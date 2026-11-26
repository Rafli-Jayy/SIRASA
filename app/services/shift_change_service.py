"""Evaluate a daily time change with neighboring operating dates; no writes."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from ..repositories import shift_change_repo as repo
from ..repositories import schedule_calendar_repo as calendar_repo
from ..repositories import scheduling_inputs_repo as inputs
from ..repositories import scheduling_generator_repo as generator
from ..utils.permissions import require_role
from . import scheduling_management_service as management
from . import schedule_calendar_service as calendar
from .scheduling_rules import (ShiftWindow, WIB, normal_change_deadline,
                               validate_normal_change, validate_shift_gap)


@dataclass(frozen=True)
class Impact:
    day: date
    daily_id: int
    shift_id: int
    index: int | None
    old: ShiftWindow
    new: ShiftWindow
    deadline: datetime
    assignment_ids: tuple[int, ...]
    blockers: tuple[str, ...]

    @property
    def valid(self):
        """Only business preflight; never permission to persist."""
        return not self.blockers


def evaluate(*, now, day, daily_id, start, end, shifts, duties, sessions,
             leave, locations, eligibility, masters):
    if type(day) is not date or type(daily_id) is not int or daily_id <= 0:
        raise ValueError('Pilih tanggal dan shift harian yang sah.')
    target = next((s for s in shifts if s.daily_id == daily_id and s.day == day), None)
    if target is None:
        raise ValueError('Shift harian tidak ditemukan. Jadwal lama tanpa identitas belum dapat diubah.')
    old = ShiftWindow(day, target.start, target.end)
    new = ShiftWindow(day, start, end)
    blockers = []
    if target.status != 'TERBUKA':
        blockers.append('Shift sudah ditutup atau tidak terbuka.')
    if old == new:
        blockers.append('Jam baru sama dengan jam sebelumnya.')
    try:
        validate_normal_change(now, old=old, new=new)
    except ValueError as exc:
        blockers.append(str(exc))
    for other in shifts:
        if abs((other.day - day).days) > 2 or other.daily_id == daily_id:
            continue
        if other.day != day and other.daily_id is None and not other.active:
            # Historical legacy rows without active duties cannot block another date.
            continue
        if other.status == 'DITUTUP':
            if other.active:
                blockers.append(f'{other.label}: shift ditutup masih memiliki penugasan aktif.')
            continue
        if other.daily_id is None:
            blockers.append(f'{other.label}: identitas jadwal lama belum lengkap.')
        try:
            validate_shift_gap(new, ShiftWindow(other.day, other.start, other.end))
        except ValueError as exc:
            blockers.append(f'{other.label}: {exc}')
    master = next((m for m in masters if m['id'] == target.shift_id), None)
    if not master or not master['is_active']:
        blockers.append('Pilihan jam asal tidak aktif atau tidak ditemukan.')
    selected = tuple(d for d in duties if d['shift_id'] == target.shift_id)
    active = tuple(d for d in selected if d['status'] == 'TERJADWAL')
    if not active:
        blockers.append('Tidak ada penugasan aktif pada shift ini.')
    if any(d['has_attendance'] for d in selected):
        blockers.append('Shift memiliki riwayat check-in; perubahan normal tidak tersedia.')
    if any(s['shift_id'] == target.shift_id for s in sessions):
        blockers.append('Shift sudah memiliki sesi Poli; perlu penanganan operasional tersendiri.')
    active_locations = {(r['duty_type'], r['id']) for r in locations if r['is_active']}
    fields = {'LOKET': 'counter_id', 'POLI': 'clinic_id', 'DOKTER': 'room_id'}
    start_local, end_local = new.starts_at.replace(tzinfo=None), new.ends_at.replace(tzinfo=None)
    for d in active:
        label = f"Penugasan #{d['id']}"
        role = d['duty_type']
        field = fields.get(role)
        if not d['is_active'] or d['role'] != role or field is None:
            blockers.append(f'{label}: akun atau role tidak memenuhi syarat.')
        if field is not None and (role, d[field]) not in active_locations:
            blockers.append(f'{label}: fasilitas tidak aktif.')
        if role == 'DOKTER' and d['user_id'] not in eligibility.get(d['room_id'], ()):
            blockers.append(f'{label}: dokter tidak memenuhi kualifikasi ruangan.')
        if any(l['staff_user_id'] == d['user_id'] and l['starts_at'] < end_local
               and l['ends_at'] > start_local for l in leave):
            blockers.append(f'{label}: jam baru bertabrakan dengan izin petugas.')
        if any(a['id'] != d['id'] and a['user_id'] == d['user_id'] and a['status'] == 'TERJADWAL'
               for a in duties):
            blockers.append(f'{label}: petugas memiliki penugasan lain pada hari ini; perlu pemeriksaan shift tambahan.')
    return Impact(day, daily_id, target.shift_id, target.index, old, new,
                  normal_change_deadline(old=old, new=new), tuple(d['id'] for d in active),
                  tuple(dict.fromkeys(blockers)))


def read_impact(conn, now, day, daily_id, start, end, *, duties=None):
    """Shared input snapshot for preview and locked save revalidation."""
    if type(day) is not date or day < date.min + timedelta(days=2) or day > date.max - timedelta(days=3):
        raise ValueError('Tanggal tidak mendukung pemeriksaan lintas hari.')
    begin, end_day = day - timedelta(days=2), day + timedelta(days=2)
    daily, assignments = calendar_repo.read(conn, begin, end_day)
    shifts = calendar.build_calendar(now, begin, end_day, daily, assignments, {}).shifts
    return evaluate(now=now, day=day, daily_id=daily_id, start=start, end=end,
                    shifts=shifts, duties=repo.duties(conn, day) if duties is None else duties,
                    sessions=repo.sessions(conn, day),
                    leave=inputs.unavailability(conn, datetime.combine(day, time.min),
                        datetime.combine(day + timedelta(days=2), time.min)),
                    locations=inputs.locations(conn), eligibility=generator.doctor_room_eligibility(conn),
                    masters=inputs.shifts(conn))


def preview(session, day, daily_id, start, end):
    require_role(session, 'ADMIN')
    if type(day) is not date:
        raise ValueError('Tanggal tidak valid.')
    with management._connect() as conn:
        inputs.begin_read_only(conn)
        management._authorized(conn, session)
        now = generator.database_now(conn).astimezone(WIB)
        return read_impact(conn, now, day, daily_id, start, end)
