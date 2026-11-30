"""BATCH-CAPACITY-LOKET-001: one report, offline regression + PostgreSQL rollback."""
from __future__ import annotations
import argparse, os, subprocess, sys, tempfile, traceback
from pathlib import Path
from hashlib import sha256
from datetime import datetime,time,timedelta
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
PATCH='patches/candidates/BATCH_CAPACITY_LOKET_001.patch'
SQL='sql/candidates/BATCH_CAPACITY_LOKET_001_FRAGMENT.sql'
BUILDER='tools/build_batch_capacity_loket_001.py'
BASE24='0d87f76f8c630d8d60d2600fa6210546a63e54918ffc32b165ba7d9198aff1c9'
PIN={'tools/build_batch_capacity_loket_001.py': '0352bc744dc9902d6171f6267a7d6f83cdcd4cc13f101b747fe3396a614cf878', 'sql/candidates/BATCH_CAPACITY_LOKET_001_FRAGMENT.sql': 'f3af86de5b15aac5505138b66d06447e75f273b088810350d797cbfb2011f9d4', 'tools/preflight_schedule_holiday_replan_rev006_001.py': '41d08959f02a7a418f10fe33852aa35533cbf386715a48cb803d7a68cd89b6a7', 'tools/preflight_schedule_holiday_cutoff_rev006_001.py': 'e563b730a1cf5b26def46bd2f7331ae1de41656adf60f55cdc0d4f5c81c2b0ef', 'tools/preflight_schedule_holiday_rev006_001.py': '1dbcc3d0a3967d98e35525d3009d2f09aec8c746110e57faf482a4e767d7b92b'}
FIX=900006250000


def require(ok,msg):
    if not ok:raise RuntimeError(msg)


def checked(path):
    data=(ROOT/path).read_bytes()
    require(sha256(data).hexdigest()==PIN[path],'Hash berbeda: '+path)
    return data


def sql_body():
    raw=checked(SQL).decode('utf-8').rstrip()
    require(raw.count('\nBEGIN;\n')==1 and raw.endswith('\nROLLBACK;'),'SQL wrapper berbeda')
    body=raw.split('\nBEGIN;\n',1)[1].removesuffix('\nROLLBACK;')
    require(not any(l.strip().upper() in ('BEGIN;','COMMIT;','ROLLBACK;','END TRANSACTION;') for l in body.splitlines()),'Unexpected transaction command')
    return body


def snapshot(r,c,h,target,scratch,emit):
    import build_batch_capacity_loket_001 as builder
    import preflight_schedule_legacy_compat_24h_001 as legacy
    bridge,d22,d23,d24=r.snapshot(c,h,target,scratch,emit)
    require(sha256(d24).hexdigest()==BASE24 and (ROOT/r.PATCH).read_bytes()==d24,'Candidate 24 differs from reported PASS')
    data=builder.build(target);diff=scratch/'25.patch';diff.write_bytes(data)
    base=legacy.operational.snapshot.adapter.core.audit.prev.base
    base.apply_one(target,PATCH,diff)
    emit(f'OK 25/25 patch; kompilasi {base.compile_sources(target)} file Python')
    emit('Capacity SHA256 '+sha256(data).hexdigest())
    return bridge,d22,d23,d24,data


def offline(h,target,scratch,data,emit):
    runner=h.checked('tools/run_schedule_rev006_regression_001.py').decode('utf-8')
    anchor="'test_loket_service.py','test_rev006_release_integration_001.py',"
    require(runner.count(anchor)==1,'Offline runner anchor drift')
    runner=runner.replace(anchor,anchor+"\n        'test_holiday_001.py','test_holiday_rev006_001.py','test_holiday_cutoff_rev006_001.py','test_holiday_replan_rev006_001.py','test_loket_repo.py',")
    child=scratch/'runner.py';child.write_text(runner,encoding='utf-8')
    env={k:v for k,v in os.environ.items() if not(k.upper().startswith(('PG','DB_','SIRASA_','DATABASE','PYTEST','PYTHONPATH','POSTGRES')) or k.upper() in ('HOME','USERPROFILE','HOMEDRIVE','HOMEPATH'))}
    env.update(HOME=str(scratch),USERPROFILE=str(scratch),PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',SIRASA_NO_MOTION='1')
    result=subprocess.run([sys.executable,'-I','-B',str(child),str(target)],cwd=target,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=180,check=False)
    emit(result.stdout.decode('utf-8',errors='replace'));emit(f'PYTEST EXIT {result.returncode}')
    require(result.returncode==0,'Offline regression failed')
    dest=ROOT/PATCH;require(not dest.exists() or dest.read_bytes()==data,'Existing candidate differs')
    if not dest.exists():
        with dest.open('xb') as f:f.write(data)
    emit('OUTPUT '+PATCH);emit('BATCH CAPACITY OFFLINE PASS')


def capacity_smoke(h,conn,emit):
    from app.services.scheduling_rules import WIB
    from app.repositories import loket_repo
    from app.services import system_service
    from app.repositories import system_repo
    inventory=system_service._evaluate_inventory(system_repo.inspect_database(conn,'sirasa'),'sirasa')
    require(inventory.ready,'Batch schema contract not ready')
    require(conn.execute('SELECT sirasa.capacity_units_rev006(240,15,5),sirasa.capacity_units_rev006(180,15,3),sirasa.capacity_units_rev006(10,15,5),sirasa.capacity_units_rev006(100,0,0)').fetchone()==(45,55,0,0),'Capacity arithmetic differs')
    h.expect_failure(conn,lambda:conn.execute("SELECT sirasa.issue_counter_ticket('REGULER',NULL::bigint,NULL::bigint)"),'P0001','wajib memilih Poli')
    h.expect_failure(conn,lambda:conn.execute("SELECT sirasa.issue_counter_ticket('REGULER',NULL::bigint,NULL::bigint,1::bigint)"),'P0001','Petugas Loket')
    # Actual deferred guard function tested on isolated temp table; no ticket identity/queue sequence allocation.
    conn.execute('CREATE TEMP TABLE cap_ticket_fixture(id bigint,service_date date) ON COMMIT DROP')
    conn.execute('CREATE TRIGGER cap_ticket_fixture AFTER INSERT ON pg_temp.cap_ticket_fixture FOR EACH ROW EXECUTE FUNCTION sirasa.require_capacity_reservation_rev006()')
    h.expect_failure(conn,lambda:conn.execute('INSERT INTO pg_temp.cap_ticket_fixture VALUES (%s,current_date)',(FIX,)),'23514','wajib memiliki reservasi')
    emit('PASS capacity SQL arithmetic, old issuer disabled, missing attendance rejected, actual reservation guard on temp fixture')
    # The quote supports an explicit observation time ONLY for simulation/read; issuer always uses clock_timestamp.
    # Use real tables, active roles and explicit fixture IDs in an unused future week. Never issue a real ticket here.
    now=conn.execute('SELECT clock_timestamp()').fetchone()[0].astimezone(WIB)
    actor=conn.execute("SELECT id FROM sirasa.users WHERE role='ADMIN' AND is_active ORDER BY id LIMIT 1").fetchone()
    lk=conn.execute("SELECT u.id,c.id FROM sirasa.users u CROSS JOIN sirasa.counters c WHERE u.role='LOKET' AND u.is_active AND c.is_active ORDER BY u.id,c.id LIMIT 1").fetchone()
    target=conn.execute('''SELECT c.id,c.estimated_exam_minutes,c.buffer_minutes,p.id,u.id,r.id
        FROM sirasa.clinics c JOIN sirasa.rooms r ON r.clinic_id=c.id AND r.is_active
        JOIN sirasa.doctor_clinic_eligibility e ON e.clinic_id=c.id AND e.is_active
        JOIN sirasa.users u ON u.id=e.doctor_user_id AND u.role='DOKTER' AND u.is_active
        CROSS JOIN sirasa.users p WHERE p.role='POLI' AND p.is_active AND c.is_active
        ORDER BY c.id,p.id,u.id,r.id LIMIT 1''').fetchone()
    require(actor is not None and lk is not None and target is not None,'Fixture needs active Admin/Loket/Poli and qualified Doctor/room')
    actor=actor[0];clinic,exam,buffer,poli,doctor,room=target
    users=[lk[0],poli,doctor]
    day=next((d for d in (now.date()+timedelta(days=n) for n in range(300,391)) if d.isoweekday()==1 and conn.execute('''SELECT sirasa.holiday_cancel_clear_rev006(%s)
        AND NOT EXISTS(SELECT 1 FROM sirasa.scheduling_periods WHERE %s BETWEEN week_start AND week_end)
        AND NOT EXISTS(SELECT 1 FROM sirasa.daily_shifts WHERE work_date BETWEEN %s::date-1 AND %s::date+1)
        AND NOT EXISTS(SELECT 1 FROM sirasa.operational_holidays WHERE service_date=%s)
        AND NOT EXISTS(SELECT 1 FROM sirasa.staff_unavailability WHERE staff_user_id=ANY(%s) AND revoked_at IS NULL AND starts_at<(%s::date+time '12:00') AND ends_at>(%s::date+time '08:00'))''',(d,d,d,d,d,users,d,d)).fetchone()[0]),None)
    require(day is not None,'No unused safe capacity fixture day')
    conn.execute('INSERT INTO sirasa.scheduling_periods(id,week_start,week_end,created_by) OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s,%s)',(FIX,day,day+timedelta(days=6),actor))
    conn.execute("INSERT INTO sirasa.shifts(id,name,start_time,end_time) OVERRIDING SYSTEM VALUE VALUES (%s,'__REV006_CAP25__',time '08:00',time '12:00')",(FIX+1,))
    conn.execute("INSERT INTO sirasa.daily_shifts(id,period_id,work_date,shift_id,start_time,end_time,created_by) OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s,%s,time '08:00',time '12:00',%s)",(FIX+2,FIX,day,FIX+1,actor))
    checkin=datetime.combine(day,time(8),WIB);observed=datetime.combine(day,time(9),WIB)
    for i,(uid,role,co,cl,ro,av) in enumerate(((lk[0],'LOKET',lk[1],None,None,'AKTIF'),(poli,'POLI',None,clinic,None,'AKTIF'),(doctor,'DOKTER',None,None,room,'SIAP'))):
        conn.execute('''INSERT INTO sirasa.duty_assignments(id,user_id,work_date,shift_id,duty_type,counter_id,clinic_id,room_id,created_by)
          OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)''',(FIX+10+i,uid,day,FIX+1,role,co,cl,ro,actor))
        conn.execute('INSERT INTO sirasa.attendances(id,assignment_id,checked_in_at,availability) OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s,%s)',(FIX+20+i,FIX+10+i,checkin,av))
    def quote(at):return conn.execute('SELECT * FROM sirasa.capacity_quote_rev006(%s,%s,%s,NULL,%s)',(day,FIX+1,clinic,at)).fetchone()
    expect=(33,55,max(0,(165-buffer)//exam))
    q=quote(observed)
    require(q[:4]==(*expect,min(expect)),f'Actual quote differs: {q[:4]} expected {(*expect,min(expect))}')
    emit(f'PASS real scheduled staff and attendance quote at simulated 09:00: Loket/Poli/Dokter/free={q[:4]}')
    conn.execute("UPDATE sirasa.attendances SET availability='ISTIRAHAT' WHERE id=%s",(FIX+22,))
    q=quote(observed);require(q[2]==q[3]==0,'Resting doctor still opens quota')
    conn.execute("UPDATE sirasa.attendances SET availability='SIAP' WHERE id=%s",(FIX+22,))
    require(quote(observed)[:4]==(*expect,min(expect)),'Rest recovery quote differs')
    q=quote(datetime.combine(day,time(11,50),WIB));require(q[3]==0 and 'H-10' in q[4],'Exact H-10 cutoff not enforced')
    require(loket_repo.reserved_destination(conn,FIX,day) is None,'Unexpected reservation for nonexistent ticket')
    # Read with real DB clock must never grant future-day issuance.
    q=conn.execute('SELECT * FROM sirasa.capacity_quote_rev006(%s,%s,%s)',(day,FIX+1,clinic)).fetchone()
    require(q[3]==0,'Future shift opened using actual clock')
    emit('PASS actual rest exclusion, exact H-10, simulated-vs-actual clock separation, repository missing reservation')
    emit('NOT TESTED: full positive issuance/registration in PostgreSQL, lifecycle/no double count with real ticket rows, concurrent clients, real commit, actual CLI. Existing sequence allocation intentionally avoided.')


def postgres(r,c,h,bridge,d22,d23,d24,data,emit):
    require((ROOT/PATCH).read_bytes()==data,'Offline PASS candidate 25 required')
    old_sql=r.sql_body;old_smoke=r.replan_smoke;old_absent=h.absent
    original=[]
    def body():return old_sql()+'\n'+sql_body()
    def smoke(hh,conn,log):old_smoke(hh,conn,log);capacity_smoke(hh,conn,log)
    def absent(conn):
        old_absent(conn)
        names=('capacity_lock_rev006()','capacity_units_rev006(numeric,integer,integer)','capacity_quote_rev006(date,bigint,bigint,bigint,timestamp with time zone)','capacity_loket_context_rev006(bigint,bigint)','guard_capacity_reservation_rev006()','require_capacity_reservation_rev006()','guard_reserved_identity_rev006()','issue_counter_ticket(character varying,bigint,bigint,bigint)')
        require(conn.execute("SELECT to_regclass('sirasa.ticket_capacity_reservations') IS NULL").fetchone()[0] is True,'Reservation table remains')
        for n in names:require(conn.execute('SELECT to_regprocedure(%s) IS NULL',('sirasa.'+n,)).fetchone()[0] is True,'Batch routine remains: '+n)
        require(conn.execute("SELECT NOT EXISTS(SELECT 1 FROM pg_trigger WHERE tgname IN ('check_capacity_reservation_rev006','require_capacity_reservation_rev006','guard_reserved_ticket_rev006','guard_reserved_session_rev006','guard_reserved_visit_rev006'))").fetchone()[0] is True,'Batch trigger remains')
        for table in ('shifts','scheduling_periods','daily_shifts','duty_assignments','attendances'):
            require(conn.execute(f'SELECT NOT EXISTS(SELECT 1 FROM sirasa.{table} WHERE id BETWEEN %s AND %s)',(FIX,FIX+99)).fetchone()[0] is True,'Reserved fixture ID exists: '+table)
        state=tuple(conn.execute('SELECT pg_get_functiondef(to_regprocedure(%s))',(n,)).fetchone()[0] for n in ('sirasa.validate_new_visit()','sirasa.issue_counter_ticket(character varying,bigint,bigint)','sirasa.available_clinic_slots(bigint)'))
        if original:require(state==original[0],'Original function definition changed')
        else:original.append(state)
        emit('PASS batch objects/fixture IDs absent and original function definitions intact')
    with patch.object(r,'sql_body',body),patch.object(r,'replan_smoke',smoke),patch.object(h,'absent',absent):
        r.postgres(c,h,bridge,d22,d23,d24,emit)
    emit('BATCH CAPACITY LOKET PARTIAL CANDIDATE PASS — NOT A RELEASE PASS')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rollback-only',action='store_true',help='Run offline then PostgreSQL rollback; confirm backup and all clients stopped')
    args=parser.parse_args()
    name='BATCH_CAPACITY_LOKET_001_REPORT.txt' if args.rollback_only else 'BATCH_CAPACITY_LOKET_001_OFFLINE.txt'
    report=ROOT/name
    if report.exists():print('Pindahkan laporan lama; tidak ditimpa.');return 2
    with report.open('x',encoding='utf-8',newline='\n') as f:
        def emit(m):print(m,flush=True);f.write(m+'\n');f.flush()
        try:
            for path in PIN:checked(path)
            import preflight_schedule_holiday_replan_rev006_001 as r
            import preflight_schedule_holiday_cutoff_rev006_001 as c
            import preflight_schedule_holiday_rev006_001 as h
            with tempfile.TemporaryDirectory(prefix='sirasa_capacity25_') as tmp:
                scratch=Path(tmp);target=scratch/'source';target.mkdir()
                bridge,d22,d23,d24,data=snapshot(r,c,h,target,scratch,emit)
                offline(h,target,scratch,data,emit)
                if args.rollback_only:
                    require(not any(n=='app' or n.startswith('app.') for n in sys.modules),'Active app already imported')
                    sys.path.insert(0,str(target));postgres(r,c,h,bridge,d22,d23,d24,data,emit)
                else:emit('Offline only; PostgreSQL not tested.')
            return 0
        except Exception as exc:
            emit(f'BLOCKED: {type(exc).__name__}; SQLSTATE={getattr(exc,"sqlstate",None)}')
            if isinstance(exc,(RuntimeError,ValueError,FileNotFoundError,ImportError)):emit(str(exc)[:500])
            elif getattr(exc,'diag',None) is not None:emit((exc.diag.message_primary or 'SQL error')[:500])
            for frame in traceback.extract_tb(exc.__traceback__):emit(f'  {Path(frame.filename).name}:{frame.lineno} in {frame.name}')
            emit('NOT A RELEASE PASS; halt if rollback verification failed.');return 1
        finally:print('OUTPUT '+name,flush=True)

if __name__=='__main__':raise SystemExit(main())
