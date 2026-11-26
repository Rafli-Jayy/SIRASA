"""Same-day operational intervals; reuse the scheduling time contract.

No database access or action authorization. Midnight is exclusive.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Iterable

from .scheduling_rules import (EDIT_LEAD, WIB, SchedulingRuleError,
    ShiftWindow, ShiftEnd, validate_normal_shift, validate_shift_gap,
    validate_staff_assignment, validate_normal_change)


def _local_now(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise SchedulingRuleError('Waktu acuan wajib memiliki timezone.')
    return value.astimezone(WIB)


@dataclass(frozen=True)
class OperationalShiftWindow(ShiftWindow):
    """Compatibility name; no independent overnight arithmetic."""

    @property
    def overnight(self) -> bool:
        return False

    def contains(self, now: datetime) -> bool:
        return self.starts_at <= _local_now(now) < self.ends_at


def validate_operational_gap(first: OperationalShiftWindow,
                             second: OperationalShiftWindow) -> None:
    validate_shift_gap(first, second)


def validate_operational_staff(candidate: OperationalShiftWindow,
                               existing: Iterable[OperationalShiftWindow], *,
                               extra_shift_approved: bool = False) -> None:
    validate_staff_assignment(candidate, existing, extra_shift_approved=extra_shift_approved)


def operational_change_deadline(*, old: OperationalShiftWindow | None = None,
                                new: OperationalShiftWindow | None = None) -> datetime:
    windows = tuple(s for s in (old, new) if s is not None)
    if not windows:
        raise SchedulingRuleError('Shift lama atau usulan wajib tersedia.')
    return min(s.starts_at for s in windows) - EDIT_LEAD


def validate_operational_change(now: datetime, *, old: OperationalShiftWindow | None = None,
                                new: OperationalShiftWindow | None = None) -> None:
    validate_normal_change(now, old=old, new=new)


def validate_weekly_operational_gaps(rows: Iterable[tuple[int, time, ShiftEnd]]) -> None:
    """Check a repeating weekly pattern, including Sunday-to-Monday boundary.

    Weekday is ISO 1..7. This checks the proposed repeating pattern only, not
    actual schedules or holidays. No database or authorization is involved.
    """
    monday = date(2000, 1, 3)
    windows = []
    for weekday, start, end in rows:
        if type(weekday) is not int or not 1 <= weekday <= 7:
            raise SchedulingRuleError('Hari rutin harus 1–7 (Senin–Minggu).')
        window = OperationalShiftWindow(monday + timedelta(days=weekday - 1), start, end)
        validate_normal_shift(window)
        windows.append(window)
    if not windows:
        return
    windows.sort(key=lambda s: s.starts_at)
    for left, right in zip(windows, windows[1:]):
        validate_operational_gap(left, right)
    first = windows[0]
    following_week = OperationalShiftWindow(first.work_date + timedelta(days=7), first.start_time, first.end_time)
    validate_operational_gap(windows[-1], following_week)
