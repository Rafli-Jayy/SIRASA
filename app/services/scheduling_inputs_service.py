"""Input generator mingguan: baca & evaluasi, bukan penerbitan jadwal.

Jangan gunakan kandidat sebagai penugasan: belum cek konflik penugasan,
spesialisasi dokter, rotasi, hari libur global, atau persetujuan publikasi.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Iterable

from ..repositories import scheduling_inputs_repo as repo
from ..repositories import holiday_repo
from ..utils.permissions import AccessDenied, require_role
from .scheduling_rules import ShiftWindow, SchedulingRuleError, validate_normal_shift, week_bounds


class SchedulingInputError(ValueError):
    """Input database tidak konsisten atau tidak dapat dipakai."""


@dataclass(frozen=True)
class DemandSlot:
    day: date
    duty_type: str
    shift_id: int
    location_id: int
    needed: int
    source: str
    source_id: int
    shift_name: str
    location_name: str
    window: ShiftWindow | None
    blockers: tuple[str, ...]
    role_available_ids: tuple[int, ...]

    @property
    def state(self) -> str:
        if self.needed == 0:
            return 'TUTUP'
        return 'TERBLOKIR' if self.blockers else 'KEBUTUHAN'


@dataclass(frozen=True)
class WeekInputs:
    begin: date
    end: date
    slots: tuple[DemandSlot, ...]
    weekly_count: int
    override_count: int
    unavailability_count: int
    holidays: tuple[date,...] = ()


_LOCATION_FIELDS = {'LOKET': 'counter_id', 'POLI': 'clinic_id', 'DOKTER': 'room_id'}


def _key(day, row):
    role = row['duty_type']
    field = _LOCATION_FIELDS.get(role)
    if field is None or row.get(field) is None or any(
        row.get(f) is not None for f in _LOCATION_FIELDS.values() if f != field
    ):
        raise SchedulingInputError('Role/lokasi kebutuhan tidak konsisten.')
    if type(row['shift_id']) is not int or row['shift_id'] <= 0 or type(row[field]) is not int or row[field] <= 0:
        raise SchedulingInputError('ID shift/lokasi tidak valid.')
    return (day, role, row['shift_id'], row[field])


def _validate_count(row, source):
    n = row['needed']
    minimum = 0 if source == 'OVERRIDE' else 1
    maximum = 3 if row['duty_type'] == 'POLI' else 1
    if type(n) is not int or not minimum <= n <= maximum:
        raise SchedulingInputError('Jumlah kebutuhan di luar kontrak schema.')


def _unique_map(rows, key):
    result = {}
    for row in rows:
        k = key(row)
        if k in result:
            raise SchedulingInputError('Data sumber ganda pada kunci yang seharusnya unik.')
        result[k] = row
    return result


def _role_available(staff, periods, role, window):
    # staff_unavailability memakai waktu lokal WIB tanpa tzinfo, bukan UTC.
    start = window.starts_at.replace(tzinfo=None)
    end = window.ends_at.replace(tzinfo=None)
    blocked = {p['staff_user_id'] for p in periods
               if p['starts_at'] < end and p['ends_at'] > start}
    return tuple(sorted(s['id'] for s in staff if s['role'] == role and s['id'] not in blocked))


def build_week_inputs(week_day: date, *, weekly: Iterable[dict], overrides: Iterable[dict],
                      shifts: Iterable[dict], locations: Iterable[dict],
                      staff: Iterable[dict], periods: Iterable[dict],
                      window_overrides: dict[tuple[date, int], ShiftWindow] | None = None, holidays=()) -> WeekInputs:
    """Expand pola Senin–Minggu; override menang hanya pada slot identik.

    Tidak mengubah data lama. Slot dengan master tidak valid tetap tampak
    sebagai TERBLOKIR. Slot tanpa pola/override tidak diciptakan.
    Semua input harus merupakan snapshot hasil repository (weekly aktif,
    staff aktif, periode belum dicabut). Tanggal validitas pola inklusif.
    """
    begin, end = week_bounds(week_day)
    weekly, overrides, staff, periods = tuple(weekly), tuple(overrides), tuple(staff), tuple(periods)
    # Only callers validating existing assignments supply authoritative snapshots.
    # Generation/publication keep their original master-based input behavior.
    window_overrides = dict(window_overrides or {})
    for (day, shift_id), window in window_overrides.items():
        if (not isinstance(window, ShiftWindow) or window.work_date != day
                or type(shift_id) is not int or shift_id <= 0 or not begin <= day <= end):
            raise SchedulingInputError('Identitas snapshot jam tidak valid.')
    shift_map = _unique_map(shifts, lambda r: r['id'])
    location_map = _unique_map(locations, lambda r: (r['duty_type'], r['id']))
    _unique_map(staff, lambda r: r['id'])
    effective = {}
    for row in weekly:
        _validate_count(row, 'MINGGUAN')
        if type(row['weekday']) is not int or not 1 <= row['weekday'] <= 7:
            raise SchedulingInputError('Hari pola tidak valid.')
        day = begin + timedelta(days=row['weekday'] - 1)
        if day < row['valid_from'] or (row['valid_until'] is not None and day > row['valid_until']):
            continue
        key = _key(day, row)
        if key in effective:
            raise SchedulingInputError('Pola mingguan aktif bertumpang tindih pada slot yang sama.')
        effective[key] = ('MINGGUAN', row)
    seen_overrides = set()
    for row in overrides:
        day = row['service_date']
        if not begin <= day <= end:
            continue
        _validate_count(row, 'OVERRIDE')
        key = _key(day, row)
        if key in seen_overrides:
            raise SchedulingInputError('Override harian ganda pada slot yang sama.')
        seen_overrides.add(key)
        effective[key] = ('OVERRIDE', row)
    slots = []
    for (day, role, shift_id, location_id), (source, row) in sorted(effective.items()):
        shift = shift_map.get(shift_id)
        location = location_map.get((role, location_id))
        blockers = []
        window = None
        if shift is None:
            blockers.append('Master shift tidak ditemukan.')
        else:
            if not shift['is_active']:
                blockers.append('Master shift tidak aktif.')
            try:
                window = window_overrides.get((day, shift_id))
                if window is None:
                    window = ShiftWindow(day, shift['start_time'], shift['end_time'])
                validate_normal_shift(window)
            except SchedulingRuleError as exc:
                blockers.append(str(exc))
        if location is None:
            blockers.append('Master lokasi tidak ditemukan.')
        elif not location['is_active']:
            blockers.append('Lokasi atau Poli induk tidak aktif.')
        candidates = ()
        if row['needed'] > 0 and not blockers and window is not None:
            candidates = _role_available(staff, periods, role, window)
            if len(candidates) < row['needed']:
                blockers.append('Jumlah petugas se-role yang tersedia kurang dari kebutuhan.')
        slots.append(DemandSlot(day, role, shift_id, location_id, row['needed'], source,
                                row['id'], shift['name'] if shift else f'Shift #{shift_id}',
                                location['name'] if location else f'Lokasi #{location_id}',
                                window, tuple(blockers), candidates))
    return WeekInputs(begin, end, tuple(slots), len(weekly), len(overrides), len(periods), tuple(sorted(set(holidays))))


def _read_week_on_connection(conn, session, week_day: date) -> WeekInputs:
    """Internal: gunakan koneksi baru; otorisasi ulang di snapshot yang sama."""
    require_role(session, 'ADMIN')
    week_bounds(week_day)
    repo.begin_read_only(conn)
    return _load_week_snapshot(conn, session, week_day)


def _load_week_snapshot(conn, session, week_day: date, *,
                        window_overrides=None) -> WeekInputs:
    """Pembacaan bersama; pemanggil wajib menjamin snapshot/lock transaksi."""
    require_role(session, 'ADMIN')
    begin, end = week_bounds(week_day)
    if repo.account_status(conn, session.user_id) != ('ADMIN', True):
        raise AccessDenied('Sesi Admin sudah tidak aktif atau role berubah.')
    return build_week_inputs(week_day,
        weekly=repo.weekly_demands(conn, begin, end), overrides=repo.day_overrides(conn, begin, end),
        shifts=repo.shifts(conn), locations=repo.locations(conn), staff=repo.active_staff(conn),
        periods=repo.unavailability(conn, datetime.combine(begin, time.min),
                                    datetime.combine(end + timedelta(days=2), time.min)),
        window_overrides=window_overrides, holidays=holiday_repo.dates(conn,begin,end))


def read_week(session, week_day: date) -> WeekInputs:
    """API service bagi Admin; satu transaksi read-only, tanpa SQL di UI."""
    require_role(session, 'ADMIN')
    week_bounds(week_day)
    from ..config import load_settings
    from ..db import open_connection
    with open_connection(load_settings()) as conn:
        return _read_week_on_connection(conn, session, week_day)
