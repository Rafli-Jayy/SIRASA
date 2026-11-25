"""SCHEDULE-WEEKLY-003: pola kebutuhan berulang -> penugasan periode terbit.

Tidak ada SQL pada layer ini. Pola berlaku lintas minggu; penugasan hanya
terbit setelah preview dan konfirmasi ADMIN. Tidak pernah berjalan pada login.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from ..config import load_settings
from ..db import open_connection
from ..repositories import operational_demand_repo as demand_repo
from ..repositories import auto_schedule_multi_repo as schedule_repo
from ..utils.permissions import require_role
from .admin_service import _authorize, AdminValidationError
from .operational_demand_service import (
    WeeklyDemand, OperationalDemandError, ROLES, build_demand_preview,
    validate_weekly_demand,
)
from .operational_demand_store_service import _patterns, _apply_overrides
from .staff_availability_planning_02c import (
    normalize_exceptions, affected_assignment_ids,
)
from . import auto_schedule_multi_service as multi

_DAYS = {'weekday': (1, 2, 3, 4, 5), 'six': (1, 2, 3, 4, 5, 6),
         'daily': (1, 2, 3, 4, 5, 6, 7), 'weekend': (6, 7)}
_LOCATION = {'LOKET': 'counters', 'POLI': 'clinics', 'DOKTER': 'rooms'}
_ROLE_ORDER = {r: n for n, r in enumerate(ROLES)}


def next_monday(today: date) -> date:
    """Minggu berikutnya (bukan minggu yang sedang berjalan)."""
    return today + timedelta(days=7 - today.weekday())


def week_range(today: date, weeks: int = 1) -> tuple[date, date]:
    if type(today) is not date or type(weeks) is not int or weeks not in (1, 4):
        raise OperationalDemandError('Pilihan periode hanya 1 atau 4 minggu.')
    begin = next_monday(today)
    return begin, begin + timedelta(days=7 * weeks - 1)


def weekdays_for(preset: str, single_day: int | None = None) -> tuple[int, ...]:
    if preset == 'single':
        if type(single_day) is not int or not 1 <= single_day <= 7:
            raise OperationalDemandError('Pilih satu hari Senin sampai Minggu.')
        return (single_day,)
    if preset not in _DAYS:
        raise OperationalDemandError('Pilihan hari operasional tidak dikenal.')
    return _DAYS[preset]


def create_weekly_group(session, *, role: str, shift_id: int, location_id: int,
                        needed: int, preset: str, single_day: int | None = None):
    """Simpan beberapa hari sebagai satu transaksi. Jika ada duplikat, rollback semua.

    valid_from otomatis Senin minggu depan. Pola tidak punya valid_until:
    tetap aktif setiap minggu sampai alur perubahan pola terpisah disediakan.
    """
    require_role(session, 'ADMIN')
    days = weekdays_for(preset, single_day)
    with open_connection(load_settings()) as conn:
        _authorize(conn, session)
        demand_repo.lock_write(conn)
        begin = next_monday(demand_repo.today(conn))
        patterns = [WeeklyDemand(day, role, shift_id, location_id, needed, begin)
                    for day in days]
        for pattern in patterns:
            validate_weekly_demand(pattern)
        if not demand_repo.master_is_active(conn, role, shift_id, location_id):
            raise OperationalDemandError('Shift atau fasilitas tidak aktif. Tidak ada pola disimpan.')
        return tuple(demand_repo.create_weekly(conn, p, session.user_id) for p in patterns)


def _demand(conn, begin: date, end: date):
    weekly = _patterns(demand_repo.weekly(conn, begin, end))
    base = build_demand_preview(weekly, begin, end)
    return _apply_overrides(base, demand_repo.overrides(conn, begin, end))


def list_weekly_patterns(session):
    """Daftar pola yang relevan untuk 4 minggu ke depan, read-only."""
    require_role(session, 'ADMIN')
    with open_connection(load_settings()) as conn:
        with conn.cursor() as cur:
            cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        _authorize(conn, session)
        begin, end = week_range(demand_repo.today(conn), 4)
        return begin, end, tuple(demand_repo.weekly(conn, begin, end))


@dataclass(frozen=True)
class RecurringPlan:
    begin: date
    end: date
    new: tuple
    total: int
    covered: int
    by_role: tuple
    missing: tuple[str, ...]
    issues: tuple[str, ...]
    sessions: tuple
    demand: tuple[str, ...]
    display_rows: tuple[tuple, ...]

    @property
    def complete(self) -> bool:
        return self.total > 0 and self.covered == self.total and not self.missing and not self.issues

    @property
    def safe_to_save(self) -> bool:
        return self.complete and bool(self.new or self.sessions)


def propose(begin: date, end: date, snap: dict, effective) -> RecurringPlan:
    """Perluas pola 01B, pilih orang menggunakan algoritme 02C (pure-Python)."""
    slots = tuple(effective.slots)
    issues: list[str] = []
    missing: list[str] = []
    new = []
    daily = list(snap['daily'])
    shifts = {s['id']: s for s in snap['shifts'] if s['is_active']}
    places = {role: {p['id']: p for p in snap[_LOCATION[role]] if p['is_active']}
              for role in ROLES}
    users = snap['users']
    existing_sessions = {(s['service_date'], s['clinic_id'], s['shift_id'])
                         for s in snap['sessions']}
    sessions = set()
    requirements = {r: 0 for r in ROLES}
    fulfilled = {r: 0 for r in ROLES}
    created = {r: 0 for r in ROLES}
    exceptions = normalize_exceptions(snap.get('unavailability', ()))
    affected = affected_assignment_ids(daily, exceptions, begin, end)
    if affected:
        issues.append('PERLU PENGGANTI: penugasan #' + ', #'.join(map(str, affected))
                      + ' terdampak ketidaktersediaan; perbaiki jadwal terlebih dulu.')
    if not slots:
        issues.append('Belum ada pola kebutuhan aktif untuk periode ini. Atur pola mingguan dahulu.')

    for row in daily:
        if (row['status'] == 'TERJADWAL' and begin <= row['work_date'] <= end
                and row['duty_type'] in ROLES and
                (row.get('role') != row['duty_type']
                 or not row.get('account_active', True)
                 or not row.get('shift_active', True)
                 or not row.get('location_active', True))):
            issues.append(f'{row["work_date"]}: penugasan tersimpan tidak valid; perbaiki manual.')

    # Tidak boleh ada dua kebutuhan Dokter di Poli+shift yang sama bila ada
    # dua ruang. Sesi Dokter tetap unik per Poli/tanggal/shift.
    doctor_clinics = set()
    for slot in slots:
        if slot.role == 'DOKTER':
            room = places['DOKTER'].get(slot.location_id)
            if room is None or room.get('clinic_id') is None:
                issues.append(f'{slot.day}: ruang Dokter #{slot.location_id} tidak aktif/tidak ada.')
                continue
            key = (slot.day, slot.shift_id, room['clinic_id'])
            if key in doctor_clinics:
                issues.append(f'{slot.day}: lebih dari satu kebutuhan Dokter pada Poli+shift yang sama.')
            doctor_clinics.add(key)
    for slot in slots:
        if slot.role == 'POLI' and (slot.day, slot.shift_id, slot.location_id) not in doctor_clinics:
            issues.append(f'{slot.day}: Poli #{slot.location_id} memerlukan pola Dokter di shift yang sama.')

    # Cegah hasil setengah terbit bila konfigurasi pola rusak.
    if issues:
        wanted = {r: sum(s.needed for s in slots if s.role == r) for r in ROLES}
        return RecurringPlan(begin, end, (), sum(wanted.values()), 0,
                             tuple((r, wanted[r], 0, 0) for r in ROLES), (),
                             tuple(dict.fromkeys(issues)), (),
                             (f'{len(slots)} slot kebutuhan ditemukan; belum dapat dijadwalkan.',), ())

    # Single.propose sudah menangani jam istirahat, rolling 5/7 hari,
    # ketidaktersediaan, riwayat pembatalan, dan jadwal mingguan lama.
    params = multi.MultiParams(begin, end, 0, 0, 0, 1, 5, 12,
                               (1, 2, 3, 4, 5, 6, 7))
    order = sorted(slots, key=lambda s: (s.day, shifts.get(s.shift_id, {}).get('start_time', ''),
                                        _ROLE_ORDER[s.role], s.location_id))
    for slot in order:
        requirements[slot.role] += slot.needed
        shift = shifts.get(slot.shift_id)
        loc = places[slot.role].get(slot.location_id)
        label = f'{slot.day} · {slot.role} · shift #{slot.shift_id} · lokasi #{slot.location_id}'
        if shift is None or loc is None or shift['start_time'] >= shift['end_time']:
            missing.append(label + ': master shift/fasilitas tidak valid.')
            continue
        existing = [r for r in daily if r['status'] == 'TERJADWAL'
                    and multi._fits(r, slot.role, slot.day, slot.shift_id, slot.location_id)]
        if len({r['user_id'] for r in existing}) > slot.needed:
            missing.append(label + ': penugasan terbit melebihi kebutuhan; periksa manual.')
            continue
        assigned = min(slot.needed, len({r['user_id'] for r in existing}))
        fulfilled[slot.role] += assigned
        if assigned == slot.needed:
            if slot.role == 'DOKTER':
                sessions.add((slot.day, loc['clinic_id'], slot.shift_id))
            continue
        if any(r['status'] != 'TERJADWAL' and
               multi._fits(r, slot.role, slot.day, slot.shift_id, slot.location_id)
               for r in daily):
            missing.append(label + ': terdapat riwayat pembatalan/penggantian.')
            continue
        if multi._weekly_for(snap, slot.role, slot.day, slot.shift_id,
                             loc['clinic_id'] if slot.role == 'DOKTER' else slot.location_id):
            missing.append(label + ': pola jadwal nama petugas lama perlu ditinjau.')
            continue
        plan = multi._slot_plan(params, snap, daily, slot.role, slot.day,
                                shift, loc, slot.needed)
        issues.extend(plan.issues)
        additions = tuple(plan.new)
        for item in additions:
            new.append(item)
            daily.append(multi._synthetic(item))
            fulfilled[slot.role] += 1
            created[slot.role] += 1
        if len(additions) < slot.needed - assigned:
            missing.append(label + ': petugas memenuhi syarat tidak mencukupi.')
        if slot.role == 'DOKTER' and fulfilled['DOKTER']:
            if assigned + len(additions) >= slot.needed:
                sessions.add((slot.day, loc['clinic_id'], slot.shift_id))

    demand = (f'Pola otomatis berulang tiap minggu · {begin} s.d. {end}',
              f'{len(slots)} kebutuhan lokasi/shift pada periode ini',
              f'{len(effective.closed_slots)} slot ditutup lewat pengecualian tanggal',
              'Jam kerja berasal dari master shift; tidak perlu diisi setiap minggu.',
              'Bukan penerbitan otomatis saat login/refresh.')
    relevant = {(s.day, s.role, s.shift_id, s.location_id) for s in slots}
    visible = []
    for row in snap['daily']:
        if row['status'] != 'TERJADWAL' or row['duty_type'] not in ROLES:
            continue
        loc_id = row.get(_LOCATION_ID[row['duty_type']])
        if (row['work_date'], row['duty_type'], row['shift_id'], loc_id) in relevant:
            visible.append((row['work_date'], row['duty_type'], row.get('staff', 'Petugas'),
                            row.get('shift', 'Shift'), row.get('location', 'Fasilitas'), 'SUDAH ADA'))
    for item in new:
        visible.append((item.day, item.role, item.staff, item.shift, item.location, 'USULAN BARU'))
    visible.sort(key=lambda v: (v[0], _ROLE_ORDER[v[1]], v[3], v[4], v[2]))
    total = sum(requirements.values())
    by_role = tuple((r, requirements[r], fulfilled[r], created[r]) for r in ROLES)
    return RecurringPlan(begin, end, tuple(new), total, sum(fulfilled.values()),
                         by_role, tuple(missing), tuple(dict.fromkeys(issues)),
                         tuple(sorted(sessions - existing_sessions)), demand, tuple(visible))


_LOCATION_ID = {'LOKET': 'counter_id', 'POLI': 'clinic_id', 'DOKTER': 'room_id'}


def preview(session, weeks: int = 1) -> RecurringPlan:
    require_role(session, 'ADMIN')
    with open_connection(load_settings()) as conn:
        with conn.cursor() as cur:
            cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        _authorize(conn, session)
        begin, end = week_range(demand_repo.today(conn), weeks)
        snap = schedule_repo.snapshot(conn, begin, end)
        # Sama dengan batas generator yang lama, termasuk batas 31 hari.
        multi.validate(begin, end, today=snap['today'])
        effective = _demand(conn, begin, end)
        return propose(begin, end, snap, effective)


def generate(session, expected: RecurringPlan):
    require_role(session, 'ADMIN')
    if not isinstance(expected, RecurringPlan) or not expected.safe_to_save:
        raise AdminValidationError('Preview belum lengkap. Tidak ada jadwal disimpan.')
    with open_connection(load_settings()) as conn:
        _authorize(conn, session)
        schedule_repo.lock_for_generate(conn)
        _authorize(conn, session)
        # Pola/override menggunakan lock_generation yang sama saat ditulis.
        snap = schedule_repo.snapshot(conn, expected.begin, expected.end)
        multi.validate(expected.begin, expected.end, today=snap['today'])
        actual = propose(expected.begin, expected.end, snap,
                         _demand(conn, expected.begin, expected.end))
        if actual != expected or not actual.safe_to_save:
            raise AdminValidationError('Pola/ketersediaan/jadwal berubah. Preview ulang; tidak ada data disimpan.')
        for item in actual.new:
            schedule_repo.save_assignment(conn, item, session.user_id)
        session_count = sum(schedule_repo.save_session(conn, key, session.user_id)
                            for key in actual.sessions)
        return multi.MultiResult(len(actual.new), session_count)
