"""DOCTOR-EXAM-001: exact source compatibility, offline tests, rollback DDL, backup and installation."""
from __future__ import annotations
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[1]
TOOLS=ROOT/'tools'
BASE28='85a83b512b9c014c6fe0dcbad42ca367bd9302c374196609204d61ff1619cffa'
BASE='b38cfb8e184c1582119a02b37ca70b620e10be9c'
STAGE='SIRASA_NORMAL_STAGE_001_20261126_130759_765823.zip'
PINS={'preflight_normal_integration_001.py':'e1d69c2b91dd05e404b3a987fd445fae1734c7180a9bf2c4079b2d4d7d0295db',
      'deploy_normal_001.py':'d1e2f2bb3ec7776080fca37019417f285360006182c1bf53acfcb633c50904dc',
      'run_schedule_rev006_regression_001.py':'e1cf3ce9608c6217486f67b0ed6ca69fe779b20ea71bc7971b66133a8fd1a196'}
POLI_BUILD_PIN='7d0ef2f700668385dce02eb6007ea82798aac9cc26a2ddf24473ece6303697db'
POLI_PINS={'app/ui/poli_motion.py':'ee52fecfa55e5bad49a00fb8e7afd788c69dd7872896d520c285c8c727ab0eaa',
'app/ui/poli_workspace.py':'743a1708127c79d397a5c7a4fc958af51c879e3bdb0706778a4fc945374f49e8',
 'tests/test_poli_ui_001.py':'b35595d5ab2593db678df30a080a2164062d162a63123b2cce0b4070ed307847'}
SOURCE_PINS={'app/ui/menu_clinical.py':'7a704e00ee40d13c9959ca7713ee9c207fbdf490a6a20aeb05113e5bb3169711',
 'app/services/clinical_service.py':'21dcf97e75591a8c7135e16a2f1c7775b9454614a40ef5696f798bcf2d452487',
 'app/repositories/clinical_repo.py':'27746be6382b07ebdd4ce484d5183aecb8be0806cf988acd5f9cff60e4582c15'}


def need(ok,msg):
    if not ok:raise RuntimeError(msg)


def sha(data):return hashlib.sha256(data).hexdigest()
def canon(data):return data.replace(b'\r\n',b'\n')
def verified(path,digest):need(path.is_file() and sha(canon(path.read_bytes()))==digest,'Source/tool berbeda: '+str(path.relative_to(ROOT)))


def plan(stage,target,emit):
    from doctor_exam_001 import build
    import deploy_normal_001 as deploy
    need(sha((ROOT/'patches/candidates/BATCH_HSC_001.patch').read_bytes())==BASE28,'Patch kandidat 28 tidak cocok')
    for folder in ('app','tests'):
        for path in (ROOT/folder).rglob('*'):
            if not path.is_file() or any(x.startswith('.') or x=='__pycache__' for x in path.relative_to(ROOT).parts) or path.suffix in ('.pyc','.pyo'):continue
            name=path.relative_to(ROOT).as_posix();src=deploy.safe_path(ROOT,name);dest=deploy.safe_path(target,name)
            dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,dest)
    changes={}
    with ZipFile(stage) as z:
        need(z.testzip() is None and len(z.namelist())==len(set(z.namelist())),'Staging rusak')
        m=json.loads(z.read('MANIFEST.json'))
        need(m['baseline']==BASE and m['candidate28']==BASE28 and m['database']=='sirasa_db' and len(m['files'])==107,'Staging bukan kandidat 28')
        def original(name):
            raw=z.read('source_delta/'+name)
            need(sha(raw)==m['files'][name]['after_sha256'],'Manifest stage tidak cocok: '+name)
            if name in SOURCE_PINS:need(sha(canon(raw))==SOURCE_PINS[name],'Baseline pin tidak cocok: '+name)
            return canon(raw)
        shared=('app/ui/menu_clinical.py','app/services/clinical_service.py','app/ui/loket_workspace.py')
        active={n:canon(deploy.safe_path(ROOT,n).read_bytes()) for n in shared}
        baseline={n:original(n) for n in shared}
        installed=active!=baseline
        if installed:
            verified(TOOLS/'poli_ui_001/build.py',POLI_BUILD_PIN)
            from poli_ui_001 import build as poli
            need(all(active[n]==poli.transform(n,baseline[n].decode('utf-8')).encode('utf-8') for n in shared),'Source klinis berbeda dari kandidat 28/UI-POLI-001; jangan overwrite')
            for n,pin in POLI_PINS.items():verified(deploy.safe_path(ROOT,n),pin)
        else:
            need(not any(deploy.safe_path(ROOT,n).exists() for n in POLI_PINS),'UI-POLI terpasang sebagian; perlu review')
        verified(ROOT/'app/repositories/clinical_repo.py',SOURCE_PINS['app/repositories/clinical_repo.py'])
        emit('PASS source variant: '+('candidate28 + UI-POLI-001' if installed else 'candidate28 tanpa UI-POLI-001'))
        for name in build.CHANGED:
            p=deploy.safe_path(ROOT,name);current=p.read_bytes()
            expected=active[name] if name in shared else original(name)
            need(canon(current)==expected,'Konflik file lokal: '+name)
            desired=build.transform(name,expected.decode('utf-8')).encode('utf-8');compile(desired,name,'exec')
            (target/name).write_bytes(desired);changes[name]={'before_sha256':sha(current),'after_sha256':sha(desired)}
        for name,template in build.NEW.items():
            need(not deploy.safe_path(ROOT,name).exists(),'File baru sudah ada: '+name)
            raw=(build.T/template).read_bytes();compile(raw,name,'exec');dest=deploy.safe_path(target,name);dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(raw)
            changes[name]={'before_sha256':None,'after_sha256':sha(raw)}
    for n in changes:emit('STAGE '+n)
    return changes,installed


def regress(target,scratch,poli,emit):
    runner=(TOOLS/'run_schedule_rev006_regression_001.py').read_text(encoding='utf-8')
    anchor="'test_loket_service.py','test_rev006_release_integration_001.py',"
    need(runner.count(anchor)==1,'Runner test list berubah')
    extra=['test_holiday_001.py','test_holiday_rev006_001.py','test_holiday_cutoff_rev006_001.py','test_holiday_replan_rev006_001.py','test_loket_repo.py','test_poli_dokter_001.py','test_operational_001.py','test_hsc_001.py','test_doctor_exam_001.py']
    if poli:extra.append('test_poli_ui_001.py')
    runner=runner.replace(anchor,anchor+'\n        '+','.join(repr(n) for n in extra)+',')
    child=scratch/'exam_regression.py';child.write_text(runner,encoding='utf-8')
    env={k:v for k,v in os.environ.items() if not(k.upper().startswith(('PG','DB_','SIRASA_','DATABASE','PYTEST','PYTHONPATH','POSTGRES')) or k.upper() in ('HOME','USERPROFILE','HOMEDRIVE','HOMEPATH'))}
    env.update(HOME=str(scratch),USERPROFILE=str(scratch),PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',SIRASA_NO_MOTION='1')
    result=subprocess.run([sys.executable,'-I','-B',str(child),str(target)],cwd=target,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=240,check=False)
    out=result.stdout.decode('utf-8',errors='replace');emit(out)
    n=re.findall(r'(\d+) passed',out)
    need(result.returncode==0 and n and int(n[-1])>=(485 if poli else 467)+30 and not re.search(r'\d+ skipped',out),'Regresi belum PASS penuh; tidak memasang')


def gate(conn,emit):
    need(conn.execute('SELECT current_database()').fetchone()==('sirasa_db',),'Target bukan sirasa_db')
    conn.execute('SELECT pg_stat_clear_snapshot()')
    need(not conn.execute("SELECT 1 FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid() AND backend_type='client backend' LIMIT 1").fetchone(),'Tutup seluruh CLI, Voice Worker, dan koneksi pgAdmin ke sirasa_db')
    need(not conn.execute("SELECT 1 FROM pg_event_trigger WHERE evtenabled<>'D' LIMIT 1").fetchone(),'Event trigger aktif; perlu review')
    n=conn.execute('SELECT count(*) FROM sirasa.examinations WHERE ended_at IS NULL').fetchone()[0]
    emit(f'GATE pemeriksaan aktif: {n}')
    need(n==0,'Selesaikan pemeriksaan aktif dengan versi lama dahulu. Tidak ada reset.')
    # Additive migration; other attendance/queue obligations can be preserved exactly.


def state(normal,conn):
    names=normal.tables(conn)
    return names,normal.rows_state(conn,names),normal.catalog_state(conn)


def candidate(normal,conn,baseline):
    from app.repositories import system_repo
    from app.services import system_service
    names,rows,_=baseline
    need(set(normal.tables(conn))==set(names)|{'examination_records'},'Inventory bukan 40 tabel yang diharapkan')
    result=system_service._evaluate_inventory(system_repo.inspect_database(conn,'sirasa'),'sirasa')
    need(result.ready and result.table_count==40,'Kontrak schema 40 tabel belum lengkap')
    need(normal.rows_state(conn,names)==rows,'Data lama berubah; batalkan deployment')
    need(conn.execute('SELECT count(*) FROM sirasa.examination_records').fetchone()==(0,),'Tabel baru harus kosong saat instalasi')


def lock_tables(conn,names):
    from psycopg import sql
    conn.execute(sql.SQL('LOCK TABLE {} IN ACCESS EXCLUSIVE MODE NOWAIT').format(sql.SQL(', ').join(sql.Identifier('sirasa',n) for n in names)))


def ddl(conn,body):
    import psycopg
    with psycopg.ClientCursor(conn) as cur:
        cur.execute(body)
        while cur.nextset():pass
    conn.execute('SET CONSTRAINTS ALL IMMEDIATE')


def install(normal,deploy,target,changes,args,folder,emit):
    env_hash=sha((ROOT/'.env').read_bytes());backup=folder/'source_before.zip'
    body=(ROOT/'sql/candidates/DOCTOR_EXAM_001.sql').read_text(encoding='utf-8')
    # SQL pins are produced at package build; do not allow accidental local edit.
    need(sha(body.encode('utf-8'))==SQL_PIN,'SQL migration berbeda dari paket')
    base=None;source_started=False;commit_attempted=False;committed=False
    try:
        with normal.connect_normal() as conn:
            with conn.transaction(force_rollback=True):
                conn.execute('SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE')
                names=normal.tables(conn);need(len(names)==39 and 'examination_records' not in names,'Schema bukan baseline 39 tabel')
                lock_tables(conn,names);gate(conn,emit);base=state(normal,conn)
                ddl(conn,body);candidate(normal,conn,base)
                emit('PASS rollback DDL: 40 tabel, data lama tetap, tabel baru kosong')
            with conn.transaction(force_rollback=True):
                conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                gate(conn,emit);need(state(normal,conn)==base,'Rollback dry-run tidak dapat diverifikasi')
                emit('PASS rollback schema/data/sequence baseline 39')
            if not args.apply:return True,True
            deploy.source_backup(ROOT,changes,backup);emit('PASS backup source')
            with conn.transaction():
                conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                gate(conn,emit);need(state(normal,conn)==base,'Database berubah sejak dry-run')
                snapshot=conn.execute('SELECT pg_export_snapshot()').fetchone()[0]
                deploy.pg_backup(conn,args.pg_bin,folder/'sirasa_db_before.dump',snapshot)
            emit('PASS backup database (archive list/decode; restore live belum diuji)')
            with conn.transaction():
                conn.execute('SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE')
                lock_tables(conn,base[0]);gate(conn,emit);need(state(normal,conn)==base,'Database berubah sejak backup')
                need(sha((ROOT/'.env').read_bytes())==env_hash,'.env berubah')
                deploy.check_before(ROOT,changes)
                ddl(conn,body);candidate(normal,conn,base)
                source_started=True;deploy.apply_source(ROOT,target,changes)
                gate(conn,emit);need(sha((ROOT/'.env').read_bytes())==env_hash,'.env berubah')
                after=normal.catalog_state(conn);commit_attempted=True;emit('PASS 40 tabel dan source; menuju COMMIT')
            committed=True;emit('COMMIT berhasil dikonfirmasi')
            with conn.transaction(force_rollback=True):
                conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                gate(conn,emit);candidate(normal,conn,base)
                need(normal.catalog_state(conn)==after,'Schema berubah pasca-COMMIT')
                need(all(deploy.local_hash(deploy.safe_path(ROOT,n))==h['after_sha256'] for n,h in changes.items()),'Source berubah pasca-COMMIT')
                need(sha((ROOT/'.env').read_bytes())==env_hash,'.env berubah')
            emit('PASS verifikasi pasca-COMMIT: 40 tabel, data lama, source, .env')
        return True,True
    except BaseException as exc:
        emit(f'BLOCKED {type(exc).__name__}; SQLSTATE={getattr(exc,"sqlstate",None)}')
        if isinstance(exc,RuntimeError):emit(str(exc)[:300])
        elif getattr(exc,'diag',None) is not None:emit((exc.diag.message_primary or 'SQL error')[:200])
        for fr in traceback.extract_tb(exc.__traceback__):emit(f'  {Path(fr.filename).name}:{fr.lineno} in {fr.name}')
        if base is None and not source_started:return False,True
        if not committed:
            try:
                with normal.connect_normal() as check:
                    with check.transaction(force_rollback=True):
                        check.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                        gate(check,emit);need(state(normal,check)==base,'Rollback tidak terverifikasi')
                if source_started:deploy.restore_source(ROOT,changes,backup)
                emit('PASS baseline rollback, source dipulihkan bila tersentuh')
                return False,True
            except BaseException as recovery:emit('RECOVERY BLOCKED '+type(recovery).__name__)
        emit('STOP: status COMMIT atau recovery belum aman. Jangan buka aplikasi/ulang installer.')
        return False,False


def main():
    p=argparse.ArgumentParser(description=__doc__);mode=p.add_mutually_exclusive_group(required=True);mode.add_argument('--prepare',action='store_true');mode.add_argument('--apply',action='store_true')
    p.add_argument('--stage',type=Path,default=ROOT/STAGE);p.add_argument('--pg-bin');args=p.parse_args()
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f');report=ROOT/f'DOCTOR_EXAM_001_REPORT_{stamp}.txt';journal=ROOT/'DOCTOR_EXAM_001_IN_PROGRESS.json';owned=False;safe=True
    with report.open('x',encoding='utf-8') as f:
        def emit(m):print(m,flush=True);f.write(str(m)+'\n');f.flush()
        try:
            for n in ('NORMAL_DEPLOY_001_IN_PROGRESS.json','UI_POLI_001_IN_PROGRESS.json',journal.name):need(not (ROOT/n).exists(),'Pemasangan lain belum selesai: '+n)
            for n,pin in PINS.items():verified(TOOLS/n,pin)
            import preflight_normal_integration_001 as normal
            import deploy_normal_001 as deploy
            need(args.stage.is_file(),'ZIP staging kandidat 28 tidak ditemukan')
            with tempfile.TemporaryDirectory(prefix='sirasa_doctor_exam_') as tmp:
                scratch=Path(tmp);target=scratch/'source';target.mkdir()
                changes,poli=plan(args.stage,target,emit);regress(target,scratch,poli,emit)
                need(not any(n=='app' or n.startswith('app.') for n in sys.modules),'App aktif terimpor sebelum deployment')
                sys.path.insert(0,str(target))
                folder=ROOT/f'DOCTOR_EXAM_001_BACKUP_{stamp}'
                with journal.open('x',encoding='utf-8') as jf:
                    owned=True;json.dump({'backup':folder.name,'report':report.name,'apply':args.apply},jf);jf.flush();os.fsync(jf.fileno())
                if args.apply:folder.mkdir()
                safe=False;ok,safe=install(normal,deploy,target,changes,args,folder,emit)
            if ok:emit('DOCTOR EXAM INSTALLATION PASS — NOT RELEASE PASS' if args.apply else 'DOCTOR EXAM PREPARATION PASS — belum terpasang')
            else:emit('DOCTOR EXAM BLOCKED')
            emit('NOT TESTED: pelayanan positif CLI/PG, concurrency live, recovery backup live, perangkat terminal Windows')
            return 0 if ok else 1
        except BaseException as exc:
            emit('BLOCKED '+type(exc).__name__+(': '+str(exc)[:250] if isinstance(exc,RuntimeError) else ''))
            for fr in traceback.extract_tb(exc.__traceback__):emit(f'  {Path(fr.filename).name}:{fr.lineno} in {fr.name}')
            return 1
        finally:
            if owned and safe:journal.rename(ROOT/f'DOCTOR_EXAM_001_JOURNAL_{stamp}.json')
            elif owned:emit('Marker IN_PROGRESS dipertahankan; jangan buka aplikasi/ulang pemasangan')
            print('REPORT '+report.name,flush=True)


SQL_PIN='d958deb57f1650a14a4583fb50301879707abf650379e570423711c286dc1f39'
if __name__=='__main__':raise SystemExit(main())
