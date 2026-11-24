"""STAFF-AVAIL-02B: service ADMIN untuk pengecualian ketersediaan.

Tanpa perubahan jadwal/kehadiran: status TERSEDIA = tidak ada exception
aktif; PERLU_PENGGANTI hanya proyeksi baca, bukan update assignment.
UI ADMIN dan generator multi-petugas BELUM dihubungkan di patch ini.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from ..config import load_settings
from ..db import PsycopgError, open_connection
from ..repositories import admin_repo
from ..repositories import staff_availability_repo_02b as repo
from ..utils.permissions import require_role
from .admin_service import _authorize, _date
from .staff_availability_rules_02a import (
    AvailabilityRuleError, ScheduledDuty, UnavailablePeriod,
    published_assignments_needing_review,
)


@dataclass(frozen=True)
class SavedException:
    record_id: int
    assignments_needing_review: tuple[int, ...]


@dataclass(frozen=True)
class AvailabilityPreview:
    first: date
    last: date
    active_exceptions: tuple[UnavailablePeriod, ...]
    assignments_needing_review: tuple[int, ...]


def _id(value, label):
    if type(value) is not int or value <= 0:
        raise AvailabilityRuleError(f'{label} harus berupa ID bulat positif.')
    return value


def _datetime(value, label):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError as exc:
            raise AvailabilityRuleError(f'{label}: format YYYY-MM-DDTHH:MM tidak valid.') from exc
    if not isinstance(value, datetime) or value.tzinfo is not None:
        raise AvailabilityRuleError(f'{label} harus waktu WIB tanpa timezone.')
    return value


def _future_period(starts_at, ends_at, now):
    if starts_at <= now:
        raise AvailabilityRuleError('Waktu mulai harus di masa mendatang (WIB database).')
    if ends_at > starts_at + timedelta(days=31):
        raise AvailabilityRuleError('Durasi pengecualian maksimal 31 hari.')


def _record_to_unavailable(row):
    return UnavailablePeriod(row['staff_user_id'], row['starts_at'], row['ends_at'])


def _assignment_to_duty(row):
    return ScheduledDuty(
        row['assignment_id'], row['staff_user_id'],
        datetime.combine(row['work_date'], row['start_time']),
        datetime.combine(row['work_date'], row['end_time']),
        row['status'],
    )


def _affected(connection, exceptions, first, last, staff_id=None):
    assignments = tuple(_assignment_to_duty(row) for row in
                        repo.published_assignments(connection, first, last, staff_id))
    return published_assignments_needing_review(assignments, exceptions)


def preview(session, first, last, staff_id=None):
    """Read-only list of exceptions and impacted published assignments."""
    require_role(session, 'ADMIN')
    first = _date(first, 'Tanggal awal')
    last = _date(last, 'Tanggal akhir')
    if type(first) is not date or type(last) is not date or last < first:
        raise AvailabilityRuleError('Tanggal preview tidak valid.')
    if (last - first).days >= 31:
        raise AvailabilityRuleError('Rentang preview maksimal 31 hari.')
    if staff_id is not None:
        _id(staff_id, 'Petugas')
    try:
        end = datetime.combine(last + timedelta(days=1), time.min)
    except OverflowError as exc:
        raise AvailabilityRuleError('Tanggal akhir di luar rentang yang didukung.') from exc
    start = datetime.combine(first, time.min)
    with open_connection(load_settings()) as conn:
        with conn.cursor() as cur:
            cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        _authorize(conn, session)
        exceptions = tuple(_record_to_unavailable(row) for row in
                           repo.active_in_period(conn, start, end, staff_id))
        flagged = _affected(conn, exceptions, first, last, staff_id)
        return AvailabilityPreview(first, last, exceptions, flagged)


def register_unavailability(session, staff_id, starts_at, ends_at):
    """ADMIN records an exception; published assignments are NOT modified.

    Concurrent overlapping records are rejected by the PostgreSQL exclusion
    constraint and rolled back by the connection transaction context.
    """
    require_role(session, 'ADMIN')
    _id(staff_id, 'Petugas')
    starts_at = _datetime(starts_at, 'Waktu mulai')
    ends_at = _datetime(ends_at, 'Waktu selesai')
    entry = UnavailablePeriod(staff_id, starts_at, ends_at)
    if ends_at > starts_at + timedelta(days=31):
        raise AvailabilityRuleError('Durasi pengecualian maksimal 31 hari.')
    with open_connection(load_settings()) as conn:
        _authorize(conn, session)
        staff = repo.lock_staff(conn, staff_id)
        if staff is None or staff['role'] not in ('LOKET', 'POLI', 'DOKTER') or not staff['is_active']:
            raise AvailabilityRuleError('Petugas Loket/Poli/Dokter aktif tidak ditemukan.')
        _future_period(starts_at, ends_at, repo.now_wib(conn))
        if repo.active_in_period(conn, starts_at, ends_at, staff_id):
            raise AvailabilityRuleError('Periode tidak tersedia bertabrakan dengan catatan aktif.')
        try:
            record_id = repo.create(conn, staff_id, starts_at, ends_at, session.user_id)
        except PsycopgError as exc:
            if getattr(exc, 'sqlstate', None) == '23P01':
                raise AvailabilityRuleError(
                    'Catatan tidak tersedia bertabrakan dengan perubahan ADMIN lain. Muat ulang.'
                ) from exc
            raise
        admin_repo.log_action(conn, session.user_id, 'CREATE', 'staff_unavailability',
                              record_id, 'Pengecualian ketersediaan dicatat ADMIN')
        affected = _affected(conn, (entry,), starts_at.date(), ends_at.date(), staff_id)
        return SavedException(record_id, affected)


def revoke_unavailability(session, record_id):
    """ADMIN revokes future-only exception. No change to assigned duties."""
    require_role(session, 'ADMIN')
    _id(record_id, 'Catatan')
    with open_connection(load_settings()) as conn:
        _authorize(conn, session)
        row = repo.lock_record(conn, record_id)
        if row is None:
            raise AvailabilityRuleError('Catatan tidak ditemukan.')
        if row['revoked_at'] is not None:
            raise AvailabilityRuleError('Catatan sudah dicabut sebelumnya.')
        if row['starts_at'] <= repo.now_wib(conn):
            raise AvailabilityRuleError('Periode sudah dimulai; tidak bisa dicabut otomatis.')
        revoked_id = repo.revoke(conn, record_id, session.user_id)
        if revoked_id is None:
            raise AvailabilityRuleError('Catatan berubah; muat ulang sebelum mencoba lagi.')
        admin_repo.log_action(conn, session.user_id, 'REVOKE', 'staff_unavailability',
                              record_id, 'Pengecualian ketersediaan dicabut ADMIN')
        return record_id
