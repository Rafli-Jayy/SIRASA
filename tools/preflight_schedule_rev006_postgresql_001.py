"""Real PostgreSQL bridge on a verified temporary snapshot. No commit or deploy."""
from __future__ import annotations
import argparse
from datetime import date, datetime, time, timedelta
from difflib import unified_diff
from hashlib import sha256
import os
from pathlib import Path
import sys
import tempfile
import traceback

ROOT = Path(__file__).resolve().parents[1]
BASE = 'b38cfb8e184c1582119a02b37ca70b620e10be9c'
SQL = 'sql/candidates/SCHEDULE_DB_REV006_001.sql'
VERIFY = 'sql/audits/SCHEDULE_DB_REV006_001_VERIFY_ROLLBACK.sql'
FIX = 'patches/candidates/SCHEDULE_REV006_REGRESSION_001_FIX001.patch'
REPORT = ROOT / 'SIRASA_SCHEDULE_REV006_POSTGRESQL_001.txt'
PINNED = {
    SQL: '4c7cd53bc778a518389def1902d21391ed5add55f3a28e8a5a07811dc566c7a7',
    VERIFY: '86e33f10328ec42dad317b9ea0d0fb42f10e96738b2108cc253e7ddc9122ba2e',
    'tools/build_schedule_rev006_regression_001_fix001.py': '30da7a89fcda9933c6f089c5b2f61573b22cc0588a3efbb8b4b6d89c3f11047f',
    'tools/preflight_schedule_rev006_regression_001_fix001.py': 'ae3b82d69e835bc55da8c445e7e4758569a6507ee85dcdb14a1f669db8eeb706',
    'tools/build_schedule_rev006_regression_001.py': 'af24189771f21d391f6665630efebc3e7a9d072eee309d6fdcbfde9171723fa6',
    'tools/preflight_schedule_rev006_regression_001.py': '65a10151838ced7441c747eaa40c1f9048b5202f524bb6be4d2fdf5483e87215',
    'tools/test_rev006_release_integration_001.py': '86e7a23c6e4c1b3749aed80be4f23868662abadc26959f7ae9e93e7cd8eb8533',
}


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def checked(name):
    data = (ROOT / name).read_bytes()
    require(sha256(data).hexdigest() == PINNED[name], 'Hash berbeda: ' + name)
    return data


def candidate_body(raw):
    # Only the exact audited SQL may reach this function in the real runner.
    require(sha256(raw).hexdigest() == PINNED[SQL], 'SQL candidate hash berbeda')
    sql = raw.decode('utf-8').rstrip()
    require(sql.endswith('\nROLLBACK;'), 'SQL tidak memiliki ROLLBACK terakhir')
    return sql.removesuffix('ROLLBACK;')


def snapshot(target, scratch, emit):
    for name in PINNED:
        checked(name)
    import audit_schedule_rev006_release_001 as audit
    import build_schedule_rev006_regression_001_fix001 as builder
    from preflight_schedule_rev006_regression_001 import EXPECTED, APP_HASHES
    import preflight_schedule_legacy_compat_24h_001 as legacy
    baseline, head, hashes = audit.build_snapshot(target, scratch)
    require(baseline == head == BASE and len(hashes) == 20, 'Baseline atau rantai kandidat berbeda')
    actual = {p.relative_to(target).as_posix(): sha256(p.read_bytes()).hexdigest() for p in (target / 'app').rglob('*.py')}
    require(actual == APP_HASHES, 'Inventory app berbeda dari audit REV006')
    diff = builder.build(target, EXPECTED)
    test_name = 'tests/test_rev006_release_integration_001.py'
    test_src = checked('tools/test_rev006_release_integration_001.py')
    newdiff = 'diff --git a/' + test_name + ' b/' + test_name + '\nnew file mode 100644\n' + ''.join(unified_diff([], test_src.decode('utf-8').splitlines(True), fromfile='/dev/null', tofile='b/' + test_name))
    full = diff + newdiff.encode('utf-8')
    require((ROOT / FIX).read_bytes() == full, 'Diff FIX001 yang lulus pytest berbeda atau tidak tersedia')
    patch = scratch / '21-fix001.patch'
    patch.write_bytes(full)
    base = legacy.operational.snapshot.adapter.core.audit.prev.base
    base.apply_one(target, FIX, patch)
    emit('OK 21/21 patch; FIX001 SHA256 ' + sha256(full).hexdigest())
    emit('OK kompilasi ' + str(base.compile_sources(target)) + ' file Python')


def rollback_verification(conn, verify):
    with conn.cursor() as cur:
        cur.execute(verify)
        row = cur.fetchone()
    require(row is not None and len(row) == 14, 'Bentuk verifikasi rollback tidak sesuai')
    require(all(v is True for v in row[:11]), 'Marker rollback tidak sesuai kontrak lama')
    return tuple(row[11:])


def sequence_state(conn):
    return conn.execute("SELECT sequencename,last_value FROM pg_catalog.pg_sequences WHERE schemaname='sirasa' ORDER BY sequencename").fetchall()


def smoke(conn, emit):
    from app.services.scheduling_rules import WIB, END_OF_DAY, ShiftWindow, validate_normal_shift
    from app.services import system_service, scheduling_generator_service as generator
    from app.repositories import (system_repo, scheduling_inputs_repo as inp, master_shift_repo as master,
        admin_repo, schedule_calendar_repo as calendar, scheduling_generator_repo as gen,
        routine_policy_repo as routine, shift_time_edit_repo as edit, staff_replacement_repo as replacement,
        staff_emergency_impact_repo as emergency, admin_monitor_repo as monitor,
        loket_repo as loket, poli_repo as poli, checkout_repo as checkout)
    report = system_service._evaluate_inventory(system_repo.inspect_database(conn, 'sirasa'), 'sirasa')
    require(report.ready, 'Kontrak schema Python belum siap: ' + ','.join(report.missing_tables + report.missing_functions + report.missing_triggers + report.missing_views))
    require(edit.source_ready() and edit.database_ready(conn), 'Gate edit jam belum siap pada kandidat')
    emit('PASS schema contract + source/database gate')
    # Same fixed unused synthetic master as the SQL candidate; no sequence allocation.
    fixture = -900006
    name = '__REV006_ROLLBACK_FIXTURE__'
    conn.execute('INSERT INTO sirasa.shifts(id,name,start_time,end_time,is_active) OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s::time,%s::time,true)', (fixture,name,'23:00','23:30'))
    master.update(conn,fixture,name,time(23),END_OF_DAY,True)
    locked = master.lock_shift(conn,fixture)
    for row in (locked, next(r for r in inp.shifts(conn) if r['id']==fixture), next(r for r in admin_repo.list_records(conn,'shifts') if r['id']==fixture)):
        require(row['start_time']==time(23) and row['end_time']==END_OF_DAY, 'Adapter master gagal membaca 24:00 dari driver asli')
    day = date(2030,1,1)
    row = conn.execute('SELECT start_time,end_time::text,starts_at,ends_at,daily_shift_id FROM sirasa.effective_shift_window_004b3(%s,%s::bigint)', (day,fixture)).fetchone()
    w = ShiftWindow(day,time(23),END_OF_DAY)
    validate_normal_shift(w)
    require(row[0]==w.start_time and row[1]=='24:00:00' and row[2]==w.starts_at and row[3]==w.ends_at and row[4] is None, 'SQL dan Python berbeda pada batas 24:00')
    emit('PASS master repo update/read + actual psycopg 24:00 + helper (synthetic row, rollback only)')
    first,last,n = conn.execute('SELECT min(work_date),max(work_date),count(*) FROM sirasa.daily_shifts').fetchone()
    require(n>0 and (last-first).days<=366, 'Tidak ada snapshot harian atau rentang lebih dari 366 hari; review scope')
    daily,assignments = calendar.read(conn,first,last)
    require(len(daily)==n, 'Calendar reader tidak mengembalikan seluruh snapshot')
    for r in daily:
        validate_normal_shift(ShiftWindow(r['work_date'],r['start_time'],r['end_time']))
    duties,windows = generator.read_neighbor_context(conn,first,last)
    expected = conn.execute("SELECT count(*) FROM sirasa.daily_shifts WHERE status='TERBUKA' AND work_date BETWEEN %s AND %s", (first-timedelta(days=2),last+timedelta(days=2))).fetchone()[0]
    require(len(windows)==expected, 'Jumlah open stored windows berbeda')
    emit(f'PASS calendar + generator neighbor context (daily={len(daily)}, assignments={len(assignments)}, duties={len(duties)}, windows={len(windows)})')
    selections = 0
    for policy in routine.versions(conn):
        for r in routine.selections(conn,policy['id']):
            validate_normal_shift(ShiftWindow(day,r['start_time'],r['end_time']))
            selections+=1
    expected = conn.execute('SELECT count(*) FROM sirasa.routine_service_policy_shifts').fetchone()[0]
    require(selections==expected, 'Jumlah routine selections berbeda')
    emit(f'PASS routine repository (selections={selections})')
    ids = conn.execute("SELECT id FROM sirasa.duty_assignments WHERE status='TERJADWAL' ORDER BY id LIMIT 20").fetchall()
    for (id_,) in ids:
        r = replacement.duty(conn,id_)
        require(r is not None and r['id']==id_, 'Replacement reader tidak menemukan duty')
        validate_normal_shift(ShiftWindow(r['work_date'],r['start_time'],r['end_time']))
    emit(f'PASS replacement reader query (rows={len(ids)}; 0 means no positive row coverage)')
    now = conn.execute("SELECT clock_timestamp() AT TIME ZONE 'Asia/Jakarta'").fetchone()[0]
    monitor_rows = monitor.attendance(conn,now.date())
    emergency_rows = emergency.duties(conn,now)
    emit(f'PASS monitor/emergency queries (rows={len(monitor_rows)}/{len(emergency_rows)})')
    users = conn.execute("SELECT id,role FROM sirasa.users WHERE is_active AND role IN ('LOKET','POLI') ORDER BY id LIMIT 20").fetchall()
    duty_count = checkout_count = 0
    for uid,role in users:
        rows = (loket if role=='LOKET' else poli).list_duties(conn,uid)
        duty_count+=len(rows)
        checkout_count+=len(checkout.open_duties(conn,uid,role))
    emit(f'PASS Loket/Poli/checkout read queries (users={len(users)}, duties={duty_count}, open={checkout_count}; 0 means no positive row coverage)')
    emit('NOT TESTED: positive ticket issue, real queue mutation, actual CLI login, Holiday')


def integration(body, verify, emit):
    import psycopg
    from psycopg.pq import TransactionStatus
    from dotenv import dotenv_values
    from app.config import load_settings
    require((ROOT / '.env').is_file(), '.env lokal tidak ditemukan; tidak memakai default koneksi')
    env = {k:v for k,v in dotenv_values(ROOT / '.env').items() if v is not None}
    env.update(os.environ)
    settings = load_settings(env)
    require(settings.db_name=='sirasa_db' and settings.db_schema=='sirasa', 'Target harus sirasa_db/sirasa')
    params = settings.connection_params()
    params['application_name']='sirasa-rev006-rollback-test'
    # autocommit only for independent before/after SELECT. Candidate owns explicit BEGIN.
    conn = psycopg.connect(**params,autocommit=True)
    try:
        require(conn.execute('SELECT current_database()').fetchone()[0]=='sirasa_db','DB aktual berbeda')
        before=rollback_verification(conn,verify)
        sequences=sequence_state(conn)
        emit(f'BEFORE master/daily/routine={before}')
        notices=[]
        def notice(diagnostic):
            msg=diagnostic.message_primary or ''
            if msg.startswith(('REV006','SCHEDULE-DB-REV006-001')):
                notices.append(msg)
                emit('NOTICE: '+msg)
        conn.add_notice_handler(notice)
        try:
            # ClientCursor sends the pinned multi-statement SQL with its original BEGIN.
            # Only the final ROLLBACK is deferred to the mandatory finally block.
            with psycopg.ClientCursor(conn) as cur:
                cur.execute(body)
                while cur.nextset():
                    pass
            require(conn.info.transaction_status==TransactionStatus.INTRANS,'SQL transaction not active')
            require(any('SQL CANDIDATE PASS' in s for s in notices),'SQL candidate did not report PASS')
            require(conn.execute("SELECT to_regprocedure('sirasa.effective_shift_window_004b3(date,bigint)') IS NOT NULL").fetchone()[0] is True,'Helper not installed inside transaction')
            smoke(conn,emit)
            require(conn.info.transaction_status==TransactionStatus.INTRANS,'Transaction no longer active')
        finally:
            # Even when a query fails, do not commit. Disconnect is a second safeguard.
            conn.execute('ROLLBACK')
            require(conn.info.transaction_status==TransactionStatus.IDLE,'ROLLBACK status not idle')
            emit('ROLLBACK executed')
            after=rollback_verification(conn,verify)
            require(after==before,'Jumlah data scheduling berubah')
            require(sequence_state(conn)==sequences,'Sequence berubah; review manual, jangan reset')
            emit(f'PASS rollback 11/11; master/daily/routine={after}; visible sequence values unchanged')
    finally:
        conn.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rollback-only',action='store_true',help='Confirm backup and all SIRASA clients/worker stopped')
    args=parser.parse_args()
    if not args.rollback_only:
        print('Backup dahulu, tutup semua aplikasi/worker/Query Tool lain, lalu gunakan --rollback-only. Tidak ada koneksi dibuat.')
        return 2
    if REPORT.exists():
        print('Pindahkan laporan lama; tidak ditimpa.')
        return 2
    with REPORT.open('x',encoding='utf-8',newline='\n') as report:
        def emit(msg):
            print(msg,flush=True)
            report.write(msg+'\n');report.flush()
        try:
            emit('REV006 POSTGRESQL BRIDGE 001 / ROLLBACK ONLY')
            body=candidate_body(checked(SQL))
            verify=checked(VERIFY).decode('utf-8')
            with tempfile.TemporaryDirectory(prefix='sirasa_rev006_pg_') as tmp:
                scratch=Path(tmp);target=scratch/'source';target.mkdir()
                snapshot(target,scratch,emit)
                require(not any(n=='app' or n.startswith('app.') for n in sys.modules),'Active app module already imported')
                sys.path.insert(0,str(target))
                # Avoid importing application code from the active root.
                integration(body,verify,emit)
            emit('REV006 POSTGRESQL BRIDGE PASS — NOT A RELEASE PASS')
            return 0
        except Exception as exc:
            # No repr of settings, connection or raw rows. SQLSTATE is useful for DB failures.
            emit(f'BLOCKED: {type(exc).__name__}; SQLSTATE={getattr(exc,"sqlstate",None)}')
            if isinstance(exc,(RuntimeError,FileNotFoundError,ImportError)):
                emit(str(exc)[:500])
            elif getattr(exc,'diag',None) is not None:
                emit((exc.diag.message_primary or 'SQL error')[:500])
            for frame in traceback.extract_tb(exc.__traceback__):
                emit(f'  {Path(frame.filename).name}:{frame.lineno} in {frame.name}')
            emit('NOT A RELEASE PASS. If connection/rollback verification failed, verify rollback separately.')
            return 1
        finally:
            print('OUTPUT '+REPORT.name,flush=True)


if __name__=='__main__':
    raise SystemExit(main())
