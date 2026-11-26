"""Routine schedule revision 01: pure calendar configuration, no database writes."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Iterable, Mapping

from .scheduling_rules import (
    WIB, ShiftWindow, ShiftEnd, shift_clock_key, SchedulingRuleError, normal_change_deadline,
    validate_normal_shift, validate_shift_gap, week_bounds,
)

DAYS = ('Senin', 'Selasa', 'Rabu', 'Kamis', 'Jumat', 'Sabtu', 'Minggu')


@dataclass(frozen=True)
class RoutineShift:
    weekday: int
    shift_id: int
    name: str
    start: time
    end: ShiftEnd


@dataclass(frozen=True)
class CalendarRow:
    day: date
    shift: RoutineShift
    state: str


def available_masters(masters: Iterable[dict]) -> tuple[dict, ...]:
    """Return usable normal templates without changing old/invalid masters."""
    result = []
    seen = set()
    for row in masters:
        sid = row['id']
        if type(sid) is not int or sid <= 0 or sid in seen:
            raise SchedulingRuleError('ID master shift tidak valid atau ganda.')
        seen.add(sid)
        if row['is_active'] is not True:
            continue
        try:
            validate_normal_shift(ShiftWindow(date(2000, 1, 3), row['start_time'], row['end_time']))
        except SchedulingRuleError:
            continue
        result.append(dict(row))
    return tuple(sorted(result, key=lambda r: (r['start_time'], shift_clock_key(r['end_time'], end=True), r['id'])))


def build_routine(selection: Mapping[int, Iterable[int]], masters: Iterable[dict]) -> tuple[RoutineShift, ...]:
    """One selection per weekday; empty individual days are allowed.

    Reject overlaps or gaps <30 min; do not silently repair master hours.
    """
    if any(type(day) is not int or not 1 <= day <= 7 for day in selection):
        raise SchedulingRuleError('Hari harus 1–7 (Senin–Minggu).')
    master_by_id = {r['id']: r for r in available_masters(masters)}
    rows = []
    for day in range(1, 8):
        ids = tuple(selection.get(day, ()))
        if any(type(sid) is not int or sid not in master_by_id for sid in ids):
            raise SchedulingRuleError(f'{DAYS[day-1]}: master tidak tersedia atau jam tidak valid.')
        if len(ids) != len(set(ids)):
            raise SchedulingRuleError(f'{DAYS[day-1]}: shift dipilih dua kali.')
        selected = sorted((master_by_id[sid] for sid in ids), key=lambda r: (r['start_time'], shift_clock_key(r['end_time'], end=True), r['id']))
        windows = [ShiftWindow(date(2000, 1, 3), r['start_time'], r['end_time']) for r in selected]
        for first, second in zip(windows, windows[1:]):
            try:
                validate_shift_gap(first, second)
            except SchedulingRuleError as exc:
                raise SchedulingRuleError(f'{DAYS[day-1]}: {exc}') from exc
        rows.extend(RoutineShift(day, r['id'], r['name'], r['start_time'], r['end_time']) for r in selected)
    if not rows:
        raise SchedulingRuleError('Pilih minimal satu shift rutin dalam seminggu.')
    # Validate the repeating weekly boundary, including Sunday -> Monday.
    from .operational_shift_window import validate_weekly_operational_gaps
    validate_weekly_operational_gaps((r.weekday, r.start, r.end) for r in rows)
    return tuple(rows)


def preview_calendar(week_day: date, routine: Iterable[RoutineShift], *, now: datetime) -> tuple[CalendarRow, ...]:
    """Calendar only: 3 jam sebelum shift eligibility does NOT imply available staff or publication."""
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise SchedulingRuleError('Waktu acuan harus memiliki timezone.')
    current = now.astimezone(WIB)
    begin, _ = week_bounds(week_day)
    result = []
    for row in sorted(routine, key=lambda r: (r.weekday, r.start, shift_clock_key(r.end, end=True), r.shift_id)):
        day = begin + timedelta(days=row.weekday-1)
        window = ShiftWindow(day, row.start, row.end)
        validate_normal_shift(window)
        if day < current.date():
            state = 'LEWAT_TANGGAL'
        elif current > normal_change_deadline(new=window):
            state = 'LEWAT_H3'
        else:
            state = 'CALON_WAKTU'
        result.append(CalendarRow(day, row, state))
    return tuple(result)
