"""One explicit holiday; normal closure and weekly policies stay unchanged."""
from dataclasses import dataclass
from datetime import date, datetime, time
from ..repositories import holiday_repo as repo
from ..repositories import routine_policy_repo as policies
from . import shift_closure_service as single
from .scheduling_rules import WIB, HOLIDAY_LEAD


@dataclass(frozen=True)
class HolidayPlan:
    day: date
    reason: str
    deadline: datetime
    shifts: tuple
    closures: tuple

    @property
    def assignment_count(self):
        return sum(len(p.assignment_ids) for p in self.closures)


def deadline(day, now, shifts, fallback_starts=()):
    if type(day) is not date or not isinstance(now,datetime) or now.utcoffset() is None:
        raise single.ClosureError('Tanggal atau jam database tidak valid.')
    now=now.astimezone(WIB)
    if day<now.date():
        raise single.ClosureError('Tanggal lampau tidak dapat dijadikan hari libur.')
    if any(s.day!=day or s.daily_id is None or s.status not in ('TERBUKA','DITUTUP') or s.period_status not in ('DRAFT','PUBLISHED') for s in shifts):
        raise single.ClosureError('Jadwal legacy perlu rekonsiliasi sebelum menetapkan libur.')
    if any(s.status=='DITUTUP' and s.active for s in shifts):
        raise single.ClosureError('Shift ditutup masih memiliki petugas aktif.')
    if len({s.shift_id for s in shifts})!=len(shifts):
        raise single.ClosureError('Identitas shift ganda.')
    if shifts:
        indices=[s.index for s in shifts]
        if all(i is None for i in indices) and all(s.period_status=='DRAFT' for s in shifts):
            # DRAFT has no permanent index: use earliest stored shift, including closed.
            starts=[s.start for s in shifts]
        elif all(i is not None for i in indices) and len(set(indices))==len(indices) and 1 in indices:
            starts=[s.start for s in shifts if s.index==1 or s.status=='TERBUKA']
        else:
            raise single.ClosureError('Indeks shift belum konsisten.')
    else:
        starts=list(fallback_starts)
    if not starts:
        if day==now.date():
            raise single.ClosureError('Hari ini belum memiliki acuan pembukaan; cutoff libur tidak dapat ditentukan.')
        # No opening is known. Conservative fallback: before midnight of target date.
        starts=[time.min]
    cutoff=datetime.combine(day,min(starts),WIB)-HOLIDAY_LEAD
    if now>cutoff:
        raise single.ClosureError('Batas konfirmasi libur H-1 jam telah lewat.')
    return cutoff


def _prepare(conn, session, day, reason):
    single.management._authorized(conn,session)
    if type(day) is not date:
        raise single.ClosureError('Tanggal tidak valid.')
    if not isinstance(reason,str) or not 3<=len(reason.strip())<=150 or not reason.isprintable():
        raise single.ClosureError('Alasan hari libur wajib 3–150 karakter.')
    if day in repo.dates(conn,day,day):
        raise single.ClosureError('Tanggal sudah menjadi hari libur.')
    now=single.gen.database_now(conn)
    daily,assign=single.cal_repo.read(conn,day,day)
    shifts=single.calendar.build_calendar(now,day,day,daily,assign,{}).on(day)
    if repo.day_blocked(conn,day):
        raise single.ClosureError('Sudah ada tiket, sesi Poli atau riwayat check-in. Libur normal ditolak.')
    opened=tuple(s for s in shifts if s.status=='TERBUKA')
    # A positive override without an open daily shift cannot safely be closed by
    # the existing closure writer. Require manual reconciliation, not silent edits.
    if any(r['needed']>0 and r['shift_id'] not in {s.shift_id for s in opened}
           for r in single.inputs.day_overrides(conn,day,day)):
        raise single.ClosureError('Ada kebutuhan fasilitas tanpa shift terbuka; perlu rekonsiliasi.')
    starts=[]
    if not shifts:
        policy=next((v for v in policies.versions(conn) if v['effective_from']<=day),None)
        if policy:
            starts.extend(r['start_time'] for r in policies.selections(conn,policy['id']) if r['weekday']==day.isoweekday())
        masters={m['id']:m for m in single.inputs.shifts(conn)}
        for r in single.inputs.weekly_demands(conn,day,day):
            if r['weekday']==day.isoweekday() and r['needed']>0:
                m=masters.get(r['shift_id'])
                if m is None:
                    raise single.ClosureError('Master kebutuhan lama tidak ditemukan.')
                starts.append(m['start_time'])
    cutoff=deadline(day,now,shifts,starts)
    plans=tuple(single._prepare(conn,session,day,s.daily_id,reason,holiday_deadline=cutoff) for s in opened)
    if tuple(p.shift for p in plans)!=opened:
        raise single.ClosureError('Jadwal berubah ketika diperiksa.')
    return HolidayPlan(day,reason.strip(),cutoff,shifts,plans)


def preview(session,day,reason):
    single.require_role(session,'ADMIN')
    with single.management._connect() as conn:
        single.inputs.begin_read_only(conn)
        return _prepare(conn,session,day,reason)


def save(session,expected,*,confirmed=False):
    single.management._require_confirmed(session,confirmed)
    if not isinstance(expected,HolidayPlan):
        raise single.ClosureError('Rancangan hari libur tidak valid.')
    with single.management._connect() as conn:
        single.repo.lock(conn)
        fresh=_prepare(conn,session,expected.day,expected.reason)
        if fresh!=expected:
            raise single.ClosureError('Dampak hari libur berubah. Periksa ulang.')
        for plan in fresh.closures:
            single.write_plan(conn,session.user_id,plan)
        hid=repo.insert(conn,fresh.day,fresh.reason,session.user_id)
        single.management.repo.audit(conn,session.user_id,'CREATE','operational_holidays',hid,fresh.reason)
        if single.gen.database_now(conn).astimezone(WIB)>fresh.deadline:
            raise single.ClosureError('Batas konfirmasi libur H-1 jam telah lewat.')
        single.management.pub.notify_admin(conn)
    return hid
