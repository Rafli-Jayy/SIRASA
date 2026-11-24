"""Test offline rules only; no DB, UI, seed, network, or code mutation."""
import unittest
from datetime import date, datetime, time

from app.services.staff_availability_rules_02a import (
    AvailabilityRuleError, ScheduledDuty, UnavailablePeriod,
    TERSEDIA, TIDAK_TERSEDIA, unavailable_for_dates,
    unavailable_for_shift, status_for_slot, eligible_candidates,
    published_assignments_needing_review,
)


def at(h, m=0, d=30):
    return datetime(2026, 11, d, h, m)


class StaffAvailabilityRules02ATests(unittest.TestCase):
    def test_no_exception_means_eligible_not_checked_in(self):
        self.assertEqual(status_for_slot(1, at(7), at(12), []), TERSEDIA)

    def test_unavailable_same_shift(self):
        e = unavailable_for_shift(1, date(2026, 11, 30), time(7), time(12))
        self.assertEqual(status_for_slot(1, at(7), at(12), [e]), TIDAK_TERSEDIA)

    def test_unavailable_partial_shift_excludes_whole_shift(self):
        e = UnavailablePeriod(1, at(9), at(10))
        self.assertEqual(status_for_slot(1, at(7), at(12), [e]), TIDAK_TERSEDIA)

    def test_other_staff_not_affected(self):
        e = UnavailablePeriod(1, at(7), at(12))
        self.assertEqual(status_for_slot(2, at(7), at(12), [e]), TERSEDIA)

    def test_right_boundary_touch_is_not_overlap(self):
        e = UnavailablePeriod(1, at(7), at(12))
        self.assertEqual(status_for_slot(1, at(12), at(16), [e]), TERSEDIA)

    def test_left_boundary_touch_is_not_overlap(self):
        e = UnavailablePeriod(1, at(12), at(16))
        self.assertEqual(status_for_slot(1, at(7), at(12), [e]), TERSEDIA)

    def test_full_day_is_inclusive(self):
        e = unavailable_for_dates(1, date(2026, 11, 30), date(2026, 12, 1))
        self.assertEqual(status_for_slot(1, at(7), at(12), [e]), TIDAK_TERSEDIA)
        self.assertEqual(status_for_slot(1, datetime(2026,12,1,7), datetime(2026,12,1,12), [e]), TIDAK_TERSEDIA)
        self.assertEqual(status_for_slot(1, datetime(2026,12,2,7), datetime(2026,12,2,12), [e]), TERSEDIA)

    def test_generator_exceptions_work_in_filter(self):
        e = UnavailablePeriod(2, at(7), at(12))
        self.assertEqual(eligible_candidates((n for n in [1,2,3]), at(7), at(12), (x for x in [e])), (1,3))

    def test_duplicate_candidate_rejected(self):
        with self.assertRaises(AvailabilityRuleError):
            eligible_candidates([1,1], at(7), at(12), [])

    def test_bad_staff_ids_rejected(self):
        for v in (0, -1, True, "2"):
            with self.subTest(v=v), self.assertRaises(AvailabilityRuleError):
                UnavailablePeriod(v, at(7), at(12))

    def test_invalid_period_rejected(self):
        with self.assertRaises(AvailabilityRuleError):
            UnavailablePeriod(1, at(12), at(12))
        with self.assertRaises(AvailabilityRuleError):
            UnavailablePeriod(1, at(12), at(7))

    def test_aware_datetime_rejected(self):
        from datetime import timezone
        with self.assertRaises(AvailabilityRuleError):
            UnavailablePeriod(1, at(7).replace(tzinfo=timezone.utc), at(12))

    def test_cross_day_shift_rejected(self):
        with self.assertRaises(AvailabilityRuleError):
            unavailable_for_shift(1, date(2026,11,30), time(21), time(6))

    def test_published_assignment_flagged_without_mutation(self):
        duty = ScheduledDuty(100, 1, at(7), at(12))
        e = UnavailablePeriod(1, at(9), at(10))
        flagged = published_assignments_needing_review([duty], [e])
        self.assertEqual(flagged, (100,))
        self.assertEqual(duty.status, "TERJADWAL")

    def test_cancelled_and_replaced_not_flagged(self):
        duties = [ScheduledDuty(100,1,at(7),at(12),"DIBATALKAN"),
                  ScheduledDuty(101,1,at(7),at(12),"DIGANTIKAN")]
        e = UnavailablePeriod(1, at(9), at(10))
        self.assertEqual(published_assignments_needing_review(duties, [e]), ())

    def test_other_day_duty_not_flagged(self):
        duty = ScheduledDuty(100, 1, at(7), at(12))
        e = UnavailablePeriod(1, datetime(2026,12,1,7), datetime(2026,12,1,12))
        self.assertEqual(published_assignments_needing_review([duty], [e]), ())

    def test_duplicate_published_assignment_rejected(self):
        d = ScheduledDuty(100, 1, at(7), at(12))
        with self.assertRaises(AvailabilityRuleError):
            published_assignments_needing_review([d,d], [])

    def test_invalid_record_rejected(self):
        with self.assertRaises(AvailabilityRuleError):
            status_for_slot(1, at(7), at(12), [None])


if __name__ == "__main__":
    unittest.main()
