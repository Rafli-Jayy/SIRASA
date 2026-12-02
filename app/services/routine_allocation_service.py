"""ROUTINE-003: provisional adaptive facility preview, NEVER publication.

Default one shift/person/day. Complete chains first (Loket + Poli + doctor).
Chronological chain seeding with augmenting-path matching, stable facility ID
ordering and weekly planned duration preference. Not a global optimal solver.
"""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from ..repositories import routine_allocation_repo as repo
from ..repositories import routine_policy_repo as policies
from ..repositories import scheduling_inputs_repo as inputs
from ..repositories import scheduling_generator_repo as gen
from ..utils.permissions import require_role
from . import scheduling_management_service as management
from .routine_schedule_service import RoutineShift, build_routine
from .scheduling_rules import (WIB, ShiftWindow, validate_normal_shift,
    validate_shift_gap, validate_normal_change, week_bounds, shift_clock_key)


class AllocationError(ValueError):
    pass


@dataclass(frozen=True)
class FacilityProposal:
    role: str
    location_id: int
    name: str
    user_id: int | None
    reason: str = ''


@dataclass(frozen=True)
class ShiftProposal:
    shift: RoutineShift
    facilities: tuple[FacilityProposal, ...]
    reason: str = ''


@dataclass(frozen=True)
class DayProposal:
    day: date
    state: str
    shifts: tuple[ShiftProposal, ...] = ()
    notes: tuple[str, ...] = ()


def target_dates(today, mode, day=None):
    begin, end = week_bounds(today)
    if mode == 'current': start, stop = today, end
    elif mode == 'next': start, stop = end+timedelta(days=1), end+timedelta(days=7)
    elif mode == 'both': start, stop = today, end+timedelta(days=7)
    elif mode == 'special':
        if not isinstance(day,date) or isinstance(day,datetime) or day < today:
            raise AllocationError('Pilih tanggal hari ini atau mendatang.')
        return (day,)
    else: raise AllocationError('Pilihan periode tidak valid.')
    return tuple(start+timedelta(days=i) for i in range((stop-start).days+1))


def _augment(target, choices, matching):
    """Add one left-side item without dropping any previously matched item.

    Breadth-first alternating paths prefer an immediately free candidate;
    deterministic candidate order provides stable previews. Failure is read-only.
    """
    owner = {uid: item for item, uid in matching.items()}
    queue = [target]
    seen = {target}
    predecessor = {}
    for item in queue:
        for uid in choices[item]:
            if uid in predecessor:
                continue
            predecessor[uid] = item
            if uid not in owner:
                while True:
                    left = predecessor[uid]
                    previous = matching.get(left)
                    matching[left] = uid
                    if previous is None:
                        return True
                    uid = previous
            other = owner[uid]
            if other not in seen:
                seen.add(other)
                queue.append(other)
    return False


def _seed_day(allocators):
    """Give each feasible shift a full chain before expanding facilities.

    Earlier successful chains are never sacrificed. Reassignment is tentative:
    commit a new seed only when all three role matchings can be extended.
    """
    roles = ('LOKET', 'POLI', 'DOKTER')
    choices = {role: {} for role in roles}
    destinations = {}
    matches = {role: {} for role in roles}
    for alloc in allocators:
        if not alloc.active['LOKET'] or not alloc.active['POLI']:
            continue
        doctors = {}
        for clinic in alloc.active['POLI']:
            for uid, room in alloc.doctor_options(clinic['id'], alloc.pools['DOKTER']).items():
                doctors.setdefault(uid, (clinic['id'], room))
        destinations[alloc] = doctors
        choices['DOKTER'][alloc] = tuple(doctors)
        for role in ('LOKET', 'POLI'):
            choices[role][alloc] = tuple(sorted(alloc.pools[role], key=lambda uid: (alloc.load[uid], uid)))
        tentative = {role: dict(matches[role]) for role in roles}
        if all(_augment(alloc, choices[role], tentative[role]) for role in roles):
            matches = tentative
    for alloc in matches['LOKET']:
        doctor = matches['DOKTER'][alloc]
        clinic, room = destinations[alloc][doctor]
        alloc.assign('LOKET', alloc.active['LOKET'][0]['id'], matches['LOKET'][alloc])
        alloc.assign('POLI', clinic, matches['POLI'][alloc])
        alloc.assign('DOKTER', room, doctor)


class _ShiftAllocator:
    """One tentative shift; state shared via daily used IDs and weekly load."""
    def __init__(self, shift, day, locations, room_clinics, staff, periods, eligibility, used, load):
        self.shift, self.day = shift, day
        self.room_clinics, self.eligibility = room_clinics, eligibility
        self.used, self.load = used, load
        window = ShiftWindow(day, shift.start, shift.end)
        self.duration = int(window.duration.total_seconds())
        # Repository returns local WIB timestamps without timezone.
        start,end = window.starts_at.replace(tzinfo=None),window.ends_at.replace(tzinfo=None)
        unavailable = {r['staff_user_id'] for r in periods if r['starts_at'] < end and r['ends_at'] > start}
        self.pools = {role:{r['id'] for r in staff if r['role']==role} - unavailable
                      for role in ('LOKET','POLI','DOKTER')}
        self.active = {role:sorted((r for r in locations if r['duty_type']==role and r['is_active']),key=lambda r:r['id'])
                       for role in self.pools}
        self.assigned = {}

    def available(self, role):
        return self.pools[role]-self.used

    def pick(self, candidates):
        return min(candidates,key=lambda u:(self.load[u],u))

    def assign(self, role, loc, user):
        self.assigned[(role,loc)] = user
        self.used.add(user)
        self.load[user] += self.duration

    def doctor_options(self, clinic, pool):
        """Ordered doctor -> room options for a single clinic."""
        rooms = [(r['id'], pool & set(self.eligibility.get(r['id'], ())))
                 for r in self.active['DOKTER'] if self.room_clinics.get(r['id']) == clinic]
        options = {}
        def doc_key(uid):
            alternatives = {self.room_clinics.get(r['id']) for r in self.active['DOKTER']
                            if uid in self.eligibility.get(r['id'], ())}
            return (len(alternatives), self.load[uid], uid)
        for room, candidates in sorted(rooms, key=lambda item: (len(item[1]), item[0])):
            for uid in sorted(candidates, key=doc_key):
                options.setdefault(uid, room)
        return options

    def own_doctors(self):
        return {loc: uid for (role, loc), uid in self.assigned.items() if role == 'DOKTER'}

    def replace_doctors(self, matches):
        # Release only this shift's tentative doctor assignments; other shifts
        # remain reserved. Recompute workload without double counting.
        for loc, uid in self.own_doctors().items():
            del self.assigned[('DOKTER', loc)]
            self.used.remove(uid)
            self.load[uid] -= self.duration
        for loc, uid in matches.items():
            self.assign('DOKTER', loc, uid)

    def add_clinic(self):
        if not self.available('POLI'):
            return False
        own = self.own_doctors()
        pool = self.available('DOKTER') | set(own.values())
        matched = {self.room_clinics[room]: uid for room, uid in own.items()}
        options = {r['id']: self.doctor_options(r['id'], pool) for r in self.active['POLI']}
        for clinic in self.active['POLI']:
            cid = clinic['id']
            if ('POLI', cid) in self.assigned:
                continue
            tentative = dict(matched)
            if not _augment(cid, options, tentative):
                continue
            old_room = {self.room_clinics[room]: room for room in own}
            rooms = {old_room[c] if c in matched and matched[c] == uid else options[c][uid]: uid
                     for c, uid in tentative.items()}
            self.replace_doctors(rooms)
            self.assign('POLI', cid, self.pick(self.available('POLI')))
            return True
        return False

    def add_counter(self):
        if not self.available('LOKET'): return False
        for loc in self.active['LOKET']:
            if ('LOKET',loc['id']) not in self.assigned:
                self.assign('LOKET',loc['id'],self.pick(self.available('LOKET')))
                return True
        return False

    def expand(self):
        if not self.assigned:
            return
        while self.add_clinic():
            pass
        while self.add_counter():
            pass
        own = self.own_doctors()
        pool = self.available('DOKTER') | set(own.values())
        choices = {room['id']: tuple(sorted(pool & set(self.eligibility.get(room['id'], ())),
                                           key=lambda uid: (self.load[uid], uid)))
                   for room in self.active['DOKTER']
                   if ('POLI', self.room_clinics.get(room['id'])) in self.assigned}
        matches = dict(own)
        for room in choices:
            if room not in matches:
                _augment(room, choices, matches)
        if matches != own:
            self.replace_doctors(matches)

    def result(self):
        results=[]
        for role in ('LOKET','POLI','DOKTER'):
            for loc in self.active[role]:
                uid=self.assigned.get((role,loc['id']))
                if uid is not None: reason=''
                elif not self.assigned: reason='Rantai Loket–Poli–Dokter belum dapat dipenuhi.'
                elif role=='DOKTER' and ('POLI',self.room_clinics.get(loc['id'])) not in self.assigned:
                    reason='Poli induk belum dialokasikan.'
                elif role=='DOKTER': reason='Dokter berkualifikasi belum tersedia untuk ruangan ini.'
                elif role=='POLI': reason='Petugas Poli atau dokter berkualifikasi belum tersedia.'
                else: reason='Petugas Loket belum tersedia.'
                results.append(FacilityProposal(role,loc['id'],loc['name'],uid,reason))
        return ShiftProposal(self.shift,tuple(results),'' if self.assigned else 'Tidak ada rantai pelayanan lengkap yang diusulkan.')


def build_preview(days, *, now, versions, masters, locations, room_clinics, staff,
                  periods, eligibility, protected, existing, legacy_days=(), special_shift=None,
                  stored_windows=()):
    if now.utcoffset() is None: raise AllocationError('Waktu acuan wajib memiliki timezone.')
    now=now.astimezone(WIB)
    masters=tuple(masters); locations=tuple(locations); staff=tuple(staff); periods=tuple(periods)
    master_map={r['id']:r for r in masters}
    if special_shift is not None and len(days)!=1: raise AllocationError('Jadwal khusus hanya satu tanggal.')
    loads=defaultdict(lambda:defaultdict(int))
    protected=dict(protected)
    existing = tuple(existing)
    stored_windows = tuple(stored_windows)
    occupied = {(e.shift_id, e.window) for e in existing}
    for shift_id, window in stored_windows:
        occupied.add((shift_id, window))
        protected.setdefault(window.work_date, ('Shift harian sudah tercatat',))
    for e in existing:
        protected.setdefault(e.window.work_date,('Penugasan aktif sudah tersedia',))
        loads[week_bounds(e.window.work_date)[0]][e.user_id]+=int(e.window.duration.total_seconds())
    result=[]
    for day in sorted(set(days)):
        notes=['Pola kebutuhan lama ada pada tanggal ini; perlu rekonsiliasi sebelum publikasi baru.'] if day in legacy_days else []
        if day in protected:
            state='LIBUR' if 'Hari libur resmi' in protected[day] else 'DIPERTAHANKAN'
            result.append(DayProposal(day,state,notes=tuple(protected[day])+tuple(notes)));continue
        if day<now.date():
            result.append(DayProposal(day,'LEWAT',notes=tuple(notes)));continue
        if special_shift is not None:
            row=master_map.get(special_shift)
            if row is None: raise AllocationError('Shift tidak ditemukan.')
            selected=(RoutineShift(day.isoweekday(),row['id'],row['name'],row['start_time'],row['end_time']),)
        else:
            version=next((v for v in sorted(versions,key=lambda v:v[0],reverse=True) if v[0]<=day),None)
            if version is None:
                result.append(DayProposal(day,'BELUM DIATUR',notes=tuple(notes)));continue
            selected=tuple(r for r in version[1] if r.weekday==day.isoweekday())
        if not selected:
            result.append(DayProposal(day,'TIDAK ADA SHIFT RUTIN',notes=tuple(notes)));continue
        try:
            valid=build_routine({day.isoweekday():[r.shift_id for r in selected]},masters)
            if tuple(valid)!=tuple(sorted(selected,key=lambda r:(r.start,shift_clock_key(r.end, end=True),r.shift_id))):
                raise AllocationError('Master shift berbeda dari snapshot konfigurasi rutin.')
        except ValueError as exc:
            result.append(DayProposal(day,'PERLU DIPERIKSA',notes=tuple(notes)+(str(exc),)));continue
        # All actual windows supplied by the caller (including neighboring dates)
        # and earlier accepted proposals participate in operational gap checks.
        windows = [ShiftWindow(day, r.start, r.end) for r in valid]
        try:
            for window in windows:
                for _, other in sorted(occupied, key=lambda item: (item[1].starts_at, item[1].ends_at, item[0])):
                    validate_shift_gap(window, other)
        except ValueError as exc:
            result.append(DayProposal(day,'PERLU DIPERIKSA',notes=tuple(notes)+(str(exc),)));continue
        shifts=[]; used=set()
        for r in valid:
            try: validate_normal_change(now,new=ShiftWindow(day,r.start,r.end))
            except ValueError as exc: shifts.append(ShiftProposal(r,(),str(exc)));continue
            shifts.append(_ShiftAllocator(r,day,locations,room_clinics,staff,periods,eligibility,used,loads[week_bounds(day)[0]]))
        _seed_day([s for s in shifts if isinstance(s, _ShiftAllocator)])
        for s in shifts:
            if isinstance(s,_ShiftAllocator): s.expand()
        shifts=[s.result() if isinstance(s,_ShiftAllocator) else s for s in shifts]
        state='ADA USULAN' if any(f.user_id is not None for s in shifts for f in s.facilities) else 'BELUM ADA USULAN'
        for proposal in shifts:
            if any(f.user_id is not None for f in proposal.facilities):
                r = proposal.shift
                occupied.add((r.shift_id, ShiftWindow(day,r.start,r.end)))
        result.append(DayProposal(day,state,tuple(shifts),tuple(notes)))
    return tuple(result)


def preview(session, mode, day=None, shift_id=None):
    require_role(session,'ADMIN')
    if (mode=='special') != (shift_id is not None):
        raise AllocationError('Tanggal tertentu wajib memilih satu shift.')
    with management._connect() as conn:
        inputs.begin_read_only(conn)
        management._authorized(conn,session)
        now=gen.database_now(conn).astimezone(WIB)
        days=target_dates(now.date(),mode,day)
        begin,end=week_bounds(days[0])[0],week_bounds(days[-1])[1]
        versions=tuple((v['effective_from'],tuple(RoutineShift(r['weekday'],r['shift_id'],r['name'],r['start_time'],r['end_time']) for r in policies.selections(conn,v['id']))) for v in policies.versions(conn) if v['effective_from']<=days[-1]) if mode!='special' else ()
        legacy=inputs.weekly_demands(conn,begin,end)
        legacy_days={d for d in days if any(r['weekday']==d.isoweekday() and r['valid_from']<=d and (r['valid_until'] is None or d<=r['valid_until']) for r in legacy)}
        from .scheduling_generator_service import read_neighbor_context
        existing, windows = read_neighbor_context(conn,begin,end)
        plans=build_preview(days,now=now,versions=versions,masters=inputs.shifts(conn),locations=inputs.locations(conn),
            room_clinics={r['id']:r['clinic_id'] for r in repo.rooms(conn)},staff=inputs.active_staff(conn),
            periods=inputs.unavailability(conn,datetime.combine(begin,time.min),datetime.combine(end+timedelta(days=2),time.min)),
            eligibility=gen.doctor_room_eligibility(conn),protected=repo.protected_dates(conn,begin,end),
            existing=existing,stored_windows=windows,
            legacy_days=legacy_days,special_shift=shift_id)
        return plans,repo.staff_names(conn)


def _existing(row):
    from .scheduling_generator_service import _duty_from_row
    return _duty_from_row(row)
