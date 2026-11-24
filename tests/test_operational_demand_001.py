"""Unit test murni Tahap 01A; tidak membutuhkan PostgreSQL."""
import unittest
from dataclasses import replace
from datetime import date, timedelta

from app.services.operational_demand_service import (
    OperationalDemandError, WeeklyDemand, build_demand_preview, inspect_coverage,
)

MON = date(2026, 11, 30)


def sample(**overrides):
    return replace(WeeklyDemand(weekday=1, role="LOKET", shift_id=1, location_id=1,
                                needed=1, valid_from=MON), **overrides)


class OperationalDemandTests(unittest.TestCase):
    def test_only_requested_day_and_facility(self):
        plan = build_demand_preview([sample()], MON, MON + timedelta(days=6))
        self.assertEqual(len(plan.slots), 1)
        self.assertEqual(plan.slots[0].location_id, 1)
        self.assertEqual(plan.total_positions, 1)

    def test_each_week_repeats_only_when_valid(self):
        plan = build_demand_preview([sample()], MON, MON + timedelta(days=14))
        self.assertEqual([x.day for x in plan.slots],
                         [MON, MON + timedelta(days=7), MON + timedelta(days=14)])

    def test_date_range_respected(self):
        plan = build_demand_preview([sample(valid_until=MON)], MON, MON + timedelta(days=14))
        self.assertEqual(len(plan.slots), 1)

    def test_disabled_pattern_not_expanded(self):
        self.assertEqual(build_demand_preview([sample(enabled=False)], MON, MON).slots, ())

    def test_multiple_poli_staff_allowed(self):
        plan = build_demand_preview([sample(role="POLI", needed=3)], MON, MON)
        self.assertEqual(plan.total_positions, 3)

    def test_multiple_loket_or_doctor_rejected(self):
        for role in ("LOKET", "DOKTER"):
            with self.subTest(role=role), self.assertRaises(OperationalDemandError):
                build_demand_preview([sample(role=role, needed=2)], MON, MON)

    def test_invalid_weekday_and_id(self):
        for bad in (sample(weekday=8), sample(shift_id=True), sample(location_id=0)):
            with self.subTest(bad=bad), self.assertRaises(OperationalDemandError):
                build_demand_preview([bad], MON, MON)

    def test_invalid_period(self):
        with self.assertRaises(OperationalDemandError):
            build_demand_preview([sample()], MON + timedelta(days=1), MON)
        with self.assertRaises(OperationalDemandError):
            build_demand_preview([], MON, MON + timedelta(days=31))

    def test_duplicate_slot_rejected(self):
        with self.assertRaises(OperationalDemandError):
            build_demand_preview([sample(), sample()], MON, MON)

    def test_disjoint_valid_period_not_duplicate(self):
        plan = build_demand_preview(
            [sample(valid_until=MON), sample(valid_from=MON + timedelta(days=7))],
            MON, MON + timedelta(days=7),
        )
        self.assertEqual(len(plan.slots), 2)

    def test_coverage_ignores_cancelled_and_other_locations(self):
        p = build_demand_preview([sample()], MON, MON)
        rows = [
            {"work_date": MON, "duty_type": "LOKET", "shift_id": 1,
             "counter_id": 1, "user_id": 1, "status": "TERJADWAL"},
            {"work_date": MON, "duty_type": "LOKET", "shift_id": 1,
             "counter_id": 1, "user_id": 2, "status": "DIBATALKAN"},
            {"work_date": MON, "duty_type": "LOKET", "shift_id": 1,
             "counter_id": 2, "user_id": 3, "status": "TERJADWAL"},
        ]
        (coverage,) = inspect_coverage(p, rows)
        self.assertEqual(coverage.scheduled, 1)
        self.assertEqual(coverage.missing, 0)

    def test_unfilled_slot_not_fabricated(self):
        p = build_demand_preview([sample(role="POLI", needed=2)], MON, MON)
        (coverage,) = inspect_coverage(p, ())
        self.assertEqual(coverage.scheduled, 0)
        self.assertEqual(coverage.missing, 2)

    def test_deterministic_order(self):
        needs = [sample(role="DOKTER"), sample(role="LOKET", location_id=2), sample()]
        self.assertEqual(build_demand_preview(needs, MON, MON),
                         build_demand_preview(reversed(needs), MON, MON))


if __name__ == "__main__":
    unittest.main()
