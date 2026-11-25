"""01F1: izin normal H-1; izin terdampak penugasan terbit ditahan untuk 01F2."""
from dataclasses import dataclass
from datetime import datetime,timedelta,time
from ..repositories import staff_availability_repo as repo
from ..repositories import scheduling_inputs_repo as inputs
from ..repositories import scheduling_generator_repo as gen
from ..repositories import scheduling_publication_repo as pub
from ..utils.permissions import require_role, AccessDenied
from .scheduling_rules import WIB,validate_normal_leave


class AvailabilityError(ValueError):
    pass


@dataclass(frozen=True)
class LeavePreview:
    staff_id: int
    start: datetime
    end: datetime
    staff_name: str
    role: str
    affected: tuple[int,...]
    overlaps: tuple[int,...]

    @property
    def blockers(self):
        result=[]
        if self.overlaps: result.append(f'Izin aktif bertumpang tindih: {list(self.overlaps)}.')
        if self.affected: result.append(f'Penugasan terbit terdampak: {list(self.affected)}. Penggantian/penutupan perlu diproses pada 01F2.')
        return tuple(result)


def _connect():
    from ..config import load_settings
    from ..db import open_connection
    return open_connection(load_settings())


def _authorize(conn,session):
    require_role(session,'ADMIN')
    if inputs.account_status(conn,session.user_id)!=('ADMIN',True):
        raise AccessDenied('Admin tidak aktif atau role berubah.')


def _validate(staff_id,start,end,now):
    if type(staff_id) is not int or staff_id<=0: raise AvailabilityError('ID petugas tidak valid.')
    if any(not isinstance(x,datetime) or x.tzinfo is not None for x in (start,end)):
        raise AvailabilityError('Waktu izin harus tanggal/jam lokal WIB tanpa timezone.')
    if not start<end<=start+timedelta(days=31): raise AvailabilityError('Durasi izin harus lebih dari 0 dan maksimal 31 hari.')
    validate_normal_leave(now,start.date())


def _preview(conn,staff_id,start,end):
    _validate(staff_id,start,end,gen.database_now(conn))
    row=next((x for x in repo.staff(conn) if x['id']==staff_id and x['is_active']),None)
    if row is None: raise AvailabilityError('Pilih petugas operasional aktif.')
    return LeavePreview(staff_id,start,end,row['full_name'],row['role'],
        tuple(x['id'] for x in repo.affected(conn,staff_id,start,end)),
        tuple(x['id'] for x in repo.overlaps(conn,staff_id,start,end)))


def snapshot(session):
    require_role(session,'ADMIN')
    with _connect() as conn:
        inputs.begin_read_only(conn); _authorize(conn,session)
        today=gen.database_now(conn).astimezone(WIB).date()
        return {'today':today,'staff':repo.staff(conn),'periods':repo.periods(conn,datetime.combine(today,time.min))}


def preview(session,staff_id,start,end):
    require_role(session,'ADMIN')
    with _connect() as conn:
        inputs.begin_read_only(conn); _authorize(conn,session)
        return _preview(conn,staff_id,start,end)


def _reason(reason):
    if not isinstance(reason,str) or not 3<=len(reason.strip())<=200:
        raise AvailabilityError('Alasan administrasi wajib 3–200 karakter.')
    return reason.strip()


def record(session,plan,reason,*,confirmed=False):
    require_role(session,'ADMIN')
    if confirmed is not True or not isinstance(plan,LeavePreview): raise AvailabilityError('Preview dan konfirmasi Admin wajib.')
    reason=_reason(reason)
    with _connect() as conn:
        repo.lock_changes(conn); _authorize(conn,session)
        current=_preview(conn,plan.staff_id,plan.start,plan.end)
        if current!=plan: raise AvailabilityError('Data berubah sejak preview; periksa ulang.')
        if current.blockers: raise AvailabilityError(' '.join(current.blockers))
        pid=repo.insert_period(conn,plan.staff_id,plan.start,plan.end,session.user_id)
        repo.audit(conn,session.user_id,'CREATE',pid,reason,None,
                   {'staff_user_id':plan.staff_id,'starts_at':plan.start,'ends_at':plan.end})
        pub.notify_admin(conn)
        return pid


def revoke(session,expected,reason,*,confirmed=False):
    require_role(session,'ADMIN')
    if confirmed is not True: raise AvailabilityError('Konfirmasi Admin wajib.')
    reason=_reason(reason)
    with _connect() as conn:
        repo.lock_changes(conn); _authorize(conn,session)
        now=gen.database_now(conn).astimezone(WIB)
        row=next((r for r in repo.periods(conn,datetime.combine(now.date(),time.min)) if r['id']==expected['id']),None)
        if row!=expected or row is None or row['revoked_at'] is not None: raise AvailabilityError('Izin berubah atau sudah dicabut.')
        validate_normal_leave(now,row['starts_at'].date())
        repo.revoke_period(conn,row['id'],session.user_id)
        repo.audit(conn,session.user_id,'UPDATE',row['id'],reason,{'revoked':False},{'revoked':True})
        pub.notify_admin(conn)
