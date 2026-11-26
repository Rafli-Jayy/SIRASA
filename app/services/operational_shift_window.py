"""24-hour interval primitives for the upcoming operational integration.

This module does not change the existing scheduler, authorize actions, or
write data. Dates anchor the start of a shift; the end can be on the next day.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Iterable

from .scheduling_rules import EDIT_LEAD, MIN_GAP, WIB, SchedulingRuleError


def _local_now(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise SchedulingRuleError('Waktu acuan wajib memiliki timezone.')
    return value.astimezone(WIB)


@dataclass(frozen=True)
class OperationalShiftWindow:
    work_date: date
    start_time: time
    end_time: time

    def __post_init__(self) -> None:
        if type(self.work_date) is not date:
            raise SchedulingRuleError('Tanggal tugas harus berupa date.')
        if any(not isinstance(t, time) or t.tzinfo is not None
               for t in (self.start_time, self.end_time)):
            raise SchedulingRuleError('Jam harus berupa time lokal tanpa timezone.')
        if self.start_time == self.end_time:
            raise SchedulingRuleError('Jam mulai dan selesai tidak boleh sama.')
        if self.overnight and self.work_date == date.max:
            raise SchedulingRuleError('Tanggal selesai berada di luar rentang kalender.')

    @property
    def overnight(self) -> bool:
        return self.end_time < self.start_time

    @property
    def starts_at(self) -> datetime:
        return datetime.combine(self.work_date, self.start_time, WIB)

    @property
    def ends_at(self) -> datetime:
        end_date = self.work_date + timedelta(days=int(self.overnight))
        return datetime.combine(end_date, self.end_time, WIB)

    @property
    def duration(self) -> timedelta:
        return self.ends_at - self.starts_at

    def contains(self, now: datetime) -> bool:
        return self.starts_at <= _local_now(now) < self.ends_at


def validate_operational_gap(first: OperationalShiftWindow,
                             second: OperationalShiftWindow) -> None:
    """Compare real intervals, even if their start dates are different."""
    earlier, later = sorted((first, second), key=lambda s: s.starts_at)
    if later.starts_at < earlier.ends_at:
        raise SchedulingRuleError('Shift tidak boleh bertumpang tindih, termasuk lintas hari.')
    if later.starts_at - earlier.ends_at < MIN_GAP:
        raise SchedulingRuleError('Jeda antarshift minimal 30 menit.')


def validate_operational_staff(candidate: OperationalShiftWindow,
                               existing: Iterable[OperationalShiftWindow], *,
                               extra_shift_approved: bool = False) -> None:
    """Existing must contain active assignments for the same staff, except target."""
    others = tuple(existing)
    for shift in others:
        validate_operational_gap(candidate, shift)
    if any(s.work_date == candidate.work_date for s in others) and extra_shift_approved is not True:
        raise SchedulingRuleError('Shift tambahan memerlukan persetujuan Admin.')


def operational_change_deadline(*, old: OperationalShiftWindow | None = None,
                                new: OperationalShiftWindow | None = None) -> datetime:
    windows = tuple(s for s in (old, new) if s is not None)
    if not windows:
        raise SchedulingRuleError('Shift lama atau usulan wajib tersedia.')
    return min(s.starts_at for s in windows) - EDIT_LEAD


def validate_operational_change(now: datetime, *, old: OperationalShiftWindow | None = None,
                                new: OperationalShiftWindow | None = None) -> None:
    deadline = operational_change_deadline(old=old, new=new)
    if _local_now(now) > deadline:
        raise SchedulingRuleError(f'Batas perubahan normal: {deadline:%d-%m-%Y %H:%M} WIB.')


def validate_weekly_operational_gaps(rows: Iterable[tuple[int, time, time]]) -> None:
    """Check a repeating weekly pattern, including Sunday-to-Monday boundary.

    Weekday is ISO 1..7. This checks the proposed repeating pattern only, not
    actual schedules or holidays. No database or authorization is involved.
    """
    monday = date(2000, 1, 3)
    windows = []
    for weekday, start, end in rows:
        if type(weekday) is not int or not 1 <= weekday <= 7:
            raise SchedulingRuleError('Hari rutin harus 1–7 (Senin–Minggu).')
        windows.append(OperationalShiftWindow(monday + timedelta(days=weekday - 1), start, end))
    if not windows:
        return
    windows.sort(key=lambda s: s.starts_at)
    for left, right in zip(windows, windows[1:]):
        validate_operational_gap(left, right)
    first = windows[0]
    following_week = OperationalShiftWindow(first.work_date + timedelta(days=7), first.start_time, first.end_time)
    validate_operational_gap(windows[-1], following_week)
