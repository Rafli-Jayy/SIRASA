from datetime import date, datetime, time, timedelta, timezone

import pytest

from app.services.operational_shift_window import (
    OperationalShiftWindow as Window, validate_operational_gap,
    validate_operational_staff, operational_change_deadline,
    validate_operational_change, validate_weekly_operational_gaps,
)
from app.services.scheduling_rules import WIB, SchedulingRuleError, END_OF_DAY

DAY = date(2026, 11, 29)
NEXT = DAY + timedelta(days=1)


@pytest.mark.parametrize('start,end,hours,night', [
    (time(0), time(5), 5, False), (time(1), time(5), 4, False),
    (time(5,30), time(11), 5.5, False), (time(17), time(23,30), 6.5, False),
    (time(22), END_OF_DAY, 2, False), (time(23), END_OF_DAY, 1, False),
    (time(0), time(23,59), 23 + 59/60, False),
])
def test_duration(start, end, hours, night):
    w = Window(DAY, start, end)
    assert w.duration.total_seconds()/3600 == pytest.approx(hours)
    assert w.overnight is night
    assert w.ends_at.date() == (NEXT if end == END_OF_DAY else DAY)


@pytest.mark.parametrize('day,start,end', [
    (DAY, time(0), time(0)), (DAY, time(7), time(7)),
    (DAY, time(22), time(6)), (DAY, time(22), time(0)),
    (DAY, time(7,tzinfo=WIB), time(8)), (DAY, '22:00', time(6)),
    (datetime(2026,11,29), time(22), time(6)),
    (date.max, time(22), time(6)),
])
def test_invalid_window(day,start,end):
    with pytest.raises(SchedulingRuleError):
        Window(day,start,end)


@pytest.mark.parametrize('day,hour,minute,inside', [
    (DAY,21,59,False), (DAY,22,0,True), (DAY,23,59,True),
    (NEXT,0,0,False), (NEXT,0,1,False),
])
def test_midnight_exclusive_membership(day,hour,minute,inside):
    assert Window(DAY,time(22),END_OF_DAY).contains(datetime.combine(day,time(hour,minute),WIB)) is inside


def test_utc_and_year_boundary():
    w=Window(date(2026,12,31),time(23),END_OF_DAY)
    assert w.ends_at.date()==date(2027,1,1)
    assert w.contains(datetime(2026,12,31,16,30,tzinfo=timezone.utc))
    assert not w.contains(datetime(2026,12,31,17,tzinfo=timezone.utc))
    with pytest.raises(SchedulingRuleError):
        w.contains(datetime(2027,1,1,3))


@pytest.mark.parametrize('start,allowed', [(time(0),False),(time(0,1),False),(time(0,29),False),(time(0,30),True)])
def test_cross_day_gap(start,allowed):
    a,b=Window(DAY,time(22),END_OF_DAY),Window(NEXT,start,time(12))
    if allowed:
        validate_operational_gap(a,b); validate_operational_gap(b,a)
    else:
        with pytest.raises(SchedulingRuleError): validate_operational_gap(a,b)


def test_staff_overlap_even_with_approval():
    with pytest.raises(SchedulingRuleError):
        validate_operational_staff(Window(NEXT,time(0,29),time(12)), [Window(DAY,time(22),END_OF_DAY)],extra_shift_approved=True)


def test_staff_same_start_date_needs_approval():
    a,b=Window(DAY,time(5),time(10)),Window(DAY,time(22),END_OF_DAY)
    with pytest.raises(SchedulingRuleError): validate_operational_staff(b,[a])
    validate_operational_staff(b,[a],extra_shift_approved=True)
    validate_operational_staff(Window(NEXT,time(0,30),time(12)),[b])


def test_cutoff_previous_day_and_exact_boundary():
    w=Window(NEXT,time(1),time(6))
    cutoff=datetime.combine(DAY,time(22),WIB)
    assert operational_change_deadline(new=w)==cutoff
    validate_operational_change(cutoff,new=w)
    with pytest.raises(SchedulingRuleError): validate_operational_change(cutoff+timedelta(seconds=1),new=w)


def test_cutoff_earlier_start_on_edit():
    old=Window(DAY,time(22),END_OF_DAY); new=Window(DAY,time(21),END_OF_DAY)
    assert operational_change_deadline(old=old,new=new)==datetime.combine(DAY,time(18),WIB)
    with pytest.raises(SchedulingRuleError): operational_change_deadline()


@pytest.mark.parametrize('start,allowed',[(time(0),False),(time(0,29),False),(time(0,30),True)])
def test_sunday_to_monday_pattern(start,allowed):
    rows=[(7,time(22),END_OF_DAY),(1,start,time(12))]
    if allowed: validate_weekly_operational_gaps(rows)
    else:
        with pytest.raises(SchedulingRuleError): validate_weekly_operational_gaps(rows)


def test_week_pattern_duplicate_and_bad_day():
    with pytest.raises(SchedulingRuleError): validate_weekly_operational_gaps([(0,time(22),END_OF_DAY)])
    with pytest.raises(SchedulingRuleError): validate_weekly_operational_gaps([(1,time(22),END_OF_DAY)]*2)
    validate_weekly_operational_gaps([(1,time(22),END_OF_DAY)])
    validate_weekly_operational_gaps([])
