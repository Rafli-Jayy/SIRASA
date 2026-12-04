"""FLOW-004: save automatic assignments for eligible, unmanaged dates.

Existing dates are protected as a whole; official period publication is NOT
performed. DRAFT metadata and legacy-compatible assignments are atomic.
"""
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from ..repositories import routine_publish_repo as repo
from ..repositories import routine_allocation_repo as allocation_repo
from ..repositories import routine_policy_repo as policies
from ..repositories import scheduling_inputs_repo as inputs
from ..repositories import scheduling_generator_repo as gen
from ..repositories import scheduling_management_repo as cfg
from ..repositories import scheduling_publication_repo as writer
from ..utils.permissions import require_role
from . import scheduling_management_service as management
from . import routine_allocation_service as auto
from . import routine_policy_service as policy_service
from .routine_schedule_service import RoutineShift, build_routine
from .scheduling_rules import WIB, ShiftWindow, validate_normal_change, week_bounds


class FlowError(ValueError):
    pass


@dataclass(frozen=True)
class Request:
    days: tuple[date, ...]
    # Exact date + master IDs. Explicit temporary configuration takes priority.
    temporary: tuple[tuple[date, tuple[int, ...]], ...] = ()
    policy: policy_service.PolicyPreview | None = None


@dataclass(frozen=True)
class Plan:
    request: Request
    days: tuple[auto.DayProposal, ...]
    legacy: tuple[tuple, ...]
    periods: tuple[tuple, ...]
    names: tuple[tuple[int, str], ...]


@dataclass(frozen=True)
class Result:
    assignment_ids: tuple[int, ...]
    daily_ids: tuple[int, ...]
    dates: tuple[date, ...]


def normalize(request):
    if not isinstance(request, Request) or not request.days or len(request.days)>14:
        raise FlowError('Pilih 1–14 tanggal.')
    if any(type(d) is not date for d in request.days) or len(set(request.days))!=len(request.days):
        raise FlowError('Tanggal tidak valid atau ganda.')
    days=tuple(sorted(request.days)); temp={}
    if (days[-1]-days[0]).days>13:
        raise FlowError('Rentang maksimal 14 hari.')
    for d, ids in request.temporary:
        if d not in days or d in temp or any(type(i) is not int or i<=0 for i in ids) or len(set(ids))!=len(ids):
            raise FlowError('Pilihan shift sementara tidak valid.')
        temp[d]=tuple(sorted(ids))
    if request.policy is not None and not isinstance(request.policy, policy_service.PolicyPreview):
        raise FlowError("Pengaturan mingguan tidak valid.")
    return Request(days,tuple(sorted(temp.items())),request.policy)


def proposed(day):
    return tuple((s.shift,f) for s in day.shifts for f in s.facilities if f.user_id is not None)


def legacy_key(row, day):
    role=row['duty_type']; field={'LOKET':'counter_id','POLI':'clinic_id','DOKTER':'room_id'}.get(role)
    return (day,row['shift_id'],role,row.get(field))


def reconcile_legacy(plans, weekly):
    """Do not hide unsatisfied old demands or silently override them."""
    result=[]; legacy=[]
    for day in plans:
        rows=[r for r in weekly if r['weekday']==day.day.isoweekday() and r['valid_from']<=day.day
              and (r['valid_until'] is None or day.day<=r['valid_until'])]
        if day.state=='ADA USULAN':
            wanted={(day.day,s.shift_id,f.role,f.location_id) for s,f in proposed(day)}
            keys=[legacy_key(r,day.day) for r in rows]
            if len(set(keys))!=len(keys) or any(r['needed']!=1 or k not in wanted for r,k in zip(rows,keys)):
                day=replace(day,state='PERLU DIKELOLA',notes=day.notes+('Jadwal lama pada tanggal ini tidak cocok dengan usulan. Tidak ada perubahan pada tanggal ini.',))
            else:
                legacy.extend((*k,r['id']) for r,k in zip(rows,keys))
        result.append(day)
    return tuple(result),tuple(sorted(legacy))


def _prepare(conn, session, request):
    management._authorized(conn,session)
    request=normalize(request)
    now=gen.database_now(conn).astimezone(WIB)
    begin,end=week_bounds(request.days[0])[0],week_bounds(request.days[-1])[1]
    masters=inputs.shifts(conn)
    versions=tuple((v['effective_from'],tuple(RoutineShift(r['weekday'],r['shift_id'],r['name'],r['start_time'],r['end_time'])
        for r in policies.selections(conn,v['id']))) for v in policies.versions(conn) if v['effective_from']<=request.days[-1])
    if request.policy is not None:
        selection = {}
        for row in request.policy.rows:
            selection.setdefault(row.weekday, []).append(row.shift_id)
        actual_policy = policy_service._prepare(conn, session, request.policy.effective_from, selection)
        if actual_policy != request.policy:
            raise FlowError('Pengaturan mingguan berubah. Periksa ulang sebelum menyimpan.')
        # The approved new default applies only from its effective date. Explicit
        # temporary date choices remain authoritative for this request.
        versions += ((actual_policy.effective_from, actual_policy.rows),)
    # Build an exact-date version for each requested date, not a persistent policy.
    temporary=dict(request.temporary); effective=[]
    for d in request.days:
        if d in temporary:
            ids=temporary[d]
            rows=build_routine({d.isoweekday():ids},masters) if ids else ()
        else:
            prior=next((v for v in sorted(versions,reverse=True,key=lambda v:v[0]) if v[0]<=d),None)
            if prior is None: continue
            rows=prior[1]
        effective.append((d,rows))
    # A missing policy must not inherit a temporary choice from the previous day.
    # Allocate in one pass with synthetic versions, then restore missing states.
    missing={d for d in request.days if d not in temporary and not any(v[0]<=d for v in versions)}
    effective.extend((d,()) for d in missing)
    weekly=inputs.weekly_demands(conn,begin,end)
    protected=allocation_repo.protected_dates(conn,begin,end)
    metadata=repo.periods(conn,begin,end)
    for d in request.days:
        if any(r['week_start']==week_bounds(d)[0] and r['status']!='DRAFT' for r in metadata):
            protected.setdefault(d,('Periode sudah terbit; gunakan pengelolaan jadwal.',))
    from .scheduling_generator_service import read_neighbor_context
    existing, windows = read_neighbor_context(conn,begin,end)
    plans=auto.build_preview(request.days,now=now,versions=effective,masters=masters,
        locations=inputs.locations(conn),room_clinics={r['id']:r['clinic_id'] for r in allocation_repo.rooms(conn)},
        staff=inputs.active_staff(conn),periods=inputs.unavailability(conn,datetime.combine(begin,time.min),datetime.combine(end+timedelta(days=2),time.min)),
        eligibility=gen.doctor_room_eligibility(conn),protected=protected,
        existing=existing,stored_windows=windows)
    plans=tuple(replace(d,state='BELUM DIATUR') if d.day in missing and d.state=='TIDAK ADA SHIFT RUTIN' else d for d in plans)
    plans,legacy=reconcile_legacy(plans,weekly)
    return Plan(request,plans,legacy,tuple((r['week_start'],r['id'],r['status']) for r in metadata),tuple(sorted(allocation_repo.staff_names(conn).items())))


def preview(session, request):
    require_role(session,'ADMIN')
    with management._connect() as conn:
        inputs.begin_read_only(conn)
        return _prepare(conn,session,request)


def dates(session,mode,day=None):
    require_role(session,'ADMIN')
    with management._connect() as conn:
        inputs.begin_read_only(conn); management._authorized(conn,session)
        return auto.target_dates(gen.database_now(conn).astimezone(WIB).date(),mode,day)


def has_complete_chain(facilities):
    roles={f.role for f in facilities if f.user_id is not None}
    return {'LOKET','POLI','DOKTER'}.issubset(roles)


def saveable(plan):
    return tuple(d for d in plan.days if d.state=='ADA USULAN' and proposed(d))


def publish(session, expected, *, confirmed=False):
    require_role(session,'ADMIN')
    if confirmed is not True or not isinstance(expected,Plan) or not saveable(expected):
        raise FlowError('Tidak ada usulan yang disetujui untuk disimpan.')
    with management._connect() as conn:
        repo.lock_publish(conn)
        actual=_prepare(conn,session,expected.request)
        if actual!=expected: raise FlowError('Data atau batas waktu berubah. Periksa rancangan baru sebelum menyimpan.')
        selected=saveable(actual); period_map={d:i for d,i,status in actual.periods if status=='DRAFT'}
        legacy={r[:4] for r in actual.legacy}; assignments=[]; daily=[]; windows=[]
        for d in selected:
            begin,end=week_bounds(d.day)
            if begin not in period_map:
                pid=repo.insert_period(conn,begin,end,session.user_id);period_map[begin]=pid
                cfg.audit(conn,session.user_id,'CREATE','scheduling_periods',pid,'FLOW-004: metadata DRAFT')
            for sp in d.shifts:
                selected_facilities=[f for f in sp.facilities if f.user_id is not None]
                if not selected_facilities: continue
                s=sp.shift
                if not has_complete_chain(selected_facilities):
                    raise FlowError(f'Rantai layanan shift {s.name} pada {d.day} belum lengkap (wajib minimal 1 Loket, 1 Poli, dan 1 Dokter).')
                window=ShiftWindow(d.day,s.start,s.end); windows.append(window)
                validate_normal_change(gen.database_now(conn),new=window)
                did=repo.insert_daily(conn,period_map[begin],d.day,s,session.user_id); daily.append(did)
                cfg.audit(conn,session.user_id,'CREATE','daily_shifts',did,'FLOW-004: identitas shift draft')
                for f in selected_facilities:
                    if (d.day,s.shift_id,f.role,f.location_id) not in legacy:
                        oid=repo.insert_need(conn,d.day,s.shift_id,f.role,f.location_id,session.user_id)
                        cfg.audit(conn,session.user_id,'CREATE','operational_day_overrides',oid,'FLOW-004: kebutuhan hasil alokasi otomatis')
                    aid=writer.insert_assignment(conn,user_id=f.user_id,day=d.day,shift_id=s.shift_id,role=f.role,location_id=f.location_id,actor_id=session.user_id)
                    cfg.audit(conn,session.user_id,'CREATE','duty_assignments',aid,'FLOW-004: penugasan otomatis disetujui Admin');assignments.append(aid)
        if actual.request.policy is not None:
            policy_service.insert_prepared(conn, session, actual.request.policy)
        now=gen.database_now(conn)
        for window in windows: validate_normal_change(now,new=window)
        writer.notify_admin(conn)
    return Result(tuple(assignments),tuple(daily),tuple(d.day for d in selected))
