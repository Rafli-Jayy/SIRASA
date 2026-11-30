"""One report: candidate 26 offline regression then PostgreSQL rollback only."""
from __future__ import annotations
import argparse, os, subprocess, sys, tempfile, traceback
from pathlib import Path
from hashlib import sha256
from datetime import datetime,timedelta
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
PATCH='patches/candidates/BATCH_POLI_DOKTER_001.patch'
SQL='sql/candidates/BATCH_POLI_DOKTER_001_FRAGMENT.sql'
BASE25='6be169e80b24091b750f09750926240ce9a722f359a9fc52a3e8f1bf53ee459c'
PIN={'tools/build_batch_poli_dokter_001.py': 'b61df9c005e48f7a72457b8b2a0fff4deb67bad4e1b877ad466e390dafa31886', 'tools/batch_poli_dokter_001/clinical_repo.py': '1cac92364fe86a26002589311d1a9b8e3aa107976939acd96bb544d11f1e75b2', 'tools/batch_poli_dokter_001/clinical_service.py': '4d59d0f4b27b4c2871f6a168bd62d28250a0c7c374cea2b2fa412922c8500de1', 'tools/batch_poli_dokter_001/menu_clinical.py': '79f7fd9a2a8a22d52b100dd62a5197a5c984b125fade706dd2580fc8fa9b9ebe', 'tools/batch_poli_dokter_001/test_poli_dokter_001.py': 'b2539875f7ee7d5cce800d6eed779344478cb99c88c50029d22b28e2c990cc2d', 'sql/candidates/BATCH_POLI_DOKTER_001_FRAGMENT.sql': '2a1f210a4470b7838a8c0056bbe08731691f9526ccb1b284162f4276c9558d6e', 'tools/preflight_batch_capacity_loket_001.py': '9d71d275ac989cbaa9707f303a731a6335a7e5f403a03dbf70e5e5853abdc5a1', 'tools/preflight_batch_capacity_loket_001_fix001.py': '3fd2fbe8f1919eb6f43219a509bb40344a08bf50845efb968b12c0fdade9ea16'}


def require(ok,msg):
    if not ok:raise RuntimeError(msg)


def checked(path):
    data=(ROOT/path).read_bytes()
    require(sha256(data).hexdigest()==PIN[path],'Hash berbeda: '+path)
    return data


def sql_body():
    raw=checked(SQL).decode('utf-8').rstrip()
    require(raw.count('\nBEGIN;\n')==1 and raw.endswith('\nROLLBACK;'),'SQL wrapper differs')
    body=raw.split('\nBEGIN;\n',1)[1].removesuffix('\nROLLBACK;')
    require(not any(l.strip().upper() in ('BEGIN;','COMMIT;','ROLLBACK;','END TRANSACTION;') for l in body.splitlines()),'Unexpected transaction command')
    return body


def snapshot(batch,r,c,h,target,scratch,emit):
    import build_batch_poli_dokter_001 as builder
    import preflight_schedule_legacy_compat_24h_001 as legacy
    bridge,d22,d23,d24,d25=batch.snapshot(r,c,h,target,scratch,emit)
    require(sha256(d25).hexdigest()==BASE25 and (ROOT/batch.PATCH).read_bytes()==d25,'Candidate 25 differs from reported PASS')
    data=builder.build(target);diff=scratch/'26.patch';diff.write_bytes(data)
    base=legacy.operational.snapshot.adapter.core.audit.prev.base
    base.apply_one(target,PATCH,diff)
    emit(f'OK 26/26 patch; kompilasi {base.compile_sources(target)} file Python')
    emit('Poli Dokter SHA256 '+sha256(data).hexdigest())
    return bridge,d22,d23,d24,d25,data


def offline(h,target,scratch,data,emit):
    runner=h.checked('tools/run_schedule_rev006_regression_001.py').decode('utf-8')
    anchor="'test_loket_service.py','test_rev006_release_integration_001.py',"
    require(runner.count(anchor)==1,'Offline runner anchor drift')
    runner=runner.replace(anchor,anchor+"\n        'test_holiday_001.py','test_holiday_rev006_001.py','test_holiday_cutoff_rev006_001.py','test_holiday_replan_rev006_001.py','test_loket_repo.py','test_poli_dokter_001.py',")
    child=scratch/'runner26.py';child.write_text(runner,encoding='utf-8')
    env={k:v for k,v in os.environ.items() if not(k.upper().startswith(('PG','DB_','SIRASA_','DATABASE','PYTEST','PYTHONPATH','POSTGRES')) or k.upper() in ('HOME','USERPROFILE','HOMEDRIVE','HOMEPATH'))}
    env.update(HOME=str(scratch),USERPROFILE=str(scratch),PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',SIRASA_NO_MOTION='1')
    p=subprocess.run([sys.executable,'-I','-B',str(child),str(target)],cwd=target,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=180,check=False)
    emit(p.stdout.decode('utf-8',errors='replace'));emit(f'PYTEST EXIT {p.returncode}')
    require(p.returncode==0,'Offline regression failed')
    dest=ROOT/PATCH;require(not dest.exists() or dest.read_bytes()==data,'Existing candidate differs')
    if not dest.exists():
        with dest.open('xb') as f:f.write(data)
    emit('OUTPUT '+PATCH);emit('BATCH POLI DOKTER OFFLINE PASS')


def clinical_smoke(h,conn,emit):
    from app.repositories import clinical_repo as repo,system_repo
    from app.services import clinical_service as service,system_service
    require(system_service._evaluate_inventory(system_repo.inspect_database(conn,'sirasa'),'sirasa').ready,'Clinical schema contract not ready')
    # Candidate 25 leaves a synthetic future date with three real attendance rows;
    # use those rows, not existing operational data and not sequences.
    fix=900006250000;doc=fix+22;poli=fix+21
    rows=conn.execute('SELECT attendance_id,event_kind,availability FROM sirasa.staff_readiness_history WHERE attendance_id IN (%s,%s) ORDER BY attendance_id,event_no',(poli,doc)).fetchall()
    require((poli,'STATE','AKTIF') in rows and (doc,'STATE','SIAP') in rows,'Readiness history capture missing')
    d=conn.execute('''SELECT d.user_id,d.id,d.work_date,d.shift_id,r.clinic_id FROM sirasa.duty_assignments d JOIN sirasa.rooms r ON r.id=d.room_id WHERE d.id=%s''',(fix+12,)).fetchone()
    require(d is not None,'Prior capacity fixture missing')
    actual=repo.duty(conn,d[0],'DOKTER',d[1],locked=True)
    require(actual is not None and actual['attendance_id']==doc and service.window_state(actual) in ('EARLY','BLOCKED'),'Doctor future window differs')
    ready=repo.ready_doctors(conn,actual,locked=True)
    require(any(x['attendance_id']==doc for x in ready) and service.select_doctor(ready) is None,'Future doctor must not be allocated')
    require(repo.patients(conn,actual)==[] and repo.recent_categories(conn,actual)==[] and repo.public_calls(conn,actual)==[],'Unexpected patient rows in fixture')
    emit('PASS real duty, H-15/actual time gate, doctor monitoring/readiness and empty patient queries')
    repo.set_availability(conn,doc,'ISTIRAHAT');repo.event(conn,doc,'REST')
    rest=conn.execute("SELECT observed_at,rest_until FROM sirasa.staff_readiness_history WHERE attendance_id=%s AND event_kind='REST'",(doc,)).fetchone()
    require(rest is not None and rest[1]-rest[0]==timedelta(minutes=15),'Rest interval differs')
    def availability(at):return conn.execute("SELECT sirasa.clinical_availability_rev006(%s,'ISTIRAHAT','DOKTER',%s)",(doc,at)).fetchone()[0]
    require(availability(rest[1]-timedelta(microseconds=1))=='ISTIRAHAT' and availability(rest[1])=='SIAP','Exact automatic rest expiry differs')
    require(conn.execute('SELECT availability FROM sirasa.attendances WHERE id=%s',(doc,)).fetchone()[0]=='ISTIRAHAT','Read unexpectedly mutated attendance')
    h.expect_failure(conn,lambda:repo.event(conn,doc,'REST'),'23505','readiness_rest_once_rev006')
    h.expect_failure(conn,lambda:conn.execute('DELETE FROM sirasa.staff_readiness_history WHERE attendance_id=%s',(doc,)),'23514','Riwayat kesiapan')
    repo.set_availability(conn,doc,'SIAP');repo.event(conn,doc,'AVAILABLE')
    h.expect_failure(conn,lambda:repo.event(conn,doc,'ACCEPT',fix),'P0001','Serah terima pasien')
    h.expect_failure(conn,lambda:conn.execute('''INSERT INTO sirasa.examinations(id,visit_id,room_id,doctor_attendance_id) OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s,%s)''',(fix,fix,actual['room_id'],doc)),'23514','Pemeriksaan harus sesuai')
    emit('PASS actual readiness history, one rest, exact automatic expiry, immutable history and negative acceptance/examination guards')
    emit('NOT TESTED: real positive patient/ticket/exam lifecycle and TTS, sequence allocation, full CLI renderer, concurrent clients, commit. Offline mocked lifecycle only; future synthetic attendance queries exercised.')


def postgres(batch,fixer,r,c,h,bridge,d22,d23,d24,d25,data,emit):
    require((ROOT/PATCH).read_bytes()==data,'Offline PASS candidate 26 required')
    old_sql=batch.sql_body;old_smoke=batch.capacity_smoke;old_holiday=h.smoke;old_absent=h.absent
    def body():return old_sql()+'\n'+sql_body()
    def smoke(hh,conn,log):old_smoke(hh,conn,log);clinical_smoke(hh,conn,log)
    def holiday(conn,log):old_holiday(conn,log);fixer.clear_holiday_temp_fixtures(conn,log)
    def absent(conn):
        old_absent(conn)
        require(conn.execute("SELECT to_regclass('sirasa.staff_readiness_history') IS NULL").fetchone()[0] is True,'Readiness history remains')
        for n in ('guard_readiness_history_rev006()','record_readiness_rev006(bigint,character varying,bigint)','capture_readiness_rev006()','clinical_availability_rev006(bigint,character varying,character varying,timestamp with time zone)','clinical_ready_since_rev006(bigint,character varying,timestamp with time zone,timestamp with time zone)','guard_clinical_busy_rev006()','guard_clinical_exam_rev006()'):
            require(conn.execute('SELECT to_regprocedure(%s) IS NULL',('sirasa.'+n,)).fetchone()[0] is True,'Clinical routine remains: '+n)
        require(conn.execute("SELECT NOT EXISTS(SELECT 1 FROM pg_trigger WHERE tgname IN ('check_readiness_history_rev006','capture_readiness_rev006','check_clinical_busy_rev006','check_clinical_exam_rev006'))").fetchone()[0] is True,'Clinical trigger remains')
        emit('PASS clinical objects absent')
    with patch.object(batch,'sql_body',body),patch.object(batch,'capacity_smoke',smoke),patch.object(h,'smoke',holiday),patch.object(h,'absent',absent):
        batch.postgres(r,c,h,bridge,d22,d23,d24,d25,emit)
    emit('BATCH POLI DOKTER POSTGRESQL PARTIAL CANDIDATE PASS — NOT A RELEASE PASS')


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--rollback-only',action='store_true',required=True,help='Confirm backup and stop all clients/voice workers')
    parser.parse_args()
    report=ROOT/('BATCH_POLI_DOKTER_001_REPORT_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.txt')
    with report.open('x',encoding='utf-8',newline='\n') as f:
        def emit(m):print(m,flush=True);f.write(m+'\n');f.flush()
        try:
            for path in PIN:checked(path)
            import preflight_batch_capacity_loket_001 as batch
            import preflight_batch_capacity_loket_001_fix001 as fixer
            import preflight_schedule_holiday_replan_rev006_001 as r
            import preflight_schedule_holiday_cutoff_rev006_001 as c
            import preflight_schedule_holiday_rev006_001 as h
            for path in batch.PIN:batch.checked(path)
            with tempfile.TemporaryDirectory(prefix='sirasa_clinical26_') as tmp:
                scratch=Path(tmp);target=scratch/'source';target.mkdir()
                bridge,d22,d23,d24,d25,data=snapshot(batch,r,c,h,target,scratch,emit)
                offline(h,target,scratch,data,emit)
                require(not any(n=='app' or n.startswith('app.') for n in sys.modules),'Active app already imported')
                sys.path.insert(0,str(target));postgres(batch,fixer,r,c,h,bridge,d22,d23,d24,d25,data,emit)
            return 0
        except Exception as exc:
            emit(f'BLOCKED: {type(exc).__name__}; SQLSTATE={getattr(exc,"sqlstate",None)}')
            if isinstance(exc,(RuntimeError,ValueError,FileNotFoundError,ImportError)):emit(str(exc)[:500])
            elif getattr(exc,'diag',None) is not None:emit((exc.diag.message_primary or 'SQL error')[:500])
            for frame in traceback.extract_tb(exc.__traceback__):emit(f'  {Path(frame.filename).name}:{frame.lineno} in {frame.name}')
            emit('NOT A RELEASE PASS; halt if rollback verification failed.');return 1
        finally:print('OUTPUT '+report.name,flush=True)

if __name__=='__main__':raise SystemExit(main())
