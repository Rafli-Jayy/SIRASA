"""01F2A: satu izin/satu penugasan, tanpa shift tambahan atau sesi berjalan."""
from dataclasses import dataclass
from ..repositories import staff_replacement_repo as repo
from ..repositories import scheduling_generator_repo as gen
from ..repositories import scheduling_inputs_repo as inputs
from ..repositories import scheduling_publication_repo as pub
from ..repositories import staff_availability_repo as availability_repo
from ..utils.permissions import require_role
from . import staff_availability_service as leave
from .scheduling_inputs_service import _load_week_snapshot, DemandSlot
from .scheduling_generator_service import _duty_from_row, _key, read_neighbor_context
from .scheduling_rules import validate_normal_change, validate_normal_shift, validate_shift_gap, WIB, week_bounds


@dataclass(frozen=True)
class Candidate:
    user_id: int
    name: str
    planned_minutes: int


@dataclass(frozen=True)
class ReplacementPlan:
    leave: leave.LeavePreview
    assignment_id: int
    slot: DemandSlot
    candidates: tuple[Candidate, ...]
    blockers: tuple[str, ...]
    can_close: bool
    old_change_reason: str | None
    override_note: str | None


@dataclass(frozen=True)
class ReplacementResult:
    period_id: int
    old_assignment_id: int
    replacement_id: int | None
    override_id: int | None


def _plan(conn, session, staff_id, start, end):
    p = leave._preview(conn, staff_id, start, end)
    if p.overlaps: raise leave.AvailabilityError('Izin aktif bertumpang tindih.')
    if len(p.affected)!=1:
        raise leave.AvailabilityError('01F2A hanya memproses tepat satu penugasan terdampak; tidak ada perubahan.')
    return _plan_assignment(conn, session, p, p.affected[0])


def _validate_neighbor_windows(duty, duties, snapshots):
    """Do not ignore stored windows without assignments or adjacent dates."""
    windows = {(e.shift_id, e.window) for e in duties}
    windows.update(snapshots)
    for shift_id, other in sorted(windows, key=lambda x: (x[1].starts_at, x[1].ends_at, x[0])):
        if shift_id == duty.shift_id and other.work_date == duty.window.work_date:
            if other != duty.window:
                raise leave.AvailabilityError('Jam shift tidak konsisten.')
            continue
        validate_shift_gap(duty.window, other)


def _replacement_windows(duty, old, snapshots):
    """Read only open snapshots for the target day; never invent an edited window."""
    windows = {}
    for shift_id, window in snapshots:
        if window.work_date != duty.window.work_date:
            continue
        key = (window.work_date, shift_id)
        if key in windows:
            raise leave.AvailabilityError('Snapshot shift harian ganda.')
        windows[key] = window
    target = windows.get((duty.window.work_date, duty.shift_id))
    if old.get('daily_status') == 'TERBUKA':
        if target != duty.window:
            raise leave.AvailabilityError('Snapshot jam penugasan berubah atau tidak tersedia.')
    elif old.get('daily_status') is not None or target is not None:
        raise leave.AvailabilityError('Status snapshot penugasan tidak konsisten.')
    return windows


def _validate_emergency_window(now, window):
    validate_normal_shift(window)
    local = now.astimezone(WIB)
    if local.date() != window.work_date or local >= window.starts_at:
        raise leave.AvailabilityError("Darurat 01F3A hanya untuk hari ini sebelum shift dimulai (WIB).")


def _plan_assignment(conn, session, p, assignment_id, *, emergency=False):
    old = repo.duty(conn, assignment_id)
    staff_id = p.staff_id
    if old is None or old['id'] != assignment_id or old['status']!='TERJADWAL' or old['user_id']!=staff_id:
        raise leave.AvailabilityError('Penugasan bukan penugasan aktif yang dapat diganti.')
    if old['duty_type'] not in ('LOKET','POLI','DOKTER'):
        raise leave.AvailabilityError('Jenis tugas lama tidak didukung.')
    if not old.get('shift_active', False) or old.get('daily_status') == 'DITUTUP':
        raise leave.AvailabilityError('Shift tidak aktif atau sudah ditutup.')
    if old['has_attendance'] or old['has_session']:
        raise leave.AvailabilityError('Sudah ada riwayat check-in atau sesi Poli terkait; perubahan ditahan.')
    d = _duty_from_row(old)
    now = gen.database_now(conn)
    validate_normal_shift(d.window)
    if emergency:
        _validate_emergency_window(now, d.window)
    else:
        validate_normal_change(now,old=d.window,new=d.window)
    begin, end = week_bounds(d.window.work_date)
    duties, snapshots = read_neighbor_context(conn, begin, end)
    window_overrides = _replacement_windows(d, old, snapshots)
    week = _load_week_snapshot(conn, session, d.window.work_date,
                               window_overrides=window_overrides)
    slot = next((s for s in week.slots if _key(s)==d.key),None)
    if slot is None or slot.needed<=0 or slot.window!=d.window:
        raise leave.AvailabilityError('Penugasan tidak cocok dengan kebutuhan efektif aktif.')
    if slot.blockers:
        raise leave.AvailabilityError('Kebutuhan belum valid: '+' '.join(slot.blockers))
    _validate_neighbor_windows(d, duties, snapshots)
    same_day = [e for e in duties if e.window.work_date==d.window.work_date]
    if emergency and sum(e.user_id == staff_id for e in same_day) != 1:
        raise leave.AvailabilityError("Darurat multi-shift petugas belum didukung.")
    same_slot = [e for e in same_day if e.key==d.key]
    if len(same_slot)!=slot.needed or not any(e.assignment_id==d.assignment_id for e in same_slot):
        raise leave.AvailabilityError('Jumlah penugasan existing tidak sesuai kebutuhan; perlu review.')
    # Mirror generator global gap across distinct operational shift IDs.
    windows = {s.shift_id:s.window for s in week.slots if s.day==d.window.work_date and s.needed>0 and s.window is not None}
    for e in same_day:
        validate_normal_shift(e.window)
        if e.shift_id in windows and windows[e.shift_id]!=e.window:
            raise leave.AvailabilityError('Jam shift tidak konsisten.')
        windows[e.shift_id]=e.window
    ordered = sorted(windows.values(),key=lambda w:w.starts_at)
    for a,b in zip(ordered,ordered[1:]): validate_shift_gap(a,b)
    qualified = set(slot.role_available_ids)
    if d.duty_type=='DOKTER':
        mapping = gen.doctor_room_eligibility(conn)
        if d.location_id not in mapping: raise leave.AvailabilityError('Pemetaan ruang tidak tersedia.')
        qualified.intersection_update(mapping[d.location_id])
    if any(e.user_id not in qualified for e in same_slot if e.assignment_id!=d.assignment_id):
        raise leave.AvailabilityError('Penugasan lain pada slot ini perlu ditinjau.')
    ids = qualified - {staff_id} - {e.user_id for e in same_day} - repo.open_attendance_staff(conn)
    names = {r['id']:r['full_name'] for r in availability_repo.staff(conn) if r['is_active'] and r['role']==d.duty_type}
    candidates = tuple(sorted((Candidate(i,names[i],sum(int(e.window.duration.total_seconds())//60 for e in duties
        if e.user_id==i and week.begin <= e.window.work_date <= week.end))
        for i in ids if i in names),key=lambda c:(c.planned_minutes,c.user_id)))
    # No auto closure of a multi-person clinic or silent reduction in needed count.
    can_close = not candidates and slot.needed==1
    blockers = () if candidates or can_close else ('Tidak ada pengganti; penutupan slot multi-petugas belum didukung.',)
    override_note=None
    if slot.source=='OVERRIDE':
        detail=repo.override_detail(conn,slot.source_id)
        if detail is None or detail['needed']!=slot.needed:
            raise leave.AvailabilityError('Override tidak konsisten.')
        override_note=detail['change_note']
    return ReplacementPlan(p,d.assignment_id,slot,candidates,blockers,can_close,old.get('change_reason'),override_note),old


def preview(session, staff_id, start, end):
    require_role(session,'ADMIN')
    with leave._connect() as conn:
        inputs.begin_read_only(conn); leave._authorize(conn,session)
        return _plan(conn,session,staff_id,start,end)[0]


def apply(session, plan, reason, *, replacement_id=None, close=False, confirmed=False):
    require_role(session,'ADMIN')
    if confirmed is not True or not isinstance(plan,ReplacementPlan):
        raise leave.AvailabilityError('Preview dan konfirmasi Admin wajib.')
    reason=leave._reason(reason)
    if type(close) is not bool or (close and replacement_id is not None) or (not close and type(replacement_id) is not int):
        raise leave.AvailabilityError('Pilih tepat satu tindakan.')
    with leave._connect() as conn:
        repo.lock_changes(conn); leave._authorize(conn,session)
        current,old=_plan(conn,session,plan.leave.staff_id,plan.leave.start,plan.leave.end)
        if current!=plan: raise leave.AvailabilityError('Data berubah sejak preview; periksa ulang.')
        new_id, override_id = _write_resolution(conn, current, old, session.user_id, reason,
                                                replacement_id=replacement_id, close=close)
        actor=session.user_id
        pid=availability_repo.insert_period(conn,plan.leave.staff_id,plan.leave.start,plan.leave.end,actor)
        availability_repo.audit(conn,actor,'CREATE',pid,reason,None,
            {'staff_user_id':plan.leave.staff_id,'starts_at':plan.leave.start,'ends_at':plan.leave.end,
             'old_assignment_id':current.assignment_id,'replacement_id':new_id,'override_id':override_id})
        # Recheck clock just before commit; no human input held under locks.
        validate_normal_change(gen.database_now(conn),old=current.slot.window,new=current.slot.window)
        leave._validate(plan.leave.staff_id,plan.leave.start,plan.leave.end,gen.database_now(conn))
        pub.notify_admin(conn)
        return ReplacementResult(pid,current.assignment_id,new_id,override_id)


def _validate_resolution(current, *, replacement_id, close):
    if type(close) is not bool or (close and replacement_id is not None) or (not close and type(replacement_id) is not int):
        raise leave.AvailabilityError('Pilih tepat satu tindakan.')
    if current.blockers: raise leave.AvailabilityError(' '.join(current.blockers))
    if close and not current.can_close: raise leave.AvailabilityError('Penutupan tidak diizinkan selama pengganti tersedia atau slot multi-petugas.')
    if not close and replacement_id not in {c.user_id for c in current.candidates}:
        raise leave.AvailabilityError('Pengganti tidak memenuhi syarat.')


def _write_resolution(conn, current, old, actor, reason, *, replacement_id, close):
    _validate_resolution(current, replacement_id=replacement_id, close=close)
    status='DIBATALKAN' if close else 'DIGANTIKAN'
    repo.retire(conn,current.assignment_id,status,reason)
    repo.audit(conn,actor,'UPDATE','duty_assignments',current.assignment_id,reason,
               {'status':'TERJADWAL','change_reason':current.old_change_reason},{'status':status,'change_reason':reason})
    new_id=override_id=None
    if close:
        override_id=repo.close_slot(conn,current.slot,old,actor,reason)
        repo.audit(conn,actor,'UPDATE' if current.slot.source=='OVERRIDE' else 'CREATE',
                   'operational_day_overrides',override_id,reason,
                   {'needed':1,'source_id':current.slot.source_id,'change_note':current.override_note}, {'needed':0,'assignment_id':current.assignment_id,'change_note':reason})
    else:
        new_id=repo.insert_replacement(conn,old,replacement_id,actor,reason)
        repo.audit(conn,actor,'CREATE','duty_assignments',new_id,reason,None,
                   {'user_id':replacement_id,'replaces_assignment_id':current.assignment_id,'status':'TERJADWAL'})
    return new_id, override_id
