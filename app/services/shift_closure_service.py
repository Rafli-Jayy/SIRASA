"""Close a future/unstarted stored shift, preserving all history and master data."""
from dataclasses import dataclass
from datetime import date, datetime
from ..repositories import shift_closure_repo as repo
from ..repositories import schedule_calendar_repo as cal_repo
from ..repositories import scheduling_inputs_repo as inputs
from ..repositories import scheduling_generator_repo as gen
from ..utils.permissions import require_role
from . import scheduling_management_service as management
from . import schedule_calendar_service as calendar
from . import snapshot_reader_compat as compat
from .scheduling_rules import WIB, ShiftWindow, validate_normal_shift, validate_normal_change

FIELDS={'LOKET':'counter_id','POLI':'clinic_id','DOKTER':'room_id'}


class ClosureError(ValueError):
    pass


@dataclass(frozen=True)
class Slot:
    role: str
    location_id: int
    override_id: int | None
    old_needed: int | None


@dataclass(frozen=True)
class Plan:
    shift: calendar.CalendarShift
    duties: tuple
    slots: tuple[Slot, ...]
    reason: str

    @property
    def assignment_ids(self):
        return tuple(d['id'] for d in self.duties if d['status']=='TERJADWAL')


def _slot(row):
    role=row['duty_type']
    field=FIELDS.get(role)
    if field is None or type(row.get(field)) is not int or row[field]<=0:
        raise ClosureError('Terdapat fasilitas/penugasan legacy yang perlu diperiksa.')
    return role,row[field]


def evaluate(*, now, day, daily_id, shifts, duties, weekly, overrides, masters, patient_blockers, reason, snapshot_verified=False, holiday_deadline=None):
    if type(day) is not date or type(daily_id) is not int or daily_id<=0:
        raise ClosureError('Identitas tanggal dan shift tidak valid.')
    if not isinstance(reason,str) or not 3<=len(reason.strip())<=150 or not reason.isprintable():
        raise ClosureError('Alasan penutupan wajib 3–150 karakter.')
    if not isinstance(now,datetime) or now.utcoffset() is None:
        raise ClosureError('Waktu database tidak valid.')
    target=next((s for s in shifts if s.day==day and s.daily_id==daily_id),None)
    if target is None:
        raise ClosureError('Shift harian tidak ditemukan; jadwal legacy belum dapat ditutup di sini.')
    if target.status!='TERBUKA' or target.period_status not in ('DRAFT','PUBLISHED'):
        raise ClosureError('Shift tidak terbuka atau metadata periode tidak valid.')
    window=ShiftWindow(day,target.start,target.end)
    validate_normal_shift(window)
    if holiday_deadline is None:
        validate_normal_change(now,old=window)
    elif holiday_deadline.utcoffset() is None or now.astimezone(WIB)>holiday_deadline:
        raise ClosureError("Batas konfirmasi hari libur telah lewat.")
    if now.astimezone(WIB).date()>day:
        raise ClosureError('Tanggal sudah berlalu.')
    master=next((m for m in masters if m['id']==target.shift_id),None)
    if master is None or (not compat.matches_master(target,master) and snapshot_verified is not True):
        raise ClosureError('Jam master dan snapshot berbeda; integrasi belum terverifikasi.')
    if any(d['has_attendance'] for d in duties):
        raise ClosureError('Shift memiliki riwayat check-in. Penutupan normal ditolak.')
    has_session,has_patient=patient_blockers
    if has_session:
        raise ClosureError('Shift sudah memiliki sesi Poli; perlu penanganan operasional.')
    if has_patient:
        raise ClosureError('Masih ada kewajiban pasien pada tanggal ini. Tidak ada pasien yang dibatalkan otomatis.')
    # Snapshot covers every effective demand slot, including legacy pattern slots.
    # Existing zero overrides stay untouched. Missing override becomes zero.
    keys=set()
    for row in duties:
        if row['shift_id']!=target.shift_id:
            raise ClosureError('Snapshot penugasan tidak sesuai shift.')
        if row['status']=='TERJADWAL':
            keys.add(_slot(row))
    for row in weekly:
        if (row['shift_id']==target.shift_id and row['weekday']==day.isoweekday()
            and row['valid_from']<=day and (row['valid_until'] is None or row['valid_until']>=day)):
            keys.add(_slot(row))
    indexed={}
    for row in overrides:
        if row['shift_id']!=target.shift_id or row['service_date']!=day:
            continue
        key=_slot(row)
        if key in indexed:
            raise ClosureError('Kebutuhan harian ganda; perlu pemeriksaan.')
        indexed[key]=row;keys.add(key)
    if not keys and holiday_deadline is None:
        raise ClosureError('Shift tanpa kebutuhan atau penugasan aktif perlu pemeriksaan terlebih dahulu.')
    slots=[]
    for key in sorted(keys):
        row=indexed.get(key)
        slots.append(Slot(*key,row['id'] if row else None,row['needed'] if row else None))
    return Plan(target,tuple(duties),tuple(slots),reason.strip())


def _prepare(conn, session, day, daily_id, reason, *, holiday_deadline=None):
    management._authorized(conn,session)
    now=gen.database_now(conn).astimezone(WIB)
    daily,assign=cal_repo.read(conn,day,day)
    shifts=calendar.build_calendar(now,day,day,daily,assign,{}).on(day)
    target=next((s for s in shifts if s.daily_id==daily_id),None)
    if target is None:
        raise ClosureError('Shift harian tidak ditemukan.')
    masters=inputs.shifts(conn)
    master=next((m for m in masters if m['id']==target.shift_id),None)
    verified=not compat.matches_master(target,master) and compat.verified_snapshot(conn,target,master)
    return evaluate(now=now,day=day,daily_id=daily_id,shifts=shifts,
        duties=repo.duties(conn,day,target.shift_id),weekly=inputs.weekly_demands(conn,day,day),
        overrides=inputs.day_overrides(conn,day,day),masters=masters,
        patient_blockers=repo.patient_blockers(conn,day,target.shift_id),reason=reason,snapshot_verified=verified,holiday_deadline=holiday_deadline)


def preview(session,day,daily_id,reason):
    require_role(session,'ADMIN')
    if type(day) is not date or type(daily_id) is not int or daily_id<=0:
        raise ClosureError('Identitas tanggal dan shift tidak valid.')
    with management._connect() as conn:
        inputs.begin_read_only(conn)
        return _prepare(conn,session,day,daily_id,reason)


def save(session,expected,*,confirmed=False):
    management._require_confirmed(session,confirmed)
    if not isinstance(expected,Plan):
        raise ClosureError('Rancangan penutupan tidak valid.')
    with management._connect() as conn:
        repo.lock(conn)
        s=expected.shift
        fresh=_prepare(conn,session,s.day,s.daily_id,expected.reason)
        if fresh!=expected:
            raise ClosureError('Jadwal atau dampak berubah. Periksa ulang sebelum menyimpan.')
        write_plan(conn,session.user_id,fresh)
        # Recheck cutoff after writes; failure rolls everything back.
        validate_normal_change(gen.database_now(conn),old=ShiftWindow(s.day,s.start,s.end))
        management.pub.notify_admin(conn)
    return len(fresh.assignment_ids)


def write_plan(conn, actor, plan):
    """Internal transaction writer; caller must hold locks and revalidate plan."""
    s=plan.shift
    for slot in plan.slots:
        if slot.old_needed==0:
            continue
        oid=repo.zero_need(conn,s.day,s.shift_id,slot.role,slot.location_id,
            slot.override_id,slot.old_needed,actor,plan.reason)
        management.repo.audit(conn,actor,'UPDATE' if slot.override_id is not None else 'CREATE',
            'operational_day_overrides',oid,f'Tutup shift #{s.daily_id}: {slot.old_needed} -> 0; {plan.reason}')
    for did in plan.assignment_ids:
        repo.cancel_duty(conn,s.day,s.shift_id,did,plan.reason)
        management.repo.audit(conn,actor,'UPDATE','duty_assignments',did,
            f'Tutup shift #{s.daily_id}: TERJADWAL -> DIBATALKAN; {plan.reason}')
    repo.close_daily(conn,s.day,s.daily_id,s.shift_id)
    management.repo.audit(conn,actor,'UPDATE','daily_shifts',s.daily_id,
        f'TERBUKA -> DITUTUP; {plan.reason}')
