"""FIX001: isolate prior Holiday smoke fixtures; resume candidate 25 PostgreSQL only."""
from __future__ import annotations
import argparse
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import sys
import tempfile
import traceback
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
RUNNER = 'tools/preflight_batch_capacity_loket_001.py'
RUNNER_SHA = '9d71d275ac989cbaa9707f303a731a6335a7e5f403a03dbf70e5e5853abdc5a1'
CANDIDATE_SHA = '6be169e80b24091b750f09750926240ce9a722f359a9fc52a3e8f1bf53ee459c'
TEMP_NAMES = ('daily_shifts', 'duty_assignments', 'operational_day_overrides', 'clinic_sessions', 'tickets')


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def digest(data):
    return sha256(data).hexdigest()


def clear_holiday_temp_fixtures(conn, emit):
    # Candidate 22 creates these with ON COMMIT DROP, but batch 25 proceeds
    # within the same transaction. pg_temp implicitly precedes sirasa even
    # inside validate_attendance() SET search_path TO sirasa, public.
    # Strictly require session-local temp objects, never drop real tables.
    for name in TEMP_NAMES:
        row = conn.execute('''SELECT c.relpersistence, c.relnamespace=pg_my_temp_schema()
            FROM pg_catalog.pg_class c WHERE c.oid=to_regclass(%s)''', ('pg_temp.'+name,)).fetchone()
        require(row == ('t', True), 'Expected session temp fixture not found: '+name)
    for name in TEMP_NAMES:
        # All identifiers are fixed constants above; no external input.
        conn.execute('DROP TABLE pg_temp.'+name)
    for name in TEMP_NAMES:
        row = conn.execute('SELECT to_regclass(%s) IS NULL, to_regclass(%s) IS NOT NULL', ('pg_temp.'+name, 'sirasa.'+name)).fetchone()
        require(row == (True, True), 'Temp fixture cleanup or original table check failed: '+name)
    emit('PASS FIX001: 5 Holiday temp fixtures removed; 5 original sirasa tables still present')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rollback-only', action='store_true', required=True,
                        help='Confirm backup and all clients/voice workers stopped')
    parser.parse_args()
    report = ROOT / ('BATCH_CAPACITY_LOKET_001_FIX001_REPORT_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.txt')
    with report.open('x', encoding='utf-8', newline='\n') as f:
        def emit(message):
            print(message, flush=True)
            f.write(message+'\n'); f.flush()
        try:
            emit('BATCH CAPACITY FIX001 / POSTGRESQL ROLLBACK ONLY')
            require(digest((ROOT/RUNNER).read_bytes()) == RUNNER_SHA, 'Original batch runner differs; stop')
            import preflight_batch_capacity_loket_001 as batch
            for path in batch.PIN:
                batch.checked(path)
            candidate = ROOT/batch.PATCH
            require(digest(candidate.read_bytes()) == CANDIDATE_SHA, 'Candidate 25 differs from reported offline PASS')
            import preflight_schedule_holiday_replan_rev006_001 as r
            import preflight_schedule_holiday_cutoff_rev006_001 as c
            import preflight_schedule_holiday_rev006_001 as h
            original_smoke = h.smoke
            def isolated_smoke(conn, log):
                original_smoke(conn, log)
                clear_holiday_temp_fixtures(conn, log)
            with tempfile.TemporaryDirectory(prefix='sirasa_capacity25_fix001_') as tmp:
                scratch = Path(tmp); target = scratch/'source'; target.mkdir()
                bridge,d22,d23,d24,data = batch.snapshot(r,c,h,target,scratch,emit)
                require(digest(data) == CANDIDATE_SHA and candidate.read_bytes() == data,
                        'Reconstructed candidate differs from tested candidate 25')
                emit('OFFLINE NOT RERUN: candidate hash matches user report (416 passed); source compilation rechecked')
                require(not any(n=='app' or n.startswith('app.') for n in sys.modules), 'Active app already imported')
                sys.path.insert(0,str(target))
                # All original SQL and rollback verification preserved.
                with patch.object(h, 'smoke', isolated_smoke):
                    batch.postgres(r,c,h,bridge,d22,d23,d24,data,emit)
                emit('BATCH CAPACITY FIX001 POSTGRESQL PARTIAL CANDIDATE PASS — NOT A RELEASE PASS')
            return 0
        except Exception as exc:
            emit(f'BLOCKED: {type(exc).__name__}; SQLSTATE={getattr(exc,"sqlstate",None)}')
            if isinstance(exc,(RuntimeError,ValueError,FileNotFoundError,ImportError)):
                emit(str(exc)[:500])
            elif getattr(exc,'diag',None) is not None:
                emit((exc.diag.message_primary or 'SQL error')[:500])
            for frame in traceback.extract_tb(exc.__traceback__):
                emit(f'  {Path(frame.filename).name}:{frame.lineno} in {frame.name}')
            emit('NOT A RELEASE PASS; halt if rollback verification failed.')
            return 1
        finally:
            print('OUTPUT '+report.name,flush=True)


if __name__=='__main__':
    raise SystemExit(main())
