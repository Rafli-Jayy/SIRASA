"""Atomic normal closure of all stored open shifts on a single date.
Not an official holiday: no schema changes, no H-1 exception.
"""
from dataclasses import dataclass
from datetime import date
from . import shift_closure_service as single
from .scheduling_rules import WIB, ShiftWindow, validate_normal_change


@dataclass(frozen=True)
class DayPlan:
    day: date
    shifts: tuple
    plans: tuple[single.Plan, ...]
    reason: str

    @property
    def assignment_ids(self):
        return tuple(d for plan in self.plans for d in plan.assignment_ids)

    @property
    def changed_slots(self):
        return sum(slot.old_needed != 0 for plan in self.plans for slot in plan.slots)


def _validate_day(day):
    if type(day) is not date:
        raise single.ClosureError('Tanggal tidak valid.')


def targets(day, shifts, now):
    """All targets, never just the eligible subset; block legacy and stale data."""
    _validate_day(day)
    if now.utcoffset() is None or day < now.astimezone(WIB).date():
        raise single.ClosureError('Tanggal atau waktu tidak valid untuk penutupan normal.')
    if not shifts or any(s.day != day or s.daily_id is None or s.status not in ('TERBUKA','DITUTUP') for s in shifts):
        raise single.ClosureError('Tanggal kosong atau jadwal legacy perlu pemeriksaan.')
    if len({s.daily_id for s in shifts}) != len(shifts) or len({s.shift_id for s in shifts}) != len(shifts):
        raise single.ClosureError('Identitas shift ganda; perlu pemeriksaan.')
    if any(s.status == 'DITUTUP' and s.active for s in shifts):
        raise single.ClosureError('Shift tertutup masih memiliki penugasan aktif.')
    opened=tuple(s for s in shifts if s.status == 'TERBUKA')
    if not opened:
        raise single.ClosureError('Semua shift sudah ditutup.')
    for s in opened:
        validate_normal_change(now,old=ShiftWindow(day,s.start,s.end))
    return opened


def _prepare(conn, session, day, reason):
    single.management._authorized(conn,session)
    now=single.gen.database_now(conn)
    daily,assignments=single.cal_repo.read(conn,day,day)
    shifts=single.calendar.build_calendar(now,day,day,daily,assignments,{}).on(day)
    opened=targets(day,shifts,now)
    plans=tuple(single._prepare(conn,session,day,s.daily_id,reason) for s in opened)
    if tuple(p.shift for p in plans) != opened:
        raise single.ClosureError('Jadwal berubah ketika diperiksa.')
    return DayPlan(day,shifts,plans,plans[0].reason)


def preview(session,day,reason):
    single.require_role(session,'ADMIN')
    _validate_day(day)
    with single.management._connect() as conn:
        single.inputs.begin_read_only(conn)
        return _prepare(conn,session,day,reason)


def save(session,expected,*,confirmed=False):
    single.management._require_confirmed(session,confirmed)
    if not isinstance(expected,DayPlan):
        raise single.ClosureError('Rancangan penutupan tanggal tidak valid.')
    _validate_day(expected.day)
    with single.management._connect() as conn:
        single.repo.lock(conn)
        fresh=_prepare(conn,session,expected.day,expected.reason)
        if fresh != expected:
            raise single.ClosureError('Jadwal atau dampak berubah. Periksa ulang.')
        for plan in fresh.plans:
            single.write_plan(conn,session.user_id,plan)
        # Every cutoff must still hold at commit, or all changes roll back.
        now=single.gen.database_now(conn)
        for plan in fresh.plans:
            s=plan.shift
            validate_normal_change(now,old=ShiftWindow(s.day,s.start,s.end))
        single.management.pub.notify_admin(conn)
    return len(fresh.plans),len(fresh.assignment_ids)
