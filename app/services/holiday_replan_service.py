"""Atomic Holiday Replan. Reuse shift identities, never reactivate old duties."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import json
from ..repositories import holiday_replan_repo as repo, holiday_repo
from ..repositories import scheduling_publication_repo as writer
from . import shift_closure_service as single
from . import scheduling_generator_service as generator
from .scheduling_rules import WIB, ShiftWindow, parse_shift_clock, validate_normal_shift, format_shift_clock


@dataclass(frozen=True)
class ReopenShift:
    daily_id: int
    shift_id: int
    index: int | None
    start: str
    end: str


@dataclass(frozen=True)
class Need:
    override_id: int
    shift_id: int
    role: str
    location_id: int
    needed: int
    old_note: str


@dataclass(frozen=True)
class Assignment:
    override_id: int
    user_id: int
    name: str
    facility_name: str


@dataclass(frozen=True)
class Plan:
    day: date
    holiday_id: int
    original_reason: str
    reason: str
    deadline: datetime
    snapshot: str
    shifts: tuple[ReopenShift,...]
    needs: tuple[Need,...]
    assignments: tuple[Assignment,...]
    eligibility: tuple[tuple,...]

    def lines(self):
        labels={n.override_id:n for n in self.needs}
        windows={s.shift_id:s for s in self.shifts}
        return [f'{self.day:%d/%m/%Y} | Batas {self.deadline:%d/%m/%Y %H:%M} WIB',
                f'{len(self.shifts)} shift dibuka; {len(self.assignments)} penugasan baru.',
                *[f'Shift {s.index:02d} | {s.start}–{s.end}' if s.index is not None else f'Shift draft #{s.shift_id} | {s.start}–{s.end}' for s in self.shifts],
                *[f'{windows[labels[a.override_id].shift_id].start} | {labels[a.override_id].role} {a.facility_name}: {a.name}' for a in self.assignments],
                'Penugasan lama tetap menjadi riwayat. ID/index shift tidak berubah.',f'Alasan: {self.reason}']


def build_plan(row, options, now, reason, *, force=False):
    """Pure plan; SQL additionally verifies all live snapshot/eligibility conditions."""
    day=row['service_date']
    if type(day) is not date or not isinstance(now,datetime) or now.utcoffset() is None:
        raise ValueError('Tanggal atau jam database tidak valid.')
    if not isinstance(reason,str) or not reason.isprintable() or not 3<=len(reason.strip())<=150:
        raise ValueError('Alasan pembatalan wajib 3–150 karakter.')
    if row['supported'] is not True:
        raise ValueError('Replan memerlukan snapshot kebutuhan harian lengkap; perlu rekonsiliasi.')
    cutoff=(row['declaration_deadline']-timedelta(hours=2)).astimezone(WIB)
    if now.astimezone(WIB).date()>day or (now>=cutoff+timedelta(hours=3) if force else now>cutoff):
        raise ValueError('Batas replan H-3 telah lewat.')
    snap=row['snapshot'];shifts=[];needs=[]
    for s in snap['shifts']:
        if s['status']!='TERBUKA':continue
        start=parse_shift_clock(s['start_time']);end=parse_shift_clock(s['end_time'],end=True)
        validate_normal_shift(ShiftWindow(day,start,end))
        shifts.append(ReopenShift(s['id'],s['shift_id'],s['shift_index'],format_shift_clock(start),format_shift_clock(end,end=True)))
    ids={s.shift_id for s in shifts}
    for o in snap['overrides']:
        if o['needed']==0:continue
        field={'LOKET':'counter_id','POLI':'clinic_id','DOKTER':'room_id'}.get(o['duty_type'])
        if field is None or o['shift_id'] not in ids or type(o['needed']) is not int or not 1<=o['needed']<=(3 if o['duty_type']=='POLI' else 1) or type(o.get(field)) is not int:
            raise ValueError('Kebutuhan snapshot tidak valid.')
        needs.append(Need(o['id'],o['shift_id'],o['duty_type'],o[field],o['needed'],o['change_note']))
    if not shifts or ids!={n.shift_id for n in needs} or len(ids)!=len(shifts) or len({n.override_id for n in needs})!=len(needs):
        raise ValueError('Setiap shift replan harus memiliki kebutuhan eksplisit.')
    shifts=tuple(sorted(shifts,key=lambda s:(s.start,s.daily_id)));needs=tuple(sorted(needs,key=lambda n:n.override_id))
    eligible=tuple(sorted((r['override_id'],r['user_id'],r['full_name'],r['load_seconds'],r['facility_name']) for r in options))
    if len({(o,u) for o,u,_,_,_ in eligible})!=len(eligible):raise ValueError('Kandidat ganda.')
    names={(o,u):(n,f) for o,u,n,_,f in eligible};load={u:v for _,u,_,v,_ in eligible}
    positions=[(n.override_id,i) for n in needs for i in range(n.needed)]
    choices={p:tuple(u for o,u,_,_,_ in eligible if o==p[0]) for p in positions}
    # Existing maximum-cardinality matcher, with the same preference for planned workload then ID.
    picked=generator._matching(positions,choices,load)
    if len(picked)!=len(positions):raise ValueError('Petugas memenuhi syarat tidak cukup; hari tetap libur.')
    assignments=tuple(Assignment(p[0],u,*names[p[0],u]) for p,u in sorted(picked.items()))
    return Plan(day,row['id'],row['reason'],reason.strip(),cutoff,json.dumps(snap,sort_keys=True,separators=(',',':')),shifts,needs,assignments,eligible)


def _prepare(conn,session,day,reason):
    single.management._authorized(conn,session)
    if type(day) is not date:raise ValueError('Tanggal tidak valid.')
    row=repo.context(conn,day)
    repo.validate(conn,row['id'])
    return build_plan(row,repo.candidates(conn,row['id']),single.gen.database_now(conn),reason)


def preview(session,day,reason):
    single.require_role(session,'ADMIN')
    with single.management._connect() as conn:
        single.inputs.begin_read_only(conn)
        return _prepare(conn,session,day,reason)


def write_plan(conn, actor, plan):
    """Internal writer; caller holds existing closure locks and verified fresh plan."""
    hid=holiday_repo.cancel(conn,plan.holiday_id,plan.day,actor,plan.reason)
    audit=single.management.repo.audit
    for s in plan.shifts:
        repo.reopen(conn,plan.day,s.daily_id)
        audit(conn,actor,'UPDATE','daily_shifts',s.daily_id,'Atomic Replan: DITUTUP -> TERBUKA')
    for n in plan.needs:
        repo.restore_need(conn,plan.day,n.override_id,n.needed,n.old_note,plan.original_reason)
        audit(conn,actor,'UPDATE','operational_day_overrides',n.override_id,f'Atomic Replan: 0 -> {n.needed}')
    by_id={n.override_id:n for n in plan.needs}
    for a in plan.assignments:
        n=by_id[a.override_id]
        did=writer.insert_assignment(conn,user_id=a.user_id,day=plan.day,shift_id=n.shift_id,role=n.role,location_id=n.location_id,actor_id=actor)
        audit(conn,actor,'CREATE','duty_assignments',did,'Atomic Replan: penugasan baru')
    audit(conn,actor,'UPDATE','operational_holidays',hid,'Atomic Replan: '+plan.reason)
    repo.complete(conn,hid)
    return hid


def save(session,expected,*,confirmed=False):
    single.management._require_confirmed(session,confirmed)
    if not isinstance(expected,Plan):raise ValueError('Rancangan replan tidak valid.')
    with single.management._connect() as conn:
        single.repo.lock(conn)
        fresh=_prepare(conn,session,expected.day,expected.reason)
        if fresh!=expected:raise ValueError('Rancangan replan berubah. Periksa ulang.')
        hid=write_plan(conn,session.user_id,fresh)
        if single.gen.database_now(conn)>fresh.deadline:raise ValueError('Batas replan H-3 telah lewat.')
        single.management.pub.notify_admin(conn)
    return hid
