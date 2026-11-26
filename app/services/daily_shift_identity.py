"""01G2B: pure index allocation and rank projection for 01G2A snapshots.

No DB, authorization, publication, clock, or writes. A future service must lock
period and load ALL its rows (including closed rows) in one transaction, then
revalidate and apply plans. Never treat a projected rank as service readiness.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Iterable

from .scheduling_rules import (
    SchedulingRuleError, ShiftWindow, validate_normal_shift, validate_shift_gap,
    week_bounds, shift_clock_key,
)


class DailyShiftIdentityError(SchedulingRuleError):
    """Invalid snapshot or index plan; caller must stop, not repair silently."""


def _positive(value: int, name: str) -> None:
    if type(value) is not int or value <= 0:
        raise DailyShiftIdentityError(f'{name} harus bilangan bulat positif.')


@dataclass(frozen=True)
class DailyShift:
    id: int
    period_id: int
    shift_id: int
    window: ShiftWindow
    shift_index: int | None = None
    status: str = 'TERBUKA'

    def __post_init__(self) -> None:
        for value, name in ((self.id, 'ID harian'), (self.period_id, 'ID periode'),
                            (self.shift_id, 'ID master')):
            _positive(value, name)
        if self.shift_index is not None:
            _positive(self.shift_index, 'Indeks shift')
            if self.shift_index > 2_147_483_647:
                raise DailyShiftIdentityError('Indeks melebihi batas INTEGER PostgreSQL.')
        if self.status not in ('TERBUKA', 'DITUTUP'):
            raise DailyShiftIdentityError('Status shift harian tidak valid.')
        if not isinstance(self.window, ShiftWindow):
            raise DailyShiftIdentityError('Window shift tidak valid.')
        validate_normal_shift(self.window)

    @property
    def work_date(self) -> date:
        return self.window.work_date


@dataclass(frozen=True)
class IndexAllocation:
    daily_shift_id: int
    shift_index: int


@dataclass(frozen=True)
class RankedShift:
    shift: DailyShift
    operational_rank: int | None


def _key(shift: DailyShift):
    return (shift.work_date, shift.window.start_time, shift_clock_key(shift.window.end_time, end=True), shift.id)


def _snapshot(rows: Iterable[DailyShift]) -> tuple[DailyShift, ...]:
    result = tuple(rows)
    if any(not isinstance(row, DailyShift) for row in result):
        raise DailyShiftIdentityError('Snapshot harus berisi DailyShift.')
    result = tuple(sorted(result, key=_key))
    ids, masters, indices = set(), set(), set()
    last_open = None
    periods = {row.period_id for row in result}
    weeks = {week_bounds(row.work_date)[0] for row in result}
    if len(periods) > 1 or len(weeks) > 1:
        raise DailyShiftIdentityError('Snapshot harus berasal dari satu periode mingguan.')
    for row in result:
        master = (row.work_date, row.shift_id)
        index = (row.work_date, row.shift_index)
        if row.id in ids or master in masters:
            raise DailyShiftIdentityError('ID harian atau master per tanggal duplikat.')
        if row.shift_index is not None and index in indices:
            raise DailyShiftIdentityError('Indeks per tanggal duplikat.')
        ids.add(row.id)
        masters.add(master)
        if row.shift_index is not None:
            indices.add(index)
        if row.status == 'TERBUKA':
            if last_open is not None:
                validate_shift_gap(last_open.window, row.window)
            last_open = row
    return result


def plan_initial_indices(rows: Iterable[DailyShift]) -> tuple[IndexAllocation, ...]:
    """First publication: per date, chronological 1..n incl. closed rows.

    Closed draft rows are retained and indexed too. Already staged indices
    must agree exactly; any discrepancy blocks publication rather than renumber.
    Returns only assignments for NULL indices. Empty snapshot returns empty
    plan, NOT permission to publish an empty period.
    """
    counters: dict[date, int] = {}
    allocations = []
    for row in _snapshot(rows):
        index = counters.get(row.work_date, 0) + 1
        counters[row.work_date] = index
        if row.shift_index is None:
            allocations.append(IndexAllocation(row.id, index))
        elif row.shift_index != index:
            raise DailyShiftIdentityError('Indeks draft tidak sesuai urutan publikasi awal.')
    return tuple(allocations)


def plan_appended_indices(existing: Iterable[DailyShift], new: Iterable[DailyShift]) -> tuple[IndexAllocation, ...]:
    """Plan later insertion; existing rows must ALL be indexed.

    New rows are in-memory proposals with distinct positive IDs (not DB insert
    instructions). Caller maps these proposal IDs to inserted rows and inserts
    already indexed in a PUBLISHED period. Use the max including closed rows.
    This planner does not authorize a time/date change or validate 3 jam sebelum shift.
    """
    old, additions = tuple(existing), tuple(new)
    ordered = _snapshot(old + additions)
    if any(row.shift_index is None for row in old):
        raise DailyShiftIdentityError('Snapshot terbit memiliki indeks kosong.')
    if any(row.shift_index is not None for row in additions):
        raise DailyShiftIdentityError('Usulan shift baru belum boleh memiliki indeks.')
    new_ids = {row.id for row in additions}
    maximum: dict[date, int] = {}
    for row in old:
        maximum[row.work_date] = max(maximum.get(row.work_date, 0), row.shift_index)
    result = []
    for row in ordered:
        if row.id in new_ids:
            index = maximum.get(row.work_date, 0) + 1
            _positive(index, 'Indeks shift')
            if index > 2_147_483_647:
                raise DailyShiftIdentityError('Indeks shift telah mencapai batas INTEGER.')
            maximum[row.work_date] = index
            result.append(IndexAllocation(row.id, index))
    return tuple(result)


def rank_open_shifts(rows: Iterable[DailyShift]) -> tuple[RankedShift, ...]:
    """Chronological rank of open rows per date; closed rows have no rank.

    For DRAFT use only as a preview. The caller is responsible for labeling
    draft, published, expired, holiday and legacy operational state correctly.
    """
    counters: dict[date, int] = {}
    result = []
    for row in _snapshot(rows):
        rank = None
        if row.status == 'TERBUKA':
            rank = counters.get(row.work_date, 0) + 1
            counters[row.work_date] = rank
        result.append(RankedShift(row, rank))
    return tuple(result)
