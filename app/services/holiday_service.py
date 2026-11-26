"""One explicit holiday; normal closure and weekly policies stay unchanged."""
from dataclasses import dataclass
from datetime import date, datetime, time
from ..repositories import holiday_repo as repo
from ..repositories import routine_policy_repo as policies
from . import shift_closure_service as single
from .scheduling_rules import WIB, HOLIDAY_LEAD, EDIT_LEAD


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


def deadline(day, now, shifts, fallback_starts=(), *, force=False):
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
    if (now>=cutoff+HOLIDAY_LEAD if force else now>cutoff):
        raise single.ClosureError('Batas konfirmasi libur H-1 jam telah lewat atau pembukaan sudah tiba.')
    return cutoff


def _prepare(conn, session, day, reason, *, force=False):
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
    cutoff=deadline(day,now,shifts,starts,force=True) if force else deadline(day,now,shifts,starts)
    plans=tuple(single._prepare(conn,session,day,s.daily_id,reason,holiday_deadline=cutoff+HOLIDAY_LEAD if force else cutoff) for s in opened)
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
        # SQL records the same opening cutoff before closures. Deferred guard
        # rejects a partially closed day at transaction completion.
        hid=repo.insert(conn,fresh.day,fresh.reason,session.user_id)
        for plan in fresh.closures:
            single.write_plan(conn,session.user_id,plan)
        single.management.repo.audit(conn,session.user_id,'CREATE','operational_holidays',hid,fresh.reason)
        if single.gen.database_now(conn).astimezone(WIB)>fresh.deadline:
            raise single.ClosureError('Batas konfirmasi libur H-1 jam telah lewat.')
        single.management.pub.notify_admin(conn)
    return hid


@dataclass(frozen=True)
class CancelPlan:
    day: date
    holiday_id: int
    original_reason: str
    created_at: datetime
    reason: str
    deadline: datetime


def _prepare_cancel(conn, session, day, reason, *, force=False):
    single.management._authorized(conn,session)
    if type(day) is not date or not isinstance(reason,str) or not reason.isprintable() or not 3<=len(reason.strip())<=150:
        raise single.ClosureError('Tanggal/alasan pembatalan tidak valid.')
    row=repo.cancel_context(conn,day)
    if row is None:raise single.ClosureError('Hari libur aktif tidak ditemukan.')
    if row['clear'] is not True:
        raise single.ClosureError('Ada riwayat jadwal atau periode terbit; perlu penyusunan ulang terpisah, tidak dibuka otomatis.')
    now=single.gen.database_now(conn).astimezone(WIB)
    if day<now.date() or (day==now.date() and row['opening'] is None):
        raise single.ClosureError('Tanggal lampau atau tanpa acuan pembukaan hari ini.')
    cutoff=datetime.combine(day,row['opening'] or time.min,WIB)-EDIT_LEAD
    if (now>=cutoff+EDIT_LEAD if force else now>cutoff):
        raise single.ClosureError('Batas pembatalan normal H-3 jam telah lewat. Perlu penanganan darurat terpisah.')
    return CancelPlan(day,row['id'],row['reason'],row['created_at'],reason.strip(),cutoff)


def preview_cancel(session,day,reason):
    single.require_role(session,'ADMIN')
    with single.management._connect() as conn:
        single.inputs.begin_read_only(conn)
        return _prepare_cancel(conn,session,day,reason)


def save_cancel(session,expected,*,confirmed=False):
    single.management._require_confirmed(session,confirmed)
    if not isinstance(expected,CancelPlan):raise single.ClosureError('Rancangan pembatalan tidak valid.')
    with single.management._connect() as conn:
        single.repo.lock(conn)
        fresh=_prepare_cancel(conn,session,expected.day,expected.reason)
        if fresh!=expected:raise single.ClosureError('Dampak pembatalan berubah. Periksa ulang.')
        hid=repo.cancel(conn,fresh.holiday_id,fresh.day,session.user_id,fresh.reason)
        single.management.repo.audit(conn,session.user_id,'UPDATE','operational_holidays',hid,'Pembatalan libur: '+fresh.reason)
        if single.gen.database_now(conn).astimezone(WIB)>fresh.deadline:
            raise single.ClosureError('Batas pembatalan normal H-3 jam telah lewat.')
        single.management.pub.notify_admin(conn)
    return hid
