"""Integrasi read-only aturan 02A ke generator 001 dan 003.

Pengecualian adalah rencana ketersediaan, bukan absensi/check-in.
Tidak membatalkan penugasan lama; existing yang terdampak memblokir generate
sampai ditangani melalui alur Kelola Jadwal yang sudah ada.
"""
from __future__ import annotations

from datetime import date, datetime, time
from collections.abc import Iterable, Mapping

from .staff_availability_rules_02a import (
    TERSEDIA, UnavailablePeriod, ScheduledDuty,
    status_for_slot, published_assignments_needing_review,
)


def normalize_exceptions(rows: Iterable[Mapping]) -> tuple[UnavailablePeriod, ...]:
    """Membaca snapshot dari repository 02B tanpa memodifikasi datanya."""
    return tuple(UnavailablePeriod(
        staff_id=row['staff_user_id'],
        starts_at=row['starts_at'],
        ends_at=row['ends_at'],
    ) for row in rows)


def eligible_for_slot(user_id: int, day: date, start: time, end: time,
                      exceptions: Iterable[UnavailablePeriod]) -> bool:
    """Irisan sebagian cukup untuk menolak seluruh shift kandidat."""
    return status_for_slot(user_id, datetime.combine(day, start),
                           datetime.combine(day, end), exceptions) == TERSEDIA


def affected_assignment_ids(daily: Iterable[Mapping],
                            exceptions: Iterable[UnavailablePeriod],
                            first: date, last: date) -> tuple[int, ...]:
    """Hanya penugasan TERJADWAL yang sudah tersimpan, bukan usulan sintetis."""
    records = tuple(exceptions)
    if not records:
        return ()
    duties = []
    for row in daily:
        if row['status'] != 'TERJADWAL' or not first <= row['work_date'] <= last:
            continue
        if row.get('id') is None:
            # Item baru yang hanya ada di memori tidak boleh disebut jadwal terbit.
            continue
        duties.append(ScheduledDuty(
            assignment_id=row['id'], staff_id=row['user_id'],
            starts_at=datetime.combine(row['work_date'], row['start_time']),
            ends_at=datetime.combine(row['work_date'], row['end_time']),
            status='TERJADWAL',
        ))
    return published_assignments_needing_review(duties, records)
