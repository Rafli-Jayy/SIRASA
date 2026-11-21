"""DEV-021: generator append-only, preview murni dan transaksi atomik."""
from dataclasses import dataclass
from datetime import date, timedelta
from ..config import load_settings
from ..db import open_connection
from ..repositories import schedule_repo as repo
from ..utils.permissions import require_role
from .admin_service import AdminValidationError, _authorize, _date

ROLES=('LOKET','POLI','DOKTER')


@dataclass(frozen=True)
class Entry:
    row: dict
    status: str
    reason: str


@dataclass(frozen=True)
class Plan:
    begin: date
    end: date
    entries: tuple[Entry,...]
    sessions: tuple[tuple,...]
    session_labels: tuple[tuple,...] = ()
    @property
    def conflicts(self): return sum(e.status=='KONFLIK' for e in self.entries)
    @property
    def new(self): return sum(e.status=='BARU' for e in self.entries)
    @property
    def existing(self): return sum(e.status=='SUDAH ADA' for e in self.entries)
    @property
    def skipped(self): return sum(e.status=='DILEWATI' for e in self.entries)


@dataclass(frozen=True)
class Result:
    plan: Plan
    assignments: int=0
    sessions: int=0


def bounds(today, begin=None, end=None):
    start=today if begin is None else _date(begin,'Tanggal awal')
    finish=(start+timedelta(days=6) if begin is None else start) if end is None else _date(end,'Tanggal akhir')
    if start<today or finish<start or (finish-start).days>=31:
        raise AdminValidationError('Rentang harus mulai hari ini atau mendatang, berurutan, maksimal 31 hari.')
    return start,finish


def valid(row):
    return (row['duty_type'] in ROLES and row['role']==row['duty_type'] and
            row['account_active'] and row['shift_active'] and row['location_active'])


def identity(r):
    return tuple(r[k] for k in ('user_id','shift_id','duty_type','counter_id','clinic_id','room_id','station_id'))


def overlap(a,b):
    if a['work_date']!=b['work_date'] or not (a['start_time']<b['end_time'] and b['start_time']<a['end_time']):
        return False
    return (a['user_id']==b['user_id'] or any(a[k] is not None and a[k]==b[k] for k in ('counter_id','room_id','station_id')))


def make_plan(begin,end,weekly,daily,sessions):
    """Tidak menulis DB. Catatan pembatalan/penggantian tidak dihidupkan kembali."""
    entries=[]
    for offset in range((end-begin).days+1):
        day=begin+timedelta(days=offset)
        old=[r for r in daily if r['work_date']==day]
        active=[r for r in old if r['status']=='TERJADWAL']
        candidates=[]
        for w in weekly:
            if w['weekday']!=day.isoweekday() or not (w['valid_from']<=day and (w['valid_until'] is None or day<=w['valid_until'])):continue
            r=dict(w,work_date=day)
            related=[x for x in old if x['weekly_schedule_id']==w['id'] or identity(x)==identity(r)]
            if any(x['status']=='TERJADWAL' for x in related):
                # Link yang dipindah/diubah manual tetap dihormati; tidak ditimpa.
                entries.append(Entry(r,'SUDAH ADA','Penugasan asal atau identik sudah tersedia.'))
            elif related:
                entries.append(Entry(r,'DILEWATI','Riwayat pembatalan/penggantian dipertahankan.'))
            elif w['duty_type'] not in ROLES:
                entries.append(Entry(r,'DILEWATI','Jenis tugas legacy tidak digunakan.'))
            elif not valid(r):
                entries.append(Entry(r,'KONFLIK','Role, akun, shift atau fasilitas tidak aktif/sesuai.'))
            else:candidates.append(r)
        for i,r in enumerate(candidates):
            conflict=any(overlap(r,x) for x in active) or any(i!=j and overlap(r,x) for j,x in enumerate(candidates))
            entries.append(Entry(r,'KONFLIK' if conflict else 'BARU','Waktu petugas/Loket/ruang bertabrakan.' if conflict else 'Siap dibuat.'))
    # Sesi juga melengkapi penugasan dokter manual yang valid. Tidak mengubah sesi lama.
    doctors=[r for r in daily if r['status']=='TERJADWAL' and r['duty_type']=='DOKTER' and valid(r)]
    doctors += [e.row for e in entries if e.status=='BARU' and e.row['duty_type']=='DOKTER']
    existing={(r['service_date'],r['clinic_id'],r['shift_id']) for r in sessions}
    keys={(r['work_date'],r['target_clinic'],r['shift_id']) for r in doctors if r['target_clinic'] is not None}
    labels={(r['work_date'],r['target_clinic'],r['shift_id']):(r['clinic_name'],r['shift']) for r in doctors}
    new_keys=tuple(sorted(keys-existing))
    return Plan(begin,end,tuple(sorted(entries,key=lambda e:(e.row['work_date'],e.row['id']))),new_keys,tuple(labels[k] for k in new_keys))


def _plan(conn,begin,end):
    a,b=bounds(repo.today(conn),begin,end)
    return make_plan(a,b,repo.weekly(conn,a,b),repo.daily(conn,a,b),repo.sessions(conn,a,b))


def preview(session,begin=None,end=None):
    require_role(session,'ADMIN')
    with open_connection(load_settings()) as conn:
        with conn.cursor() as cur:cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        _authorize(conn,session)
        return _plan(conn,begin,end)


def generate(session,begin=None,end=None,expected=None):
    require_role(session,'ADMIN')
    with open_connection(load_settings()) as conn:
        _authorize(conn,session)
        repo.lock_generation(conn)
        _authorize(conn,session)
        plan=_plan(conn,begin,end)
        if expected is not None and plan!=expected:
            raise AdminValidationError('Jadwal berubah sejak preview. Periksa ulang sebelum generate.')
        if plan.conflicts:return Result(plan)
        for entry in plan.entries:
            if entry.status=='BARU':repo.insert_assignment(conn,entry.row,session.user_id)
        count=sum(repo.insert_session(conn,key,session.user_id) for key in plan.sessions)
        return Result(plan,plan.new,count)


def list_sessions(session,begin,end):
    require_role(session,'ADMIN')
    with open_connection(load_settings()) as conn:
        _authorize(conn,session)
        a,b=bounds(repo.today(conn),begin,end)
        return repo.sessions(conn,a,b)
