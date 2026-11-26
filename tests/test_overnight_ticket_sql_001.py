"""Static package checks only. These do not execute PostgreSQL."""
from pathlib import Path
import re

SQL = (Path(__file__).resolve().parents[1] / 'sql/diagnostics/test_overnight_ticket_001_rollback.sql').read_text()
ISSUER = SQL.split('AS $issuer$\n', 1)[1].split('\n$issuer$;', 1)[0]


def test_rollback_only():
    assert "current_database() <> 'sirasa_24h_test'" in SQL
    assert SQL.rstrip().endswith('ROLLBACK;')
    assert not re.search(r'^\s*COMMIT\s*;', SQL, re.M | re.I)


def test_preflight_checks_original_function():
    assert 'md5(btrim(regexp_replace(prosrc' in SQL
    assert "to_regprocedure('sirasa.issue_counter_ticket(character varying,bigint,bigint)')" in SQL
    assert SQL.index('$guard$;') < SQL.index('ALTER TABLE sirasa.shifts')


def test_date_from_authorized_assignment():
    assert 'SELECT da.work_date INTO v_service_date' in ISSUER
    assert 'VALUES (v_service_date,1)' in ISSUER
    assert 'VALUES (v_service_date,v_number,p_category,p_attendance_id,NULL,p_counter_id)' in ISSUER
    assert 'v_today' not in ISSUER


def test_real_interval_and_snapshot():
    assert 'effective_shift_window_004b3(da.work_date,da.shift_id)' in ISSUER
    assert 'sh.starts_at <= v_now AND v_now < sh.ends_at' in ISSUER
    assert "sh.daily_shift_id IS NULL OR sh.daily_status='TERBUKA'" in ISSUER


def test_permission_checks_preserved():
    for token in ("da.duty_type='LOKET'", "da.status='TERJADWAL'", "u.role='LOKET'", 'u.is_active', 'c.is_active', 'sh.is_active', 'a.checked_out_at IS NULL', "a.availability='AKTIF'", 'a.checked_in_at <= v_now', 'da.counter_id=p_counter_id'):
        assert token in ISSUER


def test_sequence_update_and_single_ticket_insert():
    assert 'ON CONFLICT (service_date) DO UPDATE' in ISSUER
    assert 'last_number=sirasa.daily_ticket_sequences.last_number+1' in ISSUER
    assert ISSUER.count('INSERT INTO sirasa.tickets(') == 1


def test_no_clock_override_in_candidate():
    assert ISSUER.count('v_now := clock_timestamp();') == 1
    assert 'p_test_now' not in ISSUER
    assert 'CREATE FUNCTION pg_temp.qa_issue_ticket' in SQL
    assert "body := replace(body,'v_now := clock_timestamp();','v_now := p_test_now;')" in SQL


def test_locks_and_no_early_success():
    assert 'LOCK TABLE sirasa.shifts, sirasa.daily_shifts IN SHARE MODE NOWAIT' in ISSUER
    assert 'FOR UPDATE OF a,da NOWAIT' in ISSUER
    assert ISSUER.index('IF NOT FOUND') < ISSUER.index('INSERT INTO sirasa.daily_ticket_sequences')


def test_fixture_asserts_actual_sequence_and_trigger():
    for token in ("TIMESTAMPTZ '2100-01-01 00:00+07'", "TIMESTAMPTZ '2100-01-01 06:00+07'", 't.daily_number<>3', 't.service_date<>d+1 OR t.daily_number<>1', 'JOIN sirasa.queue_entries qe', "qe.stage='LOKET')<>4", 'UPDATE sirasa.shifts SET start_time'):
        assert token in SQL
