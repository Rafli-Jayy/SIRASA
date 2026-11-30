"""Candidate 23: pinned cutoff alignment, offline then real rollback. Never deploy."""
from __future__ import annotations
import argparse
from datetime import datetime,time,timedelta
from hashlib import sha256
import os
from pathlib import Path
import subprocess,sys,tempfile,traceback
from types import SimpleNamespace
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
PATCH='patches/candidates/SCHEDULE_HOLIDAY_CUTOFF_REV006_001.patch'
SQL='sql/candidates/SCHEDULE_HOLIDAY_CUTOFF_REV006_001_FRAGMENT.sql'
TEST='tools/test_holiday_cutoff_rev006_001.py'
BUILDER='tools/build_schedule_holiday_cutoff_rev006_001.py'
BASE22='9858978ff6c421155463e9a10e4a3eb72c6f6953e7a7cf96334ec230705bbc48'
PIN={
 'tools/preflight_schedule_holiday_rev006_001.py':'1dbcc3d0a3967d98e35525d3009d2f09aec8c746110e57faf482a4e767d7b92b',
 BUILDER:'0d2a451643da8eca355634a58adb73f95bd6988dabb8ead6272ec972eef82788',
 TEST:'5b0829005631d08f6a99bc05ab2d4d5b43481479c86332d39a398f81e455465f',
 SQL:'3858f0f6643280fb4dea0783a0349e81b2cf1c039fc7ef2ea74cedff559ea130',
}

def require(ok,msg):
    if not ok:raise RuntimeError(msg)

def checked(name):
    data=(ROOT/name).read_bytes()
    require(sha256(data).hexdigest()==PIN[name],'Hash differs: '+name)
    return data

def extra_sql():
    raw=checked(SQL).decode('utf-8').rstrip()
    require(raw.count('\nBEGIN;\n')==1 and raw.endswith('\nROLLBACK;'),'SQL wrapper drift')
    body=raw.split('\nBEGIN;\n',1)[1].removesuffix('\nROLLBACK;')
    require(not any(x.strip().upper() in ('BEGIN;','COMMIT;','ROLLBACK;','END TRANSACTION;') for x in body.splitlines()),'Unexpected transaction command')
    return body

def snapshot(h,target,scratch,emit):
    for name in PIN:checked(name)
    bridge,data22=h.snapshot(target,scratch,emit)
    require(sha256(data22).hexdigest()==BASE22 and (ROOT/h.PATCH).read_bytes()==data22,'Candidate 22 differs from reported PASS')
    import build_schedule_holiday_cutoff_rev006_001 as builder
    import preflight_schedule_legacy_compat_24h_001 as legacy
    data=builder.build(target,checked(TEST).decode('utf-8'))
    diff=scratch/'23.patch';diff.write_bytes(data)
    base=legacy.operational.snapshot.adapter.core.audit.prev.base
    base.apply_one(target,PATCH,diff)
    emit(f'OK 23/23 patch; kompilasi {base.compile_sources(target)} file Python')
    emit('Cutoff SHA256 '+sha256(data).hexdigest())
    return bridge,data22,data

def offline(h,target,scratch,data,emit):
    runner=h.checked('tools/run_schedule_rev006_regression_001.py').decode('utf-8')
    anchor="'test_loket_service.py','test_rev006_release_integration_001.py',"
    require(runner.count(anchor)==1,'Offline runner anchor drift')
    runner=runner.replace(anchor,anchor+"\n        'test_holiday_001.py','test_holiday_rev006_001.py','test_holiday_cutoff_rev006_001.py',")
    child=scratch/'runner.py';child.write_text(runner,encoding='utf-8')
    env={k:v for k,v in os.environ.items() if not (k.upper().startswith(('PG','DB_','SIRASA_','DATABASE','PYTEST','PYTHONPATH','POSTGRES')) or k.upper() in ('HOME','USERPROFILE','HOMEDRIVE','HOMEPATH'))}
    env.update(HOME=str(scratch),USERPROFILE=str(scratch),PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',SIRASA_NO_MOTION='1')
    res=subprocess.run([sys.executable,'-I','-B',str(child),str(target)],cwd=target,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=180,check=False)
    emit(res.stdout.decode('utf-8',errors='replace'));emit(f'PYTEST EXIT {res.returncode}')
    require(res.returncode==0,'Offline tests failed')
    dest=ROOT/PATCH;require(not dest.exists() or dest.read_bytes()==data,'Existing candidate differs')
    if not dest.exists():
        with dest.open('xb') as f:f.write(data)
    emit('OUTPUT '+PATCH);emit('HOLIDAY CUTOFF OFFLINE CANDIDATE PASS — NOT A RELEASE PASS')

def scheduled_smoke(h,conn,emit):
    from app.services import holiday_service as svc
    from app.services.scheduling_rules import WIB
    from app.repositories import holiday_repo as repo
    # Force pending deferred events from candidate22 smoke before starting a new fixture.
    conn.execute('SET CONSTRAINTS sirasa.check_holiday_completion_rev006 IMMEDIATE')
    conn.execute('SET CONSTRAINTS sirasa.check_holiday_completion_rev006 DEFERRED')
    now=svc.single.gen.database_now(conn).astimezone(WIB)
    actor=conn.execute("SELECT id FROM sirasa.users WHERE role='ADMIN' AND is_active ORDER BY id LIMIT 1").fetchone()[0]
    staff=conn.execute("SELECT id FROM sirasa.users WHERE role='LOKET' AND is_active ORDER BY id LIMIT 1").fetchone()
    counter=conn.execute('SELECT id FROM sirasa.counters WHERE is_active ORDER BY id LIMIT 1').fetchone()
    require(staff is not None and counter is not None,'Fixture needs active Loket and counter')
    day=next((d for d in (now.date()+timedelta(days=n) for n in range(100,181)) if d.isoweekday()==1 and conn.execute('''SELECT sirasa.holiday_cancel_clear_rev006(%s)
      AND NOT EXISTS(SELECT 1 FROM sirasa.scheduling_periods WHERE %s BETWEEN week_start AND week_end)
      AND NOT EXISTS(SELECT 1 FROM sirasa.daily_shifts WHERE work_date BETWEEN %s::date-1 AND %s::date+1)
      AND NOT EXISTS(SELECT 1 FROM sirasa.operational_holidays WHERE service_date=%s)''',(d,d,d,d,d)).fetchone()[0]),None)
    require(day is not None,'No safe synthetic week')
    base=900006230000
    # Explicit identity values, no calls to existing sequence. Any collision fails and rolls back.
    conn.execute('INSERT INTO sirasa.scheduling_periods(id,week_start,week_end,created_by) OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s,%s)',(base,day,day+timedelta(days=6),actor))
    specs=((1,'12:00','14:00','TERBUKA'),(2,'05:00','06:00','DITUTUP'),(3,'09:00','11:00','TERBUKA'))
    for idx,start,end,status in specs:
        sid=base+idx;did=base+10+idx
        conn.execute('INSERT INTO sirasa.shifts(id,name,start_time,end_time) OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s::time,%s::time)',(sid,f'__REV006_H23_{idx}__',start,end))
        conn.execute('''INSERT INTO sirasa.daily_shifts(id,period_id,work_date,shift_id,start_time,end_time,status,shift_index,created_by)
          OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s,%s,%s::time,%s::time,%s,%s,%s)''',(did,base,day,sid,start,end,status,idx,actor))
    conn.execute("UPDATE sirasa.scheduling_periods SET status='PUBLISHED',published_from=%s,published_by=%s WHERE id=%s",(day,actor,base))
    conn.execute("""INSERT INTO sirasa.duty_assignments(id,user_id,work_date,shift_id,duty_type,counter_id,created_by)
        OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s,%s,'LOKET',%s,%s)""",(base+30,staff[0],day,base+3,counter[0],actor))
    conn.execute("""INSERT INTO sirasa.operational_day_overrides(id,service_date,duty_type,shift_id,counter_id,needed,change_note,created_by)
        OVERRIDING SYSTEM VALUE VALUES (%s,%s,'LOKET',%s,%s,1,'Fixture cutoff',%s)""",(base+31,day,base+3,counter[0],actor))
    reason='REV006 scheduled-day rollback fixture';admin=SimpleNamespace(user_id=actor,role='ADMIN')
    plan=svc._prepare(conn,admin,day,reason)
    cutoff=datetime.combine(day,time(8),WIB)
    require(plan.deadline==cutoff and len(plan.closures)==2 and plan.assignment_count==1,'Unexpected actual closure plan')
    require(conn.execute('SELECT sirasa.holiday_opening_rev006(%s)',(day,)).fetchone()[0]==time(9),'SQL opening differs from Python')
    def incomplete():
        repo.insert(conn,day,reason,actor)
        conn.execute('SET CONSTRAINTS sirasa.check_holiday_completion_rev006 IMMEDIATE')
    h.expect_failure(conn,incomplete,'23514','Libur belum lengkap')
    require(not repo.dates(conn,day,day),'Incomplete declaration did not roll back')
    conn.execute('SET CONSTRAINTS sirasa.check_holiday_completion_rev006 DEFERRED')
    hid=repo.insert(conn,day,reason,actor)
    require(conn.execute('SELECT declaration_deadline FROM sirasa.operational_holidays WHERE id=%s',(hid,)).fetchone()[0]==cutoff,'Stored cutoff differs')
    # Use actual closure writer. Only audit ID allocation is replaced with explicit fixture IDs;
    # actual audit table, FK and immutable trigger remain enabled. No existing sequence usage.
    logs=[]
    def audit(c,u,action,entity,eid,why):
        lid=base+100+len(logs)
        c.execute('''INSERT INTO sirasa.activity_logs(id,actor_user_id,action,entity_name,entity_id,reason)
          OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s,%s,%s,%s)''',(lid,u,action,entity,eid,why))
        logs.append(lid)
    require(all(slot.override_id is not None or slot.old_needed==0 for p in plan.closures for slot in p.slots),'Fixture would allocate an existing sequence')
    with patch.object(svc.single.management.repo,'audit',audit):
        for p in plan.closures:svc.single.write_plan(conn,actor,p)
        audit(conn,actor,'CREATE','operational_holidays',hid,reason)
    conn.execute('SET CONSTRAINTS sirasa.check_holiday_completion_rev006 IMMEDIATE')
    require(conn.execute("SELECT shift_index,status FROM sirasa.daily_shifts WHERE work_date=%s ORDER BY shift_index",(day,)).fetchall()==[(1,'DITUTUP'),(2,'DITUTUP'),(3,'DITUTUP')],'Shift status or identity differs')
    require(conn.execute('SELECT status FROM sirasa.duty_assignments WHERE id=%s',(base+30,)).fetchone()[0]=='DIBATALKAN','Duty not cancelled')
    require(conn.execute('SELECT needed FROM sirasa.operational_day_overrides WHERE id=%s',(base+31,)).fetchone()[0]==0,'Override not zero')
    require(len(logs)==5 and conn.execute('SELECT count(*) FROM sirasa.activity_logs WHERE id=ANY(%s)',(logs,)).fetchone()[0]==5,'Audit rows missing')
    h.expect_failure(conn,lambda:conn.execute('DELETE FROM sirasa.activity_logs WHERE id=%s',(logs[0],)),'P0001','Log aktivitas bersifat append-only')
    emit('PASS scheduled synthetic day: SQL/Python cutoff matches; incomplete declaration rejected; actual closure writer, 1 cancelled duty, 1 zero override, 5 audit rows with explicit IDs')
    try:svc._prepare_cancel(conn,admin,day,'Batal fixture')
    except ValueError as exc:require('riwayat jadwal' in str(exc),'Unexpected cancellation block')
    else:raise RuntimeError('Cancellation of historical schedule must remain blocked')
    emit('PASS historical cancellation stays blocked — replan not implemented')
    emit('NOT TESTED: original audit sequence allocation, real service save/commit, concurrent connections, CLI, positive ticket issue, scheduled-day replan')

def postgres(h,bridge,data22,data,emit):
    require((ROOT/PATCH).read_bytes()==data,'Offline PASS candidate 23 required')
    original_sql=h.sql_body;original_smoke=h.smoke;original_absent=h.absent
    def body():return original_sql()+'\n'+extra_sql()
    def smoke(conn,log):original_smoke(conn,log);scheduled_smoke(h,conn,log)
    def absent(conn):
        original_absent(conn)
        require(conn.execute("SELECT to_regprocedure('sirasa.guard_holiday_completion_rev006()') IS NULL AND NOT EXISTS(SELECT 1 FROM pg_trigger WHERE tgname='check_holiday_completion_rev006')").fetchone()[0] is True,'Cutoff marker remains')
        for table in ('scheduling_periods','shifts','daily_shifts','duty_assignments','operational_day_overrides','activity_logs'):
            require(conn.execute(f'SELECT NOT EXISTS(SELECT 1 FROM sirasa.{table} WHERE id BETWEEN %s AND %s)',(900006230000,900006230199)).fetchone()[0] is True,'Reserved fixture IDs not absent: '+table)
        emit('PASS cutoff objects and synthetic fixture IDs absent')
    with patch.object(h,'sql_body',body),patch.object(h,'smoke',smoke),patch.object(h,'absent',absent):
        h.postgres(bridge,data22,emit)
    emit('HOLIDAY CUTOFF POSTGRESQL CANDIDATE PASS — NOT A RELEASE PASS')

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--rollback-only',action='store_true');args=p.parse_args()
    name='SIRASA_SCHEDULE_HOLIDAY_CUTOFF_REV006_001_'+('POSTGRESQL' if args.rollback_only else 'OFFLINE')+'.txt'
    report=ROOT/name
    if report.exists():print('Pindahkan laporan lama; tidak ditimpa.');return 2
    with report.open('x',encoding='utf-8',newline='\n') as f:
        def emit(m):print(m,flush=True);f.write(m+'\n');f.flush()
        try:
            checked('tools/preflight_schedule_holiday_rev006_001.py')
            import preflight_schedule_holiday_rev006_001 as h
            with tempfile.TemporaryDirectory(prefix='sirasa_holiday23_') as tmp:
                scratch=Path(tmp);target=scratch/'source';target.mkdir()
                bridge,data22,data=snapshot(h,target,scratch,emit)
                if args.rollback_only:
                    require(not any(n=='app' or n.startswith('app.') for n in sys.modules),'Active app already imported')
                    sys.path.insert(0,str(target));postgres(h,bridge,data22,data,emit)
                else:offline(h,target,scratch,data,emit)
            return 0
        except Exception as exc:
            emit(f'BLOCKED: {type(exc).__name__}; SQLSTATE={getattr(exc,"sqlstate",None)}')
            if isinstance(exc,(RuntimeError,ValueError,FileNotFoundError,ImportError)):emit(str(exc)[:500])
            elif getattr(exc,'diag',None) is not None:emit((exc.diag.message_primary or 'SQL error')[:500])
            for frame in traceback.extract_tb(exc.__traceback__):emit(f'  {Path(frame.filename).name}:{frame.lineno} in {frame.name}')
            emit('NOT A RELEASE PASS. Hentikan jika verifikasi rollback gagal.');return 1
        finally:print('OUTPUT '+name,flush=True)

if __name__=='__main__':raise SystemExit(main())
