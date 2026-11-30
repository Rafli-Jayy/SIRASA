"""Deterministic compatibility/regression diff; no application or DB execution."""
from pathlib import Path
from hashlib import sha256
from difflib import unified_diff


def one(s,a,b):
    if s.count(a)!=1:
        raise ValueError(f'Expected exactly one anchor: {a[:100]!r}; got {s.count(a)}')
    return s.replace(a,b)


def transform(path,s):
    if path=='app/services/admin_service.py':
        s=one(s,'from ..repositories import admin_repo','from ..repositories import admin_repo\nfrom .scheduling_rules import ShiftWindow, parse_shift_clock, validate_normal_shift')
        return one(s,'''    start, end = _time(starts, "Jam mulai"), _time(ends, "Jam selesai")
    if start >= end:
        raise AdminValidationError("Jam selesai harus lebih besar dari jam mulai.")''','''    try:
        start = parse_shift_clock(str(starts))
        end = parse_shift_clock(str(ends), end=True)
        validate_normal_shift(ShiftWindow(date(2000, 1, 1), start, end))
    except ValueError as exc:
        raise AdminValidationError(str(exc)) from exc''')
    if path=='app/repositories/admin_repo.py':
        s=one(s,'from ..realtime import publish_change','from ..realtime import publish_change\nfrom ..services.scheduling_rules import shift_clock_sql')
        s=one(s,'''"shift": """INSERT INTO sirasa.shifts (name, start_time, end_time)
               VALUES (%s, %s, %s) RETURNING id"""''','''"shift": """INSERT INTO sirasa.shifts (name, start_time, end_time)
               VALUES (%s, %s::time, %s::time) RETURNING id"""''')
        return one(s,'    return _one_id(connection, _INSERT_MASTER[kind], values)','''    if kind == "shift":
        name, start, end = values
        values = (name, shift_clock_sql(start), shift_clock_sql(end, end=True))
    return _one_id(connection, _INSERT_MASTER[kind], values)''')
    if path=='app/ui/admin_preview.py':
        s=one(s,'from ..services.admin_monitor_service import summarize_attendance','from ..services.admin_monitor_service import summarize_attendance\nfrom ..services.scheduling_rules import parse_shift_clock')
        return one(s,"start_time=time.fromisoformat(str(shift['start_time'])),end_time=time.fromisoformat(str(shift['end_time']))","start_time=parse_shift_clock(str(shift['start_time'])),end_time=parse_shift_clock(str(shift['end_time']), end=True)")
    if path=='app/services/schema_contract.py':
        s=one(s,'    "exam_transfers", "activity_logs", "voice_settings", "voice_test_requests",','''    "exam_transfers", "activity_logs", "voice_settings", "voice_test_requests",
    # Actual scheduling dependencies audited on REV-006 (not Holiday).
    "daily_shifts", "scheduling_periods", "doctor_clinic_eligibility",
    "operational_day_overrides", "operational_weekly_demands",
    "routine_service_policies", "routine_service_policy_shifts", "staff_unavailability",''')
        s=one(s,'    "issue_counter_ticket",  # tiket baru dari Loket','''    "issue_counter_ticket",  # tiket baru dari Loket
    "effective_shift_window_004b3", "schedule_week_gap_rev006",
    "guard_daily_shift_01g2a", "require_loket_ticket_024h",''')
        return one(s,'    "no_edit_activity_log",','    "no_edit_activity_log",\n    "require_loket_ticket_024h",')
    if path=='tests/test_scheduling_rules_01a.py':
        s=one(s,'''def test_legacy_outside_normal_range_rejected(start, end):
    with pytest.raises(rules.SchedulingRuleError):
        rules.validate_normal_shift(shift(start, end))''','''def test_rev006_outside_old_normal_range_accepted(start, end):
    rules.validate_normal_shift(shift(start, end))''')
        s=one(s,'''    rules.validate_normal_shift(shift(7, 21, end_min=30))
    with pytest.raises(rules.SchedulingRuleError):
        rules.validate_normal_shift(shift(7, 21, end_min=31))''','''    rules.validate_normal_shift(shift(7, 21, end_min=30))
    rules.validate_normal_shift(rules.ShiftWindow(DAY, time(18), rules.END_OF_DAY))
    with pytest.raises(rules.SchedulingRuleError):
        rules.validate_normal_shift(rules.ShiftWindow(DAY, time(0), rules.END_OF_DAY))''')
        return one(s,'[shift(0, 23, day=DAY + timedelta(days=1))]','[rules.ShiftWindow(DAY + timedelta(days=1), time(0), rules.END_OF_DAY)]')
    if path=='tests/test_operational_shift_window_004b2.py':
        s=one(s,'from app.services.scheduling_rules import WIB, SchedulingRuleError','from app.services.scheduling_rules import WIB, SchedulingRuleError, END_OF_DAY')
        s=one(s,'(time(22), time(6), 8, True), (time(22), time(0), 2, True),','(time(22), END_OF_DAY, 2, False), (time(23), END_OF_DAY, 1, False),')
        s=one(s,'(NEXT if night else DAY)','(NEXT if end == END_OF_DAY else DAY)')
        s=one(s,"(DAY, time(0), time(0)), (DAY, time(7), time(7)),","(DAY, time(0), time(0)), (DAY, time(7), time(7)),\n    (DAY, time(22), time(6)), (DAY, time(22), time(0)),")
        s=one(s,'''    (DAY,21,59,False), (DAY,22,0,True), (NEXT,0,0,True),
    (NEXT,5,59,True), (NEXT,6,0,False),''','''    (DAY,21,59,False), (DAY,22,0,True), (DAY,23,59,True),
    (NEXT,0,0,False), (NEXT,0,1,False),''')
        s=one(s,'def test_overnight_membership(day,hour,minute,inside):\n    assert Window(DAY,time(22),time(6))','def test_midnight_exclusive_membership(day,hour,minute,inside):\n    assert Window(DAY,time(22),END_OF_DAY)')
        s=one(s,'Window(date(2026,12,31),time(23),time(6))','Window(date(2026,12,31),time(23),END_OF_DAY)')
        s=one(s,'assert w.contains(datetime(2026,12,31,20,tzinfo=timezone.utc))','assert w.contains(datetime(2026,12,31,16,30,tzinfo=timezone.utc))\n    assert not w.contains(datetime(2026,12,31,17,tzinfo=timezone.utc))')
        s=one(s,"[(time(5),False),(time(6),False),(time(6,29),False),(time(6,30),True)]","[(time(0),False),(time(0,1),False),(time(0,29),False),(time(0,30),True)]")
        s=one(s,'a,b=Window(DAY,time(22),time(6)),Window(NEXT,start,time(12))','a,b=Window(DAY,time(22),END_OF_DAY),Window(NEXT,start,time(12))')
        s=one(s,'validate_operational_staff(Window(NEXT,time(5),time(12)), [Window(DAY,time(22),time(6))],extra_shift_approved=True)','validate_operational_staff(Window(NEXT,time(0,29),time(12)), [Window(DAY,time(22),END_OF_DAY)],extra_shift_approved=True)')
        s=one(s,'a,b=Window(DAY,time(5),time(10)),Window(DAY,time(22),time(6))','a,b=Window(DAY,time(5),time(10)),Window(DAY,time(22),END_OF_DAY)')
        s=one(s,'Window(NEXT,time(6,30),time(12)),[b]','Window(NEXT,time(0,30),time(12)),[b]')
        s=one(s,'old=Window(DAY,time(22),time(6)); new=Window(DAY,time(21),time(5))','old=Window(DAY,time(22),END_OF_DAY); new=Window(DAY,time(21),END_OF_DAY)')
        s=one(s,'[(time(5),False),(time(6),False),(time(6,30),True)]','[(time(0),False),(time(0,29),False),(time(0,30),True)]')
        s=one(s,'rows=[(7,time(22),time(6)),(1,start,time(12))]','rows=[(7,time(22),END_OF_DAY),(1,start,time(12))]')
        return s.replace('(0,time(22),time(6))','(0,time(22),END_OF_DAY)').replace('(1,time(22),time(6))','(1,time(22),END_OF_DAY)')
    if path=='tests/test_daily_shift_identity_01g2b.py':
        s=one(s,'from app.services.scheduling_rules import ShiftWindow, SchedulingRuleError','from app.services.scheduling_rules import ShiftWindow, SchedulingRuleError, parse_shift_clock')
        s=one(s,'ShiftWindow(day, time.fromisoformat(start), time.fromisoformat(end))','ShiftWindow(day, parse_shift_clock(start), parse_shift_clock(end, end=True))')
        return one(s,"    with pytest.raises(SchedulingRuleError): row(start='06:00')", "    assert row(start='06:00').window.start_time == time(6)\n    assert row(start='18:00',end='24:00').window.end_time == '24:00'\n    with pytest.raises(SchedulingRuleError): row(start='23:00',end='01:00')\n    with pytest.raises(SchedulingRuleError): row(start='00:00',end='24:00')")
    if path=='tests/test_shift_change_004b1.py':
        s=one(s,'''@pytest.mark.parametrize('start,end',[(time(6),time(21)),(time(18),time(22)),(time(17,30),time(21))])
def test_invalid_or_noop(start,end):
    assert not svc.evaluate(**data(start=start,end=end)).valid''','''@pytest.mark.parametrize('start,end',[(time(6),time(21)),(time(18),time(22)),(time(18),'24:00')])
def test_rev006_wider_hours_valid(start,end):
    assert svc.evaluate(**data(start=start,end=end,now=datetime.combine(DAY,time(2),WIB))).valid


def test_noop_and_overnight():
    assert not svc.evaluate(**data(start=time(17,30),end=time(21))).valid
    with pytest.raises(ValueError):
        svc.evaluate(**data(start=time(23),end=time(1)))''')
        return one(s,'SimpleNamespace(on=lambda d:[shift()])','SimpleNamespace(shifts=(shift(),))')
    if path=='tests/test_shift_time_edit_001.py':
        s=one(s,"'UPDATE sirasa.daily_shifts SET start_time=%s,end_time=%s'","'UPDATE sirasa.daily_shifts SET start_time=%s::time,end_time=%s::time'")
        return one(s,'assert cur.args==(i.new.start_time,i.new.end_time,i.daily_id,i.day,i.shift_id,i.old.start_time,i.old.end_time,i.index)','assert cur.args==(i.new.start_time.isoformat(),i.new.end_time.isoformat(),i.daily_id,i.day,i.shift_id,i.old.start_time.isoformat(),i.old.end_time.isoformat(),i.index)')
    raise ValueError(path)


def build(target,expected):
    out=[]
    for path,digest in expected.items():
        old=(target/path).read_bytes()
        if sha256(old).hexdigest()!=digest: raise ValueError(f'Hash drift: {path}')
        a=old.decode('utf-8'); b=transform(path,a)
        if a==b:raise ValueError(f'No change: {path}')
        compile(b,path,'exec')
        out.append(f'diff --git a/{path} b/{path}\n'+''.join(unified_diff(a.splitlines(True),b.splitlines(True),fromfile='a/'+path,tofile='b/'+path)))
    return ''.join(out).encode('utf-8')
