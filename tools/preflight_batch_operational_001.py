"""One integrated candidate-27 report: deterministic Git snapshot, offline suite, PostgreSQL rollback only."""
from __future__ import annotations
import argparse, os, subprocess, sys, tempfile, traceback
from pathlib import Path
from hashlib import sha256
from datetime import datetime,timedelta
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
PATCH='patches/candidates/BATCH_OPERATIONAL_001.patch'
SQL='sql/candidates/BATCH_OPERATIONAL_001_FRAGMENT.sql'
BASE26='279b43cc5e84aacec1a155ec3ca60c4b85cf9e31136b9c2820e796e722331a42'
PIN={'tools/build_batch_operational_001.py': '7f5e904f9555278ce4d6f948d492db1dcf57b37ec0484b5e932f19995101ff5f', 'tools/batch_operational_001/operational_repo.py': '80d983cccccf17badec1926088dac58e9e3fc4b6833a71f5ab052d444f9374b5', 'tools/batch_operational_001/admin_operational.py': 'a9a029c14670949a10c70eeedebfda5d51517ff3b8a953bda9a1a31f1b6d04c2', 'tools/batch_operational_001/operational_service.py': '75aadc17fdc28dcc2dfc1cfdfe32bb4d1645c91dc9f284556d2fb417f2c22056', 'tools/batch_operational_001/test_operational_001.py': 'bf6f839aff1ec333032c2797294cd0d24bbeef2279f182888dd2af1a7eb9f903', 'sql/candidates/BATCH_OPERATIONAL_001_FRAGMENT.sql': '9924ec4d4b7750a12f5ff444a2fda61b28c5e0af848d137de1be7a57e12b2fb7', 'tools/preflight_batch_poli_dokter_001.py': 'd65f3a333da02bddfa51c21ce73fa6b321453f1157f81a8dc372afee72a8600a'}


def require(ok,msg):
    if not ok:raise RuntimeError(msg)


def checked(path):
    data=(ROOT/path).read_bytes();require(sha256(data).hexdigest()==PIN[path],'Hash berbeda: '+path);return data


def sql_body():
    raw=checked(SQL).decode('utf-8').rstrip()
    require(raw.count('\nBEGIN;\n')==1 and raw.endswith('\nROLLBACK;'),'SQL wrapper berbeda')
    body=raw.split('\nBEGIN;\n',1)[1].removesuffix('\nROLLBACK;')
    require(not any(l.strip().upper() in ('BEGIN;','COMMIT;','ROLLBACK;','END TRANSACTION;') for l in body.splitlines()),'Unexpected transaction command')
    return body


def snapshot(p,batch,r,c,h,target,scratch,emit):
    import build_batch_operational_001 as builder
    import preflight_schedule_legacy_compat_24h_001 as legacy
    bridge,d22,d23,d24,d25,d26=p.snapshot(batch,r,c,h,target,scratch,emit)
    require(sha256(d26).hexdigest()==BASE26 and (ROOT/p.PATCH).read_bytes()==d26,'Candidate 26 differs from reported PASS')
    data=builder.build(target);diff=scratch/'27.patch';diff.write_bytes(data)
    base=legacy.operational.snapshot.adapter.core.audit.prev.base
    base.apply_one(target,PATCH,diff)
    emit(f'OK 27/27 patch; kompilasi {base.compile_sources(target)} file Python')
    emit('Operational SHA256 '+sha256(data).hexdigest())
    return bridge,d22,d23,d24,d25,d26,data


def offline(h,target,scratch,data,emit):
    runner=h.checked('tools/run_schedule_rev006_regression_001.py').decode('utf-8')
    anchor="'test_loket_service.py','test_rev006_release_integration_001.py',"
    require(runner.count(anchor)==1,'Offline runner anchor drift')
    runner=runner.replace(anchor,anchor+"\n        'test_holiday_001.py','test_holiday_rev006_001.py','test_holiday_cutoff_rev006_001.py','test_holiday_replan_rev006_001.py','test_loket_repo.py','test_poli_dokter_001.py','test_operational_001.py',")
    child=scratch/'runner27.py';child.write_text(runner,encoding='utf-8')
    env={k:v for k,v in os.environ.items() if not(k.upper().startswith(('PG','DB_','SIRASA_','DATABASE','PYTEST','PYTHONPATH','POSTGRES')) or k.upper() in ('HOME','USERPROFILE','HOMEDRIVE','HOMEPATH'))}
    env.update(HOME=str(scratch),USERPROFILE=str(scratch),PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',SIRASA_NO_MOTION='1')
    result=subprocess.run([sys.executable,'-I','-B',str(child),str(target)],cwd=target,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=180,check=False)
    emit(result.stdout.decode('utf-8',errors='replace'));emit(f'PYTEST EXIT {result.returncode}')
    require(result.returncode==0,'Offline regression failed')
    dest=ROOT/PATCH;require(not dest.exists() or dest.read_bytes()==data,'Existing candidate differs')
    if not dest.exists():
        with dest.open('xb') as f:f.write(data)
    emit('OUTPUT '+PATCH);emit('BATCH OPERATIONAL OFFLINE PASS')


def operational_smoke(h,conn,emit):
    from app.repositories import operational_repo as repo,system_repo
    from app.services import system_service
    require(system_service._evaluate_inventory(system_repo.inspect_database(conn,'sirasa'),'sirasa').ready,'Operational schema contract not ready')
    now=conn.execute('SELECT clock_timestamp()').fetchone()[0]
    def step(start,last,at,eligible):
        return conn.execute('SELECT sirasa.operational_countdown_step_rev006(%s,%s,%s,%s)',(start,last,at,eligible)).fetchone()[0]
    require(step(None,None,now,True)=='START','Countdown start')
    require(step(now,now+timedelta(seconds=58),now+timedelta(seconds=59),True)=='WAIT','Countdown before 60s')
    require(step(now,now+timedelta(seconds=59),now+timedelta(seconds=60),True)=='CHECKOUT','Exact 60s')
    require(step(now,now+timedelta(seconds=40),now+timedelta(seconds=60),True)=='START','Stale worker must restart')
    require(step(now,now+timedelta(seconds=59),now+timedelta(seconds=60),False)=='CANCEL','Pending duty cancels timer')
    emit('PASS SQL countdown START/WAIT/exact 60s/CANCEL and stale heartbeat restart')
    # Prior capacity fixture uses explicit IDs and future shift; only touch those synthetic rows.
    fix=900006250000;aid=fix+20
    status=conn.execute('SELECT * FROM sirasa.operational_status_rev006(%s)',(aid,)).fetchone()
    require(status is not None and status[0] is False and status[1]==0,'Future fixture status differs')
    require(conn.execute('SELECT sirasa.operational_pending_rev006(%s)',(aid,)).fetchone()[0]==0,'Unexpected synthetic backlog')
    require(conn.execute('SELECT sirasa.operational_pending_rev006(%s)',(fix,)).fetchone()[0]==1,'Unknown attendance must fail closed')
    conn.execute('INSERT INTO sirasa.operational_checkout_countdowns VALUES(%s,%s,%s)',(aid,now,now))
    require(repo.tick(conn,aid)=='CANCEL','Future shift must cancel countdown')
    require(conn.execute('SELECT NOT EXISTS(SELECT 1 FROM sirasa.operational_checkout_countdowns WHERE attendance_id=%s)',(aid,)).fetchone()[0] is True,'Countdown row remains')
    require(conn.execute('SELECT checked_out_at FROM sirasa.attendances WHERE id=%s',(aid,)).fetchone()[0] is None,'Future fixture checked out')
    require(repo.schema_ready(conn) and any(x['assignment_id']==fix+10 for x in repo.monitor(conn)),'Operational monitor query failed')
    emit('PASS real future attendance status, safe executor cancel, persisted timer removed, no checkout, Admin monitor query')
    repo.rest_loket(conn,aid)
    rest=conn.execute("SELECT observed_at,rest_until FROM sirasa.staff_readiness_history WHERE attendance_id=%s AND event_kind='REST'",(aid,)).fetchone()
    require(rest is not None and rest[1]-rest[0]==timedelta(minutes=15),'Loket rest timer differs')
    def availability(at):return conn.execute("SELECT sirasa.clinical_availability_rev006(%s,'ISTIRAHAT','LOKET',%s)",(aid,at)).fetchone()[0]
    require(availability(rest[1]-timedelta(microseconds=1))=='ISTIRAHAT' and availability(rest[1])=='AKTIF','Loket rest expiry differs')
    require(conn.execute('SELECT availability FROM sirasa.attendances WHERE id=%s',(aid,)).fetchone()[0]=='ISTIRAHAT','Read mutated attendance')
    emit('PASS actual Loket readiness history and exact 15-minute logical expiry')
    emit('NOT TESTED: positive real checkout after elapsed 60s, audit identity allocation, real reserved patient drain past shift/midnight, conflicting clients and worker, actual CLI, live COMMIT. No sequence allocation or real executor launch in rollback.')


def postgres(p,batch,fixer,r,c,h,bridge,d22,d23,d24,d25,d26,data,emit):
    require((ROOT/PATCH).read_bytes()==data,'Offline PASS candidate 27 required')
    old_sql=p.sql_body;old_smoke=p.clinical_smoke;old_absent=h.absent
    def body():return old_sql()+'\n'+sql_body()
    def smoke(hh,conn,log):old_smoke(hh,conn,log);operational_smoke(hh,conn,log)
    def absent(conn):
        old_absent(conn)
        require(conn.execute("SELECT to_regclass('sirasa.operational_checkout_countdowns') IS NULL").fetchone()[0] is True,'Operational countdown remains')
        for n in ('operational_pending_rev006(bigint)','operational_clear_rev006(bigint,timestamp with time zone)','operational_status_rev006(bigint)','operational_countdown_step_rev006(timestamp with time zone,timestamp with time zone,timestamp with time zone,boolean)','guard_operational_checkout_rev006()','clear_operational_countdown_rev006()','operational_tick_rev006(bigint)','guard_operational_call_rev006()'):
            require(conn.execute('SELECT to_regprocedure(%s) IS NULL',('sirasa.'+n,)).fetchone()[0] is True,'Operational routine remains: '+n)
        require(conn.execute("SELECT NOT EXISTS(SELECT 1 FROM pg_trigger WHERE tgname IN ('check_operational_checkout_rev006','clear_operational_countdown_rev006','check_operational_call_rev006'))").fetchone()[0] is True,'Operational trigger remains')
        emit('PASS operational objects absent')
    with patch.object(p,'sql_body',body),patch.object(p,'clinical_smoke',smoke),patch.object(h,'absent',absent):
        p.postgres(batch,fixer,r,c,h,bridge,d22,d23,d24,d25,d26,emit)
    emit('BATCH OPERATIONAL POSTGRESQL PARTIAL CANDIDATE PASS — NOT A RELEASE PASS')


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--rollback-only',action='store_true',required=True,help='Confirm backup and stop all clients/voice workers/executors')
    parser.parse_args()
    report=ROOT/('BATCH_OPERATIONAL_001_REPORT_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.txt')
    with report.open('x',encoding='utf-8',newline='\n') as f:
        def emit(m):print(m,flush=True);f.write(m+'\n');f.flush()
        try:
            for path in PIN:checked(path)
            import preflight_batch_poli_dokter_001 as p
            import preflight_batch_capacity_loket_001 as batch
            import preflight_batch_capacity_loket_001_fix001 as fixer
            import preflight_schedule_holiday_replan_rev006_001 as r
            import preflight_schedule_holiday_cutoff_rev006_001 as c
            import preflight_schedule_holiday_rev006_001 as h
            for path in p.PIN:p.checked(path)
            for path in batch.PIN:batch.checked(path)
            with tempfile.TemporaryDirectory(prefix='sirasa_operational27_') as tmp:
                scratch=Path(tmp);target=scratch/'source';target.mkdir()
                bridge,d22,d23,d24,d25,d26,data=snapshot(p,batch,r,c,h,target,scratch,emit)
                offline(h,target,scratch,data,emit)
                require(not any(n=='app' or n.startswith('app.') for n in sys.modules),'Active app already imported')
                sys.path.insert(0,str(target));postgres(p,batch,fixer,r,c,h,bridge,d22,d23,d24,d25,d26,data,emit)
            return 0
        except Exception as exc:
            emit(f'BLOCKED: {type(exc).__name__}; SQLSTATE={getattr(exc,"sqlstate",None)}')
            if isinstance(exc,(RuntimeError,ValueError,FileNotFoundError,ImportError)):emit(str(exc)[:500])
            elif getattr(exc,'diag',None) is not None:emit((exc.diag.message_primary or 'SQL error')[:500])
            for frame in traceback.extract_tb(exc.__traceback__):emit(f'  {Path(frame.filename).name}:{frame.lineno} in {frame.name}')
            emit('NOT A RELEASE PASS; halt if rollback verification failed.');return 1
        finally:print('OUTPUT '+report.name,flush=True)

if __name__=='__main__':raise SystemExit(main())
