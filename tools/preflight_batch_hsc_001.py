"""One integrated candidate-28 report: deterministic Git snapshot, offline suite, PostgreSQL rollback only."""
from __future__ import annotations
import argparse, os, subprocess, sys, tempfile, traceback
from pathlib import Path
from hashlib import sha256
from datetime import datetime,timedelta
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
PATCH='patches/candidates/BATCH_HSC_001.patch'
SQL='sql/candidates/BATCH_HSC_001_FRAGMENT.sql'
BASE27='bcf52beb048cfb3a0426aca9c0d9945a9cbeddbdaa09fd76713fec8de861952c'
PIN={'tools/build_batch_hsc_001.py': 'e239704ae0cfa753e2c31f0e1c744eb336de7f59b44fe2bfa8b03185b2071fc7', 'tools/batch_hsc_001/admin_hsc.py': '9a0f60b4cec5f57eaacbc5123ef0f95aa2f369650d9362706a19e1cb9a5e4f80', 'tools/batch_hsc_001/hsc_repo.py': '4bb1c4f3d3054695d8fa2b6c1bb210b9b98dbe77802b5a55ee1780ade1a407f0', 'tools/batch_hsc_001/hsc_service.py': '2ed5609bbc82eb52acd219be2ec418c484c5965b198f0909bbf54fba9da2abcf', 'tools/batch_hsc_001/test_hsc_001.py': 'e96865920b3649798a94326c9aab57197d81c942eb8aad8fb5f65db531bcddda', 'sql/candidates/BATCH_HSC_001_FRAGMENT.sql': '135ff7f1fb751072891adf26799869dab1e575e3d7e9fba8952ed1ae72579939', 'tools/preflight_batch_operational_001.py': '69c6fc094ba53791761a86294c62ada7aeff386463d2db4768204efee5d083f1'}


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


def snapshot(op,p,batch,r,c,h,target,scratch,emit):
    import build_batch_hsc_001 as builder
    import preflight_schedule_legacy_compat_24h_001 as legacy
    items=op.snapshot(p,batch,r,c,h,target,scratch,emit)
    require(sha256(items[-1]).hexdigest()==BASE27 and (ROOT/op.PATCH).read_bytes()==items[-1],'Candidate 27 differs from PASS')
    data=builder.build(target);diff=scratch/'28.patch';diff.write_bytes(data)
    base=legacy.operational.snapshot.adapter.core.audit.prev.base
    base.apply_one(target,PATCH,diff)
    emit(f'OK 28/28 patch; kompilasi {base.compile_sources(target)} file Python')
    emit('HSC SHA256 '+sha256(data).hexdigest())
    return (*items,data)


def offline(h,target,scratch,data,emit):
    runner=h.checked('tools/run_schedule_rev006_regression_001.py').decode('utf-8')
    anchor="'test_loket_service.py','test_rev006_release_integration_001.py',"
    require(runner.count(anchor)==1,'Offline runner anchor drift')
    runner=runner.replace(anchor,anchor+"\n        'test_holiday_001.py','test_holiday_rev006_001.py','test_holiday_cutoff_rev006_001.py','test_holiday_replan_rev006_001.py','test_loket_repo.py','test_poli_dokter_001.py','test_operational_001.py','test_hsc_001.py',")
    child=scratch/'runner28.py';child.write_text(runner,encoding='utf-8')
    env={k:v for k,v in os.environ.items() if not(k.upper().startswith(('PG','DB_','SIRASA_','DATABASE','PYTEST','PYTHONPATH','POSTGRES')) or k.upper() in ('HOME','USERPROFILE','HOMEDRIVE','HOMEPATH'))}
    env.update(HOME=str(scratch),USERPROFILE=str(scratch),PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',SIRASA_NO_MOTION='1')
    result=subprocess.run([sys.executable,'-I','-B',str(child),str(target)],cwd=target,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=180,check=False)
    emit(result.stdout.decode('utf-8',errors='replace'));emit(f'PYTEST EXIT {result.returncode}')
    require(result.returncode==0,'Offline regression failed')
    dest=ROOT/PATCH;require(not dest.exists() or dest.read_bytes()==data,'Existing candidate differs')
    if not dest.exists():
        with dest.open('xb') as f:f.write(data)
    emit('OUTPUT '+PATCH);emit('BATCH HSC OFFLINE PASS')


def hsc_smoke(h,conn,emit):
    from app.repositories import hsc_repo as repo,system_repo
    from app.services import system_service
    import json
    require(system_service._evaluate_inventory(system_repo.inspect_database(conn,'sirasa'),'sirasa').ready,'HSC schema contract not ready')
    actor=conn.execute("SELECT id FROM sirasa.users WHERE role='ADMIN' AND is_active ORDER BY id LIMIT 1").fetchone()
    require(actor is not None,'No active Admin for rollback fixture');actor=actor[0]
    day=conn.execute("SELECT (clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date").fetchone()[0]
    before=repo.snapshot(conn,day)
    def force(action,d,target,by):
        return conn.execute('SELECT sirasa.hsc_force_rev006(%s,%s,%s,%s)',(action,d,target,by)).fetchone()[0]
    require(not force('FORCE_SHIFT',day,900006280001,actor),'Unscoped force accepted')
    h.expect_failure(conn,lambda:repo.reset(conn,day,False,actor),'23514','Reset HSC tidak sah')
    def incomplete():
        repo.begin(conn,actor,'FORCE_SHIFT',day,900006280001,'HSC rollback fixture',json.dumps(before))
        conn.execute('SET CONSTRAINTS sirasa.check_hsc_complete_rev006 IMMEDIATE')
    h.expect_failure(conn,incomplete,'23514','HSC tidak lengkap')
    with conn.transaction(force_rollback=True):
        repo.begin(conn,actor,'FORCE_SHIFT',day,900006280001,'HSC rollback fixture',json.dumps(before))
        require(force('FORCE_SHIFT',day,900006280001,actor),'Exact scope not active')
        require(not force('FORCE_SHIFT',day,900006280002,actor),'Wrong target allowed')
        require(not force('FORCE_SHIFT',day+timedelta(days=1),900006280001,actor),'Wrong date allowed')
        require(not force('FORCE_CANCEL',day,900006280001,actor),'Wrong action allowed')
        require(not force('FORCE_SHIFT',day,900006280001,actor+999999999),'Wrong actor allowed')
        repo.finish(conn,day)
        require(not force('FORCE_SHIFT',day,900006280001,actor),'Completed scope still active')
        row=conn.execute('SELECT before_data,after_data,completed_at FROM sirasa.hsc_action_log WHERE transaction_id=pg_current_xact_id()::text').fetchone()
        require(row[0]==row[1] and row[2] is not None,'Before/after audit mismatch')
        h.expect_failure(conn,lambda:conn.execute("UPDATE sirasa.hsc_action_log SET reason='tampered' WHERE transaction_id=pg_current_xact_id()::text"),'23514','Audit HSC tidak boleh diubah')
        h.expect_failure(conn,lambda:conn.execute('DELETE FROM sirasa.hsc_action_log WHERE transaction_id=pg_current_xact_id()::text'),'23514','Audit HSC tidak boleh dihapus')
    require(conn.execute('SELECT count(*) FROM sirasa.hsc_action_log').fetchone()[0]==0,'Nested rollback audit remains')
    emit('PASS exact action/date/target/actor scope, incomplete audit rejection, immutable completed audit, no scope after completion')
    # Actual reset may run only if no existing rows would be changed. No sequence allocation.
    empty=not before['blocked'] and not before['countdowns'] and not any(x['checked_out_at'] is None for x in before['attendance']) and not any(x['state']=='MENUNGGU' for x in before['tts']) and all(x['priority_streak']==0 for x in before['queue_controls'])
    if empty:
        for action,full in [('SOFT_RESET',False),('FULL_RESET',True)]:
            with conn.transaction(force_rollback=True):
                repo.begin(conn,actor,action,day,0,'HSC empty-state rollback fixture',json.dumps(before))
                repo.reset(conn,day,full,actor)
                require(repo.snapshot(conn,day)==before,'Empty reset changed historical data')
                repo.finish(conn,day)
        emit('PASS real SQL Soft/Full Reset on empty eligible state; snapshot unchanged')
    else:emit('SKIP positive empty-state reset: existing state not eligible; no operational rows changed')
    emit('NOT TESTED: forced after-cutoff real shift/holiday/replan writes, nonempty reset mutations, actual reauthentication against live credentials, concurrent clients, full CLI, COMMIT; scope and audit only plus conditional empty reset.')


def postgres(op,p,batch,fixer,r,c,h,items,emit):
    require((ROOT/PATCH).read_bytes()==items[-1],'Offline PASS candidate 28 required')
    old_sql=op.sql_body;old_smoke=op.operational_smoke;old_absent=h.absent
    original={}
    names=('guard_daily_shift_01g2a()','guard_holiday_record_rev006()','guard_holiday_completion_rev006()','validate_holiday_replan_rev006(bigint,boolean)')
    def body():return old_sql()+'\n'+sql_body()
    def smoke(hh,conn,log):old_smoke(hh,conn,log);hsc_smoke(hh,conn,log)
    def absent(conn):
        old_absent(conn)
        require(conn.execute("SELECT to_regclass('sirasa.hsc_action_log') IS NULL").fetchone()[0] is True,'HSC audit table remains')
        for n in ('guard_hsc_action_rev006()','guard_hsc_complete_rev006()','hsc_force_rev006(text,date,bigint,bigint)','hsc_reset_blocked_rev006()','hsc_snapshot_rev006(date)','hsc_reset_rev006(date,boolean,bigint)'):
            require(conn.execute('SELECT to_regprocedure(%s) IS NULL',('sirasa.'+n,)).fetchone()[0] is True,'HSC routine remains: '+n)
        current={n:conn.execute('SELECT pg_get_functiondef(to_regprocedure(%s))',('sirasa.'+n,)).fetchone()[0] for n in names}
        if not original:original.update(current)
        else:require(current==original,'Original cutoff guard changed')
        emit('PASS HSC objects absent and original cutoff definitions intact')
    with patch.object(op,'sql_body',body),patch.object(op,'operational_smoke',smoke),patch.object(h,'absent',absent):
        op.postgres(p,batch,fixer,r,c,h,*items[:-1],emit)
    emit('BATCH HSC POSTGRESQL PARTIAL CANDIDATE PASS — NOT A RELEASE PASS')


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--rollback-only',action='store_true',required=True,help='Confirm backup and stop all clients/voice workers/executors')
    parser.parse_args()
    report=ROOT/('BATCH_HSC_001_REPORT_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.txt')
    with report.open('x',encoding='utf-8',newline='\n') as f:
        def emit(m):print(m,flush=True);f.write(m+'\n');f.flush()
        try:
            for path in PIN:checked(path)
            import preflight_batch_operational_001 as op
            import preflight_batch_poli_dokter_001 as p
            import preflight_batch_capacity_loket_001 as batch
            import preflight_batch_capacity_loket_001_fix001 as fixer
            import preflight_schedule_holiday_replan_rev006_001 as r
            import preflight_schedule_holiday_cutoff_rev006_001 as c
            import preflight_schedule_holiday_rev006_001 as h
            for path in op.PIN:op.checked(path)
            for path in p.PIN:p.checked(path)
            for path in batch.PIN:batch.checked(path)
            with tempfile.TemporaryDirectory(prefix='sirasa_hsc28_') as tmp:
                scratch=Path(tmp);target=scratch/'source';target.mkdir()
                items=snapshot(op,p,batch,r,c,h,target,scratch,emit)
                offline(h,target,scratch,items[-1],emit)
                require(not any(n=='app' or n.startswith('app.') for n in sys.modules),'Active app already imported')
                sys.path.insert(0,str(target));postgres(op,p,batch,fixer,r,c,h,items,emit)
            return 0
        except Exception as exc:
            emit(f'BLOCKED: {type(exc).__name__}; SQLSTATE={getattr(exc,"sqlstate",None)}')
            if isinstance(exc,(RuntimeError,ValueError,FileNotFoundError,ImportError)):emit(str(exc)[:500])
            elif getattr(exc,'diag',None) is not None:emit((exc.diag.message_primary or 'SQL error')[:500])
            for frame in traceback.extract_tb(exc.__traceback__):emit(f'  {Path(frame.filename).name}:{frame.lineno} in {frame.name}')
            emit('NOT A RELEASE PASS; halt if rollback verification failed.');return 1
        finally:print('OUTPUT '+report.name,flush=True)

if __name__=='__main__':raise SystemExit(main())
