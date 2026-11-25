"""AUTO-SCHEDULE-001: usulan otomatis dari parameter, bukan input petugas per petugas.

Preview read-only; generate menilai ulang kondisi DB setelah mengunci data dan
hanya menyimpan jadwal lengkap. Jadwal lama/riwayat tidak diubah.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from ..config import load_settings
from ..db import open_connection
from ..repositories import auto_schedule_repo as repo
from ..utils.permissions import require_role
from .admin_service import AdminValidationError, _authorize, _date
from .schedule_service import bounds
from .staff_availability_planning_02c import (
    normalize_exceptions, eligible_for_slot, affected_assignment_ids,
)

ROLES = ('LOKET', 'POLI', 'DOKTER')
_LOCATION_FIELD = {'LOKET':'counter_id', 'POLI':'clinic_id', 'DOKTER':'room_id'}


@dataclass(frozen=True)
class Params:
    role: str
    begin: date
    end: date
    needed: int = 1
    max_days: int = 5
    rest_hours: int = 12
    shift_id: int = 0
    location_id: int = 0
    weekdays: tuple[int, ...] = (1,2,3,4,5)


@dataclass(frozen=True)
class Assignment:
    day: date
    role: str
    user_id: int
    staff: str
    shift_id: int
    shift: str
    start_time: object
    end_time: object
    location_id: int
    location: str
    clinic_id: int | None = None


@dataclass(frozen=True)
class Plan:
    params: Params
    new: tuple[Assignment, ...]
    covered: int
    missing: tuple[str, ...]
    issues: tuple[str, ...]
    sessions: tuple[tuple, ...]
    workloads: tuple[tuple[str, int], ...]
    total_slots: int

    @property
    def safe_to_save(self):
        return bool(self.new) and not self.missing and not self.issues


@dataclass(frozen=True)
class Result:
    assignments: int
    sessions: int


def _int(value, name, minimum, maximum):
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise AdminValidationError(f'{name} harus angka bulat.') from exc
    if isinstance(value, bool) or not minimum <= number <= maximum:
        raise AdminValidationError(f'{name} harus {minimum}–{maximum}.')
    return number


def validate(role, begin, end, needed=1, max_days=5, rest_hours=12,
             shift_id=0, location_id=0, weekdays="1,2,3,4,5", *, today=None):
    if role not in ROLES:
        raise AdminValidationError('Jenis penugasan harus LOKET, POLI, atau DOKTER.')
    first, last = _date(begin, 'Tanggal awal'), _date(end, 'Tanggal akhir')
    if today is not None:
        bounds(today, first, last)  # Sama dengan generator yang sudah berjalan.
    elif first > last or (last-first).days >= 31:
        raise AdminValidationError('Rentang harus berurutan, maksimal 31 hari.')
    needed = _int(needed, 'Kebutuhan per lokasi dan shift', 1, 3)
    if needed > 1 and role != 'POLI':
        raise AdminValidationError('Satu Loket atau ruang Dokter hanya untuk satu petugas per shift.')
    shift_id = _int(shift_id, 'Shift pilihan', 0, 100000000)
    location_id = _int(location_id, 'Lokasi pilihan', 0, 100000000)
    try:
        days = tuple(sorted({int(x.strip()) for x in str(weekdays).split(',')}))
    except ValueError as exc:
        raise AdminValidationError('Hari pelayanan: tulis angka 1–7, pisahkan koma.') from exc
    if not days or any(day < 1 or day > 7 for day in days):
        raise AdminValidationError('Hari pelayanan harus menggunakan angka 1 (Senin) sampai 7 (Minggu).')
    return Params(role, first, last, needed,
                  _int(max_days, 'Maksimal hari kerja per 7 hari', 1, 7),
                  _int(rest_hours, 'Jeda antarshift (jam)', 0, 24),
                  shift_id, location_id, days)


def _task(row, day, source='daily'):
    role = row['duty_type']
    loc_id = row.get(_LOCATION_FIELD.get(role, 'none'))
    if loc_id is None:
        return None
    start, end = row['start_time'], row['end_time']
    return {
        'day': day, 'role': role, 'user_id': row['user_id'],
        'shift_id': row['shift_id'], 'location_id': loc_id,
        'start': datetime.combine(day, start),
        'end': datetime.combine(day, end), 'source': source,
    }


def _candidate_task(item):
    return {'day':item.day, 'role':item.role, 'user_id':item.user_id,
            'shift_id':item.shift_id, 'location_id':item.location_id,
            'start':datetime.combine(item.day,item.start_time),
            'end':datetime.combine(item.day,item.end_time), 'source':'new'}


def _overlap(a, b):
    return a['start'] < b['end'] and b['start'] < a['end']


def _same_assignment(a, b):
    return (a['day'],a['role'],a['user_id'],a['shift_id'],a['location_id']) == (
            b['day'],b['role'],b['user_id'],b['shift_id'],b['location_id'])


def _allowed_for_staff(user_id, day, start, end, tasks, max_days, rest_hours):
    current_start = datetime.combine(day, start)
    current_end = datetime.combine(day, end)
    mine = [x for x in tasks if x['user_id']==user_id]
    for x in mine:
        if current_start < x['end'] and x['start'] < current_end:
            return False
        gap = ((current_start-x['end']) if current_start>=x['end'] else
               (x['start']-current_end))
        if gap.total_seconds() < rest_hours*3600:
            return False
    # Rolling window: cek semua jendela tujuh hari yang memuat hari kandidat.
    dates = {x['day'] for x in mine}
    dates.add(day)
    for offset in range(7):
        low = day - timedelta(days=offset)
        if sum(low <= d < low+timedelta(days=7) for d in dates) > max_days:
            return False
    return True


def propose(params: Params, snapshot: dict) -> Plan:
    """Algoritme deterministik. Tidak SQL, tidak INSERT, dan tidak memilih acak."""
    role = params.role
    staff = sorted((u for u in snapshot['users'] if u['is_active'] and u['role']==role),
                   key=lambda u:(u['id'], u['full_name']))
    shifts = sorted((s for s in snapshot['shifts'] if s['is_active']
                     and (not params.shift_id or s['id']==params.shift_id)),
                    key=lambda s:(s['start_time'], s['id']))
    locations = sorted((l for l in snapshot['locations'] if l['is_active']
                        and (not params.location_id or l['id']==params.location_id)),
                       key=lambda l:(l['name'], l['id']))
    issues = []
    exceptions = normalize_exceptions(snapshot.get('unavailability', ()))
    affected = affected_assignment_ids(snapshot['daily'], exceptions, params.begin, params.end)
    if affected:
        issues.append('PERLU PENGGANTI: penugasan #' + ', #'.join(map(str, affected)) +
                      ' terdampak pengecualian petugas. Tinjau sebelum generate.')
    if not staff: issues.append(f'Tidak ada petugas {role} aktif.')
    if not shifts: issues.append('Tidak ada shift aktif.')
    if not locations: issues.append(f'Tidak ada lokasi {role} aktif.')
    if any(s['end_time'] <= s['start_time'] for s in shifts):
        issues.append('Ada shift lintas tengah malam/berakhir sebelum mulai; belum didukung generator ini.')
    # Cegah perencanaan berdasarkan shift yang belum bisa diproses secara aman.
    if issues:
        return Plan(params, (), 0, (), tuple(issues), (), (), 0)

    all_tasks = []
    history = []
    # Hindari tugas lama hilang ketika generator mencari orang yang masih sibuk.
    for row in snapshot['daily']:
        task = _task(row, row['work_date'])
        if task is None: continue
        if row['status']=='TERJADWAL':
            all_tasks.append(task)
            if (row['duty_type']==role and params.begin<=row['work_date']<=params.end
                    and (row.get('role', role)!=role or not row.get('account_active',True)
                         or not row.get('shift_active',True) or not row.get('location_active',True))):
                issues.append(f'{row["work_date"]}: penugasan lama {role} tidak lagi valid; periksa master data.')
        else:
            history.append(task)

    # Jadwal mingguan lama dihitung sebagai reservasi. Tidak diedit/diubah.
    for row in snapshot['weekly']:
        if row['duty_type']==role and (row.get('role',role)!=role
                or not row.get('account_active',True) or not row.get('shift_active',True)
                or not row.get('location_active',True)):
            issues.append('Ada Jadwal Mingguan '+role+' yang master petugas/shift/lokasinya tidak valid.')
        if row['start_time'] >= row['end_time']:
            issues.append('Ada Jadwal Mingguan dengan shift lintas tengah malam.')
            continue
        for n in range((params.end-params.begin).days+1):
            day = params.begin+timedelta(days=n)
            if (day.isoweekday()!=row['weekday'] or day<row['valid_from']
                    or (row['valid_until'] and day>row['valid_until'])):
                continue
            # Penugasan asal yang dibatalkan/diganti tidak boleh dihidupkan lagi.
            if any(d['work_date']==day and d['status']!='TERJADWAL' and
                   (d.get('weekly_schedule_id')==row['id'] or
                    (d['user_id']==row['user_id'] and d['shift_id']==row['shift_id'] and
                     d['duty_type']==row['duty_type'] and
                     d.get(_LOCATION_FIELD.get(row['duty_type'])) ==
                     row.get(_LOCATION_FIELD.get(row['duty_type']))))
                   for d in snapshot['daily']):
                continue
            task = _task(row, day, 'weekly')
            if task and not any(_same_assignment(task, x) for x in all_tasks):
                all_tasks.append(task)

    # Jangan diam-diam menyetujui jadwal mingguan yang bertabrakan dengan data harian.
    for index, left in enumerate(all_tasks):
        if left['source']!='weekly': continue
        for right in all_tasks[:index]:
            if _overlap(left,right) and (left['user_id']==right['user_id'] or
                (left['role']==right['role'] and left['location_id']==right['location_id']
                 and left['role'] in ('LOKET','DOKTER'))):
                issues.append(f'Jadwal Mingguan lama bertabrakan pada {left["day"]}.')
                break

    added = []
    missing = []
    covered = 0
    total_slots = 0
    for n in range((params.end-params.begin).days+1):
        day = params.begin+timedelta(days=n)
        if day.isoweekday() not in params.weekdays:
            continue
        for shift in shifts:
            for loc in locations:
                total_slots += params.needed
                in_slot = [t for t in all_tasks if t['day']==day and t['role']==role
                           and t['shift_id']==shift['id'] and t['location_id']==loc['id']]
                covered += min(params.needed,len(in_slot))
                for _ in range(max(0,params.needed-len(in_slot))):
                    # Pernah dibatalkan/diganti? Tidak boleh menghidupkan slot yang sama.
                    if any(t['day']==day and t['role']==role and t['shift_id']==shift['id']
                           and t['location_id']==loc['id'] for t in history):
                        missing.append(f'{day} · {shift["name"]} · {loc["name"]}: riwayat pembatalan/penggantian.')
                        continue
                    slot_start=datetime.combine(day,shift['start_time'])
                    slot_end=datetime.combine(day,shift['end_time'])
                    # Loket/ruang hanya satu petugas meski jam shift berbeda tetapi tumpang tindih.
                    facility_blocked = role in ('LOKET','DOKTER') and any(
                        t['day']==day and t['role']==role and t['location_id']==loc['id']
                        and slot_start < t['end'] and t['start'] < slot_end for t in all_tasks)
                    if facility_blocked:
                        missing.append(f'{day} · {shift["name"]} · {loc["name"]}: lokasi dipakai shift lain.')
                        continue
                    eligible = [u for u in staff if _allowed_for_staff(
                        u['id'],day,shift['start_time'],shift['end_time'],
                        all_tasks,params.max_days,params.rest_hours)
                        and eligible_for_slot(u['id'], day, shift['start_time'],
                                              shift['end_time'], exceptions)]
                    if not eligible:
                        missing.append(f'{day} · {shift["name"]} · {loc["name"]}: petugas tidak mencukupi.')
                        continue
                    def ranking(u):
                        mine=[t for t in all_tasks if t['user_id']==u['id']]
                        period_count=sum(params.begin<=t['day']<=params.end for t in mine)
                        shift_count=sum(params.begin<=t['day']<=params.end and t['shift_id']==shift['id'] for t in mine)
                        consecutive = int(any(t['day']==day-timedelta(days=1) for t in mine))
                        return (period_count, shift_count, consecutive, u['id'])
                    winner=min(eligible,key=ranking)
                    item=Assignment(day,role,winner['id'],winner['full_name'],shift['id'],
                        shift['name'],shift['start_time'],shift['end_time'],loc['id'],
                        loc['name'],loc.get('clinic_id') if role=='DOKTER' else None)
                    added.append(item)
                    all_tasks.append(_candidate_task(item))

    previous = {(s['service_date'],s['clinic_id'],s['shift_id']) for s in snapshot['sessions']}
    sessions = tuple(sorted({(a.day,a.clinic_id,a.shift_id) for a in added
                             if a.role=='DOKTER' and a.clinic_id is not None}-previous))
    workloads = tuple((u['full_name'],sum(t['user_id']==u['id'] and params.begin<=t['day']<=params.end
                                          for t in all_tasks)) for u in staff)
    return Plan(params,tuple(added),covered,tuple(missing),tuple(dict.fromkeys(issues)),
                sessions,workloads,total_slots)


def preview(session, role, begin, end, needed=1, max_days=5, rest_hours=12,
            shift_id=0, location_id=0, weekdays="1,2,3,4,5"):
    require_role(session,'ADMIN')
    params=validate(role,begin,end,needed,max_days,rest_hours,shift_id,location_id,weekdays)
    with open_connection(load_settings()) as conn:
        with conn.cursor() as cur:
            cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        _authorize(conn,session)
        snap=repo.snapshot(conn,params.begin,params.end,params.role)
        validate(role,begin,end,needed,max_days,rest_hours,shift_id,location_id,weekdays,today=snap['today'])
        return propose(params,snap)


def generate(session, expected: Plan) -> Result:
    """Konfirmasi dengan optimistic recheck + locking setara generator lama."""
    require_role(session,'ADMIN')
    if not isinstance(expected,Plan):
        raise AdminValidationError('Preview penugasan tidak valid.')
    params=expected.params
    if not expected.safe_to_save:
        raise AdminValidationError('Preview belum lengkap/aman. Tidak ada data disimpan.')
    with open_connection(load_settings()) as conn:
        _authorize(conn,session)
        repo.lock_for_generate(conn)
        _authorize(conn,session)
        snap=repo.snapshot(conn,params.begin,params.end,params.role)
        validate(params.role,params.begin,params.end,params.needed,
                 params.max_days,params.rest_hours,params.shift_id,params.location_id,
                 ','.join(map(str,params.weekdays)),today=snap['today'])
        actual=propose(params,snap)
        if actual != expected:
            raise AdminValidationError('Data jadwal berubah sejak preview. Ulangi preview.')
        if not actual.safe_to_save:
            raise AdminValidationError('Penugasan belum lengkap. Tidak ada data disimpan.')
        for item in actual.new:
            repo.save_assignment(conn,item,session.user_id)
        sessions=sum(repo.save_doctor_session(conn,key,session.user_id) for key in actual.sessions)
        return Result(len(actual.new),sessions)
