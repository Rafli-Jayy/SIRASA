"""Offline scenario preview; uses no DB, .env, or patient data."""
from datetime import date, time, datetime
from app.services.staff_availability_rules_02a import (
    unavailable_for_shift, eligible_candidates,
    ScheduledDuty, published_assignments_needing_review,
)


def main():
    day = date(2026, 11, 30)
    unavailable = [unavailable_for_shift(2, day, time(7), time(12))]
    start, end = datetime(2026, 11, 30, 7), datetime(2026, 11, 30, 12)
    print("PREVIEW SAJA — belum terhubung database/UI")
    print("Kandidat sebelum pengecualian: [1, 2, 3]")
    print("Kandidat tersedia:", eligible_candidates([1, 2, 3], start, end, unavailable))
    duties = [ScheduledDuty(9001, 2, start, end, "TERJADWAL")]
    print("ID penugasan perlu ditinjau:", published_assignments_needing_review(duties, unavailable))
    print("Jadwal, kehadiran, dan data PostgreSQL tidak diubah.")


if __name__ == "__main__":
    main()
