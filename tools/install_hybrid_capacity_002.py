"""HYBRID-CAPACITY-002, explicit check/apply; no Git mutations or data reset."""
from __future__ import annotations
import argparse, hashlib, json, os, re, shutil, subprocess, sys, tempfile
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from hybrid_capacity_002_pins import BASELINE_BODY_SHA256, PATCH_BODY_SHA256, UI_BLOB, MIGRATION_SHA256
ROOT=Path(__file__).resolve().parents[1]
MIGRATION=Path('sql/migrations/20261126_hybrid_capacity_002.sql')
UI=Path('app/ui/menu_loket.py')
FIXTURE=Path('tests/workspace_fakes.py')
FIXTURE_BLOB='b406682462472d2d83e82ab73464d08265e17427'
FIXTURE_OLD="dict(id=3,name='Poli Umum',free_slots=2,reason='Tersedia')"
FIXTURE_NEW="dict(id=3,name='Poli Umum',loket_free=7,poli_free=5,doctor_free=2,free_slots=2,reason='Tersedia')"
NAMES=('Poli Anak','Poli Gigi','Poli Umum')
SIGNATURE='sirasa.capacity_quote_rev006(date,bigint,bigint,bigint,timestamptz)'
OLD='''                details = [line(f"{r['name']}: {r['free_slots']} slot" + (f" — {r['reason']}" if not r['free_slots'] else ''),
                                'muted' if not r['free_slots'] else 'success') for r in destinations]'''
NEW='''                details = []
                for r in destinations:
                    details.append(line(f"{r['name']}: {r['free_slots']} slot", 'success' if r['free_slots'] else 'muted'))
                    counts = {'Loket': r['loket_free'], 'Poli': r['poli_free'], 'Dokter': r['doctor_free']}
                    limiting = ', '.join(name for name, value in counts.items() if value == r['free_slots'])
                    details.append(line(' | '.join(f'{name}: {value}' for name, value in counts.items())
                                        + (' | Pembatas: ' + limiting if r['free_slots'] else ' | ' + r['reason']), 'muted'))'''

def need(ok,msg):
    if not ok: raise RuntimeError(msg)

def body_hash(body): return hashlib.sha256(body.strip().replace('\r\n','\n').encode('utf-8')).hexdigest()

def blob_id(data):
    return hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()

def source_plan(relative,pin,old,new):
    path=ROOT/relative
    need(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(ROOT.resolve()),'Source tidak tersedia atau symlink: '+str(relative))
    orig=path.read_bytes();canon=orig.replace(b'\r\n',b'\n');text=canon.decode('utf-8')
    if text.count(new)==1 and old not in text:
        # Reverse exactly the known change and verify the original checkpoint.
        reverted=text.replace(new,old,1).encode('utf-8')
        need(pin in (blob_id(reverted),blob_id(reverted.replace(b'\n',b'\r\n'))),'Source terpasang berbeda dari checkpoint: '+str(relative))
        return orig,orig
    need(pin in (blob_id(canon),blob_id(orig)) and text.count(old)==1,'Source berbeda dari checkpoint; tidak ditimpa: '+str(relative))
    patched=text.replace(old,new,1).encode('utf-8')
    if b'\r\n' in orig and b'\n' not in orig.replace(b'\r\n',b''):
        patched=patched.replace(b'\n',b'\r\n')
    compile(patched,str(relative),'exec')
    return orig,patched

def source_plans():
    return {UI:source_plan(UI,UI_BLOB,OLD,NEW),FIXTURE:source_plan(FIXTURE,FIXTURE_BLOB,FIXTURE_OLD,FIXTURE_NEW)}

def regress(plans,emit):
    with tempfile.TemporaryDirectory(prefix='sirasa_hc002_') as tmp:
        target=Path(tmp)/'source';target.mkdir()
        for folder in ('app','tests'):
            source=ROOT/folder
            need(source.is_dir(),'Folder hilang: '+folder)
            for p in source.rglob('*.py'):
                need(not p.is_symlink() and p.resolve().is_relative_to(source.resolve()),'Source symlink/junction')
                dest=target/p.relative_to(ROOT);dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(p.read_bytes())
        for relative,(_,updated) in plans.items():
            (target/relative).write_bytes(updated)
        sql=target/MIGRATION;sql.parent.mkdir(parents=True);sql.write_bytes((ROOT/MIGRATION).read_bytes())
        env={k:v for k,v in os.environ.items() if not(k.upper().startswith(('PG','DB_','SIRASA_','DATABASE','PYTEST','PYTHONPATH','POSTGRES')) or k.upper() in ('HOME','USERPROFILE','HOMEDRIVE','HOMEPATH'))}
        env.update(HOME=tmp,USERPROFILE=tmp,PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',SIRASA_NO_MOTION='1')
        p=subprocess.run([sys.executable,'-I','-B',str(ROOT/'tools/hybrid_capacity_002_offline.py'),str(target)],cwd=target,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=240)
        output=p.stdout.decode('utf-8',errors='replace');emit(output)
        n=re.findall(r'(\d+) passed',output)
        need(p.returncode==0 and n and int(n[-1])>=541 and not re.search(r'\d+ skipped',output),'Regresi offline belum PASS')

def function_state(conn):
    row=conn.execute('SELECT oid,prosrc,pg_get_functiondef(oid),proowner,proacl FROM pg_proc WHERE oid=to_regprocedure(%s)',(SIGNATURE,)).fetchone()
    need(row is not None,'Function baseline tidak ditemukan');return row

def configs(conn):
    return conn.execute('SELECT id,name,estimated_exam_minutes,buffer_minutes FROM sirasa.clinics WHERE name=ANY(%s) ORDER BY name',(list(NAMES),)).fetchall()

def nonconfig_digest(conn):
    return conn.execute("SELECT count(*),md5(coalesce(string_agg(h,'' ORDER BY h),'')) FROM (SELECT md5((to_jsonb(c)-'estimated_exam_minutes'-'buffer_minutes')::text) h FROM sirasa.clinics c) t").fetchone()

def quotes(conn,now):
    return conn.execute('''SELECT d.work_date,d.shift_id,c.id,c.name,q.loket_free,q.poli_free,q.doctor_free,q.free_slots,q.reason
      FROM (SELECT DISTINCT work_date,shift_id FROM sirasa.duty_assignments WHERE duty_type='LOKET' AND work_date=(%s AT TIME ZONE 'Asia/Jakarta')::date AND status='TERJADWAL') d
      CROSS JOIN sirasa.clinics c CROSS JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date,d.shift_id) w
      CROSS JOIN LATERAL sirasa.capacity_quote_rev006(d.work_date,d.shift_id,c.id,NULL,%s) q
      WHERE c.is_active AND w.starts_at<=%s AND %s<w.ends_at ORDER BY d.shift_id,c.id''',(now,now,now,now)).fetchall()

def verify_quotes(rows):
    for r in rows:
        need(all(isinstance(x,int) and x>=0 for x in r[4:8]) and r[7]==min(r[4:7]),'Invariant slot gagal')

def backup(path,old,cfg,plans,emit):
    # Targeted rollback material, not full database backup; review before restoring.
    with ZipFile(path,'x',compression=ZIP_DEFLATED) as z:
        z.writestr('previous_capacity_function.sql',old[2].rstrip(';\n')+';\n')
        z.writestr('previous_clinic_config.json',json.dumps(cfg,ensure_ascii=False,indent=2))
        for relative,(orig,_) in plans.items():
            z.writestr(relative.as_posix(),orig)
    with ZipFile(path) as z:need(z.testzip() is None,'Backup rusak')
    emit('PASS backup terbatas '+path.name)

def db_patch(apply,stamp,plans,emit):
    from preflight_normal_integration_001 import connect_normal,tables,rows_state
    from psycopg import sql
    conn=connect_normal();committed=False; started=False;commit_attempted=False
    try:
        conn.execute('BEGIN');started=True
        conn.execute("SET LOCAL lock_timeout='3s'");conn.execute("SET LOCAL statement_timeout='120s'")
        need(conn.execute('SELECT current_database()').fetchone()[0]=='sirasa_db','Database bukan sirasa_db')
        need(conn.execute('SELECT pg_try_advisory_xact_lock(692006,25001)').fetchone()[0],'Operasional masih aktif; tutup seluruh CLI')
        names=tables(conn);need(len(names)==40,'Kontrak 40 tabel tidak cocok')
        conn.execute(sql.SQL('LOCK TABLE {} IN SHARE ROW EXCLUSIVE MODE').format(sql.SQL(', ').join(sql.Identifier('sirasa',n) for n in names)))
        old=function_state(conn);h=body_hash(old[1]);cfg=configs(conn)
        need(tuple(r[1] for r in cfg)==NAMES,'Tiga Poli baseline tidak cocok')
        if h==PATCH_BODY_SHA256:
            need(all(r[2:]==(5,5) for r in cfg),'Patch function sudah ada tetapi konfigurasi berbeda; review')
            emit('PASS function HC002 dan konfigurasi sudah terpasang; tidak mengubah DB lagi');conn.execute('ROLLBACK');return True
        need(h==BASELINE_BODY_SHA256,'Hash function baseline berbeda; tidak ditimpa: '+h)
        need(all(r[2:]==(15,15) for r in cfg),'Konfigurasi aktual berbeda dari 15/15; tidak ditimpa')
        migration=(ROOT/MIGRATION).read_text(encoding='utf-8')
        need(hashlib.sha256(migration.encode('utf-8')).hexdigest()==MIGRATION_SHA256 and body_hash(migration.split('$f$',2)[1])==PATCH_BODY_SHA256,'Hash patch SQL tidak cocok')
        before=rows_state(conn,[n for n in names if n!='clinics']);clinic_before=nonconfig_digest(conn)
        all_clinics_before=conn.execute('SELECT id,name,estimated_exam_minutes,buffer_minutes FROM sirasa.clinics ORDER BY id').fetchall()
        all_clinics_expected=[(r[0],r[1],5,5) if r[1] in NAMES else r for r in all_clinics_before]
        now=conn.execute('SELECT clock_timestamp()').fetchone()[0]
        old_quotes=quotes(conn,now);verify_quotes(old_quotes)
        if apply:backup(ROOT/f'HYBRID_CAPACITY_002_BACKUP_{stamp}.zip',old,cfg,plans,emit)
        conn.execute(migration)
        conn.execute('UPDATE sirasa.clinics SET estimated_exam_minutes=%s,buffer_minutes=%s WHERE name=ANY(%s)',(5,5,list(NAMES)))
        new=function_state(conn);need(body_hash(new[1])==PATCH_BODY_SHA256 and new[0]==old[0] and new[3:]==old[3:],'Function/OID/owner/ACL tidak cocok')
        need(all(r[2:]==(5,5) for r in configs(conn)),'Konfigurasi baru tidak cocok')
        # Exercise PostgreSQL capacity arithmetic and actual active-shift queries.
        for minutes,buffer,unit,want in ((300,20,5,56),(180,20,5,32),(180,5,5,35),(180,15,3,55),(180,15,2,82),(0,20,5,0)):
            got=conn.execute('SELECT sirasa.capacity_units_rev006(%s::numeric,%s,%s)',(minutes,buffer,unit)).fetchone()[0]
            need(got==want,'Aritmetika kapasitas PostgreSQL gagal')
        new_quotes=quotes(conn,now);verify_quotes(new_quotes)
        # Probe each scheduled open window before cutoff; no synthetic business rows.
        probes=conn.execute('''SELECT DISTINCT d.work_date,d.shift_id,c.id,w.starts_at,w.ends_at
          FROM sirasa.duty_assignments d CROSS JOIN sirasa.clinics c
          CROSS JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date,d.shift_id) w
          WHERE d.work_date=(%s AT TIME ZONE 'Asia/Jakarta')::date AND d.duty_type='LOKET' AND c.is_active
            AND w.is_active AND w.daily_status IS DISTINCT FROM 'DITUTUP' AND w.ends_at-w.starts_at>interval '11 minutes' ''',(now,)).fetchall()
        from datetime import timedelta
        early={'Jadwal atau Poli tidak tersedia','Di luar shift atau cutoff H-10 menit','Hari libur','Masih ada tiket tanpa reservasi atau dari shift sebelumnya'}
        exercised=sum(r[8] not in early for r in new_quotes)
        for day,shift,cid,start,end in probes:
            # Function accepts p_observed for deterministic read-only boundary checks, not historical replay.
            for t in (start+timedelta(minutes=1),end-timedelta(minutes=10)):
                r=conn.execute('SELECT * FROM sirasa.capacity_quote_rev006(%s,%s,%s,NULL,%s)',(day,shift,cid,t)).fetchone()
                need(r is not None and all(x>=0 for x in r[:4]) and r[3]==min(r[:3]),'Probe invariant slot gagal')
                if t==end-timedelta(minutes=10):need(r[:4]==(0,0,0,0),'Cutoff H-10 gagal')
                else:exercised+=int(r[4] not in early)
        need(exercised>0,'Belum ada konteks valid untuk menguji query utama; tidak commit')
        need(conn.execute('SELECT id,name,estimated_exam_minutes,buffer_minutes FROM sirasa.clinics ORDER BY id').fetchall()==all_clinics_expected,'Konfigurasi Poli selain target berubah')
        need(tables(conn)==names and rows_state(conn,[n for n in names if n!='clinics'])==before and nonconfig_digest(conn)==clinic_before,'Data selain konfigurasi target berubah')
        emit('PASS 40 tabel, seluruh data nonkonfigurasi tetap, function/OID/ACL terverifikasi')
        emit('PASS 6 aritmetika SQL; '+str(len(probes)*2)+' probe jadwal/cutoff (bukan simulasi historis)')
        for label,rows in [('SEBELUM',old_quotes),('SESUDAH',new_quotes)]:
            if not rows:emit(label+' tidak ada shift Loket yang sedang berjalan')
            for r in rows:emit(f'{label} shift={r[1]} {r[3]}: Loket={r[4]} Poli={r[5]} Dokter={r[6]} SLOT={r[7]} | {r[8]}')
        if not apply:
            conn.execute('ROLLBACK');started=False;emit('CHECK PASS — ROLLBACK, tidak ada perubahan permanen');return False
        verify_source(plans)
        commit_attempted=True;conn.execute('COMMIT');committed=True;started=False
        emit('DB COMMIT CONFIRMED')
        need(body_hash(function_state(conn)[1])==PATCH_BODY_SHA256 and all(r[2:]==(5,5) for r in configs(conn)),'Verifikasi pasca-COMMIT gagal; review manual')
        emit('PASS verifikasi pasca-COMMIT');return True
    except BaseException:
        if started and not commit_attempted:
            try:conn.execute('ROLLBACK');emit('ROLLBACK database dikonfirmasi')
            except Exception:emit('Koneksi terputus; periksa status DB sebelum mengulang')
        if commit_attempted and not committed:emit('STATUS COMMIT TIDAK DIKETAHUI; jangan reset atau ulang tanpa review')
        if committed:emit('DB SUDAH COMMIT; jangan anggap rollback')
        raise
    finally:conn.close()

def verify_source(plans):
    for relative,(orig,_) in plans.items():
        p=ROOT/relative
        need(not p.is_symlink() and p.resolve().is_relative_to(ROOT.resolve()) and p.read_bytes()==orig,'Source berubah sejak preflight: '+str(relative))

def write_source(plans,emit):
    verify_source(plans)
    for relative,(orig,updated) in plans.items():
        if orig==updated:emit('PASS sudah terpasang '+str(relative));continue
        p=ROOT/relative
        need(p.read_bytes()==orig,'Source berubah sejak preflight: '+str(relative))
        fd,tmp=tempfile.mkstemp(prefix='.hc002-',dir=p.parent)
        try:
            with os.fdopen(fd,'wb') as f:f.write(updated);f.flush();os.fsync(f.fileno())
            os.replace(tmp,p);need(p.read_bytes()==updated,'Verifikasi source gagal: '+str(relative));emit('PASS '+str(relative))
        finally:
            if os.path.exists(tmp):os.unlink(tmp)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--apply',action='store_true');args=parser.parse_args()
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f');report=ROOT/f'HYBRID_CAPACITY_002_REPORT_{stamp}.txt'
    with report.open('x',encoding='utf-8') as f:
        def emit(msg):print(msg,flush=True);f.write(msg+'\n');f.flush()
        try:
            emit('HYBRID-CAPACITY-002 FIX001 — fixture AUTO-006 sesuai kontrak kapasitas')
            plans=source_plans();regress(plans,emit);verify_source(plans)
            committed=db_patch(args.apply,stamp,plans,emit)
            if args.apply and committed:
                emit('DB telah terpasang; memasang UI dan fixture berikutnya (bukan transaksi lintas FS/DB)')
                write_source(plans,emit);emit('HYBRID CAPACITY INSTALLATION PASS — NOT RELEASE PASS')
            return 0
        except Exception as e:
            # Don't dump credentials or SQL traceback containing connection strings.
            emit('BLOCKED '+type(e).__name__+': '+(str(e) if isinstance(e,RuntimeError) else ('SQLSTATE '+str(getattr(e,'sqlstate',None))+'; periksa log PostgreSQL jika diperlukan')));return 1
        finally:
            emit('Tidak reset data, tidak mengubah .env, tidak Git commit/push. Belum uji penerbitan/layanan nyata atau konkurensi. Schema final GitHub perlu ekspor ulang setelah apply.')
            emit('REPORT '+report.name)
if __name__=='__main__':raise SystemExit(main())
