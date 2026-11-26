"""Static package checks; these tests are not an execution of PostgreSQL."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
MIG = (ROOT/'sql/migrations/20261126_effective_shift_reader_004b3.sql').read_text()
ROLLBACK = (ROOT/'sql/rollback/rollback_effective_shift_reader_004b3.sql').read_text()
PATCH = (ROOT/'patches/UI_FLOW_004B3_READERS.patch').read_text()
VERIFY = (ROOT/'sql/diagnostics/verify_effective_shift_reader_004b3.sql').read_text()


def test_migration_no_constraint_or_row_rewrites():
    assert MIG.startswith('-- 004B3:') and MIG.rstrip().endswith('COMMIT;')
    assert 'ALTER TABLE' not in MIG and 'DROP TABLE' not in MIG
    # The old ticket INSERT remains in the function definition, not migration execution.
    assert 'INSERT INTO sirasa.daily_ticket_sequences' in MIG
    assert 'UPDATE sirasa.daily_shifts' not in MIG


def test_dated_snapshot_and_legacy_fallback():
    assert 'd.shift_id=m.id AND d.work_date=p_work_date' in MIG
    assert 'COALESCE(d.start_time,m.start_time)' in MIG
    assert 'COALESCE(d.end_time,m.end_time)' in MIG
    assert 'LANGUAGE sql STABLE STRICT' in MIG
    assert 'm.is_active,' in MIG


def test_absolute_interval_and_timezone():
    assert "THEN INTERVAL '1 day' ELSE INTERVAL '0 days' END" in MIG
    assert MIG.count("AT TIME ZONE 'Asia/Jakarta'") >= 3


def test_operational_contract_preserved():
    assert 'da.work_date=v_today AND sh.is_active AND c.is_active' in MIG
    assert 'sh.start_time <= v_now::TIME AND v_now::TIME < sh.end_time' in MIG
    assert 'VALUES (v_today,v_number,p_category,p_attendance_id,NULL,p_counter_id)' in MIG
    assert 'FOR UPDATE OF a,da;' in MIG
    assert "a.availability IN ('BELUM_SIAP','SIAP')" in MIG
    assert 'INTO STRICT v_start, v_end' in MIG


def test_guard_and_reversible_functions():
    assert 'IS DISTINCT FROM (s.start_time,s.end_time)' in MIG
    assert 'IS DISTINCT FROM (s.start_time,s.end_time)' in ROLLBACK
    assert MIG.count('md5(btrim(regexp_replace(prosrc') == 2
    assert ROLLBACK.count('md5(btrim(regexp_replace(prosrc') == 2
    assert 'DROP FUNCTION sirasa.effective_shift_window_004b3(date,bigint);' in ROLLBACK
    assert 'JOIN sirasa.shifts sh ON sh.id=da.shift_id' in ROLLBACK


def test_patch_only_reader_joins():
    added = [s[1:] for s in PATCH.splitlines() if s.startswith('+') and not s.startswith('+++')]
    removed = [s[1:] for s in PATCH.splitlines() if s.startswith('-') and not s.startswith('---')]
    assert len(added)==len(removed)==11
    for a,r in zip(added,removed):
        assert 'JOIN LATERAL sirasa.effective_shift_window_004b3(' in a
        assert 'JOIN sirasa.shifts' in r
    assert PATCH.count('diff --git ')==8
    assert 'weekly_schedules ws' not in PATCH


def test_verification_is_read_only():
    assert 'BEGIN READ ONLY;' in VERIFY and VERIFY.rstrip().endswith('ROLLBACK;')
    assert not re.search(r'\b(?:INSERT INTO|UPDATE sirasa|DELETE FROM)\b', VERIFY)
