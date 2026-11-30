"""TICKET-FLOW-003. Default check rolls back all SQL; --apply requires closed CLI clients."""
from __future__ import annotations
import argparse, hashlib, os, re, subprocess, sys, tempfile
from datetime import datetime, timedelta
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from ticket_flow_003_pins import FUNCTION_PINS, MIGRATION_SHA256
# Reuse the installed, known HC002/FIX001 source anchors and offline runner safety helpers.
import install_hybrid_capacity_002 as hc

ROOT=Path(__file__).resolve().parents[1]
MIGRATION=Path('sql/migrations/20261126_ticket_flow_003.sql')
UI=Path('app/ui/menu_loket.py')
WARNING='Estimasi penuh; tiket masih dapat diterbitkan'
ALLOWED=('Tersedia',WARNING)


def need(ok,message):
    if not ok: raise RuntimeError(message)


def one(text,old,new):
    need(text.count(old)==1,'Anchor UI tidak cocok; tidak ditimpa')
    return text.replace(old,new,1)


PREVIOUS_CHANGES=(
("                available = {r['id']: r for r in destinations if r['free_slots'] > 0}",
 "                available = {r['id']: r for r in destinations\n                             if r['reason'] in ('Tersedia', 'Estimasi penuh; tiket masih dapat diterbitkan')}"),
(hc.NEW,'''                details = []
                for r in destinations:
                    allowed = r['id'] in available
                    estimate = r['free_slots']
                    label = 'ESTIMASI PENUH' if allowed and not estimate else ('TERSEDIA' if allowed else 'TIDAK TERSEDIA')
                    details.append(line(f"{r['name']}: {estimate} estimasi slot · {label}",
                                        'success' if allowed and estimate else ('warning' if allowed else 'muted')))
                    counts = {'Loket': r['loket_free'], 'Poli': r['poli_free'], 'Dokter': r['doctor_free']}
                    limiting = ', '.join(name for name, value in counts.items() if value == estimate)
                    details.append(line(' | '.join(f'{name}: {value}' for name, value in counts.items())
                                        + (' | Pembatas estimasi: ' + limiting if allowed and estimate else ' | ' + r['reason']), 'muted'))'''),
("notice, failed = 'Tidak ada kapasitas tiket baru. '","notice, failed = 'Tidak ada Poli yang dapat menerima tiket. '"),
("line('Kapasitas diperiksa ulang saat konfirmasi.', 'muted')","line('Slot adalah estimasi; jadwal dan kesiapan diperiksa ulang saat konfirmasi.', 'muted')"),
('''Choice(f"{r['name']} · {r['free_slots']} slot", r['id'])''','''Choice(f"{r['name']} · {r['free_slots']} estimasi slot" + (' · PENUH' if not r['free_slots'] else ''), r['id'])'''),
("                if not await self.confirm('Konfirmasi Penerbitan', monitor(info, tickets=True) + [line('Poli tujuan: ' + target['name'])],",
 '''                confirmation = monitor(info, tickets=True) + [line('Poli tujuan: ' + target['name'])]
                confirmation.append(line('Slot adalah estimasi, bukan jatah pasien. Perhatikan sisa waktu dan beban antrean.', 'muted'))
                if not target['free_slots']:
                    confirmation.append(line('PERINGATAN: estimasi penuh. Tiket tetap dapat diterbitkan; pasien mungkin menunggu lebih lama.', 'warning'))
                if not await self.confirm('Konfirmasi Penerbitan', confirmation,'''),
)


CHANGES=(
("                available = {r['id']: r for r in destinations if r['free_slots'] > 0}",
 "                available = {r['id']: r for r in destinations\n                             if r['reason'] in ('Tersedia', 'Estimasi penuh; tiket masih dapat diterbitkan')}"),
(hc.NEW,'''                details = []
                for r in destinations:
                    if r['reason'] == 'Tersedia':
                        details.append(line(f"{r['name']} — TERSEDIA", 'success'))
                        details.append(line('Menerima pendaftaran', 'muted'))
                    elif r['reason'] == 'Estimasi penuh; tiket masih dapat diterbitkan':
                        details.append(line(f"{r['name']} — ANTREAN PADAT", 'warning'))
                        details.append(line('Perkiraan beban tinggi; tetap menerima pendaftaran', 'muted'))
                    else:
                        label = ('PENERBITAN DITUTUP' if r['reason'] == 'Di luar shift atau cutoff H-10 menit'
                                 else 'TIDAK BEROPERASI' if r['reason'] in ('Petugas Poli belum aktif', 'Dokter belum siap atau belum aktif', 'Hari libur', 'Jadwal atau Poli tidak tersedia')
                                 else 'PENDAFTARAN TIDAK TERSEDIA')
                        details.append(line(f"{r['name']} — {label}", 'muted'))
                        details.append(line(r['reason'] or 'Status pelayanan belum diketahui', 'muted'))'''),
("notice, failed = 'Tidak ada kapasitas tiket baru. '","notice, failed = 'Tidak ada Poli yang dapat menerima tiket. '"),
("line('Kapasitas diperiksa ulang saat konfirmasi.', 'muted')","line('Kesiapan pelayanan diperiksa ulang saat konfirmasi.', 'muted')"),
('''Choice(f"{r['name']} · {r['free_slots']} slot", r['id'])''','''Choice(r['name'], r['id'])'''),
("                if not await self.confirm('Konfirmasi Penerbitan', monitor(info, tickets=True) + [line('Poli tujuan: ' + target['name'])],",
 '''                confirmation = monitor(info, tickets=True) + [line('Poli tujuan: ' + target['name'])]
                if target['reason'] == 'Estimasi penuh; tiket masih dapat diterbitkan':
                    confirmation.append(line('PERINGATAN: antrean padat menurut estimasi. Tiket tetap dapat diterbitkan; pasien mungkin menunggu lebih lama.', 'warning'))
                if not await self.confirm('Konfirmasi Penerbitan', confirmation,'''),
)


def patch_ui(text):
    # Restore only a complete known variant, then verify the original checkpoint.
    restored=text
    for variant in (CHANGES, PREVIOUS_CHANGES):
        if all(text.count(new)==1 for _,new in variant):
            for old,new in reversed(variant): restored=one(restored,new,old)
            break
    base=one(restored,hc.NEW,hc.OLD).encode('utf-8')
    need(hc.UI_BLOB in (hc.blob_id(base),hc.blob_id(base.replace(b'\n',b'\r\n'))),'Menu Loket berbeda dari HC002; tidak ditimpa')
    result=restored
    for old,new in CHANGES:result=one(result,old,new)
    compile(result,str(UI),'exec')
    return result


def source_plans():
    p=ROOT/UI
    need(p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(ROOT.resolve()),'Menu Loket tidak tersedia atau symlink')
    raw=p.read_bytes(); text=raw.replace(b'\r\n',b'\n').decode('utf-8'); updated=patch_ui(text).encode('utf-8')
    if b'\r\n' in raw and b'\n' not in raw.replace(b'\r\n',b''):updated=updated.replace(b'\n',b'\r\n')
    return {UI:(raw,updated)}


def regress(plans,emit):
    with tempfile.TemporaryDirectory(prefix='sirasa_tf003_') as tmp:
        target=Path(tmp)/'source';target.mkdir()
        for folder in ('app','tests'):
            source=ROOT/folder
            need(source.is_dir(),'Folder hilang: '+folder)
            for p in source.rglob('*.py'):
                need(not p.is_symlink() and p.resolve().is_relative_to(source.resolve()),'Source symlink/junction')
                dest=target/p.relative_to(ROOT);dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(p.read_bytes())
        for relative,(_,updated) in plans.items():(target/relative).write_bytes(updated)
        for rel in (MIGRATION,hc.MIGRATION):
            p=target/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes((ROOT/rel).read_bytes())
        env={k:v for k,v in os.environ.items() if not(k.upper().startswith(('PG','DB_','SIRASA_','DATABASE','PYTEST','PYTHONPATH','POSTGRES')) or k.upper() in ('HOME','USERPROFILE','HOMEDRIVE','HOMEPATH'))}
        env.update(HOME=tmp,USERPROFILE=tmp,PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',SIRASA_NO_MOTION='1')
        p=subprocess.run([sys.executable,'-I','-B',str(ROOT/'tools/ticket_flow_003_offline.py'),str(target)],cwd=target,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=240)
        output=p.stdout.decode('utf-8',errors='replace');emit(output)
        n=re.findall(r'(\d+) passed',output)
        need(p.returncode==0 and n and int(n[-1])>=551 and not re.search(r'\d+ (?:skipped|xfailed|xpassed)',output),'Regresi offline belum PASS')


def state(conn):
    result={}
    for sig in FUNCTION_PINS:
        row=conn.execute('SELECT oid,prosrc,pg_get_functiondef(oid),proowner,proacl,prosecdef,provolatile,proisstrict,proconfig FROM pg_proc WHERE oid=to_regprocedure(%s)',(sig,)).fetchone()
        need(row is not None,'Function tidak tersedia: '+sig);result[sig]=row
    return result


def hashes(states):return {sig:hc.body_hash(row[1]) for sig,row in states.items()}


def verify_metadata(old,new):
    need(all(new[sig][0]==r[0] and new[sig][3:]==r[3:] for sig,r in old.items()),'Metadata function berubah; rollback')


def verify_rows(rows):
    hc.verify_quotes(rows)
    for r in rows:
        need((r[7]>0)==(r[8]=='Tersedia'),'Status estimasi/eligibility tidak konsisten')
        if r[8]==WARNING:need(r[7]==0,'Status estimasi penuh tidak konsisten')


def probe(conn,now,emit):
    # Real schedule read probes; p_observed is NOT a historical replay.
    rows=conn.execute('''SELECT DISTINCT d.work_date,d.shift_id,c.id,w.starts_at,w.ends_at
          FROM sirasa.duty_assignments d CROSS JOIN sirasa.clinics c
          CROSS JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date,d.shift_id) w
          WHERE d.work_date=(%s AT TIME ZONE 'Asia/Jakarta')::date AND d.duty_type='LOKET' AND c.is_active
            AND w.is_active AND w.daily_status IS DISTINCT FROM 'DITUTUP' AND w.ends_at-w.starts_at>interval '11 minutes' ''',(now,)).fetchall()
    exercised=0; advisory=0
    early={'Jadwal atau Poli tidak tersedia','Di luar shift atau cutoff H-10 menit','Hari libur','Masih ada tiket tanpa reservasi atau dari shift sebelumnya'}
    for day,shift,cid,start,end in rows:
        for t in (start+timedelta(minutes=1),end-timedelta(minutes=11),end-timedelta(minutes=10)):
            r=conn.execute('SELECT * FROM sirasa.capacity_quote_rev006(%s,%s,%s,NULL,%s)',(day,shift,cid,t)).fetchone()
            need(r is not None and all(x>=0 for x in r[:4]) and r[3]==min(r[:3]),'Probe invariant gagal')
            if t==end-timedelta(minutes=10):need(r[:4]==(0,0,0,0) and r[4]=='Di luar shift atau cutoff H-10 menit','Cutoff H-10 gagal')
            else:
                exercised+=int(r[4] not in early);advisory+=int(r[4]==WARNING)
                need((r[3]>0)==(r[4]=='Tersedia'),'Status estimasi tidak konsisten')
    emit(f'Probe jadwal: {len(rows)*3}; konteks query utama: {exercised}; kasus estimasi penuh nyata: {advisory} (bukan simulasi historis)')
    # No writes or synthetic business rows; no sequences consumed.
    for label,want in [('Tersedia',True),(WARNING,True),('Petugas Poli belum aktif',False),('Dokter belum siap atau belum aktif',False),('Di luar shift atau cutoff H-10 menit',False),(None,False)]:
        got=conn.execute("SELECT NOT (%s::text IS DISTINCT FROM 'Tersedia' AND %s::text IS DISTINCT FROM 'Estimasi penuh; tiket masih dapat diterbitkan')",(label,label)).fetchone()[0]
        need(got==want,'Predicate izin tiket gagal')
    emit('PASS 6 predicate SQL izin penerbitan (bukan penerbitan tiket nyata)')
    return exercised


def backup(path,old,plans,emit):
    with ZipFile(path,'x',compression=ZIP_DEFLATED) as z:
        z.writestr('previous_functions.sql','\n\n'.join(r[2].rstrip(';\n')+';' for r in old.values())+'\n')
        for rel,(orig,_) in plans.items():z.writestr(rel.as_posix(),orig)
    with ZipFile(path) as z:need(z.testzip() is None,'Backup terbatas rusak')
    emit('PASS backup function/source '+path.name)


def db_patch(apply,stamp,plans,emit):
    from preflight_normal_integration_001 import connect_normal,tables,rows_state
    from psycopg import sql
    conn=connect_normal();started=False;commit_attempted=False;committed=False
    try:
        conn.execute('BEGIN');started=True
        conn.execute("SET LOCAL lock_timeout='3s'");conn.execute("SET LOCAL statement_timeout='120s'");conn.execute('SET LOCAL check_function_bodies=on')
        need(conn.execute('SELECT current_database()').fetchone()[0]=='sirasa_db','Database bukan sirasa_db')
        need(conn.execute('SELECT pg_try_advisory_xact_lock(692006,25001)').fetchone()[0],'Operasional aktif; tutup seluruh CLI')
        names=tables(conn);need(len(names)==40,'Kontrak 40 tabel tidak cocok')
        conn.execute(sql.SQL('LOCK TABLE {} IN SHARE ROW EXCLUSIVE MODE').format(sql.SQL(', ').join(sql.Identifier('sirasa',n) for n in names)))
        old=state(conn);current=hashes(old)
        old_pins={s:p[0] for s,p in FUNCTION_PINS.items()};new_pins={s:p[1] for s,p in FUNCTION_PINS.items()}
        need(current in (old_pins,new_pins),'Function aktual berbeda dari HC002/TF003; tidak ditimpa: '+', '.join(s for s in current if current[s] not in FUNCTION_PINS[s]))
        migration=(ROOT/MIGRATION).read_text(encoding='utf-8');need(hashlib.sha256(migration.encode()).hexdigest()==MIGRATION_SHA256,'Hash SQL patch tidak cocok')
        # If DB already patched, allow repair of a verified UI only, without another mutation.
        already=current==new_pins
        before=rows_state(conn,names);now=conn.execute('SELECT clock_timestamp()').fetchone()[0]
        before_quotes=hc.quotes(conn,now);hc.verify_quotes(before_quotes)
        if apply and (not already or any(orig!=updated for orig,updated in plans.values())):backup(ROOT/f'TICKET_FLOW_003_BACKUP_{stamp}.zip',old,plans,emit)
        if not already:conn.execute(migration)
        new=state(conn);need(hashes(new)==new_pins,'Hash function sesudah patch tidak cocok');verify_metadata(old,new)
        after_quotes=hc.quotes(conn,now);verify_rows(after_quotes)
        exercised=probe(conn,now,emit)+sum(r[8] not in ('Jadwal atau Poli tidak tersedia','Di luar shift atau cutoff H-10 menit','Hari libur','Masih ada tiket tanpa reservasi atau dari shift sebelumnya') for r in after_quotes)
        need(exercised>0,'Tidak ada konteks valid untuk query utama; jalankan saat jadwal aktif, jangan paksa commit')
        need(tables(conn)==names and rows_state(conn,names)==before,'Data bisnis berubah; rollback')
        emit('PASS 40 tabel; seluruh data tetap; OID, owner, ACL dan metadata tiga function terverifikasi')
        for label,rows in [('SEBELUM',before_quotes),('SESUDAH',after_quotes)]:
            if not rows:emit(label+' tidak ada shift Loket aktif')
            for r in rows:emit(f'{label} shift={r[1]} {r[3]}: Loket={r[4]} Poli={r[5]} Dokter={r[6]} ESTIMASI={r[7]} | {r[8]}')
        if not apply or already:
            conn.execute('ROLLBACK');started=False
            emit('CHECK PASS — ROLLBACK, tidak ada perubahan permanen' if not apply else 'DB TF003 sudah terpasang; tidak ada mutasi DB ulang')
            return apply
        hc.verify_source(plans);commit_attempted=True;conn.execute('COMMIT');committed=True;started=False
        emit('DB COMMIT CONFIRMED');need(hashes(state(conn))==new_pins,'Verifikasi pasca-COMMIT gagal; review manual')
        emit('PASS verifikasi pasca-COMMIT');return True
    except BaseException:
        if started and not commit_attempted:
            try:conn.execute('ROLLBACK');emit('ROLLBACK database dikonfirmasi')
            except Exception:emit('Koneksi terputus; periksa DB sebelum mengulang')
        if commit_attempted and not committed:emit('STATUS COMMIT TIDAK DIKETAHUI; jangan ulang tanpa review')
        if committed:emit('DB SUDAH COMMIT; source perlu verifikasi; jangan jalankan CLI')
        raise
    finally:conn.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--apply',action='store_true');args=parser.parse_args()
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f');report=ROOT/f'TICKET_FLOW_003_REPORT_{stamp}.txt'
    with report.open('x',encoding='utf-8') as f:
        def emit(msg):print(msg,flush=True);f.write(msg+'\n');f.flush()
        try:
            emit('TICKET-FLOW-003 FIX001 — status pelayanan tanpa angka slot, H-10 tetap')
            plans=source_plans();regress(plans,emit);hc.verify_source(plans)
            if db_patch(args.apply,stamp,plans,emit):
                emit('DB terverifikasi; memasang UI (bukan transaksi atomik lintas DB/filesystem)')
                hc.write_source(plans,emit);emit('TICKET FLOW INSTALLATION PASS — NOT RELEASE PASS')
            return 0
        except Exception as e:
            emit('BLOCKED '+type(e).__name__+': '+(str(e) if isinstance(e,RuntimeError) else ('SQLSTATE '+str(getattr(e,'sqlstate',None))+'; periksa report, jangan paksa')));return 1
        finally:
            emit('Tidak reset data, tidak mengubah .env, tidak Git commit/push. Belum uji penerbitan/konkurensi/live CLI. Ekspor ulang schema setelah apply.');emit('REPORT '+report.name)
if __name__=='__main__':raise SystemExit(main())
