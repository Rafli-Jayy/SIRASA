from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from dataclasses import replace
from types import SimpleNamespace
import pytest

from app.services import scheduling_generator_service as svc
from app.services.scheduling_inputs_service import DemandSlot, WeekInputs
from app.services.scheduling_rules import ShiftWindow, WIB, SchedulingRuleError
from app.repositories import scheduling_generator_repo as repo
from app.session import UserSession
from app.utils.permissions import AccessDenied
from tools.preview_scheduling_generator_01c import demo

MON = date(2026, 11, 30)
NOW = datetime(2026, 11, 25, 12, tzinfo=WIB)
ADMIN = UserSession(1, 'admin', 'Admin', 'ADMIN')


def slot(day=MON, role='LOKET', shift=1, loc=1, needed=1, candidates=(2, 3), start=time(7), end=time(12), blockers=()):
    return DemandSlot(day, role, shift, loc, needed, 'MINGGUAN', loc, 'Shift', 'Lokasi',
                      ShiftWindow(day, start, end), blockers, candidates)


def run(*slots, now=NOW, existing=(), holidays=(), mapping=None):
    return svc.build_schedule_preview(WeekInputs(MON, MON+timedelta(days=6), slots, 0, 0, 0),
        now=now, existing=existing, holidays=holidays, doctor_room_eligibility=mapping)


def duty(s, uid, assignment_id=1):
    return svc.ExistingDuty(assignment_id, uid, s.shift_id, s.duty_type, s.location_id, s.window)


def test_demo_fills_and_balances_week():
    p = demo()
    assert len(p.slots) == 10 and all(x.state == 'USULAN' for x in p.slots)
    counts = Counter(uid for x in p.slots for uid in x.proposed_ids)
    assert sorted(counts.values()) == [2, 2, 3, 3]
    assert p == demo()


def test_one_staff_per_day_not_per_shift():
    p = run(slot(candidates=(2,)), slot(shift=2, start=time(12,30), end=time(17), candidates=(2,)))
    assert sorted(x.state for x in p.slots) == ['KURANG', 'USULAN']


def test_matching_not_just_first_candidate():
    p = run(slot(loc=1, candidates=(2,3)), slot(loc=2, candidates=(2,)))
    assert [x.proposed_ids for x in p.slots] == [(3,), (2,)]


def test_augmenting_path_reassigns_when_needed():
    # Equal candidate counts, a free-first greedy algorithm would leave the last position empty.
    choices = {'a': (1,2), 'b': (1,3), 'c': (1,3)}
    assert len(svc._matching(tuple(choices), choices, Counter())) == 3


def test_partial_slot_not_ready():
    a = slot(role='POLI', needed=2, candidates=(2,3))
    b = slot(role='POLI', loc=2, candidates=(2,))
    p = run(a,b)
    assert sum(len(x.proposed_ids) for x in p.slots) == 2
    assert any(x.state == 'KURANG' for x in p.slots)


def test_blocked_input_preserved():
    p, = run(slot(start=time(0), end=time(23,59), blockers=('Shift di luar batas',), candidates=())).slots
    assert p.state == 'TERBLOKIR' and p.reasons == ('Shift di luar batas',)


def test_h3_exact_boundary():
    s = slot()
    assert run(s, now=s.window.starts_at-timedelta(hours=3)).slots[0].state == 'USULAN'
    assert run(s, now=s.window.starts_at-timedelta(hours=3)+timedelta(seconds=1)).slots[0].state == 'LEWAT_H3'


def test_today_and_past_dates():
    p = run(slot(), slot(day=MON+timedelta(days=1)), now=datetime(2026,12,1,4,1,tzinfo=WIB))
    assert [x.state for x in p.slots] == ['LEWAT','LEWAT_H3']


@pytest.mark.parametrize('start', [time(11), time(12), time(12,29)])
def test_gap_invalid_day(start):
    p = run(slot(), slot(shift=2, start=start, end=time(17)))
    assert all(x.state == 'TERBLOKIR' for x in p.slots)


def test_same_shift_multiple_locations_allowed():
    assert all(x.state == 'USULAN' for x in run(slot(), slot(loc=2)).slots)


def test_existing_full_unchanged_even_after_h3():
    s = slot()
    p, = run(s, now=datetime(2026,11,30,8,tzinfo=WIB), existing=[duty(s,2)]).slots
    assert p.state == 'TERPENUHI_EXISTING' and p.existing_ids == (2,) and not p.proposed_ids


def test_existing_not_reused_and_unmatched_not_deleted():
    s = slot()
    e = duty(slot(loc=3),2)
    p = run(s, existing=[e])
    assert p.slots[0].proposed_ids == (3,)
    assert any('di luar kebutuhan' in n for n in p.notes)


def test_existing_partial_fills_remaining():
    s = slot(role='POLI', needed=2)
    p, = run(s, existing=[duty(s,2)]).slots
    assert p.state == 'USULAN' and p.existing_ids == (2,) and p.proposed_ids == (3,)


def test_existing_ineligible_requires_review():
    s = slot(candidates=(3,))
    p, = run(s, existing=[duty(s,2)]).slots
    assert p.state == 'REVIEW' and p.existing_ids == (2,) and not p.proposed_ids


def test_existing_overstaff_requires_review():
    s = slot()
    p, = run(s, existing=[duty(s,2), duty(s,3,2)]).slots
    assert p.state == 'REVIEW'


def test_existing_multiple_duties_blocks_day():
    s = slot()
    e1 = duty(slot(loc=2),2)
    e2 = duty(slot(loc=3,shift=2,start=time(12,30),end=time(17)),2,2)
    assert run(s, existing=[e1,e2]).slots[0].state == 'TERBLOKIR'


def test_legacy_assignment_blocks_day():
    e = duty(slot(start=time(0),end=time(23,59),shift=3,loc=2),2)
    assert run(slot(), existing=[e]).slots[0].state == 'TERBLOKIR'


def test_holiday_and_zero_no_new_duty():
    assert run(slot(), holidays=[MON]).slots[0].state == 'TUTUP'
    assert run(slot(needed=0)).slots[0].state == 'TUTUP'


def test_closed_existing_needs_review():
    s = slot(needed=0)
    assert run(s, existing=[duty(s,2)]).slots[0].state == 'REVIEW'


def test_doctor_fail_closed_no_mapping():
    s = slot(role='DOKTER')
    assert run(s).slots[0].state == 'TERBLOKIR'
    assert not run(s).slots[0].proposed_ids


def test_doctor_mapping_intersects_role_availability():
    s = slot(role='DOKTER')
    assert run(s,mapping={1:[3,4]}).slots[0].proposed_ids == (3,)
    assert run(s,mapping={1:[4]}).slots[0].state == 'KURANG'


def test_rotation_duration_not_count():
    e = duty(slot(day=MON, start=time(7),end=time(9)), 2)
    e2 = duty(slot(day=MON,loc=2),3,2)
    s = slot(day=MON+timedelta(days=1))
    # Both have one duty but staff 2 has fewer planned hours.
    assert run(s,existing=[e,e2]).slots[0].proposed_ids == (2,)


def test_naive_time_and_duplicate_slot_rejected():
    with pytest.raises(SchedulingRuleError): run(slot(), now=datetime(2026,11,25,12))
    with pytest.raises(SchedulingRuleError): run(slot(),slot())


def test_role_rejected_before_connection():
    with pytest.raises(AccessDenied): svc.preview_week(UserSession(2,'x','x','POLI'), MON)


def test_read_uses_same_snapshot(monkeypatch):
    conn = object()
    calls = []
    def inputs(c,s,d):
        assert c is conn and s == ADMIN and d == MON
        calls.append('input')
        return WeekInputs(MON, MON+timedelta(days=6), (slot(),),0,0,0)
    def now(c):
        assert c is conn; calls.append('now'); return NOW.astimezone(timezone.utc)
    def existing(c,b,e):
        assert c is conn and b == MON-timedelta(days=2) and e == MON+timedelta(days=8)
        calls.append('existing'); return []
    monkeypatch.setattr(svc,'_read_week_on_connection',inputs)
    monkeypatch.setattr(repo,'database_now',now)
    monkeypatch.setattr(repo,'existing_assignments',existing)
    def stored(c,b,e):
        assert c is conn and (b,e)==(MON-timedelta(days=2),MON+timedelta(days=8))
        calls.append('stored'); return []
    monkeypatch.setattr(repo,'stored_windows',stored)
    assert svc._preview_on_connection(conn,ADMIN,MON).slots[0].state == 'USULAN'
    assert calls == ['input','now','existing','stored']


def test_repo_parameterized_and_read_only():
    class Cursor:
        description = [SimpleNamespace(name='id'),SimpleNamespace(name='end_time')]
        def __enter__(self): return self
        def __exit__(self,*args): return False
        def execute(self,sql,params=()): calls.append((' '.join(sql.split()),params))
        def fetchone(self): return (NOW,)
        def fetchall(self): return [(1,'12:00:00')]
    class Conn:
        def cursor(self): return Cursor()
    calls = []
    assert repo.database_now(Conn()) == NOW
    assert repo.existing_assignments(Conn(),MON,MON+timedelta(days=6)) == [{'id':1,'end_time':time(12)}]
    assert all(q.startswith('SELECT ') for q,p in calls)
    assert calls[-1][1] == (MON,MON+timedelta(days=6))
    assert "da.status='TERJADWAL'" in calls[-1][0]
