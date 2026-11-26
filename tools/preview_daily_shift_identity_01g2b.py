"""Run with python -m tools.preview_daily_shift_identity_01g2b (no DB)."""
from dataclasses import replace
from datetime import date, time

from app.services.daily_shift_identity import (
    DailyShift, plan_appended_indices, plan_initial_indices, rank_open_shifts,
)
from app.services.scheduling_rules import ShiftWindow


def _apply(rows, plan):
    indices = {item.daily_shift_id: item.shift_index for item in plan}
    return tuple(replace(row, shift_index=indices.get(row.id, row.shift_index)) for row in rows)


def _show(title, rows):
    print(f'\n{title}')
    print('ID    INDEKS  RANK  JAM           STATUS')
    for ranked in rank_open_shifts(rows):
        row = ranked.shift
        index = f'{row.shift_index:02d}' if row.shift_index is not None else '--'
        rank = f'{ranked.operational_rank:02d}' if ranked.operational_rank is not None else '--'
        print(f'{row.id:<6}{index:<8}{rank:<6}{row.window.start_time:%H:%M}-{row.window.end_time:%H:%M}   {row.status}')


def main():
    day = date(2026, 12, 7)
    draft = (
        DailyShift(101, 1, 1, ShiftWindow(day, time(9, 30), time(14, 30))),
        DailyShift(102, 1, 2, ShiftWindow(day, time(15), time(20))),
    )
    print('SIRASA 01G2B - SIMULASI IDENTITAS SHIFT (DATA FIKTIF, TANPA DB)')
    initial = _apply(draft, plan_initial_indices(draft))
    _show('PUBLIKASI PERTAMA (SIMULASI)', initial)
    addition = (DailyShift(103, 1, 3, ShiftWindow(day, time(7), time(9))),)
    added = initial + _apply(addition, plan_appended_indices(initial, addition))
    _show('SISIPKAN SHIFT LEBIH AWAL (SIMULASI)', added)
    closed = tuple(replace(row, status='DITUTUP') if row.id == 101 else row for row in added)
    _show('TUTUP SHIFT INDEKS 01 (SIMULASI)', closed)
    print('\nTidak ada koneksi database atau perubahan jadwal nyata.')


if __name__ == '__main__':
    main()
