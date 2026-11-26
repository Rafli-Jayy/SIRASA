from datetime import date, datetime, time, timedelta, timezone

import pytest

from app.services import scheduling_rules as rules

DAY = date(2026, 12, 10)


def shift(start=7, end=12, *, day=DAY, start_min=0, end_min=0):
    return rules.ShiftWindow(day, time(start, start_min), time(end, end_min))


def at(hour, minute=0, *, day=DAY):
    return datetime.combine(day, time(hour, minute), rules.WIB)


@pytest.mark.parametrize("start,end", [(0, 23), (6, 12), (17, 22)])
def test_rev006_outside_old_normal_range_accepted(start, end):
    rules.validate_normal_shift(shift(start, end))


def test_normal_boundary():
    rules.validate_normal_shift(shift(7, 21, end_min=30))
    rules.validate_normal_shift(rules.ShiftWindow(DAY, time(18), rules.END_OF_DAY))
    with pytest.raises(rules.SchedulingRuleError):
        rules.validate_normal_shift(rules.ShiftWindow(DAY, time(0), rules.END_OF_DAY))


@pytest.mark.parametrize("start,end", [(12, 12), (22, 7)])
def test_nonpositive_or_overnight_shift(start, end):
    with pytest.raises(rules.SchedulingRuleError):
        shift(start, end)


def test_gap_exact_and_reversed_order():
    second = shift(12, 17, start_min=30)
    rules.validate_shift_gap(second, shift())
    assert shift().duration == timedelta(hours=5)


@pytest.mark.parametrize("hour,minute", [(11, 59), (12, 0), (12, 29)])
def test_overlap_or_short_gap(hour, minute):
    with pytest.raises(rules.SchedulingRuleError):
        rules.validate_shift_gap(shift(), shift(hour, 17, start_min=minute))


def test_extra_shift_requires_approval():
    second = shift(12, 17, start_min=30)
    rules.validate_staff_assignment(shift(), [])
    with pytest.raises(rules.SchedulingRuleError):
        rules.validate_staff_assignment(second, [shift()])
    rules.validate_staff_assignment(second, [shift()], extra_shift_approved=True)


def test_approval_does_not_bypass_conflict():
    with pytest.raises(rules.SchedulingRuleError):
        rules.validate_staff_assignment(shift(11, 17), [shift()], extra_shift_approved=True)


def test_other_day_not_counted_as_extra_shift():
    rules.validate_staff_assignment(shift(), [shift(day=DAY - timedelta(days=1))])


def test_h3_at_boundary():
    cutoff = at(4)
    assert rules.normal_change_deadline(new=shift()) == cutoff
    rules.validate_normal_change(cutoff, new=shift())
    with pytest.raises(rules.SchedulingRuleError):
        rules.validate_normal_change(cutoff + timedelta(microseconds=1), new=shift())


def test_h3_edit_uses_earliest_old_new_and_close_old():
    early, late = shift(), shift(17, 21)
    cutoff = rules.normal_change_deadline(new=early)
    assert rules.normal_change_deadline(old=late, new=early) == cutoff
    assert rules.normal_change_deadline(old=early, new=late) == cutoff
    assert rules.normal_change_deadline(old=early) == cutoff
    with pytest.raises(rules.SchedulingRuleError):
        rules.validate_normal_change(at(8), old=early, new=late)


def test_utc_normalized_and_naive_rejected():
    cutoff = rules.normal_change_deadline(new=shift())
    rules.validate_normal_change(cutoff.astimezone(timezone.utc), new=shift())
    with pytest.raises(rules.SchedulingRuleError):
        rules.validate_normal_change(cutoff.replace(tzinfo=None), new=shift())


def test_normal_leave_calendar_day_not_24_hours():
    rules.validate_normal_leave(at(23, 59, day=DAY - timedelta(days=1)), DAY)
    with pytest.raises(rules.SchedulingRuleError):
        rules.validate_normal_leave(at(0), DAY)


def test_week_bounds_cross_year():
    assert rules.week_bounds(date(2027, 1, 1)) == (date(2026, 12, 28), date(2027, 1, 3))


def test_partial_week_generation_no_retroactive_no_holiday():
    monday, sunday = rules.week_bounds(DAY)
    windows = [shift(day=monday + timedelta(days=i)) for i in range(7)]
    late_today = shift(17, 21, end_min=30)
    windows.append(late_today)
    result = rules.eligible_generation_windows(at(9), DAY, reversed(windows),
                                                 holidays=[sunday])
    assert result == (late_today, shift(day=DAY + timedelta(days=1)),
                      shift(day=DAY + timedelta(days=2)))


def test_partial_generation_rejects_invalid_master_not_silent_shift():
    with pytest.raises(rules.SchedulingRuleError):
        rules.eligible_generation_windows(at(9), DAY, [rules.ShiftWindow(DAY + timedelta(days=1), time(0), rules.END_OF_DAY)])


def test_h3_reminder_only_when_next_not_ready():
    _, sunday = rules.week_bounds(DAY)
    assert not rules.next_period_reminder_due(at(8, day=sunday-timedelta(days=4)), sunday, next_period_ready=False)
    assert rules.next_period_reminder_due(at(8, day=sunday-timedelta(days=3)), sunday, next_period_ready=False)
    assert not rules.next_period_reminder_due(at(8, day=sunday), sunday, next_period_ready=True)
    assert not rules.next_period_reminder_due(at(8, day=sunday+timedelta(days=1)), sunday, next_period_ready=False)


def test_holiday_earlier_opening_than_index_one():
    index_one, earliest = shift(12, 17), shift()
    assert rules.holiday_deadline(index_one, earliest) == at(6)
    rules.validate_holiday_cutoff(at(6), index_one, earliest)
    with pytest.raises(rules.SchedulingRuleError):
        rules.validate_holiday_cutoff(at(6, 1), index_one, earliest)


def test_holiday_reference_dates_must_match():
    with pytest.raises(rules.SchedulingRuleError):
        rules.holiday_deadline(shift(), shift(day=DAY+timedelta(days=1)))
