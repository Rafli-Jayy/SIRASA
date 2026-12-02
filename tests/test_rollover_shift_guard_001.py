"""Contract tests: fake DB and isolated service dependencies; no PostgreSQL."""
from contextlib import contextmanager
from datetime import date
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, Mock
import sys
import pytest

ROOT = Path(__file__).resolve().parents[1]
OLD = date(2026, 12, 2)
TODAY = date(2026, 12, 3)
OLDER = date(2026, 12, 1)


def load_module(monkeypatch, name, relative):
    spec = spec_from_file_location(name, ROOT / relative)
    module = module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def guard(monkeypatch):
    return load_module(monkeypatch, '_rollover_guard_test', 'app/repositories/rollover_shift_guard_repo.py')


@pytest.fixture
def env(monkeypatch, guard):
    prefix = '_isolated_rollover'
    for suffix in ('', '.repositories', '.services', '.utils', '.config', '.db',
                   '.utils.permissions', '.services.admin_service'):
        name = prefix + suffix
        mod = ModuleType(name)
        mod.__path__ = []
        monkeypatch.setitem(sys.modules, name, mod)
    def module(suffix): return sys.modules[prefix + suffix]
    class DBError(Exception): pass
    class ValidationError(Exception): pass
    conn = MagicMock()
    @contextmanager
    def open_connection(settings):
        yield conn
    module('.config').load_settings = Mock()
    module('.db').open_connection = open_connection
    module('.db').PsycopgError = DBError
    module('.utils.permissions').require_role = Mock()
    module('.services.admin_service').AdminValidationError = ValidationError
    module('.services.admin_service')._authorize = Mock()
    repo = Mock()
    repo.today.return_value = TODAY
    repo.dates.return_value = [OLDER, OLD]
    repo.items.return_value = []
    repo.audio.return_value = ()
    module('.repositories').rollover_repo = repo
    module('.repositories').admin_repo = Mock()
    module('.repositories').rollover_shift_guard_repo = guard
    service = load_module(monkeypatch, prefix+'.services.rollover_service', 'app/services/rollover_service.py')
    monkeypatch.setattr(guard, 'protected_dates', Mock(return_value={OLD}))
    monkeypatch.setattr(guard, 'lock_schedule', Mock())
    return SimpleNamespace(service=service, guard=guard, repo=repo, conn=conn,
                           error=ValidationError, db_error=DBError)


def test_empty_dates_no_query(guard):
    conn = MagicMock()
    assert guard.protected_dates(conn, []) == set()
    conn.cursor.assert_not_called()


def test_parameterized_dates_and_deduplication(guard):
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchall.return_value = [(OLD,), (OLD,)]
    assert guard.protected_dates(conn, [OLD, OLD, OLDER]) == {OLD}
    sql, params = cur.execute.call_args.args
    assert params == ([OLD, OLDER], [OLD, OLDER])
    assert sql.count('%s') == 2
    assert '2026-12-02' not in sql


def test_sql_uses_snapshot_and_legacy_fallback(guard):
    sql = guard._PROTECTED
    assert "ds.status='TERBUKA'" in sql
    assert 'ds.id IS NULL' in sql
    assert "da.status='TERJADWAL'" in sql
    assert 'end_time <= start_time' in sql
    # 24:00 is a same-day exclusive end, not an overnight interval.
    assert "INTERVAL '1 day'" not in sql
    assert "start_time = TIME '00:00' AND end_time = TIME '24:00'" in sql
    assert 'work_date + end_time' in sql
    assert "> (statement_timestamp() AT TIME ZONE 'Asia/Jakarta')" in sql


def test_schedule_lock_nowait(guard):
    conn = MagicMock()
    guard.lock_schedule(conn)
    sql = conn.cursor.return_value.__enter__.return_value.execute.call_args.args[0]
    assert 'IN SHARE MODE NOWAIT' in sql
    for table in ('shifts', 'daily_shifts', 'duty_assignments'):
        assert 'sirasa.' + table in sql


def test_list_hides_protected_dates(env):
    assert env.service.dates(object()) == [OLDER]
    env.guard.protected_dates.assert_called_once_with(env.conn, [OLDER, OLD])


def test_preview_protected_date(env):
    with pytest.raises(env.error, match='belum berakhir'):
        env.service.preview(object(), str(OLD))
    env.repo.items.assert_not_called()


def test_preview_ended_date(env):
    assert env.service.preview(object(), str(OLDER)).day == OLDER
    env.repo.items.assert_called_once_with(env.conn, OLDER)


def test_today_not_eligible(env):
    with pytest.raises(env.error, match='sebelum hari ini'):
        env.service.preview(object(), str(TODAY))
    env.guard.protected_dates.assert_not_called()


@pytest.mark.parametrize('registration', [None, 1])
def test_close_rechecks_and_rejects_protected_date(env, registration):
    expected = env.service.Plan(OLD, (), ())
    with pytest.raises(env.error, match='belum berakhir'):
        env.service.close(object(), expected, registration_number=registration)
    env.guard.lock_schedule.assert_called_once_with(env.conn)
    env.repo.lock_for_closure.assert_called_once_with(env.conn)
    env.repo.items.assert_not_called()
    env.repo.close_item.assert_not_called()
    env.repo.skip_audio.assert_not_called()


def test_close_lock_order_and_recheck(env):
    events = []
    env.guard.lock_schedule.side_effect = lambda c: events.append('schedule')
    env.repo.lock_for_closure.side_effect = lambda c: events.append('queue')
    env.guard.protected_dates.side_effect = lambda c, d: events.append('check') or set()
    assert env.service.close(object(), env.service.Plan(OLDER, (), ())) == (0, 0)
    assert events == ['schedule', 'queue', 'check']


def test_stale_preview_still_rejected(env):
    env.repo.audio.return_value = ((1, 'MENUNGGU'),)
    with pytest.raises(env.error, match='Data berubah'):
        env.service.close(object(), env.service.Plan(OLDER, (), ()))
    env.repo.skip_audio.assert_not_called()


def test_guard_db_error_never_allows_close(env):
    env.guard.protected_dates.side_effect = env.db_error('missing daily_shifts')
    with pytest.raises(env.db_error):
        env.service.close(object(), env.service.Plan(OLD, (), ()))
    env.repo.close_item.assert_not_called()


def test_concurrent_schedule_change_rejected(env):
    exc = env.db_error('lock unavailable')
    exc.sqlstate = '55P03'
    env.guard.lock_schedule.side_effect = exc
    with pytest.raises(env.error, match='transaksi'):
        env.service.close(object(), env.service.Plan(OLD, (), ()))
    env.repo.lock_for_closure.assert_not_called()
