from dataclasses import replace
from datetime import date, time
import pytest

from app.services.daily_shift_identity import (
    DailyShift, DailyShiftIdentityError, IndexAllocation,
    plan_initial_indices, plan_appended_indices, rank_open_shifts,
)
from app.services.scheduling_rules import ShiftWindow, SchedulingRuleError, parse_shift_clock

DAY = date(2026, 12, 7)
NEXT = date(2026, 12, 8)


def row(i=1, start='09:30', end='14:30', *, day=DAY, index=None, status='TERBUKA', period=1, master=None):
    return DailyShift(i, period, i if master is None else master,
                      ShiftWindow(day, parse_shift_clock(start), parse_shift_clock(end, end=True)), index, status)


def test_initial_sort_and_reset_per_date():
    assert plan_initial_indices([row(2,'15:00','20:00'), row(3,day=NEXT), row()]) == (
        IndexAllocation(1,1), IndexAllocation(2,2), IndexAllocation(3,1))


def test_initial_includes_closed():
    assert plan_initial_indices([row(1,status='DITUTUP'),row(2,'15:00','20:00')]) == (IndexAllocation(1,1),IndexAllocation(2,2))


def test_initial_staged_matches():
    assert plan_initial_indices([row(index=1),row(2,'15:00','20:00')]) == (IndexAllocation(2,2),)


def test_initial_already_staged():
    assert plan_initial_indices([row(index=1)]) == ()


def test_initial_wrong_staged_rejected():
    with pytest.raises(DailyShiftIdentityError): plan_initial_indices([row(index=2)])


def test_initial_empty():
    assert plan_initial_indices([]) == ()


def test_append_earlier_keeps_index():
    old = [row(index=1),row(2,'15:00','20:00',index=2)]
    assert plan_appended_indices(old,[row(3,'07:00','09:00')]) == (IndexAllocation(3,3),)
    assert [r.shift_index for r in old] == [1,2]


def test_append_uses_max_including_closed_and_holes():
    assert plan_appended_indices([row(index=1),row(2,'15:00','20:00',index=5,status='DITUTUP')],[row(3,'07:00','09:00')]) == (IndexAllocation(3,6),)


def test_append_per_date():
    assert plan_appended_indices([row(index=4)],[row(2,day=NEXT)]) == (IndexAllocation(2,1),)


def test_append_multiple_deterministic():
    assert plan_appended_indices([row(index=1)], [row(3,'15:00','20:00'),row(2,'07:00','09:00')]) == (IndexAllocation(2,2),IndexAllocation(3,3))


def test_append_unindexed_old_rejected():
    with pytest.raises(DailyShiftIdentityError): plan_appended_indices([row()],[row(2,'15:00','20:00')])


def test_append_preindexed_new_rejected():
    with pytest.raises(DailyShiftIdentityError): plan_appended_indices([row(index=1)],[row(2,'15:00','20:00',index=2)])


def test_append_overflow():
    with pytest.raises(DailyShiftIdentityError): plan_appended_indices([row(index=2147483647)],[row(2,'15:00','20:00')])


def test_rank_insertion_and_close():
    result = rank_open_shifts([row(index=1,status='DITUTUP'),row(2,'15:00','20:00',index=2),row(3,'07:00','09:00',index=3)])
    assert [(r.shift.id,r.shift.shift_index,r.operational_rank) for r in result] == [(3,3,1),(1,1,None),(2,2,2)]


def test_rank_resets_each_day():
    assert [r.operational_rank for r in rank_open_shifts([row(index=1),row(2,day=NEXT,index=1)])] == [1,1]


def test_rank_draft_is_preview():
    assert rank_open_shifts([row()])[0].operational_rank == 1


def test_rank_all_closed():
    assert rank_open_shifts([row(index=1,status='DITUTUP')])[0].operational_rank is None


def test_closed_overlap_allowed_by_schema():
    assert len(rank_open_shifts([row(index=1,status='DITUTUP'),row(2,index=2)])) == 2


@pytest.mark.parametrize('rows',[
    [row(),row()],
    [row(),row(2,'15:00','20:00',master=1)],
    [row(index=1,status='DITUTUP'),row(2,'15:00','20:00',index=1)],
    [row(),row(2,day=NEXT,period=2)],
    [row(),row(2,day=date(2026,12,14))],
])
def test_bad_snapshot(rows):
    with pytest.raises(DailyShiftIdentityError): rank_open_shifts(rows)


@pytest.mark.parametrize('start',['14:00','14:30','14:59'])
def test_open_conflict_or_gap(start):
    with pytest.raises(SchedulingRuleError): rank_open_shifts([row(),row(2,start,'20:00')])


def test_exact_gap():
    assert len(rank_open_shifts([row(),row(2,'15:00','20:00')])) == 2


@pytest.mark.parametrize('field,value',[('id',0),('period_id',True),('shift_id',-1),('shift_index',0),('shift_index',True),('shift_index',2147483648),('status','SIAP')])
def test_invalid_identity(field,value):
    with pytest.raises(DailyShiftIdentityError): replace(row(),**{field:value})


def test_invalid_master_window():
    assert row(start='06:00').window.start_time == time(6)
    assert row(start='18:00',end='24:00').window.end_time == '24:00'
    with pytest.raises(SchedulingRuleError): row(start='23:00',end='01:00')
    with pytest.raises(SchedulingRuleError): row(start='00:00',end='24:00')
