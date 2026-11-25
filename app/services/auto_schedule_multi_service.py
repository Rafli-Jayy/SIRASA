"""AUTO-SCHEDULE-003: jadwal LOKET, POLI, DOKTER dalam satu operasi.

Perencanaan pure-Python; hanya preview/generate menyentuh database.
Tidak menganggap pola mingguan sebagai penugasan harian yang tersimpan.
Satu transaksi atomik: lock -> recheck -> simpan penugasan -> sesi Poli.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from ..config import load_settings
from ..db import open_connection
from ..repositories import auto_schedule_multi_repo as repo
from ..utils.permissions import require_role
from .admin_service import AdminValidationError, _authorize
from . import auto_schedule_service as single
from .staff_availability_planning_02c import (normalize_exceptions, affected_assignment_ids)

ROLES = ('LOKET', 'POLI', 'DOKTER')
_LOCATION = {'LOKET': 'counter_id', 'POLI': 'clinic_id', 'DOKTER': 'room_id'}


@dataclass(frozen=True)
class MultiParams:
    begin: date
    end: date
    shift_id: int
    counter_id: int
    clinic_id: int
    poli_needed: int
    max_days: int
    rest_hours: int
    weekdays: tuple[int, ...]


@dataclass(frozen=True)
class MultiPlan:
    params: MultiParams
    new: tuple[single.Assignment, ...]
    total: int
    covered: int
    # Urutan role konstan LOKET, POLI, DOKTER.
    by_role: tuple[tuple[str, int, int, int], ...]  # role, required, covered, new
    missing: tuple[str, ...]
    issues: tuple[str, ...]
    sessions: tuple[tuple[date, int, int], ...]
    demand: tuple[str, ...]
    display_rows: tuple[tuple, ...] = ()  # tanggal, role, petugas, shift, lokasi, asal

    @property
    def complete(self):
        return self.total > 0 and self.covered == self.total and not self.missing and not self.issues

    @property
    def safe_to_save(self):
        return self.complete and bool(self.new or self.sessions)


@dataclass(frozen=True)
class MultiResult:
    assignments: int
    sessions: int


def validate(begin, end, shift_id=0, counter_id=0, clinic_id=0,
             poli_needed=1, max_days=5, rest_hours=12,
             weekdays='1,2,3,4,5,6,7', *, today=None):
    """Gunakan validasi dari generator 001; aturan tanggal/istirahat sama."""
    standard = single.validate(
        'POLI', begin, end, needed=poli_needed,
        max_days=max_days, rest_hours=rest_hours,
        shift_id=shift_id, location_id=0, weekdays=weekdays,
        today=today,
    )
    counter = single._int(counter_id, 'Pilihan Loket', 0, 100000000)
    clinic = single._int(clinic_id, 'Pilihan Poli', 0, 100000000)
    return MultiParams(standard.begin, standard.end, standard.shift_id,
                       counter, clinic, standard.needed, standard.max_days,
                       standard.rest_hours, standard.weekdays)


def _active(rows, selected=0):
    return sorted((r for r in rows if r['is_active']
                   and (not selected or r['id'] == selected)),
                  key=lambda r: (r.get('name', ''), r['id']))


def _choose_shifts(all_shifts, shift_id):
    # 0 = otomatis memilih sejumlah shift tidak bertabrakan.
    # Greedy selesai-terawal memaksimalkan banyaknya shift yang dipilih.
    if shift_id:
        return _active(all_shifts, shift_id)
    ordered = sorted(_active(all_shifts),
                     key=lambda r: (r['end_time'], r['start_time'], r['id']))
    selected = []
    for shift in ordered:
        if not selected or shift['start_time'] >= selected[-1]['end_time']:
            selected.append(shift)
    return sorted(selected, key=lambda r: (r['start_time'], r['id']))


def _live(row):
    return row['status'] == 'TERJADWAL'


def _fits(row, role, day, shift_id, location_id, *, clinic=False):
    if row['work_date'] != day or row['shift_id'] != shift_id:
        return False
    if row['duty_type'] != role:
        return False
    if clinic and role == 'DOKTER':
        return row.get('target_clinic') == location_id
    return row.get(_LOCATION[role]) == location_id


def _weekly_for(snapshot, role, day, shift_id, loc_id):
    """Pola lama belum otomatis berarti penugasan harian siap dipakai."""
    for row in snapshot['weekly']:
        if row['duty_type'] != role or row['shift_id'] != shift_id:
            continue
        location = (row.get('target_clinic') if role == 'DOKTER'
                    else row.get(_LOCATION[role]))
        if location != loc_id or day.isoweekday() != row['weekday']:
            continue
        if row['valid_from'] <= day and (row['valid_until'] is None
                                         or day <= row['valid_until']):
            return True
    return False


def _synthetic(item):
    """Penugasan sementara hanya untuk menghitung jadwal berikutnya; tidak INSERT."""
    row = {
        'work_date': item.day, 'user_id': item.user_id,
        'shift_id': item.shift_id, 'duty_type': item.role,
        'role': item.role, 'status': 'TERJADWAL',
        'account_active': True, 'shift_active': True,
        'location_active': True, 'weekly_schedule_id': None,
        'start_time': item.start_time, 'end_time': item.end_time,
        'counter_id': None, 'clinic_id': None, 'room_id': None,
        'station_id': None,
    }
    row[_LOCATION[item.role]] = item.location_id
    row['target_clinic'] = item.clinic_id if item.role == 'DOKTER' else item.location_id if item.role == 'POLI' else None
    return row


def _slot_plan(params, snap, daily, role, day, shift, loc, needed):
    """Pakai pemilih petugas dan aturan bentrok generator 001 apa adanya."""
    sub = single.Params(role, day, day, needed, params.max_days,
                        params.rest_hours, shift['id'], loc['id'],
                        (day.isoweekday(),))
    snapshot = {
        'users': snap['users'], 'shifts': [shift], 'locations': [loc],
        'daily': daily, 'weekly': snap['weekly'], 'sessions': snap['sessions'],
        'unavailability': snap.get('unavailability', ()),
    }
    return single.propose(sub, snapshot)


def propose(params: MultiParams, snap: dict) -> MultiPlan:
    """Satu rencana menyeluruh. Semua data input berasal dari snapshot yang sama."""
    shifts = _choose_shifts(snap['shifts'], params.shift_id)
    counters = _active(snap['counters'], params.counter_id)
    clinics = _active(snap['clinics'], params.clinic_id)
    rooms = _active(snap['rooms'])
    users = snap['users']
    issues = []
    exceptions = normalize_exceptions(snap.get('unavailability', ()))
    affected = affected_assignment_ids(snap['daily'], exceptions, params.begin, params.end)
    if affected:
        issues.append('PERLU PENGGANTI: penugasan #' + ', #'.join(map(str, affected)) +
                      ' terdampak pengecualian petugas. Perbaiki dulu melalui Kelola Jadwal.')
    missing = []
    new = []
    daily = list(snap['daily'])  # copy; jangan ubah snapshot original
    requirement = {r: 0 for r in ROLES}
    fulfilled = {r: 0 for r in ROLES}
    created = {r: 0 for r in ROLES}
    sessions = set()
    existing_sessions = {(s['service_date'], s['clinic_id'], s['shift_id'])
                         for s in snap['sessions']}

    if not shifts:
        issues.append('Shift pilihan tidak aktif / tidak tersedia.')
    if not counters:
        issues.append('Loket aktif pada cakupan pilihan tidak tersedia.')
    if not clinics:
        issues.append('Poli aktif pada cakupan pilihan tidak tersedia.')
    for role in ROLES:
        if not any(u['is_active'] and u['role'] == role for u in users):
            issues.append(f'Tidak ada akun petugas {role} aktif.')
    for shift in shifts:
        if shift['end_time'] <= shift['start_time']:
            issues.append(f'Shift {shift["name"]} lintas tengah malam / jam tidak valid.')
    # Shift terpilih berdasarkan jam, tetapi master invalid tetap dilaporkan.
    if params.shift_id == 0:
        for shift in _active(snap['shifts']):
            if shift['end_time'] <= shift['start_time']:
                issues.append(f'Shift aktif {shift["name"]} memiliki jam tidak valid.')

    for clinic in clinics:
        if not any(room.get('clinic_id') == clinic['id'] for room in rooms):
            issues.append(f'Poli {clinic["name"]} belum mempunyai ruang Dokter aktif.')

    for row in daily:
        if (_live(row) and params.begin <= row['work_date'] <= params.end
                and row['duty_type'] in ROLES
                and (row.get('role') != row['duty_type']
                     or not row.get('account_active', True)
                     or not row.get('shift_active', True)
                     or not row.get('location_active', True))):
            issues.append(f'{row["work_date"]}: ada penugasan lama tidak valid, periksa di Kelola Jadwal.')

    demand = (
        f'Loket: {len(counters)} lokasi × 1 petugas per shift',
        f'Poli: {len(clinics)} unit × {params.poli_needed} petugas per shift',
        f'Dokter: 1 per Poli per shift (memakai ruang aktif)',
        'Shift dipakai: ' + (', '.join(s['name'] for s in shifts) or 'Tidak ada'),
        'Shift lain dilewati jika waktunya tumpang tindih.',
        f'Tanggal: {params.begin} s.d. {params.end}',
    )
    # Kesalahan konfigurasi -> jangan buat usulan berdasarkan asumsi yang salah.
    if issues:
        return MultiPlan(params, (), 0, 0,
                         tuple((r, 0, 0, 0) for r in ROLES),
                         (), tuple(dict.fromkeys(issues)), (), demand)

    days = (params.begin + timedelta(days=d)
            for d in range((params.end - params.begin).days + 1))
    for day in days:
        if day.isoweekday() not in params.weekdays:
            continue
        for shift in sorted(shifts, key=lambda s: (s['start_time'], s['id'])):
            for role, locations, needed in (
                ('LOKET', counters, 1),
                ('POLI', clinics, params.poli_needed),
                ('DOKTER', clinics, 1),
            ):
                for target in locations:
                    label = f'{day} · {shift["name"]} · {role} · {target["name"]}'
                    location_id = target['id']
                    doc = role == 'DOKTER'
                    live = [r for r in daily if _live(r) and
                            _fits(r, role, day, shift['id'], location_id, clinic=doc)]
                    assigned = min(needed, len(live))
                    requirement[role] += needed
                    fulfilled[role] += assigned
                    if assigned == needed:
                        if doc:
                            sessions.add((day, location_id, shift['id']))
                        continue

                    cancelled = any(not _live(r) and
                                    _fits(r, role, day, shift['id'], location_id, clinic=doc)
                                    for r in daily)
                    if cancelled:
                        missing.append(label + ': ada riwayat dibatalkan/diganti; perbaiki manual.')
                        continue
                    if _weekly_for(snap, role, day, shift['id'], location_id):
                        missing.append(label + ': ada pola mingguan lama, tetapi belum menjadi penugasan harian.')
                        continue

                    candidates = ([target] if not doc else
                                  [r for r in rooms if r.get('clinic_id') == location_id])
                    # Kalau satu ruang bentrok, coba ruang alternatif milik Poli sama.
                    proposals = []
                    for loc in candidates:
                        plan = _slot_plan(params, snap, daily, role, day, shift, loc,
                                          needed if not doc else 1)
                        if plan.issues:
                            issues.extend(plan.issues)
                        if plan.new:
                            proposals = list(plan.new)
                            break
                    if not proposals:
                        if not any(r['is_active'] and r['role'] == role for r in users):
                            reason = 'petugas aktif tidak tersedia'
                        else:
                            reason = 'tidak ada petugas/ruang yang memenuhi aturan bentrok, istirahat, dan hari kerja'
                        missing.append(label + ': ' + reason + '.')
                        continue

                    for assignment in proposals:
                        new.append(assignment)
                        daily.append(_synthetic(assignment))
                        fulfilled[role] += 1
                        created[role] += 1
                        if doc:
                            sessions.add((day, location_id, shift['id']))
                    if len(proposals) < needed - assigned:
                        missing.append(label + ': kekurangan petugas untuk slot ini.')

    all_sessions = tuple(sorted(sessions - existing_sessions))
    by_role = tuple((role, requirement[role], fulfilled[role], created[role])
                    for role in ROLES)
    total = sum(requirement.values())
    covered = sum(fulfilled.values())
    # Gabungkan jadwal HARlAN yang sudah tersimpan dengan usulan baru.
    # Pola mingguan tidak masuk sebagai "SUDAH ADA" karena belum tentu disimpan.
    visible = []
    shifts_selected = {s['id'] for s in shifts}
    counter_ids = {c['id'] for c in counters}
    clinic_ids = {c['id'] for c in clinics}
    for row in snap['daily']:
        if (row['status'] != 'TERJADWAL'
                or row['shift_id'] not in shifts_selected
                or not params.begin <= row['work_date'] <= params.end
                or row['work_date'].isoweekday() not in params.weekdays):
            continue
        role = row['duty_type']
        relevant = ((role == 'LOKET' and row.get('counter_id') in counter_ids)
                    or (role == 'POLI' and row.get('clinic_id') in clinic_ids)
                    or (role == 'DOKTER' and row.get('target_clinic') in clinic_ids))
        if relevant:
            visible.append((row['work_date'], role, row.get('staff', 'Petugas'),
                            row.get('shift', 'Shift'), row.get('location', '—'),
                            'SUDAH ADA'))
    for item in new:
        visible.append((item.day, item.role, item.staff, item.shift,
                        item.location, 'USULAN BARU'))
    visible.sort(key=lambda x: (x[0], x[3], ROLES.index(x[1]), x[4], x[2]))
    return MultiPlan(params, tuple(new), total, covered, by_role,
                     tuple(missing), tuple(dict.fromkeys(issues)),
                     all_sessions, demand, tuple(visible))


def preview(session, begin, end, shift_id=0, counter_id=0, clinic_id=0,
            poli_needed=1, max_days=5, rest_hours=12,
            weekdays='1,2,3,4,5,6,7'):
    require_role(session, 'ADMIN')
    params = validate(begin, end, shift_id, counter_id, clinic_id,
                      poli_needed, max_days, rest_hours, weekdays)
    with open_connection(load_settings()) as conn:
        with conn.cursor() as cur:
            cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        _authorize(conn, session)
        snap = repo.snapshot(conn, params.begin, params.end)
        validate(begin, end, shift_id, counter_id, clinic_id,
                 poli_needed, max_days, rest_hours, weekdays,
                 today=snap['today'])
        return propose(params, snap)


def generate(session, expected: MultiPlan) -> MultiResult:
    require_role(session, 'ADMIN')
    if not isinstance(expected, MultiPlan) or not expected.safe_to_save:
        raise AdminValidationError('Preview jadwal tiga role belum lengkap/valid. Tidak ada data disimpan.')
    p = expected.params
    with open_connection(load_settings()) as conn:
        _authorize(conn, session)
        repo.lock_for_generate(conn)
        _authorize(conn, session)
        snap = repo.snapshot(conn, p.begin, p.end)
        validate(p.begin, p.end, p.shift_id, p.counter_id, p.clinic_id,
                 p.poli_needed, p.max_days, p.rest_hours,
                 ','.join(map(str, p.weekdays)), today=snap['today'])
        actual = propose(p, snap)
        if actual != expected:
            raise AdminValidationError('Data petugas/jadwal berubah sejak preview. Buat preview ulang.')
        if not actual.safe_to_save:
            raise AdminValidationError('Rencana sudah tidak lengkap. Tidak ada data disimpan.')
        for item in actual.new:
            repo.save_assignment(conn, item, session.user_id)
        count = sum(repo.save_session(conn, key, session.user_id)
                    for key in actual.sessions)
        return MultiResult(len(actual.new), count)
