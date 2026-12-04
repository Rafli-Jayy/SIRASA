"""HSC: explicit per-action preview, password reauthentication, atomic audit.
Only cutoff is bypassed. Never reopen closed attendance or discard patients.
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import json
import re
from ..config import load_settings
from ..db import open_connection
from ..repositories import hsc_repo as repo
from ..utils.permissions import require_role, AccessDenied
from ..utils.security import verify_password

WIB=timezone(timedelta(hours=7))
ACTIONS=frozenset(('FORCE_SHIFT','FORCE_HOLIDAY','FORCE_CANCEL','SOFT_RESET','FULL_RESET'))


@dataclass(frozen=True)
class Plan:
    action: str
    day: date
    target: int
    reason: str
    start: str
    end: str
    before: str
    detail: object=None

    def lines(self):
        b=json.loads(self.before)
        lines=[f'{self.action} | {self.day:%d/%m/%Y}',f'Alasan: {self.reason}',
               f"Shift: {len(b['shifts'])} | Penugasan: {len(b['duties'])} | Sesi: {len(b['sessions'])}",
               f"Kehadiran terbuka: {sum(x['checked_out_at'] is None for x in b['attendance'])}",
               'Nomor harian, tiket dan riwayat tidak dihapus.']
        if self.action=='FORCE_SHIFT':
            old=next(x for x in b['shifts'] if x['id']==self.target)
            lines += [f"Shift #{self.target}: {old['start_time']}–{old['end_time']} → {self.start}–{self.end}"]
        elif self.action=='FORCE_HOLIDAY':lines += [f'{len(self.detail.closures)} shift ditutup; {self.detail.assignment_count} tugas dibatalkan.']
        elif self.action=='FORCE_CANCEL' and hasattr(self.detail,'lines'):lines+=self.detail.lines()
        elif self.action=='FULL_RESET':lines+=['Kehadiran terbuka hari ini ditutup final. Tidak bisa check-in ulang pada ID tugas yang sama.']
        elif self.action=='SOFT_RESET':lines+=['Kehadiran dan kesiapan tetap; bersihkan countdown dan jatah antrean.']
        return lines


def _authorize(conn, session, password=None, *, reauth=False):
    require_role(session,'ADMIN')
    row=repo.account(conn,session.user_id,lock=reauth)
    if row is None or row[:2]!=('ADMIN',True):raise AccessDenied('Akun Admin tidak aktif atau role berubah.')
    if reauth and (not isinstance(password,str) or not password or not verify_password(password,row[2])):
        raise AccessDenied('Reautentikasi Admin gagal.')


def _clock(value, end=False):
    if end and value=='24:00':return 1440
    if not isinstance(value,str) or not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]',value):
        raise ValueError('Gunakan HH:MM; 24:00 hanya sebagai akhir shift.')
    h,m=map(int,value.split(':'));return h*60+m


def _stored_clock(value):
    # PostgreSQL JSON times include seconds; refuse unknown/nonminute clocks.
    if not isinstance(value,str) or len(value)!=8 or value[5:]!=':00':raise ValueError('Jam snapshot bukan menit utuh.')
    return _clock(value[:5],True)


def _validate(action,day,target,reason,start,end):
    if action not in ACTIONS or type(day) is not date or type(target) is not int or target<0:
        raise ValueError('Aksi, tanggal atau ID HSC tidak valid.')
    if not isinstance(reason,str) or not reason.isprintable() or not 3<=len(reason.strip())<=150:
        raise ValueError('Alasan wajib 3–150 karakter.')
    if (target>0)!=(action in ('FORCE_SHIFT','FORCE_CANCEL')):raise ValueError('Target HSC tidak valid.')
    if action=='FORCE_SHIFT':
        a,b=_clock(start),_clock(end,True)
        if not a<b or b-a>=1440:raise ValueError('Shift wajib same-day dan kurang dari 24 jam.')
    return reason.strip()


def _prepare(conn,session,action,day,target,reason,start,end):
    reason=_validate(action,day,target,reason,start,end)
    now=repo.now(conn).astimezone(WIB)
    if day<now.date():raise ValueError('HSC tidak mengubah tanggal lampau.')
    data=repo.snapshot(conn,day);detail=None
    if action=='FORCE_SHIFT':
        row=next((x for x in data['shifts'] if x['id']==target and x['status']=='TERBUKA'),None)
        if not row:raise ValueError('Shift harian terbuka tidak ditemukan.')
        if any(x['cancelled_at'] is None for x in data['holidays']):raise ValueError('Tanggal masih libur.')
        old_start,old_end=_stored_clock(row['start_time']),_stored_clock(row['end_time'])
        if (_clock(start),_clock(end,True))==(old_start,old_end):raise ValueError('Jam tidak berubah.')
        if now>=datetime.combine(day,time.min,WIB)+timedelta(minutes=min(old_start,_clock(start))):raise ValueError('Shift sudah dimulai.')
        if data['tickets'] or data['sessions'] or data['attendance']:raise ValueError('Tanggal sudah memiliki tiket, sesi atau kehadiran.')
        if not any(x['shift_id']==row['shift_id'] and x['status']=='TERJADWAL' for x in data['duties']):raise ValueError('Tidak ada petugas terjadwal.')
        # PostgreSQL guard rechecks all eligibility, leave and cross-date gap on write.
    elif action=='FORCE_HOLIDAY':
        from . import holiday_service as h
        detail=h._prepare(conn,session,day,reason,force=True)
    elif action=='FORCE_CANCEL':
        from . import holiday_service as h,holiday_replan_service as r
        from ..repositories import holiday_replan_repo as rr
        active=next((x for x in data['holidays'] if x['id']==target and x['cancelled_at'] is None),None)
        if not active:raise ValueError('ID libur aktif tidak ditemukan.')
        ctx=h.repo.cancel_context(conn,day)
        if ctx is None or ctx['id']!=target:raise ValueError('Libur berubah.')
        if ctx['clear']:detail=h._prepare_cancel(conn,session,day,reason,force=True)
        else:
            row=rr.context(conn,day)
            if row['id']!=target:raise ValueError('Libur berubah.')
            detail=r.build_plan(row,rr.candidates(conn,target),now,reason,force=True)
    else:
        if day!=now.date():raise ValueError('Reset hanya untuk hari ini.')
        if data['blocked']:raise ValueError('Reset ditolak: masih ada kewajiban pasien atau audio aktif.')
    return Plan(action,day,target,reason,start,end,json.dumps(data,sort_keys=True,separators=(',',':')),detail)


def preview(session,action,day,target,reason,start='',end=''):
    require_role(session,'ADMIN')
    with open_connection(load_settings()) as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        _authorize(conn,session)
        return _prepare(conn,session,action,day,target,reason,start,end)


def execute(session,expected,password,*,confirmed=False):
    require_role(session,'ADMIN')
    if confirmed is not True or not isinstance(expected,Plan):raise ValueError('Konfirmasi HSC wajib.')
    with open_connection(load_settings()) as conn:
        repo.lock(conn)
        _authorize(conn,session,password,reauth=True)
        fresh=_prepare(conn,session,expected.action,expected.day,expected.target,expected.reason,expected.start,expected.end)
        if fresh!=expected:raise ValueError('Dampak HSC berubah; periksa ulang.')
        repo.begin(conn,session.user_id,fresh.action,fresh.day,fresh.target,fresh.reason,fresh.before)
        if fresh.action=='FORCE_SHIFT':
            repo.shift(conn,fresh.day,fresh.target,fresh.start,fresh.end)
            old=next(x for x in json.loads(fresh.before)['shifts'] if x['id']==fresh.target)
            opening=datetime.combine(fresh.day,time.min,WIB)+timedelta(minutes=min(_stored_clock(old['start_time']),_clock(fresh.start)))
            if repo.now(conn)>=opening:raise ValueError('Shift sudah dimulai.')
        elif fresh.action=='FORCE_HOLIDAY':
            from . import holiday_service as h
            p=fresh.detail
            hid=h.repo.insert(conn,p.day,p.reason,session.user_id)
            for closure in p.closures:h.single.write_plan(conn,session.user_id,closure)
            h.single.management.repo.audit(conn,session.user_id,'CREATE','operational_holidays',hid,'HSC: '+p.reason)
            if repo.now(conn)>=p.deadline+timedelta(hours=1):raise ValueError('Pembukaan sudah tiba.')
        elif fresh.action=='FORCE_CANCEL':
            from . import holiday_service as h,holiday_replan_service as r
            from ..repositories import holiday_replan_repo as rr
            p=fresh.detail
            if isinstance(p,r.Plan):
                rr.validate(conn,p.holiday_id)
                r.write_plan(conn,session.user_id,p)
            else:
                hid=h.repo.cancel(conn,p.holiday_id,p.day,session.user_id,p.reason)
                h.single.management.repo.audit(conn,session.user_id,'UPDATE','operational_holidays',hid,'HSC: '+p.reason)
            if repo.now(conn)>=p.deadline+timedelta(hours=3):raise ValueError('Pembukaan sudah tiba.')
        else:repo.reset(conn,fresh.day,fresh.action=='FULL_RESET',session.user_id)
        return repo.finish(conn,fresh.day)


def history(session):
    require_role(session,'ADMIN')
    with open_connection(load_settings()) as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        _authorize(conn,session)
        return repo.history(conn)


def targets(session, day, action):
    require_role(session,'ADMIN')
    with open_connection(load_settings()) as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        _authorize(conn,session)
        b=repo.snapshot(conn,day)
        if action=='FORCE_SHIFT':
            return [(x['id'],f"#{x['id']} · {x['start_time'][:5]}–{x['end_time'][:5]}") for x in b['shifts'] if x['status']=='TERBUKA']
        if action=='FORCE_CANCEL':
            return [(x['id'],f"#{x['id']} · {x['reason']}") for x in b['holidays'] if x['cancelled_at'] is None]
        raise ValueError('Jenis target tidak valid.')


def day_summary(session, day):
    require_role(session, 'ADMIN')
    if type(day) is not date:
        raise ValueError('Tanggal wajib valid.')
    with open_connection(load_settings()) as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        _authorize(conn, session)
        now_day = repo.now(conn).astimezone(WIB).date()
        b = repo.snapshot(conn, day)
        shifts = list(b.get('shifts') or ())
        duties = list(b.get('duties') or ())
        holidays = [h for h in (b.get('holidays') or ()) if h.get('cancelled_at') is None]
        return {
            'day': day,
            'today': now_day,
            'shifts': shifts,
            'duties_active': sum(1 for d in duties if d.get('status') == 'TERJADWAL'),
            'holidays': holidays,
            'tickets': len(b.get('tickets') or ()),
            'sessions': len(b.get('sessions') or ()),
            'attendance_open': sum(1 for a in (b.get('attendance') or ()) if a.get('checked_out_at') is None),
            'blocked': bool(b.get('blocked')),
        }
