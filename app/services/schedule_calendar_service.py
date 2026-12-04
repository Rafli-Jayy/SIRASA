"""UI-FLOW-003: stored calendar snapshot, not generated demand or readiness."""
from dataclasses import dataclass
from datetime import date,timedelta,datetime,time
from collections import defaultdict
from ..repositories import schedule_calendar_repo as repo
from ..repositories import routine_allocation_repo as allocation
from ..repositories import scheduling_inputs_repo as inputs
from ..repositories import scheduling_generator_repo as generator
from ..utils.permissions import require_role
from . import scheduling_management_service as management
from .scheduling_rules import WIB, week_bounds, EDIT_LEAD, ShiftEnd


@dataclass(frozen=True)
class CalendarShift:
    day: date
    shift_id: int
    daily_id: int | None
    index: int | None
    name: str
    start: time
    end: ShiftEnd
    status: str
    period_status: str | None
    assignments: tuple

    @property
    def label(self):
        return f'Shift {self.index:02d} — {self.name}' if self.index is not None else self.name

    @property
    def active(self):
        return tuple(a for a in self.assignments if a['status']=='TERJADWAL')

    @property
    def deadline(self):
        return datetime.combine(self.day,self.start,WIB)-EDIT_LEAD

    @property
    def is_complete(self):
        return all(c > 0 for c in self.counts)

    @property
    def display_status(self):
        if self.status=='DITUTUP':return 'Ditutup'
        if self.active:return 'Terjadwal' if self.is_complete else 'Belum lengkap'
        if self.assignments:return 'Riwayat penugasan'
        return 'Belum ada petugas'

    @property
    def counts(self):
        return tuple(sum(a['duty_type']==role for a in self.active) for role in ('LOKET','POLI','DOKTER'))


@dataclass(frozen=True)
class CalendarWeek:
    observed_at: datetime
    begin: date
    end: date
    shifts: tuple[CalendarShift,...]
    protected: frozenset[date]
    holidays: tuple = ()

    @property
    def days(self):return tuple(self.begin+timedelta(days=i) for i in range(7))

    def on(self, day):return tuple(s for s in self.shifts if s.day==day)


def build_calendar(now, begin, end, daily, assignments, protected, holidays=()):
    grouped=defaultdict(list)
    for a in assignments:grouped[(a['work_date'],a['shift_id'])].append(a)
    shifts=[]
    for d in daily:
        key=(d['work_date'],d['shift_id']);members=tuple(grouped.pop(key,()))
        shifts.append(CalendarShift(*key,d['id'],d['shift_index'],d['name'],d['start_time'],d['end_time'],d['status'],d['period_status'],members))
    for key, rows in grouped.items():
        a=rows[0]
        shifts.append(CalendarShift(*key,None,None,a['name'],a['start_time'],a['end_time'],'LEGACY',None,tuple(rows)))
    return CalendarWeek(now.astimezone(WIB),begin,end,tuple(sorted(shifts,key=lambda s:(s.day,s.start,s.shift_id))),frozenset(protected),tuple(holidays))


def read_week(session, day=None):
    require_role(session,'ADMIN')
    with management._connect() as conn:
        inputs.begin_read_only(conn)
        management._authorized(conn,session)
        now=generator.database_now(conn).astimezone(WIB)
        begin,end=week_bounds(now.date() if day is None else day)
        daily,assignments=repo.read(conn,begin,end)
        protected=allocation.protected_dates(conn,begin,end)
        holidays=tuple((d,'Hari libur resmi') for d,reasons in protected.items() if 'Hari libur resmi' in reasons)
        return build_calendar(now,begin,end,daily,assignments,protected,holidays)
