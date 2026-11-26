"""01F3A: darurat hari ini, sebelum shift, satu tugas tanpa riwayat pelayanan.
Tidak melakukan checkout paksa, perubahan retroaktif, atau bypass aturan lain.
"""
from dataclasses import dataclass
from ..utils.permissions import require_role
from . import staff_availability_service as leave
from . import staff_replacement_service as replacement
from .scheduling_rules import format_shift_clock, WIB

repo = replacement.repo
gen = replacement.gen
inputs = replacement.inputs
availability_repo = replacement.availability_repo
pub = replacement.pub


@dataclass(frozen=True)
class EmergencyPlan:
    resolution: replacement.ReplacementPlan
    reason: str


def options(session):
    """Daftar penugasan hari ini yang belum mulai; kelayakan final saat preview."""
    require_role(session, 'ADMIN')
    with leave._connect() as conn:
        inputs.begin_read_only(conn)
        leave._authorize(conn, session)
        now = gen.database_now(conn).astimezone(WIB)
        staff = {r['id']: r['full_name'] for r in availability_repo.staff(conn) if r['is_active']}
        result = []
        for row in gen.existing_assignments(conn, now.date(), now.date()):
            if row['duty_type'] not in ('LOKET', 'POLI', 'DOKTER') or row['user_id'] not in staff:
                continue
            if row['work_date'] != now.date() or row['start_time'] <= now.time().replace(tzinfo=None):
                continue
            result.append((row['id'], f"#{row['id']} · {staff[row['user_id']]} · {row['duty_type']} · {row['start_time']:%H:%M}–{format_shift_clock(row['end_time'],end=True)}"))
        return tuple(result)


def _plan(conn, session, assignment_id, reason):
    if type(assignment_id) is not int or assignment_id <= 0:
        raise leave.AvailabilityError('Pilih penugasan yang valid.')
    old = repo.duty(conn, assignment_id)
    if old is None or old['status'] != 'TERJADWAL' or old['duty_type'] not in ('LOKET', 'POLI', 'DOKTER'):
        raise leave.AvailabilityError('Penugasan aktif tidak ditemukan.')
    duty = replacement._duty_from_row(old)
    replacement._validate_emergency_window(gen.database_now(conn), duty.window)
    if old['has_attendance'] or old['has_session']:
        raise leave.AvailabilityError('Ada riwayat check-in atau sesi Poli; darurat aktif belum didukung.')
    staff_id = old['user_id']
    if staff_id in repo.open_attendance_staff(conn):
        raise leave.AvailabilityError('Petugas masih memiliki kehadiran terbuka; perubahan ditahan.')
    staff = next((r for r in availability_repo.staff(conn) if r['id'] == staff_id and r['is_active'] and r['role'] == old['duty_type']), None)
    if staff is None:
        raise leave.AvailabilityError('Role atau status petugas tidak sesuai.')
    start = duty.window.starts_at.replace(tzinfo=None)
    end = duty.window.ends_at.replace(tzinfo=None)
    affected = tuple(r['id'] for r in availability_repo.affected(conn, staff_id, start, end))
    overlaps = tuple(r['id'] for r in availability_repo.overlaps(conn, staff_id, start, end))
    if affected != (assignment_id,) or overlaps:
        raise leave.AvailabilityError('Penugasan terdampak tidak tunggal atau izin aktif bertumpang tindih.')
    p = leave.LeavePreview(staff_id, start, end, staff['full_name'], staff['role'], affected, overlaps)
    resolution, current = replacement._plan_assignment(conn, session, p, assignment_id, emergency=True)
    return EmergencyPlan(resolution, reason), current


def preview(session, assignment_id, reason):
    require_role(session, 'ADMIN')
    reason = leave._reason(reason)
    with leave._connect() as conn:
        inputs.begin_read_only(conn)
        leave._authorize(conn, session)
        return _plan(conn, session, assignment_id, reason)[0]


def apply(session, plan, *, replacement_id=None, close=False, confirmed=False):
    require_role(session, 'ADMIN')
    if confirmed is not True or not isinstance(plan, EmergencyPlan):
        raise leave.AvailabilityError('Preview dan konfirmasi darurat Admin wajib.')
    reason = leave._reason(plan.reason)
    with leave._connect() as conn:
        repo.lock_changes(conn)
        leave._authorize(conn, session)
        current, old = _plan(conn, session, plan.resolution.assignment_id, reason)
        if current != plan:
            raise leave.AvailabilityError('Data berubah sejak preview darurat; periksa ulang.')
        r = current.resolution
        actor = session.user_id
        new_id, override_id = replacement._write_resolution(conn, r, old, actor, reason,
            replacement_id=replacement_id, close=close)
        pid = availability_repo.insert_period(conn, r.leave.staff_id, r.leave.start, r.leave.end, actor)
        availability_repo.audit(conn, actor, 'CREATE', pid, reason, None, {
            'mode': 'DARURAT_SEBELUM_SHIFT', 'staff_user_id': r.leave.staff_id,
            'starts_at': r.leave.start, 'ends_at': r.leave.end, 'old_assignment_id': r.assignment_id,
            'replacement_id': new_id, 'override_id': override_id})
        replacement._validate_emergency_window(gen.database_now(conn), r.slot.window)
        pub.notify_admin(conn)
        return replacement.ReplacementResult(pid, r.assignment_id, new_id, override_id)
