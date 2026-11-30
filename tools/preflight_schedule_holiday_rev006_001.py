"""Candidate 22: offline regression by default; explicit rollback-only PostgreSQL mode."""
from __future__ import annotations
import argparse
from datetime import timedelta
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import traceback
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
PATCH='patches/candidates/SCHEDULE_HOLIDAY_REV006_001.patch'
FIX='patches/candidates/SCHEDULE_REV006_REGRESSION_001_FIX001.patch'
SQL='sql/candidates/SCHEDULE_HOLIDAY_REV006_001_FRAGMENT.sql'
PINNED={
    'tools/preflight_schedule_rev006_postgresql_001.py':'ca383fb2975269be67b3da45a3a03143e4746ae8b0d59fceef77f19aaef4d677',
    'tools/run_schedule_rev006_regression_001.py':'e1cf3ce9608c6217486f67b0ed6ca69fe779b20ea71bc7971b66133a8fd1a196',
    FIX:'47ed7480871d0c76f241c28822490d62cd01bb1d77cc8faf9038f288b091376d',
    'tools/build_schedule_holiday_rev006_001.py':'1901c2fd57ff63405914d9f98047fca63b8c51a492e76e126fae4737c6dc5be5',
    'tools/test_holiday_rev006_001.py':'acca1263f6661045a9d08a5e598090d265ed3fab917493654dcb1ced2be4cdfd',
    SQL:'ee1773ee243b7afafc80bd6a33218ca2bb060cab2d6089df348612e2b6837007',
}

def require(ok,msg):
    if not ok:raise RuntimeError(msg)


def checked(name):
    raw=(ROOT/name).read_bytes()
    require(sha256(raw).hexdigest()==PINNED[name],'Hash berbeda: '+name)
    return raw


def snapshot(target,scratch,emit):
    for name in PINNED:checked(name)
    import preflight_schedule_rev006_postgresql_001 as bridge
    import build_schedule_holiday_rev006_001 as builder
    import preflight_schedule_legacy_compat_24h_001 as legacy
    bridge.snapshot(target,scratch,emit)
    require(sha256((target/'tests/test_holiday_001.py').read_bytes()).hexdigest()=='f91bf012b85e387c9131a6f078401575105677511d3569589d95d81d5387f031','Baseline Holiday tests drift')
    data=builder.build(target,checked('tools/test_holiday_rev006_001.py').decode('utf-8'))
    diff=scratch/'22.patch';diff.write_bytes(data)
    base=legacy.operational.snapshot.adapter.core.audit.prev.base
    base.apply_one(target,PATCH,diff)
    emit(f'OK 22/22 patch; kompilasi {base.compile_sources(target)} file Python')
    emit('Holiday SHA256 '+sha256(data).hexdigest())
    return bridge,data


def offline(target,scratch,data,emit):
    runner=checked('tools/run_schedule_rev006_regression_001.py').decode('utf-8')
    anchor="'test_loket_service.py','test_rev006_release_integration_001.py',"
    require(runner.count(anchor)==1,'Offline runner anchor drift')
    runner=runner.replace(anchor,anchor+"\n        'test_holiday_001.py','test_holiday_rev006_001.py',")
    child=scratch/'runner.py';child.write_text(runner,encoding='utf-8')
    env={k:v for k,v in os.environ.items() if not (k.upper().startswith(('PG','DB_','SIRASA_','DATABASE','PYTEST','PYTHONPATH','POSTGRES')) or k.upper() in ('HOME','USERPROFILE','HOMEDRIVE','HOMEPATH'))}
    env.update(HOME=str(scratch),USERPROFILE=str(scratch),PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',SIRASA_NO_MOTION='1')
    emit('Running original FIX001 suite + Holiday tests (offline)')
    res=subprocess.run([sys.executable,'-I','-B',str(child),str(target)],cwd=target,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=180,check=False)
    emit(res.stdout.decode('utf-8',errors='replace'))
    emit(f'PYTEST EXIT {res.returncode}')
    require(res.returncode==0,'Offline regression failed; do not run rollback phase')
    dest=ROOT/PATCH
    require(not dest.exists() or dest.read_bytes()==data,'Existing candidate differs; no overwrite')
    if not dest.exists():
        with dest.open('xb') as f:f.write(data)
    emit('OUTPUT '+PATCH)
    emit('HOLIDAY REV006 OFFLINE CANDIDATE PASS — NOT A RELEASE PASS')


def sql_body():
    raw=checked(SQL).decode('utf-8').rstrip()
    require(raw.count('\nBEGIN;\n')==1 and raw.endswith('\nROLLBACK;'),'Holiday transaction wrapper drift')
    body=raw.split('\nBEGIN;\n',1)[1].removesuffix('\nROLLBACK;')
    require(not any(line.strip().upper() in ('BEGIN;','COMMIT;','ROLLBACK;','END TRANSACTION;') for line in body.splitlines()),'Unexpected transaction command')
    return body


def execute_script(conn,psy,body):
    with psy.ClientCursor(conn) as cur:
        cur.execute(body)
        while cur.nextset():pass


def expect_failure(conn,fn,state,message):
    try:
        with conn.transaction():fn()
    except Exception as exc:
        require(getattr(exc,'sqlstate',None)==state,'Unexpected error state in negative test')
        if state=='23505':
            require(exc.diag.constraint_name==message,'Wrong unique constraint')
        else:
            require(message in (exc.diag.message_primary or ''),'Wrong negative-test reason')
    else:raise RuntimeError('Negative test accepted forbidden mutation')


def absent(conn):
    row=conn.execute("""SELECT to_regclass('sirasa.operational_holidays') IS NULL,
        to_regprocedure('sirasa.guard_holiday_record_rev006()') IS NULL,
        to_regprocedure('sirasa.block_holiday_schedule_rev006()') IS NULL,
        to_regprocedure('sirasa.lock_holiday_day_rev006(date)') IS NULL,
        to_regprocedure('sirasa.holiday_opening_rev006(date)') IS NULL,
        to_regprocedure('sirasa.holiday_cancel_clear_rev006(date)') IS NULL,
        NOT EXISTS(SELECT 1 FROM pg_catalog.pg_trigger WHERE tgname IN
        ('check_holiday_record_rev006','block_holiday_daily_rev006','block_holiday_duty_rev006',
         'block_holiday_override_rev006','block_holiday_session_rev006','block_holiday_ticket_rev006',
         'block_holiday_attendance_rev006'))""").fetchone()
    require(len(row)==7 and all(v is True for v in row),'Holiday original/rollback markers differ')


def smoke(conn,emit):
    from app.repositories import holiday_repo as repo, routine_allocation_repo as allocation, system_repo
    from app.services import holiday_service as h, system_service, routine_allocation_service as routine
    from app.services.scheduling_rules import WIB
    report=system_service._evaluate_inventory(system_repo.inspect_database(conn,'sirasa'),'sirasa')
    require(report.ready,'Schema contract Holiday not ready')
    row=conn.execute("SELECT id FROM sirasa.users WHERE role='ADMIN' AND is_active ORDER BY id LIMIT 1").fetchone()
    require(row is not None,'No active Admin for rollback fixture')
    actor=row[0];admin=SimpleNamespace(user_id=actor,role='ADMIN')
    now=h.single.gen.database_now(conn).astimezone(WIB)
    # No existing row is edited. Pick an empty future day outside every published period.
    day=next((d for d in (now.date()+timedelta(days=n) for n in range(14,91))
        if conn.execute('SELECT sirasa.holiday_cancel_clear_rev006(%s)',(d,)).fetchone()[0]),None)
    require(day is not None,'No empty future fixture day within 90 days')
    reason='REV006 holiday rollback fixture'
    plan=h._prepare(conn,admin,day,reason)
    require(not plan.closures and plan.day==day,'Fixture date unexpectedly has closures')
    hid=repo.insert(conn,day,reason,actor) # only NEW holiday sequence; removed by ROLLBACK
    require(repo.dates(conn,day,day)=={day:reason},'Active holiday read failed')
    protected=allocation.protected_dates(conn,day,day)
    require('Hari libur resmi' in protected[day],'Holiday missing from protected dates')
    proposals=routine.build_preview((day,),now=now,versions=(),masters=(),locations=(),room_clinics={},staff=(),periods=(),eligibility={},protected=protected,existing=())
    require(proposals[0].state=='LIBUR' and not proposals[0].shifts,'Routine generated on holiday')
    emit('PASS real holiday repository create/read, schema, and routine skip (empty date)')
    expect_failure(conn,lambda:repo.insert(conn,day,reason,actor),'23505','uq_operational_holiday_active_rev006')
    expect_failure(conn,lambda:conn.execute('DELETE FROM sirasa.operational_holidays WHERE id=%s',(hid,)),'23514','Riwayat libur tidak boleh dihapus')
    # Temp fixtures invoke the actual shared trigger; no patient/duty/sequence writes.
    fixtures=(('daily_shifts','work_date date,status text',(day,'TERBUKA')),
              ('duty_assignments','work_date date,status text',(day,'TERJADWAL')),
              ('operational_day_overrides','service_date date,needed integer',(day,1)),
              ('clinic_sessions','service_date date',(day,)),('tickets','service_date date',(day,)))
    for table,columns,args in fixtures:
        conn.execute(f'CREATE TEMP TABLE {table} ({columns}) ON COMMIT DROP')
        conn.execute(f'CREATE TRIGGER holiday_fixture BEFORE INSERT ON pg_temp.{table} FOR EACH ROW EXECUTE FUNCTION sirasa.block_holiday_schedule_rev006()')
        sql=f'INSERT INTO pg_temp.{table} VALUES ('+','.join(['%s']*len(args))+')'
        expect_failure(conn,lambda sql=sql,args=args:conn.execute(sql,args),'23514','Tanggal merupakan hari libur aktif')
    emit('PASS five shared writer guards on temp fixtures; actual trigger inventory present')
    cp=h._prepare_cancel(conn,admin,day,'Pembatalan fixture')
    require(cp.holiday_id==hid,'Cancel preview identifies wrong holiday')
    require(repo.cancel(conn,hid,day,actor,cp.reason)==hid,'Cancel update failed')
    require(not repo.dates(conn,day,day) and day not in allocation.protected_dates(conn,day,day),'Cancelled date still protected by holiday')
    row=conn.execute('SELECT reason,cancelled_by,cancellation_reason,cancelled_at IS NOT NULL FROM sirasa.operational_holidays WHERE id=%s',(hid,)).fetchone()
    require(row==(reason,actor,cp.reason,True),'Holiday history not retained')
    expect_failure(conn,lambda:conn.execute('UPDATE sirasa.operational_holidays SET cancellation_reason=%s WHERE id=%s',('Tidak boleh',hid)),'23514','Hanya satu transisi')
    hid2=repo.insert(conn,day,reason,actor)
    require(hid2!=hid and repo.dates(conn,day,day)=={day:reason},'New holiday episode did not preserve old history')
    emit('PASS real cancellation record, active filter, immutable history, re-declaration')
    # Never close actual existing shifts here: their audit/override sequence values must remain unchanged.
    emit('NOT TESTED: actual scheduled-day close/replan, real audit row insertion, attendance trigger positive row, concurrency, CLI runtime, positive ticket issue')


def postgres(bridge,data,emit):
    require((ROOT/PATCH).read_bytes()==data,'Offline PASS candidate 22 required first')
    import psycopg
    from psycopg.pq import TransactionStatus
    from dotenv import dotenv_values
    from app.config import load_settings
    require((ROOT/'.env').is_file(),'.env tidak tersedia')
    env={k:v for k,v in dotenv_values(ROOT/'.env').items() if v is not None};env.update(os.environ)
    settings=load_settings(env)
    require(settings.db_name=='sirasa_db' and settings.db_schema=='sirasa','Wrong DB target')
    params=settings.connection_params();params['application_name']='sirasa-holiday-rev006-rollback'
    body=bridge.candidate_body(bridge.checked(bridge.SQL));verify=bridge.checked(bridge.VERIFY).decode('utf-8')
    conn=psycopg.connect(**params,autocommit=True)
    try:
        absent(conn);before=bridge.rollback_verification(conn,verify);seq=bridge.sequence_state(conn)
        emit(f'BEFORE master/daily/routine={before}')
        notices=[]
        def notice(d):
            msg=d.message_primary or ''
            if msg.startswith(('REV006','SCHEDULE-DB-REV006-001')):notices.append(msg);emit('NOTICE: '+msg)
        conn.add_notice_handler(notice)
        try:
            execute_script(conn,psycopg,body)
            require(conn.info.transaction_status==TransactionStatus.INTRANS,'REV006 transaction not active')
            require(any('SQL CANDIDATE PASS' in m for m in notices),'REV006 SQL did not report PASS')
            execute_script(conn,psycopg,sql_body())
            require(conn.info.transaction_status==TransactionStatus.INTRANS,'Holiday transaction not active')
            smoke(conn,emit)
            require(conn.info.transaction_status==TransactionStatus.INTRANS,'Transaction unexpectedly ended')
        finally:
            conn.execute('ROLLBACK')
            require(conn.info.transaction_status==TransactionStatus.IDLE,'Rollback status not idle')
            emit('ROLLBACK executed')
            absent(conn)
            require(bridge.rollback_verification(conn,verify)==before,'Scheduling counts changed')
            require(bridge.sequence_state(conn)==seq,'Existing sequence values changed; manual review')
            emit(f'PASS original 11/11 + Holiday absent 7/7; master/daily/routine={before}; existing sequences unchanged')
    finally:conn.close()
    emit('HOLIDAY REV006 POSTGRESQL PARTIAL CANDIDATE PASS — NOT A RELEASE PASS')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--rollback-only',action='store_true',help='Confirm backup and all clients/workers stopped; requires offline PASS')
    args=p.parse_args()
    name='SIRASA_SCHEDULE_HOLIDAY_REV006_001'+('_POSTGRESQL' if args.rollback_only else '_OFFLINE')+'.txt'
    report=ROOT/name
    if report.exists():print('Pindahkan laporan lama; tidak ditimpa.');return 2
    with report.open('x',encoding='utf-8',newline='\n') as f:
        def emit(m):print(m,flush=True);f.write(m+'\n');f.flush()
        try:
            emit('HOLIDAY REV006 001 / '+('ROLLBACK ONLY' if args.rollback_only else 'OFFLINE ONLY'))
            with tempfile.TemporaryDirectory(prefix='sirasa_holiday22_') as tmp:
                scratch=Path(tmp);target=scratch/'source';target.mkdir()
                bridge,data=snapshot(target,scratch,emit)
                if args.rollback_only:
                    require(not any(n=='app' or n.startswith('app.') for n in sys.modules),'Active app already imported')
                    sys.path.insert(0,str(target));postgres(bridge,data,emit)
                else:offline(target,scratch,data,emit)
            return 0
        except Exception as exc:
            emit(f'BLOCKED: {type(exc).__name__}; SQLSTATE={getattr(exc,"sqlstate",None)}')
            if isinstance(exc,(RuntimeError,FileNotFoundError,ImportError,ValueError)):emit(str(exc)[:500])
            elif getattr(exc,'diag',None) is not None:emit((exc.diag.message_primary or 'SQL error')[:500])
            for frame in traceback.extract_tb(exc.__traceback__):emit(f'  {Path(frame.filename).name}:{frame.lineno} in {frame.name}')
            emit('NOT A RELEASE PASS. Jika verifikasi rollback gagal, hentikan dan periksa database.')
            return 1
        finally:print('OUTPUT '+name,flush=True)

if __name__=='__main__':raise SystemExit(main())
