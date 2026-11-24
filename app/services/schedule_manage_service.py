"""AUTO-SCHEDULE-002: preview dan perubahan jadwal ADMIN yang aman.

Tidak menghapus penugasan, kehadiran, sesi, atau transaksi pelayanan.
Perubahan memakai pengganti berantai agar jejak penugasan lama tetap utuh.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from ..config import load_settings
from ..db import open_connection
from ..repositories import schedule_manage_repo as repo
from ..utils.permissions import require_role
from .admin_service import AdminValidationError, _authorize, _date

ACTIONS = ('GANTI_PETUGAS', 'UBAH_SHIFT', 'PINDAH_LOKASI', 'BATALKAN')
LOCATION_KEY = {'LOKET': 'counter_id', 'POLI': 'clinic_id', 'DOKTER': 'room_id'}
REST_HOURS = 12
MAX_DAYS = 5


@dataclass(frozen=True)
class ChangePlan:
    source_id: int
    action: str
    request: int
    reason: str
    fingerprint: tuple
    work_date: date
    role: str
    old_summary: str
    new_summary: str
    user_id: int | None
    shift_id: int | None
    location_id: int | None
    issues: tuple[str, ...]

    @property
    def safe_to_save(self):
        return not self.issues


def _id(value):
    try:
        parsed = int(value)
    except (ValueError, TypeError) as exc:
        raise AdminValidationError('ID penugasan/pilihan harus angka.') from exc
    if isinstance(value, bool) or parsed < 0:
        raise AdminValidationError('ID penugasan/pilihan tidak valid.')
    return parsed


def _reason(value):
    reason = str(value or '').strip()
    if len(reason) < 3 or len(reason) > 200:
        raise AdminValidationError('Alasan perubahan wajib 3–200 karakter.')
    return reason


def _fingerprint(row):
    keys = ('id','user_id','work_date','shift_id','duty_type','counter_id',
            'clinic_id','room_id','status','weekly_schedule_id',
            'replaces_assignment_id','has_attendance','has_replacement',
            'doctor_session_has_visits')
    return tuple(row.get(k) for k in keys)


def _summary(day, name, shift, location):
    return f'{day} · {name} · {shift} · {location}'


def _overlap(a_start, a_end, b_start, b_end):
    return a_start < b_end and b_start < a_end


def _all_tasks(snapshot):
    """Baca tugas aktif dan reservasi mingguan dalam ±7 hari target."""
    target = snapshot['target']
    center = target['work_date']
    daily = snapshot['daily']
    result = []
    active_keys = set()
    for row in daily:
        if row['status'] != 'TERJADWAL' or row['id'] == target['id']:
            continue
        if row['start_time'] >= row['end_time']:
            continue
        result.append((row['user_id'], row['work_date'], row['start_time'],
                       row['end_time'], row['duty_type'],
                       row.get(LOCATION_KEY.get(row['duty_type'], 'station_id'))))
        active_keys.add((row['user_id'], row['work_date'], row['shift_id'],
                         row['duty_type'], row.get(LOCATION_KEY.get(row['duty_type'], 'station_id'))))
    for weekly in snapshot['weekly']:
        if weekly['start_time'] >= weekly['end_time']:
            continue
        for n in range(-7, 8):
            day = center + timedelta(days=n)
            if (day == center and
                (weekly['id'] == target.get('weekly_schedule_id') or
                 (weekly['user_id'] == target['user_id'] and
                  weekly['shift_id'] == target['shift_id'] and
                  weekly['duty_type'] == target['duty_type'] and
                  weekly.get(LOCATION_KEY.get(weekly['duty_type'], 'station_id')) ==
                  target.get(LOCATION_KEY.get(target['duty_type'], 'station_id'))))):
                # Pada tanggal perubahan, generator lama menghormati riwayat asal.
                continue
            if (day.isoweekday() != weekly['weekday'] or
                day < weekly['valid_from'] or
                (weekly['valid_until'] is not None and day > weekly['valid_until'])):
                continue
            loc = weekly.get(LOCATION_KEY.get(weekly['duty_type'], 'station_id'))
            key = (weekly['user_id'], day, weekly['shift_id'], weekly['duty_type'], loc)
            # Jadwal mingguan yang sudah menjadi harian dihitung satu kali.
            if key in active_keys:
                continue
            # Jika pernah dibatalkan/diganti pada tanggal ini, jangan direncanakan ulang.
            if any(d['work_date'] == day and d['status'] != 'TERJADWAL' and
                   (d.get('weekly_schedule_id') == weekly['id'] or
                    (d['user_id'], d['shift_id'], d['duty_type'],
                     d.get(LOCATION_KEY.get(d['duty_type'], 'station_id'))) ==
                    (weekly['user_id'],weekly['shift_id'],weekly['duty_type'],loc))
                   for d in daily):
                continue
            result.append((weekly['user_id'], day, weekly['start_time'],
                           weekly['end_time'], weekly['duty_type'], loc))
            active_keys.add(key)
    return result


def _issues_for_candidate(snapshot, user_id, shift, location_id, *, rest_hours=REST_HOURS,
                          max_days=MAX_DAYS):
    target = snapshot['target']
    role, day = target['duty_type'], target['work_date']
    start = datetime.combine(day, shift['start_time'])
    end = datetime.combine(day, shift['end_time'])
    errors = []
    existing = _all_tasks(snapshot)
    days_worked = {day}
    for uid, old_day, old_start, old_end, old_role, old_location in existing:
        old_begin = datetime.combine(old_day, old_start)
        old_finish = datetime.combine(old_day, old_end)
        if uid == user_id:
            days_worked.add(old_day)
            if _overlap(start, end, old_begin, old_finish):
                errors.append('Petugas sudah bertugas pada jam yang sama.')
            else:
                gap = min(abs((start-old_finish).total_seconds()),
                          abs((old_begin-end).total_seconds()))
                if gap < rest_hours*3600:
                    errors.append(f'Jeda petugas kurang dari {rest_hours} jam.')
        if (old_day == day and old_role == role and old_location == location_id
                and role in ('LOKET','DOKTER')
                and _overlap(start,end,old_begin,old_finish)):
            errors.append('Lokasi masih dipakai penugasan lain pada jam tersebut.')
    for offset in range(7):
        low = day-timedelta(days=offset)
        if sum(low <= dt < low+timedelta(days=7) for dt in days_worked) > max_days:
            errors.append(f'Petugas melebihi batas {max_days} hari kerja per 7 hari.')
            break
    return tuple(dict.fromkeys(errors))


def propose(snapshot, action, choice=0, reason=''):
    """Rencana murni: tanpa query atau perubahan DB, mudah diuji ulang."""
    if action not in ACTIONS:
        raise AdminValidationError('Jenis perubahan jadwal tidak dikenal.')
    choice, reason = _id(choice), _reason(reason)
    old = snapshot['target']
    role, day = old['duty_type'], old['work_date']
    old_summary = _summary(day,old['staff'],old['shift'],old['location'])
    problems=[]
    if old['status'] != 'TERJADWAL':
        problems.append('Penugasan bukan berstatus TERJADWAL.')
    if old['has_attendance']:
        problems.append('Penugasan sudah memiliki check-in/kehadiran; tidak boleh diganti langsung.')
    if old['has_replacement']:
        problems.append('Penugasan sudah memiliki riwayat pengganti.')
    if day < snapshot['today']:
        problems.append('Penugasan yang sudah lewat tidak dapat diubah.')
    if role not in LOCATION_KEY:
        problems.append('Penugasan legacy ini tidak didukung oleh pengelola baru.')
    if role == 'DOKTER' and action in ('UBAH_SHIFT','PINDAH_LOKASI'):
        problems.append('Shift/ruang Dokter terkait sesi Poli; gunakan Ganti Petugas dengan shift dan ruang tetap.')
    if role == 'DOKTER' and action == 'BATALKAN' and old['doctor_session_has_visits']:
        problems.append('Sesi Dokter sudah memiliki kunjungan; cari pengganti, jangan batalkan.')
    if action == 'BATALKAN':
        return ChangePlan(old['id'],action,choice,reason,_fingerprint(old),day,role,
                          old_summary,'Status baru: DIBATALKAN',None,None,None,
                          tuple(dict.fromkeys(problems)))

    new_user=old['user_id']
    new_shift=old['shift_id']
    location_key=LOCATION_KEY.get(role)
    new_location=old.get(location_key) if location_key else None
    if action=='GANTI_PETUGAS':
        if choice:
            new_user=choice
        else:
            eligible=[]
            for user in snapshot['users']:
                if user['id']==old['user_id'] or user['role']!=role or not user['is_active']:
                    continue
                shift = next((s for s in snapshot['shifts'] if s['id']==new_shift),None)
                if shift and not _issues_for_candidate(snapshot,user['id'],shift,new_location):
                    load=sum(row[0]==user['id'] for row in _all_tasks(snapshot))
                    eligible.append((load,user['id']))
            if eligible:
                new_user=min(eligible)[1]
            else:
                problems.append('Tidak ada petugas pengganti otomatis yang tersedia.')
                new_user=None
        if new_user==old['user_id']:
            problems.append('Pilih petugas lain untuk menggantikan petugas lama.')
    elif action == 'UBAH_SHIFT':
        new_shift=choice
        if not choice or choice==old['shift_id']:
            problems.append('Pilih shift baru yang berbeda.')
    elif action == 'PINDAH_LOKASI':
        new_location=choice
        if not choice or choice==old.get(location_key):
            problems.append('Pilih lokasi baru yang berbeda.')

    user=next((u for u in snapshot['users'] if u['id']==new_user),None)
    shift=next((s for s in snapshot['shifts'] if s['id']==new_shift),None)
    loc=next((l for l in snapshot['locations'] if l['id']==new_location),None)
    if not user or not user['is_active'] or user['role']!=role:
        problems.append('Petugas tujuan tidak aktif atau rolenya tidak sesuai.')
    if not shift or not shift['is_active'] or shift['end_time'] <= shift['start_time']:
        problems.append('Shift tujuan tidak aktif atau jamnya tidak valid.')
    if not loc or not loc['is_active']:
        problems.append('Lokasi tujuan tidak aktif atau tidak sesuai role.')
    if user and shift and loc and user['is_active'] and user['role']==role and shift['is_active'] and loc['is_active']:
        problems.extend(_issues_for_candidate(snapshot,new_user,shift,new_location))
    summary=_summary(day,user['full_name'] if user else 'Belum ditemukan',
                     shift['name'] if shift else 'Belum valid',
                     loc['name'] if loc else 'Belum valid')
    return ChangePlan(old['id'],action,choice,reason,_fingerprint(old),day,role,
                      old_summary,summary,new_user,new_shift,new_location,
                      tuple(dict.fromkeys(problems)))


def _range(begin, end, today):
    start, finish = _date(begin,'Tanggal awal'), _date(end,'Tanggal akhir')
    if start > finish or (finish-start).days >= 31:
        raise AdminValidationError('Rentang daftar maksimal 31 hari dan harus berurutan.')
    return start,finish


def list_assignments(session, begin, end):
    require_role(session,'ADMIN')
    start, finish = _range(begin,end,None)
    with open_connection(load_settings()) as conn:
        with conn.cursor() as cur:
            cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        _authorize(conn,session)
        return repo.list_assignments(conn,start,finish)


def preview(session, assignment_id, action, choice=0, reason=''):
    require_role(session,'ADMIN')
    assignment_id=_id(assignment_id)
    with open_connection(load_settings()) as conn:
        with conn.cursor() as cur:
            cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        _authorize(conn,session)
        snapshot=repo.snapshot(conn,assignment_id)
        if snapshot is None:
            raise AdminValidationError('Penugasan tidak ditemukan. Segarkan daftar.')
        return propose(snapshot,action,choice,reason)


def apply(session, expected: ChangePlan):
    require_role(session,'ADMIN')
    if not isinstance(expected,ChangePlan) or not expected.safe_to_save:
        raise AdminValidationError('Preview belum valid; perubahan tidak disimpan.')
    with open_connection(load_settings()) as conn:
        _authorize(conn,session)
        repo.lock_for_change(conn)
        _authorize(conn,session)
        snapshot=repo.snapshot(conn,expected.source_id,lock=True)
        if snapshot is None:
            raise AdminValidationError('Penugasan tidak ditemukan. Segarkan daftar.')
        actual=propose(snapshot,expected.action,expected.request,expected.reason)
        if actual != expected:
            raise AdminValidationError('Data penugasan berubah sejak preview. Periksa ulang.')
        if not actual.safe_to_save:
            raise AdminValidationError('Penugasan tidak aman diubah. Tidak ada data disimpan.')
        if actual.action=='BATALKAN':
            return repo.apply_cancel(conn, actual.source_id,session.user_id,actual.reason)
        return repo.apply_replace(conn,source_id=actual.source_id,admin_id=session.user_id,
                                  user_id=actual.user_id,work_date=actual.work_date,
                                  shift_id=actual.shift_id,role=actual.role,
                                  location_id=actual.location_id,reason=actual.reason,
                                  action=actual.action)


def history(session):
    require_role(session,'ADMIN')
    with open_connection(load_settings()) as conn:
        with conn.cursor() as cur:
            cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        _authorize(conn,session)
        return repo.change_history(conn)
