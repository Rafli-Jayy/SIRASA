"""SIRASA 02A: pure planning rules for staff unavailability (NO DB/side effects).

All naive datetimes are local wall times in Asia/Jakarta, matching SIRASA's
same-day shifts. This is an explicit preview contract; persistence/concurrency
and integration with existing scheduling modules belong to later steps.

Absence of an exception means eligible for *consideration*, not checked in,
assigned, or fit to perform a live transaction.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Iterable

TERSEDIA = "TERSEDIA"
TIDAK_TERSEDIA = "TIDAK_TERSEDIA"


class AvailabilityRuleError(ValueError):
    """Invalid availability-planning data. Safe to display to ADMIN."""


def _positive_id(value: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise AvailabilityRuleError(f"{name} harus berupa ID bulat positif.")
    return value


def _local_datetime(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is not None:
        raise AvailabilityRuleError(f"{name} harus datetime lokal WIB tanpa timezone.")
    return value


def _period(starts_at: datetime, ends_at: datetime) -> None:
    _local_datetime(starts_at, "Waktu mulai")
    _local_datetime(ends_at, "Waktu selesai")
    if starts_at >= ends_at:
        raise AvailabilityRuleError("Waktu selesai harus setelah waktu mulai.")


@dataclass(frozen=True)
class UnavailablePeriod:
    """A declared exception: staff is not available in [start, end)."""

    staff_id: int
    starts_at: datetime
    ends_at: datetime

    def __post_init__(self) -> None:
        _positive_id(self.staff_id, "Petugas")
        _period(self.starts_at, self.ends_at)


@dataclass(frozen=True)
class ScheduledDuty:
    """Read-only projection of a published assignment, never a DB update."""

    assignment_id: int
    staff_id: int
    starts_at: datetime
    ends_at: datetime
    status: str = "TERJADWAL"

    def __post_init__(self) -> None:
        _positive_id(self.assignment_id, "Penugasan")
        _positive_id(self.staff_id, "Petugas")
        _period(self.starts_at, self.ends_at)
        if self.status not in ("TERJADWAL", "DIGANTIKAN", "DIBATALKAN"):
            raise AvailabilityRuleError("Status penugasan tidak dikenal.")


def unavailable_for_dates(staff_id: int, first: date, last: date) -> UnavailablePeriod:
    """Inclusive date interval; e.g., Monday to Wednesday means 3 full days."""
    if not isinstance(first, date) or isinstance(first, datetime) or not isinstance(last, date) or isinstance(last, datetime):
        raise AvailabilityRuleError("Tanggal awal/akhir harus date.")
    if first > last:
        raise AvailabilityRuleError("Tanggal akhir tidak boleh mendahului tanggal awal.")
    # Inclusive end can exceed date.max; fail explicitly instead of overflowing.
    try:
        end_exclusive = last + timedelta(days=1)
    except OverflowError as exc:
        raise AvailabilityRuleError("Tanggal akhir di luar rentang yang didukung.") from exc
    return UnavailablePeriod(staff_id, datetime.combine(first, time.min),
                             datetime.combine(end_exclusive, time.min))


def unavailable_for_shift(staff_id: int, day: date,
                          shift_start: time, shift_end: time) -> UnavailablePeriod:
    """A full SIRASA same-day shift (not a claim of attendance or absence)."""
    if not isinstance(day, date) or isinstance(day, datetime):
        raise AvailabilityRuleError("Tanggal shift harus date.")
    for value in (shift_start, shift_end):
        if not isinstance(value, time) or value.tzinfo is not None:
            raise AvailabilityRuleError("Jam shift harus time lokal WIB tanpa timezone.")
    if shift_start >= shift_end:
        raise AvailabilityRuleError("Shift lintas tanggal belum didukung SIRASA.")
    return UnavailablePeriod(staff_id, datetime.combine(day, shift_start),
                             datetime.combine(day, shift_end))


def _overlaps(a_start: datetime, a_end: datetime,
              b_start: datetime, b_end: datetime) -> bool:
    """Half-open interval: a boundary touch is NOT an overlap."""
    return a_start < b_end and b_start < a_end


def status_for_slot(staff_id: int, starts_at: datetime, ends_at: datetime,
                    exceptions: Iterable[UnavailablePeriod]) -> str:
    """Any partial overlap is conservatively unavailable for the *whole* slot."""
    _positive_id(staff_id, "Petugas")
    _period(starts_at, ends_at)
    for entry in exceptions:
        if not isinstance(entry, UnavailablePeriod):
            raise AvailabilityRuleError("Catatan ketersediaan tidak valid.")
        if entry.staff_id == staff_id and _overlaps(
                starts_at, ends_at, entry.starts_at, entry.ends_at):
            return TIDAK_TERSEDIA
    return TERSEDIA


def eligible_candidates(staff_ids: Iterable[int], starts_at: datetime,
                        ends_at: datetime,
                        exceptions: Iterable[UnavailablePeriod]) -> tuple[int, ...]:
    """Filter availability only; role, duties, rest and check-in are separate."""
    _period(starts_at, ends_at)
    records = tuple(exceptions)  # Safe if caller supplied a generator.
    result: list[int] = []
    seen: set[int] = set()
    for staff_id in staff_ids:
        _positive_id(staff_id, "Petugas")
        if staff_id in seen:
            raise AvailabilityRuleError("Kandidat petugas duplikat.")
        seen.add(staff_id)
        if status_for_slot(staff_id, starts_at, ends_at, records) == TERSEDIA:
            result.append(staff_id)
    return tuple(result)


def published_assignments_needing_review(
        assignments: Iterable[ScheduledDuty],
        exceptions: Iterable[UnavailablePeriod]) -> tuple[int, ...]:
    """Read-only list of affected published IDs. Never cancels/reassigns."""
    records = tuple(exceptions)
    flagged: list[int] = []
    seen: set[int] = set()
    for duty in assignments:
        if not isinstance(duty, ScheduledDuty):
            raise AvailabilityRuleError("Data penugasan tidak valid.")
        if duty.assignment_id in seen:
            raise AvailabilityRuleError("ID penugasan duplikat.")
        seen.add(duty.assignment_id)
        if duty.status == "TERJADWAL" and status_for_slot(
                duty.staff_id, duty.starts_at, duty.ends_at, records) == TIDAK_TERSEDIA:
            flagged.append(duty.assignment_id)
    return tuple(flagged)
