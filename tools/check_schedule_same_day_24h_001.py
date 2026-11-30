"""Focused pure-rule tests for REV-006; no app launch or DB connection."""
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
import sys
import unittest


def run(source):
    sys.path.insert(0, str(Path(source).resolve()))
    from app.services import scheduling_rules as r
    from app.services import operational_shift_window as o
    day = date(2026, 11, 30)
    eod = r.END_OF_DAY
    def window(start, end, d=day):
        return r.ShiftWindow(d, start, end)

    class Checks(unittest.TestCase):
        def test_midnight_end(self):
            w = window(time(23), eod)
            self.assertEqual(w.ends_at, datetime(2026,12,1,0,tzinfo=r.WIB))
            self.assertEqual(w.work_date, day)
            self.assertEqual(w.duration, timedelta(hours=1))
            r.validate_normal_shift(w)

        def test_midnight_start(self):
            r.validate_normal_shift(window(time(0), time(5)))

        def test_overnight_rejected(self):
            with self.assertRaises(r.SchedulingRuleError): window(time(23), time(1))
            with self.assertRaises(r.SchedulingRuleError): window(time(23), time(0))

        def test_equal_rejected(self):
            with self.assertRaises(r.SchedulingRuleError): window(time(8), time(8))

        def test_midnight_start_marker_rejected(self):
            with self.assertRaises(r.SchedulingRuleError): window(eod, time(6))
            with self.assertRaises(r.SchedulingRuleError): r.parse_shift_clock('24:00')

        def test_parse_end_forms(self):
            for v in ('24:00','24:00:00','24:00:00.000000'):
                with self.subTest(v=v): self.assertEqual(r.parse_shift_clock(v,end=True),eod)

        def test_reject_bad_clock(self):
            for v in ('24:01','24:00:01','24:00:00.000001','24:30','25:00','23:60','8:00','07:00+07:00','07:00Z'):
                with self.subTest(v=v), self.assertRaises(r.SchedulingRuleError): r.parse_shift_clock(v,end=True)

        def test_exact_sql_text_roundtrip(self):
            for v in (time(0),time(23,59,59,999999),eod):
                with self.subTest(v=v): self.assertEqual(r.parse_shift_clock(r.shift_clock_sql(v,end=True),end=True),v)
            self.assertEqual(r.shift_clock_sql(eod,end=True),'24:00:00')
            self.assertEqual(r.shift_clock_sql(time(0)),'00:00:00')

        def test_format_and_sort(self):
            self.assertEqual(r.format_shift_clock(eod,end=True),'24:00')
            self.assertEqual(r.format_shift_clock(time(0)),'00:00')
            self.assertGreater(r.shift_clock_key(eod,end=True),r.shift_clock_key(time.max,end=True))

        def test_naive_local_required(self):
            with self.assertRaises(r.SchedulingRuleError): window(time(8,tzinfo=timezone.utc),time(10))
            with self.assertRaises(r.SchedulingRuleError): window(time(8),time(10,tzinfo=timezone.utc))

        def test_same_day_gap(self):
            a=window(time(6),time(12))
            with self.assertRaises(r.SchedulingRuleError): r.validate_shift_gap(a,window(time(12,29),time(17)))
            r.validate_shift_gap(a,window(time(12,30),time(17)))

        def test_cross_date_gap(self):
            a=window(time(22),eod)
            for t in (time(0),time(0,29),time(0,29,59,999999)):
                with self.subTest(t=t),self.assertRaises(r.SchedulingRuleError): r.validate_shift_gap(a,window(t,time(6),day+timedelta(days=1)))
            r.validate_shift_gap(window(time(0,30),time(6),day+timedelta(days=1)),a)

        def test_sunday_monday_gap(self):
            with self.assertRaises(r.SchedulingRuleError): o.validate_weekly_operational_gaps([(7,time(22),eod),(1,time(0,29),time(6))])
            o.validate_weekly_operational_gaps([(7,time(22),eod),(1,time(0,30),time(6))])

        def test_operational_class(self):
            w=o.OperationalShiftWindow(day,time(22),eod)
            self.assertFalse(w.overnight)
            self.assertTrue(w.contains(datetime(2026,11,30,23,59,59,tzinfo=r.WIB)))
            self.assertFalse(w.contains(w.ends_at))
            with self.assertRaises(r.SchedulingRuleError): o.OperationalShiftWindow(day,time(23),time(1))

        def test_default_one_shift(self):
            a=window(time(6),time(12)); b=window(time(12,30),time(17))
            with self.assertRaises(r.SchedulingRuleError): r.validate_staff_assignment(b,[a])
            r.validate_staff_assignment(b,[a],extra_shift_approved=True)

        def test_staff_gap_not_bypassed(self):
            a=window(time(22),eod); b=window(time(0,29),time(6),day+timedelta(days=1))
            with self.assertRaises(r.SchedulingRuleError): r.validate_staff_assignment(b,[a],extra_shift_approved=True)

        def test_cutoff_h3(self):
            w=window(time(0),time(5)); deadline=datetime(2026,11,29,21,tzinfo=r.WIB)
            self.assertEqual(r.normal_change_deadline(new=w),deadline)
            r.validate_normal_change(deadline,new=w)
            with self.assertRaises(r.SchedulingRuleError): r.validate_normal_change(deadline+timedelta(seconds=1),new=w)

        def test_full_day_limit_preserved(self):
            w=window(time(0),eod)
            self.assertEqual(w.duration,timedelta(days=1))
            with self.assertRaises(r.SchedulingRuleError): r.validate_normal_shift(w)
            with self.assertRaises(r.SchedulingRuleError): o.validate_weekly_operational_gaps([(1,time(0),eod)])

        def test_date_max(self):
            with self.assertRaises(r.SchedulingRuleError): window(time(23),eod,date.max)

        def test_generator_filter(self):
            w=window(time(18),eod)
            now=datetime(2026,11,30,12,tzinfo=r.WIB)
            self.assertEqual(r.eligible_generation_windows(now,day,[w]),(w,))
            self.assertEqual(r.eligible_generation_windows(now,day,[w],holidays=[day]),())

    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Checks))
    return 0 if result.wasSuccessful() else 1

if __name__ == '__main__':
    if len(sys.argv)!=2: raise SystemExit('Usage: check_schedule_same_day_24h_001.py <snapshot>')
    raise SystemExit(run(sys.argv[1]))
