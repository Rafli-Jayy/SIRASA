"""Candidate 24. Offline by default; optional rollback-only PostgreSQL smoke. Never deploy."""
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
PATCH='patches/candidates/SCHEDULE_HOLIDAY_REPLAN_REV006_001.patch'
SQL='sql/candidates/SCHEDULE_HOLIDAY_REPLAN_REV006_001_FRAGMENT.sql'
BUILDER='tools/build_schedule_holiday_replan_rev006_001.py'
REPO='tools/holiday_replan_repo_24_source.py'
SERVICE='tools/holiday_replan_service_24_source.py'
TEST='tools/test_holiday_replan_rev006_001.py'
BASE23='d8b72acb928a7322ce6fbb17f0147b7006a1ac7a186c3ec6ee076a2aedfd79b4'
PIN={'tools/build_schedule_holiday_replan_rev006_001.py': '8b994eb0df35cadcaaf11e33601b752c3830f349d64dd1ff1f97fb55e33e8a46', 'tools/holiday_replan_repo_24_source.py': '88857c5ff7bde45baed4f2b6c21d6f8e34e17e09ea7421a5014076b2fdacc07a', 'tools/holiday_replan_service_24_source.py': 'a97ff16ef01eb2d3d41c8b2d1428cd98de0737cf8bf45f3e9cd9feee3b540c91', 'tools/test_holiday_replan_rev006_001.py': '8b2218e6b2244c3b4c7ff1bdc87d873250ca5b4bdf233bb58e55dc06f9aee8ef', 'sql/candidates/SCHEDULE_HOLIDAY_REPLAN_REV006_001_FRAGMENT.sql': 'b7074210c19506cefe0ab2c6b5d9e8b5cb9424ac2988092b260ee99ad20bdc30', 'tools/preflight_schedule_holiday_cutoff_rev006_001.py': 'e563b730a1cf5b26def46bd2f7331ae1de41656adf60f55cdc0d4f5c81c2b0ef', 'tools/preflight_schedule_holiday_rev006_001.py': '1dbcc3d0a3967d98e35525d3009d2f09aec8c746110e57faf482a4e767d7b92b'}


def require(ok,msg):
    if not ok:raise RuntimeError(msg)


def checked(path):
    raw=(ROOT/path).read_bytes()
    require(sha256(raw).hexdigest()==PIN[path],'Hash berbeda: '+path)
    return raw


def sql_body():
    raw=checked(SQL).decode('utf-8').rstrip()
    require(raw.count('\nBEGIN;\n')==1 and raw.endswith('\nROLLBACK;'),'SQL wrapper berbeda')
    body=raw.split('\nBEGIN;\n',1)[1].removesuffix('\nROLLBACK;')
    require(not any(s.strip().upper() in ('BEGIN;','COMMIT;','ROLLBACK;','END TRANSACTION;') for s in body.splitlines()),'Unexpected transaction command')
    return body


def snapshot(c,h,target,scratch,emit):
    for path in PIN:checked(path)
    bridge,data22,data23=c.snapshot(h,target,scratch,emit)
    require(sha256(data23).hexdigest()==BASE23 and (ROOT/c.PATCH).read_bytes()==data23,'Candidate 23 differs from reported PASS')
    import build_schedule_holiday_replan_rev006_001 as builder
    import preflight_schedule_legacy_compat_24h_001 as legacy
    data=builder.build(target,*[checked(x).decode('utf-8') for x in (REPO,SERVICE,TEST)])
    diff=scratch/'24.patch';diff.write_bytes(data)
    base=legacy.operational.snapshot.adapter.core.audit.prev.base
    base.apply_one(target,PATCH,diff)
    emit(f'OK 24/24 patch; kompilasi {base.compile_sources(target)} file Python')
    emit('Replan SHA256 '+sha256(data).hexdigest())
    return bridge,data22,data23,data


def offline(h,target,scratch,data,emit):
    runner=h.checked('tools/run_schedule_rev006_regression_001.py').decode('utf-8')
    anchor="'test_loket_service.py','test_rev006_release_integration_001.py',"
    require(runner.count(anchor)==1,'Offline runner anchor drift')
    runner=runner.replace(anchor,anchor+"\n        'test_holiday_001.py','test_holiday_rev006_001.py','test_holiday_cutoff_rev006_001.py','test_holiday_replan_rev006_001.py',")
    child=scratch/'runner.py';child.write_text(runner,encoding='utf-8')
    env={k:v for k,v in os.environ.items() if not (k.upper().startswith(('PG','DB_','SIRASA_','DATABASE','PYTEST','PYTHONPATH','POSTGRES')) or k.upper() in ('HOME','USERPROFILE','HOMEDRIVE','HOMEPATH'))}
    env.update(HOME=str(scratch),USERPROFILE=str(scratch),PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',SIRASA_NO_MOTION='1')
    res=subprocess.run([sys.executable,'-I','-B',str(child),str(target)],cwd=target,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=180,check=False)
    emit(res.stdout.decode('utf-8',errors='replace'));emit(f'PYTEST EXIT {res.returncode}')
    require(res.returncode==0,'Offline tests failed')
    dest=ROOT/PATCH;require(not dest.exists() or dest.read_bytes()==data,'Existing candidate differs')
    if not dest.exists():
        with dest.open('xb') as f:f.write(data)
    emit('OUTPUT '+PATCH);emit('HOLIDAY REPLAN OFFLINE CANDIDATE PASS — NOT A RELEASE PASS')


def replan_smoke(h,conn,emit):
    from app.services import holiday_service as holiday, holiday_replan_service as svc
    from app.services.scheduling_rules import WIB
    from app.repositories import holiday_repo
    conn.execute('SET CONSTRAINTS sirasa.check_holiday_completion_rev006 DEFERRED')
    conn.execute('SET CONSTRAINTS sirasa.check_holiday_replan_completion_rev006 DEFERRED')
    now=holiday.single.gen.database_now(conn).astimezone(WIB)
    actor=conn.execute("SELECT id FROM sirasa.users WHERE role='ADMIN' AND is_active ORDER BY id LIMIT 1").fetchone()[0]
    staff=conn.execute("SELECT id FROM sirasa.users WHERE role='LOKET' AND is_active ORDER BY id LIMIT 1").fetchone()
    counter=conn.execute('SELECT id FROM sirasa.counters WHERE is_active ORDER BY id LIMIT 1').fetchone()
    require(staff is not None and counter is not None,'Fixture needs active Loket and counter')
    day=next((d for d in (now.date()+timedelta(days=n) for n in range(190,281)) if d.isoweekday()==1 and conn.execute('''SELECT sirasa.holiday_cancel_clear_rev006(%s)
      AND NOT EXISTS(SELECT 1 FROM sirasa.scheduling_periods WHERE %s BETWEEN week_start AND week_end)
      AND NOT EXISTS(SELECT 1 FROM sirasa.daily_shifts WHERE work_date BETWEEN %s::date-1 AND %s::date+1)
      AND NOT EXISTS(SELECT 1 FROM sirasa.operational_holidays WHERE service_date=%s)''',(d,d,d,d,d)).fetchone()[0]),None)
    require(day is not None,'No safe synthetic replan date')
    b=900006240000
    conn.execute('INSERT INTO sirasa.scheduling_periods(id,week_start,week_end,created_by) OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s,%s)',(b,day,day+timedelta(days=6),actor))
    for i,start,end,status in ((1,'20:00','24:00','TERBUKA'),(2,'05:00','06:00','DITUTUP')):
        conn.execute('INSERT INTO sirasa.shifts(id,name,start_time,end_time) OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s::time,%s::time)',(b+i,f'__REV006_H24_{i}__',start,end))
        conn.execute('''INSERT INTO sirasa.daily_shifts(id,period_id,work_date,shift_id,start_time,end_time,status,shift_index,created_by)
          OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s,%s,%s::time,%s::time,%s,%s,%s)''',(b+10+i,b,day,b+i,start,end,status,i,actor))
    conn.execute("UPDATE sirasa.scheduling_periods SET status='PUBLISHED',published_from=%s,published_by=%s WHERE id=%s",(day,actor,b))
    conn.execute("""INSERT INTO sirasa.duty_assignments(id,user_id,work_date,shift_id,duty_type,counter_id,created_by)
        OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s,%s,'LOKET',%s,%s)""",(b+30,staff[0],day,b+1,counter[0],actor))
    conn.execute("""INSERT INTO sirasa.operational_day_overrides(id,service_date,duty_type,shift_id,counter_id,needed,change_note,created_by)
        OVERRIDING SYSTEM VALUE VALUES (%s,%s,'LOKET',%s,%s,1,'Kebutuhan sebelum libur',%s)""",(b+31,day,b+1,counter[0],actor))
    admin=SimpleNamespace(role='ADMIN',user_id=actor);reason='Libur fixture Atomic Replan';why='Batalkan libur fixture'
    declaration=holiday._prepare(conn,admin,day,reason)
    require(len(declaration.closures)==1 and declaration.assignment_count==1,'Unexpected fixture declaration')
    require(all(s.override_id is not None or s.old_needed==0 for p in declaration.closures for s in p.slots),'Fixture would advance existing override sequence')
    logs=[]
    def audit(c,u,action,entity,eid,why):
        lid=b+100+len(logs)
        c.execute('''INSERT INTO sirasa.activity_logs(id,actor_user_id,action,entity_name,entity_id,reason,created_at)
          OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s,%s,%s,%s,clock_timestamp())''',(lid,u,action,entity,eid,why));logs.append(lid)
    def assignment(c,*,user_id,day,shift_id,role,location_id,actor_id):
        require(role=='LOKET','Unexpected fixture role')
        c.execute('''INSERT INTO sirasa.duty_assignments(id,user_id,work_date,shift_id,duty_type,counter_id,created_by,status)
          OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s,%s,%s,%s,%s,'TERJADWAL')''',(b+32,user_id,day,shift_id,role,location_id,actor_id))
        return b+32
    with patch.object(holiday.single.management.repo,'audit',audit):
        hid=holiday_repo.insert(conn,day,reason,actor)
        for p in declaration.closures:holiday.single.write_plan(conn,actor,p)
        audit(conn,actor,'CREATE','operational_holidays',hid,reason)
    conn.execute('SET CONSTRAINTS sirasa.check_holiday_completion_rev006 IMMEDIATE')
    row=svc.repo.context(conn,day)
    require(row['supported'] and len(row['snapshot']['shifts'])==2,'Missing immutable preclosure snapshot')
    require(row['snapshot']['shifts'][0]['status']=='TERBUKA' and row['snapshot']['shifts'][1]['status']=='DITUTUP','Snapshot statuses not captured')
    require(row['snapshot']['overrides'][0]['needed']==1,'Original facility need not recorded')
    h.expect_failure(conn,lambda:conn.execute('UPDATE sirasa.operational_holiday_replan_details SET supported=false WHERE holiday_id=%s',(hid,)),'23514','Detail libur hanya dibuat')
    def incomplete():
        holiday_repo.cancel(conn,hid,day,actor,why)
        conn.execute('SET CONSTRAINTS sirasa.check_holiday_replan_completion_rev006 IMMEDIATE')
    h.expect_failure(conn,incomplete,'23514','Snapshot shift berubah')
    conn.execute('SET CONSTRAINTS sirasa.check_holiday_replan_completion_rev006 DEFERRED')
    require(holiday_repo.dates(conn,day,day)=={day:reason},'Failed replan lost active holiday')
    plan=svc._prepare(conn,admin,day,why)
    require(len(plan.shifts)==len(plan.assignments)==1 and plan.shifts[0].end=='24:00' and plan.shifts[0].index==1,'Unexpected actual replan preview')
    # Actual staff leave filtering: synthetic periods for all eligible staff, nested rollback.
    class UndoLeave(Exception):pass
    try:
        with conn.transaction():
            users=sorted({r['user_id'] for r in svc.repo.candidates(conn,hid)})
            require(0<len(users)<50,'Unexpected fixture candidate count')
            for j,uid in enumerate(users):
                conn.execute('''INSERT INTO sirasa.staff_unavailability(id,staff_user_id,starts_at,ends_at,recorded_by)
                  OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s,%s,%s)''',(b+40+j,uid,datetime.combine(day,time(20)),datetime.combine(day+timedelta(days=1),time.min),actor))
            try:svc._prepare(conn,admin,day,why)
            except ValueError as exc:require('tidak cukup' in str(exc),'Unexpected staff shortage error')
            else:raise RuntimeError('Replan accepted unavailable staff')
            raise UndoLeave()
    except UndoLeave:pass
    require(svc._prepare(conn,admin,day,why)==plan,'Nested leave rollback changed preview')
    emit('PASS actual staff leave eliminates all candidates; nested rollback restores preview')
    # SQL final guard rejects reopening without all exact demand and new duties; actual writer below.
    with patch.object(holiday.single.management.repo,'audit',audit),patch.object(svc.writer,'insert_assignment',assignment):
        svc.write_plan(conn,actor,plan)
    conn.execute('SET CONSTRAINTS sirasa.check_holiday_replan_completion_rev006 IMMEDIATE')
    require(not holiday_repo.dates(conn,day,day),'Holiday still active after replan')
    require(conn.execute('SELECT id,shift_index,status,end_time::text FROM sirasa.daily_shifts WHERE work_date=%s ORDER BY shift_index',(day,)).fetchall()==[(b+11,1,'TERBUKA','24:00:00'),(b+12,2,'DITUTUP','06:00:00')],'Wrong reopened shift/identity')
    require(conn.execute('SELECT id,status FROM sirasa.duty_assignments WHERE work_date=%s ORDER BY id',(day,)).fetchall()==[(b+30,'DIBATALKAN'),(b+32,'TERJADWAL')],'Old/new duties incorrect')
    require(conn.execute('SELECT needed,change_note FROM sirasa.operational_day_overrides WHERE id=%s',(b+31,)).fetchone()==(1,'Kebutuhan sebelum libur'),'Original facility demand not restored')
    require(len(logs)==8 and conn.execute('SELECT count(*) FROM sirasa.activity_logs WHERE id=ANY(%s)',(logs,)).fetchone()[0]==8,'Expected 4 declaration + 4 replan audit rows')
    emit('PASS actual scheduled-day replan writer; 24:00, prior closed shift unchanged, old duty retained, new duty, original need and audit restored')
    emit('PASS immutable snapshot and incomplete cancellation rejection; deferred SQL guard forced inside rollback')
    emit('NOT TESTED: full live service save/COMMIT, normal identity allocation, concurrency, CLI runtime, positive ticket issue, legacy without complete daily overrides')


def postgres(c,h,bridge,data22,data23,data,emit):
    require((ROOT/PATCH).read_bytes()==data,'Offline PASS candidate 24 required')
    previous_sql=c.extra_sql;previous_smoke=c.scheduled_smoke;previous_absent=h.absent
    def body():return previous_sql()+'\n'+sql_body()
    def smoke(hh,conn,log):previous_smoke(hh,conn,log);replan_smoke(hh,conn,log)
    def absent(conn):
        previous_absent(conn)
        names=('guard_holiday_detail_rev006()','capture_holiday_detail_rev006()','holiday_replan_candidates_rev006(bigint)','validate_holiday_replan_rev006(bigint,boolean)','guard_holiday_replan_completion_rev006()')
        require(conn.execute("SELECT to_regclass('sirasa.operational_holiday_replan_details') IS NULL").fetchone()[0] is True,'Replan detail remains')
        for n in names:require(conn.execute('SELECT to_regprocedure(%s) IS NULL',('sirasa.'+n,)).fetchone()[0] is True,'Replan routine remains: '+n)
        require(conn.execute("SELECT NOT EXISTS(SELECT 1 FROM pg_trigger WHERE tgname IN ('check_holiday_detail_rev006','capture_holiday_detail_rev006','check_holiday_replan_completion_rev006'))").fetchone()[0] is True,'Replan trigger remains')
        for table in ('scheduling_periods','shifts','daily_shifts','duty_assignments','operational_day_overrides','staff_unavailability','activity_logs'):
            require(conn.execute(f'SELECT NOT EXISTS(SELECT 1 FROM sirasa.{table} WHERE id BETWEEN %s AND %s)',(900006240000,900006240199)).fetchone()[0] is True,'Reserved fixture ID exists: '+table)
        emit('PASS replan objects and explicit fixture IDs absent')
    with patch.object(c,'extra_sql',body),patch.object(c,'scheduled_smoke',smoke),patch.object(h,'absent',absent):
        c.postgres(h,bridge,data22,data23,emit)
    emit('HOLIDAY REPLAN POSTGRESQL CANDIDATE PASS — NOT A RELEASE PASS')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--rollback-only',action='store_true');args=p.parse_args()
    name='SIRASA_SCHEDULE_HOLIDAY_REPLAN_REV006_001_'+('POSTGRESQL' if args.rollback_only else 'OFFLINE')+'.txt'
    report=ROOT/name
    if report.exists():print('Pindahkan laporan lama; tidak ditimpa.');return 2
    with report.open('x',encoding='utf-8',newline='\n') as f:
        def emit(m):print(m,flush=True);f.write(m+'\n');f.flush()
        try:
            checked('tools/preflight_schedule_holiday_cutoff_rev006_001.py');checked('tools/preflight_schedule_holiday_rev006_001.py')
            import preflight_schedule_holiday_cutoff_rev006_001 as c
            import preflight_schedule_holiday_rev006_001 as h
            with tempfile.TemporaryDirectory(prefix='sirasa_holiday24_') as tmp:
                scratch=Path(tmp);target=scratch/'source';target.mkdir()
                bridge,data22,data23,data=snapshot(c,h,target,scratch,emit)
                if args.rollback_only:
                    require(not any(n=='app' or n.startswith('app.') for n in sys.modules),'Active app already imported')
                    sys.path.insert(0,str(target));postgres(c,h,bridge,data22,data23,data,emit)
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
