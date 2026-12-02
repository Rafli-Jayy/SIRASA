"""Append one existing master shift without mutating previous dates/shifts.

No custom hours or existing-shift mutation. Validate effective stored windows
across dates; preserve existing metadata and historical dependencies.
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from ..repositories import shift_append_repo as repo
from ..repositories import schedule_calendar_repo as calendar_repo
from ..repositories import routine_publish_repo as publish_repo
from ..repositories import routine_allocation_repo as allocation_repo
from ..repositories import scheduling_inputs_repo as inputs
from ..repositories import scheduling_generator_repo as gen
from ..repositories import scheduling_management_repo as cfg
from ..repositories import scheduling_publication_repo as writer
from ..utils.permissions import require_role
from . import routine_allocation_service as auto
from . import routine_publish_service as flow
from . import schedule_calendar_service as calendar
from . import scheduling_management_service as management
from . import snapshot_reader_compat as compat
from .scheduling_generator_service import read_neighbor_context
from .routine_schedule_service import RoutineShift
from .scheduling_rules import WIB, ShiftWindow, week_bounds, validate_normal_change, validate_shift_gap


class AppendError(ValueError):
    pass


@dataclass(frozen=True)
class Candidate:
    shift: RoutineShift
    reason: str = ''


@dataclass(frozen=True)
class Options:
    day: date
    existing: tuple
    candidates: tuple[Candidate, ...]
    period_id: int
    index: int | None


@dataclass(frozen=True)
class Plan:
    options: Options
    proposal: auto.DayProposal
    legacy: tuple
    names: tuple


def _options(conn, session, day):
    management._authorized(conn,session)
    if type(day) is not date:
        raise AppendError('Tanggal tidak valid.')
    now=gen.database_now(conn).astimezone(WIB)
    if day<now.date():
        raise AppendError('Tanggal sudah berlalu.')
    if 'Hari libur resmi' in allocation_repo.protected_dates(conn, day, day).get(day, ()):
        raise AppendError('Tanggal merupakan hari libur aktif. Batalkan libur melalui alur resmi terlebih dahulu.')
    begin,end=week_bounds(day)
    period=repo.period(conn,begin)
    daily,assign=calendar_repo.read(conn,day,day)
    shifts=calendar.build_calendar(now,begin,end,daily,assign,{}).on(day)
    if not period or not shifts or any(s.daily_id is None for s in shifts):
        raise AppendError('Identitas shift lama belum lengkap. Jadwal lama perlu rekonsiliasi sebelum ditambah.')
    if not any(s.status=='TERBUKA' and s.active for s in shifts):
        raise AppendError('Tidak ada shift terbuka dengan penugasan. Hari yang ditutup tidak dibuka otomatis.')
    if any(s.status=='DITUTUP' and s.active for s in shifts):
        raise AppendError('Ada shift ditutup tetapi masih memiliki penugasan aktif. Perlu pemeriksaan.')
    if period['status']=='PUBLISHED' and (period['published_from'] is None or day<period['published_from']):
        raise AppendError('Tanggal di luar cakupan periode terbit.')
    if period['status'] not in ('DRAFT','PUBLISHED'):
        raise AppendError('Status periode tidak dapat dikelola.')
    indices=[s.index for s in shifts]
    if period['status']=='DRAFT' and any(i is not None for i in indices):
        raise AppendError('Nomor shift pada jadwal yang belum terbit perlu pemeriksaan.')
    if any(i is None for i in indices):
        if period['status']=='PUBLISHED' or any(i is not None for i in indices):
            raise AppendError('Indeks shift lama belum konsisten. Perlu pemeriksaan.')
        # DRAFT metadata has no official identity index yet. Do not stage
        # indices out of chronological order before official publication.
        index=None
    else:
        index=max(indices)+1
        if index>2147483647:raise AppendError('Batas indeks shift tercapai.')
    by_id={s.shift_id:s for s in shifts}
    masters=inputs.shifts(conn)
    master_map={m['id']:m for m in masters}
    for s in shifts:
        m=master_map.get(s.shift_id)
        if not compat.matches_master(s,m) and not compat.verified_snapshot(conn,s,m):
            raise AppendError('Jam harian berbeda dari jam kerja yang digunakan sistem pelayanan. Perlu integrasi sebelum ditambah.')
    dependencies={r['shift_id'] for r in repo.dependencies(conn,day)}
    # Unknown legacy overrides/sessions can represent a closed facility or an
    # untracked shift; don't infer permission to schedule through them.
    unknown=dependencies-set(by_id)
    # Read both edges of the target date, including open snapshots without duties.
    duties, stored = read_neighbor_context(conn,day,day)
    neighbors={(sid,w) for sid,w in stored if w.work_date!=day}
    neighbors.update((e.shift_id,e.window) for e in duties if e.window.work_date!=day)
    candidates=[]
    for m in masters:
        if not m['is_active']:continue
        r=RoutineShift(day.isoweekday(),m['id'],m['name'],m['start_time'],m['end_time'])
        reason=''
        if r.shift_id in by_id:reason='Sudah tercatat pada tanggal ini.'
        elif unknown:reason='Ada kebutuhan atau sesi lama tanpa identitas shift; perlu pemeriksaan.'
        else:
            try:
                window=ShiftWindow(day,r.start,r.end)
                validate_normal_change(now,new=window)
                for s in shifts:
                    if s.status=='TERBUKA':
                        try:validate_shift_gap(ShiftWindow(day,s.start,s.end),window)
                        except ValueError as exc:raise AppendError(f'{s.name}: {exc}') from exc
                for sid,other in sorted(neighbors,key=lambda item:(item[1].starts_at,item[1].ends_at,item[0])):
                    try:validate_shift_gap(other,window)
                    except ValueError as exc:
                        raise AppendError(f'{other.work_date} / shift #{sid}: {exc}') from exc
            except ValueError as exc:reason=str(exc)
        candidates.append(Candidate(r,reason))
    return Options(day,shifts,tuple(candidates),period['id'],index)


def options(session,day):
    require_role(session,'ADMIN')
    with management._connect() as conn:
        inputs.begin_read_only(conn)
        return _options(conn,session,day)


def _prepare(conn,session,day,shift_id):
    if type(shift_id) is not int or shift_id<=0:raise AppendError('Pilihan jam tidak valid.')
    opt=_options(conn,session,day)
    c=next((x for x in opt.candidates if x.shift.shift_id==shift_id),None)
    if c is None:raise AppendError('Pilihan jam tidak tersedia.')
    if c.reason:raise AppendError(c.reason)
    begin,end=week_bounds(day)
    existing, stored = read_neighbor_context(conn,begin,end)
    window=ShiftWindow(day,c.shift.start,c.shift.end)
    used={e.user_id for e in existing if e.window.work_date==day}
    staff=[s for s in inputs.active_staff(conn) if s['id'] not in used]
    # _options validated all same-day open windows and protected closed history.
    # Filter the target date only, since the general allocator protects full days.
    # Same-day staff have already been excluded; keep all neighboring windows.
    proposal,=auto.build_preview((day,),now=gen.database_now(conn),versions=(),
        masters=inputs.shifts(conn),locations=inputs.locations(conn),
        room_clinics={r['id']:r['clinic_id'] for r in allocation_repo.rooms(conn)},
        staff=staff,periods=inputs.unavailability(conn,window.starts_at.replace(tzinfo=None),window.ends_at.replace(tzinfo=None)),
        eligibility=gen.doctor_room_eligibility(conn),protected={},
        existing=tuple(e for e in existing if e.window.work_date!=day),
        stored_windows=tuple((sid,w) for sid,w in stored if w.work_date!=day),special_shift=shift_id)
    weekly=[r for r in inputs.weekly_demands(conn,day,day) if r['shift_id']==shift_id]
    proposals,legacy=flow.reconcile_legacy((proposal,),weekly)
    return Plan(opt,proposals[0],legacy,tuple(sorted(allocation_repo.staff_names(conn).items())))


def preview(session,day,shift_id):
    require_role(session,'ADMIN')
    with management._connect() as conn:
        inputs.begin_read_only(conn)
        return _prepare(conn,session,day,shift_id)


def saveable(plan):
    return plan.proposal.state=='ADA USULAN' and bool(flow.proposed(plan.proposal))


def save(session,expected,*,confirmed=False):
    require_role(session,'ADMIN')
    if confirmed is not True or not isinstance(expected,Plan) or not saveable(expected):
        raise AppendError('Tidak ada penambahan shift yang disetujui.')
    day=expected.options.day
    with management._connect() as conn:
        publish_repo.lock_publish(conn)
        actual=_prepare(conn,session,day,expected.proposal.shifts[0].shift.shift_id)
        if actual!=expected:raise AppendError('Jadwal atau ketersediaan berubah. Periksa ulang usulan.')
        s=actual.proposal.shifts[0].shift
        window=ShiftWindow(day,s.start,s.end)
        validate_normal_change(gen.database_now(conn),new=window)
        did=repo.insert_daily(conn,actual.options.period_id,day,s,actual.options.index,session.user_id)
        cfg.audit(conn,session.user_id,'CREATE','daily_shifts',did,'UI-FLOW-004A: tambah shift tanpa mengubah jadwal lama')
        legacy={r[:4] for r in actual.legacy}; ids=[]
        for _,f in flow.proposed(actual.proposal):
            if (day,s.shift_id,f.role,f.location_id) not in legacy:
                oid=publish_repo.insert_need(conn,day,s.shift_id,f.role,f.location_id,session.user_id)
                cfg.audit(conn,session.user_id,'CREATE','operational_day_overrides',oid,'UI-FLOW-004A: kebutuhan shift tambahan')
            aid=writer.insert_assignment(conn,user_id=f.user_id,day=day,shift_id=s.shift_id,role=f.role,location_id=f.location_id,actor_id=session.user_id)
            cfg.audit(conn,session.user_id,'CREATE','duty_assignments',aid,'UI-FLOW-004A: penugasan shift tambahan disetujui Admin')
            ids.append(aid)
        validate_normal_change(gen.database_now(conn),new=window)
        writer.notify_admin(conn)
    return flow.Result(tuple(ids),(did,),(day,))
