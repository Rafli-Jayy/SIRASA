"""NORMAL-DEPLOY-001: verified candidate 28, backup, transactional DDL and source swap."""
from __future__ import annotations
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile
import traceback
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
PRE = 'e1d69c2b91dd05e404b3a987fd445fae1734c7180a9bf2c4079b2d4d7d0295db'
STAGE = 'SIRASA_NORMAL_STAGE_001_20261126_130759_765823.zip'
SQL_PIN = dict(zip(('REV006','Holiday','Cutoff','Replan','Capacity','Poli-Dokter','Operational','HSC'), (
    'fb719e464871d6f862ae73e5f345ed48af3527eccb3684a21ebb36e91a9ba670',
    'f576bd4510e5eff8959b12436cb6baad6854a9d74cfb79a095bb3463c67e9b3b',
    '1df8bbf1a19e12b2fa7603d790bb49c569b16edb0d2d5253efdd672b005b721e',
    '9fb50ea8aad45724e87743758d5bf58b595490349eb7270139405dc9aaaba9f2',
    '271164b460f6de4287b15b9a13bfa8b0a9825e78f0e9f1447c4ad69fabcb4313',
    'f7740fcd050855ff2061c06827fd40692157a9ca8a524f591aacc1a9fd9842a0',
    'e7aa13b83dd5416ab132a2158eb6a8b180560e1f436e9f7508c9678aa627d890',
    '8adefd0e9fadf8be753795a2cb3219b8df7028f992bfaa6077eeaa08422f9802',
)))


def need(ok, message):
    if not ok:
        raise RuntimeError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def safe_path(root, name):
    p = PurePosixPath(name)
    need(not p.is_absolute() and len(p.parts)>1 and p.parts[0] in ('app','tests')
         and all(x not in ('','.','..') and not x.startswith('.') and ':' not in x and '\\' not in x for x in p.parts)
         and p.as_posix()==name, 'Path source tidak aman')
    target=root.joinpath(*p.parts)
    need(target.resolve().is_relative_to(root.resolve()), 'Path source di luar root')
    for parent in (target, *target.parents):
        if parent==root: break
        need(not parent.is_symlink() and not getattr(parent,'is_junction',lambda:False)(), 'Symlink/junction source ditolak')
    return target


def verify_stage(path, normal, target, changes, fragments):
    need(len(changes)==107, 'Delta tidak sama dengan laporan PASS (107 file)')
    actual={name:sha(body.encode('utf-8')) for name,body in zip(normal.STAGES,fragments)}
    need(actual==SQL_PIN and len(fragments)==8, 'Hash SQL berbeda dari laporan PASS')
    manifest={'baseline':normal.BASE,'candidate28':normal.BASE28,'database':'sirasa_db','files':changes,
              'sql_stages':SQL_PIN,'release_ready':False}
    expected={'source_delta/'+n for n in changes}|{'MANIFEST.json','README.txt','MIGRATION_REVIEW_ROLLBACK_ONLY.txt'}
    with ZipFile(path) as z:
        names=z.namelist()
        need(len(names)==len(set(names)) and set(names)==expected,'Isi staging tidak sesuai/duplikat')
        need(z.testzip() is None,'ZIP staging rusak')
        need(json.loads(z.read('MANIFEST.json'))==manifest,'Manifest staging tidak cocok; jangan deploy')
        review='-- REVIEW ONLY. NOT FOR MANUAL COMMIT.\nBEGIN;\nSET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE;\n'+'\n'.join('-- STAGE '+n+'\n'+b for n,b in zip(normal.STAGES,fragments))+'\nROLLBACK;\n'
        need(z.read('MIGRATION_REVIEW_ROLLBACK_ONLY.txt')==review.encode('utf-8'),'SQL review staging tidak cocok')
        for n, hashes in changes.items():
            data=z.read('source_delta/'+n)
            need(data==safe_path(target,n).read_bytes() and sha(data)==hashes['after_sha256'],'Isi staging berbeda: '+n)


def local_hash(path):
    return sha(path.read_bytes()) if path.is_file() else None


def check_before(root, changes):
    for n,h in changes.items():
        p=safe_path(root,n)
        need(not p.exists() or p.is_file(),'Source path bukan file: '+n)
        need(local_hash(p)==h['before_sha256'],'Source berubah: '+n)


def source_backup(root, changes, path):
    check_before(root,changes)
    with path.open('xb') as f, ZipFile(f,'w',ZIP_DEFLATED) as z:
        for n,h in changes.items():
            if h['before_sha256'] is not None:
                data=safe_path(root,n).read_bytes()
                need(sha(data)==h['before_sha256'],'Source berubah saat backup: '+n)
                z.writestr(n,data)
        z.writestr('MANIFEST.json',json.dumps(changes,indent=2))
    with ZipFile(path) as z:
        need(z.testzip() is None and json.loads(z.read('MANIFEST.json'))==changes,'Backup source rusak')
        for n,h in changes.items():
            if h['before_sha256'] is not None:
                need(sha(z.read(n))==h['before_sha256'],'Hash backup source salah: '+n)


def atomic_write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd, tmp=tempfile.mkstemp(prefix='.sirasa_deploy_',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


def apply_source(root,target,changes):
    check_before(root,changes)
    for n,h in changes.items():
        path=safe_path(root,n)
        need(local_hash(path)==h['before_sha256'],'Source berubah saat pemasangan: '+n)
        data=safe_path(target,n).read_bytes()
        need(sha(data)==h['after_sha256'],'Candidate berubah: '+n)
        atomic_write(path,data)
    for n,h in changes.items():
        need(local_hash(safe_path(root,n))==h['after_sha256'],'Verifikasi source gagal: '+n)


def restore_source(root,changes,backup):
    # No overwrite of third-party edits; verify entire restoration plan before touching files.
    with ZipFile(backup) as z:
        need(z.testzip() is None and json.loads(z.read('MANIFEST.json'))==changes,'Backup source invalid')
        for n,h in changes.items():
            need(local_hash(safe_path(root,n)) in (h['before_sha256'],h['after_sha256']),'Source berubah eksternal: '+n)
            if h['before_sha256'] is not None:
                need(sha(z.read(n))==h['before_sha256'],'Backup source invalid: '+n)
        for n,h in reversed(list(changes.items())):
            p=safe_path(root,n)
            if local_hash(p)==h['before_sha256']: continue
            need(local_hash(p)==h['after_sha256'],'Source berubah saat recovery: '+n)
            if h['before_sha256'] is None: p.unlink()
            else: atomic_write(p,z.read(n))
    check_before(root,changes)


def pg_executable(name,folder):
    suffix='.exe' if os.name=='nt' else ''
    if folder:
        p=Path(folder)/(name+suffix)
        need(p.is_file(),name+' tidak ditemukan di --pg-bin'); return str(p)
    p=shutil.which(name)
    if p: return p
    if os.name=='nt':
        base=Path(os.environ.get('ProgramFiles',r'C:\Program Files'))/'PostgreSQL'
        for version in sorted(base.glob('*'),key=lambda p:tuple(int(x) if x.isdigit() else 0 for x in p.name.split('.')),reverse=True):
            p=version/'bin'/(name+suffix)
            if p.is_file(): return str(p)
    raise RuntimeError(name+' tidak ditemukan; gunakan --pg-bin "C:\\Program Files\\PostgreSQL\\18\\bin"')


def pg_backup(conn,folder,destination,snapshot):
    dump=pg_executable('pg_dump',folder)
    restore=pg_executable('pg_restore',str(Path(dump).parent))
    info=conn.info
    env={k:v for k,v in os.environ.items() if not k.upper().startswith('PG')}
    env.update(PGHOST=info.host,PGPORT=str(info.port),PGUSER=info.user,PGPASSWORD=info.password or '',
               PGCONNECT_TIMEOUT='10',PGOPTIONS='-c default_transaction_read_only=on')
    need(not destination.exists(),'Backup DB sudah ada')
    def run(argv):
        result=subprocess.run(argv,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=600,check=False)
        need(result.returncode==0,Path(argv[0]).name+' gagal (exit '+str(result.returncode)+'); periksa versi/path/izin')
        return result.stdout
    run([dump,'--dbname=sirasa_db','--format=custom','--no-password','--file='+str(destination),'--snapshot='+snapshot])
    need(destination.is_file() and destination.stat().st_size>0,'Backup database kosong')
    toc=run([restore,'--list',str(destination)])
    need(b'sirasa' in toc,'Backup tidak memuat schema sirasa')
    run([restore,'--file='+os.devnull,str(destination)])


def baseline_matches(normal,conn,state):
    names,rows,catalog=state
    return normal.tables(conn)==names and normal.rows_state(conn,names)==rows and normal.catalog_state(conn)==catalog


def candidate_check(normal,conn,names,rows):
    from app.repositories import system_repo
    from app.services import system_service
    from psycopg import sql
    result=system_service._evaluate_inventory(system_repo.inspect_database(conn,'sirasa'),'sirasa')
    need(result.ready and result.table_count==39,'Kontrak schema kandidat bukan 39 tabel atau objek kurang')
    need(normal.rows_state(conn,names)==rows,'Data lama berubah; batalkan deployment')
    need(all(conn.execute(sql.SQL('SELECT count(*) FROM {}').format(sql.Identifier('sirasa',n))).fetchone()==(0,) for n in set(normal.tables(conn))-set(names)), 'Tabel baru tidak kosong')


def deploy(normal,target,original,changes,fragments,args,folder,emit):
    import psycopg
    from psycopg import sql
    env_hash=sha((ROOT/'.env').read_bytes())
    backup=folder/'source_before.zip'
    source_backup(ROOT,changes,backup)
    emit('PASS backup source delta + manifest (file baru ditandai)')
    state=None
    source_started=False
    committed=False
    db_attempted=False
    try:
        with normal.connect_normal() as conn:
            with conn.transaction():
                conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                normal.maintenance_gate(conn,emit)
                names=normal.tables(conn)
                need(len(names)==33,'Schema bukan baseline 33 tabel')
                state=(names,normal.rows_state(conn,names),normal.catalog_state(conn))
                snapshot=conn.execute('SELECT pg_export_snapshot()').fetchone()[0]
                pg_backup(conn,args.pg_bin,folder/'sirasa_db_before.dump',snapshot)
            emit('PASS pg_dump custom archive + pg_restore list/decode; restore live belum diuji')
            # Backup snapshot transaction has ended; recheck state under exclusive locks.
            with conn.transaction():
                conn.execute('SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE')
                need(normal.tables(conn)==names,'Inventory berubah sejak backup')
                conn.execute(sql.SQL('LOCK TABLE {} IN ACCESS EXCLUSIVE MODE NOWAIT').format(sql.SQL(', ').join(sql.Identifier('sirasa',n) for n in names)))
                normal.maintenance_gate(conn,emit)
                need(baseline_matches(normal,conn,state),'Database berubah sejak snapshot backup')
                need(sha((ROOT/'.env').read_bytes())==env_hash,'.env berubah sejak backup')
                need(normal.plan_source(original,target,ROOT,lambda _:None)==changes,'Source berubah sejak staging')
                db_attempted=True
                for i,(name,body) in enumerate(zip(normal.STAGES,fragments),1):
                    with psycopg.ClientCursor(conn) as cur:
                        cur.execute(body)
                        while cur.nextset(): pass
                    emit(f'PASS DDL {i}/8 {name} (belum COMMIT)')
                conn.execute('SET CONSTRAINTS ALL IMMEDIATE')
                candidate_check(normal,conn,names,state[1])
                emit('PASS 39 tabel, semua baris lama tetap, tabel baru kosong')
                source_started=True
                apply_source(ROOT,target,changes)
                need(normal.plan_source(original,target,ROOT,lambda _:None)=={},'Source akhir belum identik dengan kandidat')
                need(sha((ROOT/'.env').read_bytes())==env_hash,'.env berubah')
                conn.execute('SELECT pg_stat_clear_snapshot()')
                normal.maintenance_gate(conn,emit)
                expected_catalog=normal.catalog_state(conn)
                emit('PASS source 107 file; menuju COMMIT')
            committed=True
            emit('COMMIT berhasil dikonfirmasi oleh PostgreSQL')
            with conn.transaction(force_rollback=True):
                conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                normal.maintenance_gate(conn,emit)
                candidate_check(normal,conn,names,state[1])
                need(normal.catalog_state(conn)==expected_catalog,'Catalog berubah setelah COMMIT')
                need(normal.plan_source(original,target,ROOT,lambda _:None)=={},'Source berubah setelah COMMIT')
                need(sha((ROOT/'.env').read_bytes())==env_hash,'.env berubah setelah COMMIT')
            emit('PASS verifikasi pasca-COMMIT: schema, data lama, source, .env')
    except BaseException as exc:
        emit(f'FAILED {type(exc).__name__}; SQLSTATE={getattr(exc,"sqlstate",None)}')
        if isinstance(exc,RuntimeError):emit(str(exc)[:350])
        elif getattr(exc,'diag',None) is not None:emit((exc.diag.message_primary or 'SQL error')[:300])
        for frame in traceback.extract_tb(exc.__traceback__):emit(f'  {Path(frame.filename).name}:{frame.lineno} in {frame.name}')
        if not db_attempted and not source_started:
            emit('STOP sebelum perubahan permanen; tidak ada source/DDL dipasang')
            return False, True
        if not committed and state is not None:
            try:
                with normal.connect_normal() as verify:
                    with verify.transaction(force_rollback=True):
                        verify.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                        normal.maintenance_gate(verify,emit)
                        need(baseline_matches(normal,verify,state),'Rollback baseline tidak dapat dikonfirmasi')
                if source_started: restore_source(ROOT,changes,backup)
                emit('PASS rollback baseline terverifikasi; source lama dipulihkan bila sudah disentuh')
                return False,True
            except BaseException as recovery:
                emit('RECOVERY BLOCKED '+type(recovery).__name__)
        emit('STOP: status COMMIT/pasca-COMMIT belum aman. Jangan jalankan CLI, ulang deploy, atau restore manual.')
        return False,False
    return True,True


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--deploy-normal',action='store_true',required=True)
    p.add_argument('--stage',default=STAGE,help='ZIP staging exact dari laporan PASS')
    p.add_argument('--pg-bin',help='Folder bin PostgreSQL')
    args=p.parse_args()
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    report=ROOT/f'NORMAL_DEPLOY_001_REPORT_{stamp}.txt'
    journal=ROOT/'NORMAL_DEPLOY_001_IN_PROGRESS.json'
    owned=False; safe_clear=False
    with report.open('x',encoding='utf-8',newline='\n') as log:
        def emit(m):
            print(m,flush=True);log.write(m+'\n');log.flush()
        try:
            need(not journal.exists(),'Ada deployment belum selesai; jangan jalankan CLI atau ulang deploy')
            runner=ROOT/'tools/preflight_normal_integration_001.py'
            need(sha(runner.read_bytes().replace(b'\r\n',b'\n'))==PRE,'Runner asli berubah')
            import preflight_normal_integration_001 as normal
            stage=Path(args.stage)
            need(stage.name==STAGE and stage.is_file(),'Staging dari laporan PASS tidak ditemukan')
            folder=ROOT/f'NORMAL_DEPLOY_BACKUP_{stamp}'
            with journal.open('x',encoding='utf-8') as f:
                owned=True; json.dump({'backup':folder.name,'stage':stage.name,'report':report.name},f);f.flush();os.fsync(f.fileno())
            safe_clear=True  # no mutation until deploy enters
            with tempfile.TemporaryDirectory(prefix='sirasa_deploy28_') as temp:
                scratch=Path(temp);target=scratch/'candidate';original=scratch/'original';target.mkdir();original.mkdir()
                fragments=normal.reconstruct(target,original,scratch,emit)
                changes=normal.plan_source(original,target,ROOT,emit)
                verify_stage(stage,normal,target,changes,fragments)
                emit('PASS staging 107 file + manifest + 8 SQL hashes, verified against reconstructed candidate 28')
                need(not any(n=='app' or n.startswith('app.') for n in sys.modules),'App aktif terimpor sebelum deployment')
                sys.path.insert(0,str(target))
                folder.mkdir()
                safe_clear=False
                ok,safe_clear=deploy(normal,target,original,changes,fragments,args,folder,emit)
            if ok:
                emit('NORMAL DEPLOY INSTALLATION PASS — NOT RELEASE PASS')
                emit('NOT TESTED: positive live lifecycle/CLI/concurrency/voice hardware/restore rehearsal')
            else: emit('NORMAL DEPLOY BLOCKED — lihat status rollback di atas')
            return 0 if ok else 1
        except BaseException as exc:
            emit(f'BLOCKED {type(exc).__name__}; SQLSTATE={getattr(exc,"sqlstate",None)}')
            if isinstance(exc,RuntimeError):emit(str(exc)[:350])
            for frame in traceback.extract_tb(exc.__traceback__):emit(f'  {Path(frame.filename).name}:{frame.lineno} in {frame.name}')
            return 1
        finally:
            if owned and safe_clear:
                journal.rename(ROOT/f'NORMAL_DEPLOY_001_JOURNAL_{stamp}.json')
            elif owned:emit('Marker IN_PROGRESS dipertahankan; jangan buka aplikasi sampai diperiksa')
            print('OUTPUT '+report.name,flush=True)


if __name__=='__main__':
    raise SystemExit(main())
