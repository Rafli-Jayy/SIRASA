"""Monitoring Admin read-only. Aturan antrean/capacity tetap milik service/DB asli."""
from datetime import datetime, timedelta
from .scheduling_rules import ShiftWindow, WIB
from . import admin_service as admin
from .loket_service import project_waiting
from .voice_call_service import speaker_snapshot
from ..repositories import admin_monitor_repo as repo
from ..repositories.loket_repo import readonly_snapshot
from ..utils.permissions import require_role
from ..db import open_connection
from ..config import load_settings

ROLES=('LOKET','POLI','DOKTER')
KINDS=('dashboard','loket','poli','attendance')


def operational_day(connection, now):
    """One service date; ambiguous overlapping dates are not merged."""
    days = repo.active_service_dates(connection, now.date())
    if len(days) > 1:
        raise admin.AdminValidationError('Tanggal pelayanan aktif bertumpuk. Periksa jadwal lintas hari.')
    return days[0] if days else now.date()


def shift_bounds(row, now):
    day = row.get('work_date', now.date())
    window = ShiftWindow(day, row['start_time'], row['end_time'])
    # repo.clock returns naive WIB; also support explicitly aware observations.
    if now.utcoffset() is None:
        return window.starts_at.replace(tzinfo=None), window.ends_at.replace(tzinfo=None)
    return window.starts_at, window.ends_at


def attendance_state(row, now):
    if row['assignment_status']!='TERJADWAL': return row['assignment_status']
    if row['check_out'] is not None: return 'CHECK-OUT'
    if not row['account_active'] or not row['shift_active'] or not row['location_active']: return 'NONAKTIF'
    if row.get('daily_status')=='DITUTUP': return 'DITUTUP'
    start,end=shift_bounds(row,now)
    if now<start: return 'BELUM MULAI SHIFT'
    if now>=end: return 'SHIFT BERAKHIR'
    if row['check_in'] is None: return 'BELUM CHECK-IN'
    return row['availability']


def summarize_attendance(rows, now):
    result=[]
    for row in rows:
        r=dict(row);r['state']=attendance_state(r,now)
        start,end=shift_bounds(r,now)
        r['in_shift']=start<=now<end and r.get('daily_status')!='DITUTUP'
        r['on_duty']=r['state'] in ('AKTIF','SIAP','BELUM_SIAP','ISTIRAHAT')
        result.append(r)
    return result


def annotate_voice_playback(counters, speaker, day):
    """Hanya cocokkan fase worker dengan TTS event *yang sama* di Loket.

    Read-only; status dari antrean/tts_events tidak diubah. Heartbeat yang
    basi, event tidak cocok, atau panggilan tanggal lain tidak boleh membuat
    Admin menampilkan animasi playback.
    """
    for row in counters:
        row['voice_phase'] = None
        if (row.get('status') == 'DIPANGGIL'
                and row.get('service_date') == day
                and row.get('voice_state') == 'DIPROSES'
                and speaker.get('fresh')
                and row.get('voice_tts_id') is not None
                and row['voice_tts_id'] == speaker.get('event_id')):
            row['voice_phase'] = speaker.get('phase')



def snapshot(session, kind):
    require_role(session,'ADMIN')
    if kind not in KINDS: raise admin.AdminValidationError('Jenis monitoring tidak dikenal.')
    with open_connection(load_settings()) as connection:
        readonly_snapshot(connection)
        admin._authorize(connection, session)
        now=repo.clock(connection);day=operational_day(connection,now)
        rows=summarize_attendance(repo.attendance(connection,day),now)
        data=dict(now=now,day=day,attendance=rows)
        if kind=='dashboard': data['totals']=repo.totals(connection,day)
        elif kind=='loket':
            data.update(repo.loket(connection,day))
            data['recent_results'] = repo.recent_loket_results(connection, day)
            annotate_voice_playback(data['counters'],speaker_snapshot(connection),day)
            data['upcoming'],data['blocked']=project_waiting(data['waiting'],data['streak']) if data['streak'] is not None else ([],True)
        elif kind=='poli': data.update(repo.poli(connection,day,now))
        return data


def history(session, kind, day=None):
    require_role(session,'ADMIN')
    if kind not in repo.HISTORY: raise admin.AdminValidationError('Jenis riwayat tidak dikenal.')
    with open_connection(load_settings()) as connection:
        readonly_snapshot(connection)
        admin._authorize(connection,session)
        day=repo.clock(connection).date() if day is None else admin._date(day,'Tanggal riwayat')
        rows=repo.history(connection,kind,day)
        return dict(day=day,rows=rows[:100],truncated=len(rows)>100)
