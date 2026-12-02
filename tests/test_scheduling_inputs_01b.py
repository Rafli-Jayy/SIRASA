from datetime import date, datetime, time
from types import SimpleNamespace

import pytest

from app.repositories import scheduling_inputs_repo as repo
from app.services import scheduling_inputs_service as service
from app.session import UserSession
from app.utils.permissions import AccessDenied

MON = date(2026, 11, 30)
SUN = date(2026, 12, 6)
ADMIN = UserSession(1, 'test', 'Test Admin', 'ADMIN')


def demand(**changes):
    row = dict(id=1, weekday=1, duty_type='LOKET', shift_id=1,
               counter_id=1, clinic_id=None, room_id=None, needed=1,
               valid_from=MON, valid_until=None)
    row.update(changes)
    return row


def override(**changes):
    row = demand(id=20, needed=0)
    for key in ('weekday', 'valid_from', 'valid_until'):
        del row[key]
    row.update(service_date=MON, change_note='Test')
    row.update(changes)
    return row


def period(start=(7, 0), end=(12, 0), staff_id=10):
    return dict(id=1, staff_user_id=staff_id,
                starts_at=datetime.combine(MON, time(*start)),
                ends_at=datetime.combine(MON, time(*end)))


def inputs(**changes):
    base = dict(weekly=[demand()], overrides=[],
                shifts=[dict(id=1, name='Pagi', start_time=time(7), end_time=time(12), is_active=True)],
                locations=[dict(duty_type='LOKET', id=1, name='Loket 1', is_active=True)],
                staff=[dict(id=10, role='LOKET'), dict(id=11, role='LOKET'), dict(id=12, role='POLI')],
                periods=[])
    base.update(changes)
    return base


def build(day=MON, **changes):
    return service.build_week_inputs(day, **inputs(**changes))


def test_week_expansion_and_role_filter():
    result = build(date(2026, 12, 2), weekly=[demand(), demand(id=2, weekday=7)])
    assert (result.begin, result.end) == (MON, SUN)
    assert [s.day for s in result.slots] == [MON, SUN]
    assert result.slots[0].role_available_ids == (10, 11)
    assert result.slots[0].state == 'KEBUTUHAN'


def test_inclusive_validity():
    assert len(build(weekly=[demand(valid_until=MON)]).slots) == 1
    assert not build(weekly=[demand(valid_from=date(2026, 12, 1))]).slots
    assert not build(weekly=[demand(valid_until=date(2026, 11, 29))]).slots


def test_override_zero_replaces_weekly():
    slot, = build(overrides=[override()]).slots
    assert (slot.needed, slot.source, slot.source_id, slot.state) == (0, 'OVERRIDE', 20, 'TUTUP')
    assert slot.role_available_ids == ()


def test_override_can_add_without_weekly():
    slot, = build(weekly=[], overrides=[override(needed=1)]).slots
    assert (slot.source, slot.needed, slot.state) == ('OVERRIDE', 1, 'KEBUTUHAN')


def test_override_only_exact_key():
    other = demand(id=2, weekday=2)
    result = build(weekly=[demand(), other], overrides=[override()])
    assert [s.state for s in result.slots] == ['TUTUP', 'KEBUTUHAN']


def test_override_outside_week_ignored():
    slot, = build(overrides=[override(service_date=date(2026, 11, 29))]).slots
    assert slot.source == 'MINGGUAN'


def test_empty_configuration_not_auto_generated():
    assert build(weekly=[]).slots == ()


@pytest.mark.parametrize('start,end', [((7, 0), (12, 0)), ((6, 0), (7, 1)), ((11, 59), (13, 0))])
def test_overlapping_period_excludes_staff(start, end):
    slot, = build(periods=[period(start, end)]).slots
    assert slot.role_available_ids == (11,)


@pytest.mark.parametrize('start,end', [((6, 0), (7, 0)), ((12, 0), (13, 0))])
def test_adjacent_period_does_not_exclude(start, end):
    slot, = build(periods=[period(start, end)]).slots
    assert slot.role_available_ids == (10, 11)


def test_shortage_blocked():
    slot, = build(periods=[period(staff_id=10), period(staff_id=11)]).slots
    assert slot.state == 'TERBLOKIR' and slot.role_available_ids == ()
    assert 'kurang' in slot.blockers[0]


def test_legacy_shift_not_silently_dropped():
    slot, = build(shifts=[dict(id=1, name='Harian', start_time=time(0), end_time=time(23, 59), is_active=True)]).slots
    assert slot.state == 'KEBUTUHAN'
    assert slot.window.start_time == time(0)
    assert slot.window.end_time == time(23,59)
    # A full 24-hour duty remains invalid, even though midnight is supported.
    full, = build(shifts=[dict(id=1,name='Harian',start_time=time(0),end_time='24:00',is_active=True)]).slots
    assert full.state == 'TERBLOKIR' and full.blockers


@pytest.mark.parametrize('changes', [dict(shifts=[]), dict(locations=[]),
    dict(shifts=[dict(id=1, name='Pagi', start_time=time(7), end_time=time(12), is_active=False)]),
    dict(locations=[dict(duty_type='LOKET', id=1, name='Loket 1', is_active=False)])])
def test_missing_or_inactive_master_blocked(changes):
    slot, = build(**changes).slots
    assert slot.state == 'TERBLOKIR' and slot.role_available_ids == ()


@pytest.mark.parametrize('row', [demand(needed=0), demand(needed=2), demand(weekday=0), demand(clinic_id=1), demand(duty_type='ADMIN')])
def test_invalid_demand_fails_closed(row):
    with pytest.raises(service.SchedulingInputError):
        build(weekly=[row])


def test_duplicate_weekly_fails_closed():
    with pytest.raises(service.SchedulingInputError, match='bertumpang'):
        build(weekly=[demand(), demand(id=2)])


def test_duplicate_override_fails_closed():
    with pytest.raises(service.SchedulingInputError, match='ganda'):
        build(overrides=[override(), override(id=21)])


def test_poli_max_three_and_independent_role_pool():
    slot, = build(weekly=[demand(duty_type='POLI', counter_id=None, clinic_id=1, needed=3)],
                  locations=[dict(duty_type='POLI', id=1, name='Umum', is_active=True)],
                  staff=[dict(id=i, role='POLI') for i in (2, 3, 4)]).slots
    assert slot.state == 'KEBUTUHAN' and slot.role_available_ids == (2, 3, 4)


def test_doctor_pool_not_specialty_match():
    slot, = build(weekly=[demand(duty_type='DOKTER', counter_id=None, room_id=1)],
                  locations=[dict(duty_type='DOKTER', id=1, name='Ruang', is_active=True)],
                  staff=[dict(id=40, role='DOKTER'), dict(id=41, role='DOKTER')]).slots
    assert slot.role_available_ids == (40, 41)


def test_non_admin_rejected_before_connection_calls():
    with pytest.raises(AccessDenied):
        service._read_week_on_connection(None, UserSession(2, 'test', 'Test', 'POLI'), MON)
    with pytest.raises(AccessDenied):
        service.read_week(UserSession(2, 'test', 'Test', 'POLI'), MON)


def test_inactive_admin_rejected_before_data(monkeypatch):
    calls = []
    monkeypatch.setattr(repo, 'begin_read_only', lambda conn: calls.append('begin'))
    monkeypatch.setattr(repo, 'account_status', lambda conn, user_id: ('ADMIN', False))
    with pytest.raises(AccessDenied):
        service._read_week_on_connection(object(), ADMIN, MON)
    assert calls == ['begin']


def test_service_uses_single_snapshot(monkeypatch):
    data = inputs()
    conn = object()
    calls = []
    def record(name, result):
        def fn(c, *args):
            assert c is conn
            calls.append((name, args))
            return result
        return fn
    for name, result in [('begin_read_only', None), ('account_status', ('ADMIN', True)),
                         ('weekly_demands', data['weekly']), ('day_overrides', data['overrides']),
                         ('shifts', data['shifts']), ('locations', data['locations']),
                         ('active_staff', data['staff']), ('unavailability', data['periods'])]:
        monkeypatch.setattr(repo, name, record(name, result))
    monkeypatch.setattr(service.holiday_repo,'dates',record('holidays',()))
    result = service._read_week_on_connection(conn, ADMIN, MON)
    assert result.slots[0].state == 'KEBUTUHAN'
    assert calls[0] == ('begin_read_only', ())
    assert calls[1] == ('account_status', (1,))
    assert calls[2] == ('weekly_demands', (MON, SUN))
    assert calls[-2] == ('unavailability', (datetime(2026, 11, 30), datetime(2026, 12, 8)))
    assert calls[-1] == ('holidays',(MON,SUN))


class Cursor:
    def __init__(self, calls):
        self.calls = calls
        self.description = [SimpleNamespace(name='id')]
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def execute(self, sql, params=()):
        self.calls.append((' '.join(sql.split()), params))
        self.description = [SimpleNamespace(name='id')]
        if 'end_time::text' in sql: self.description.append(SimpleNamespace(name='end_time'))
    def fetchall(self): return [(1,'12:00:00')] if len(self.description)==2 else [(1,)]
    def fetchone(self): return ('ADMIN', True)


class Conn:
    def __init__(self): self.calls = []
    def cursor(self): return Cursor(self.calls)


def test_repository_read_only_queries_and_parameters():
    conn = Conn()
    repo.begin_read_only(conn)
    assert repo.account_status(conn, 1) == ('ADMIN', True)
    assert repo.weekly_demands(conn, MON, SUN) == [{'id': 1}]
    repo.day_overrides(conn, MON, SUN)
    repo.shifts(conn)
    repo.locations(conn)
    repo.active_staff(conn)
    start, end = datetime(2026, 11, 30), datetime(2026, 12, 7)
    repo.unavailability(conn, start, end)
    assert conn.calls[0][0] == 'SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY'
    assert all(sql.startswith('SELECT ') for sql, _ in conn.calls[1:])
    assert conn.calls[1][1] == (1,)
    assert conn.calls[2][1] == (SUN, MON)
    assert conn.calls[3][1] == (MON, SUN)
    assert 'r.is_active AND c.is_active' in conn.calls[5][0]
    assert 'WHERE revoked_at IS NULL AND starts_at < %s AND ends_at > %s' in conn.calls[-1][0]
    assert conn.calls[-1][1] == (end, start)
