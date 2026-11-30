"""Build incremental candidate 27 only against the verified candidate 26 tree."""
from pathlib import Path
from difflib import unified_diff
import re

TEMPLATES=Path(__file__).resolve().parent/'batch_operational_001'
NEW={'app/repositories/operational_repo.py':'operational_repo.py','app/services/operational_service.py':'operational_service.py','app/ui/admin_operational.py':'admin_operational.py','tests/test_operational_001.py':'test_operational_001.py'}
PATHS=('app/repositories/loket_repo.py','app/services/loket_service.py','app/services/checkout_service.py','app/repositories/clinical_repo.py','app/services/clinical_service.py','app/ui/menu_clinical.py','app/ui/menu_loket.py','app/ui/admin_monitor.py','app/ui/admin_controller.py','app/main.py','app/services/schema_contract.py','tests/test_rev006_release_integration_001.py')


def one(s,a,b,n=1):
    if s.count(a)!=n:raise ValueError(f'Anchor drift ({s.count(a)} expected {n}): {a[:150]}')
    return s.replace(a,b)


def block(s,name,fn):
    a=s.index('def '+name+'(');m=re.search(r'\n\ndef \w+\(',s[a+1:]);b=a+1+m.start() if m else len(s)
    return s[:a]+fn(s[a:b])+s[b:]


def transform(path,s):
    if path=='app/repositories/loket_repo.py':
        s=one(s,'        AND sh.daily_status IS DISTINCT FROM \'DITUTUP\'\n       ) AS in_shift,','''        AND sh.daily_status IS DISTINCT FROM 'DITUTUP'
        AND sirasa.operational_clear_rev006(da.id,statement_timestamp())
       ) AS in_shift,
       (sh.is_active AND sh.daily_status IS DISTINCT FROM 'DITUTUP' AND sh.starts_at-interval '15 minutes'<=statement_timestamp()
          AND statement_timestamp()<sh.starts_at AND sirasa.operational_clear_rev006(da.id,statement_timestamp())) AS preparation,
       (a.id IS NOT NULL AND a.checked_out_at IS NULL AND a.checked_in_at<=statement_timestamp()
          AND sh.ends_at<=statement_timestamp() AND sh.daily_status IS DISTINCT FROM 'DITUTUP' AND sirasa.operational_pending_rev006(a.id)>0
          AND sirasa.operational_clear_rev006(da.id,statement_timestamp())) AS soft_closing,
       (statement_timestamp()<sh.ends_at-interval '10 minutes' AND sh.starts_at<=statement_timestamp()) AS issue_window,
       (statement_timestamp()+interval '15 minutes'<=sh.ends_at) AS rest_window,
       EXISTS(SELECT 1 FROM sirasa.staff_readiness_history h WHERE h.attendance_id=a.id AND h.event_kind='REST') AS rest_used,
       (SELECT h.rest_until FROM sirasa.staff_readiness_history h WHERE h.attendance_id=a.id AND h.event_kind='REST' ORDER BY h.event_no DESC LIMIT 1) AS rest_until,
       (SELECT seconds_left FROM sirasa.operational_status_rev006(a.id)) AS checkout_seconds,
       a.availability AS raw_availability,''')
        s=one(s,'a.id AS attendance_id, a.checked_out_at, a.availability,','a.id AS attendance_id, a.checked_out_at, sirasa.clinical_availability_rev006(a.id,a.availability,da.duty_type,statement_timestamp()) AS availability,')
        s=one(s,"   AND da.work_date=(statement_timestamp() AT TIME ZONE 'Asia/Jakarta')::date", """   AND (da.work_date=(statement_timestamp() AT TIME ZONE 'Asia/Jakarta')::date
        OR (sh.starts_at-interval '15 minutes'<=statement_timestamp() AND statement_timestamp()<sh.starts_at)
        OR (a.id IS NOT NULL AND a.checked_out_at IS NULL))""")
        # Preserve original function for historical unit test contract; scope new production calls in separate function.
        a=s.index('def next_waiting(');b=s.index('\n\ndef advance_call(',a)
        t=s[a:b];t=one(t,'def next_waiting(connection, queue_control_id: int, category: str, service_date):','def next_waiting_shift(connection, queue_control_id: int, category: str, service_date, shift_id):')
        t=one(t,'AND t.service_date=%s', '''AND t.service_date=%s AND t.final_status='AKTIF'
            AND EXISTS(SELECT 1 FROM sirasa.ticket_capacity_reservations rr JOIN sirasa.clinic_sessions ss ON ss.id=rr.clinic_session_id
                WHERE rr.ticket_id=t.id AND ss.service_date=t.service_date AND ss.shift_id=%s)''')
        t=one(t,'(queue_control_id, category, service_date))','(queue_control_id, category, service_date, shift_id))')
        s=s[:b]+'\n\n'+t+s[b:]
        # Keep existing readers for historic callers; add scoped UI readers.
        for name,signature,params in (
          ('queue_summary','def queue_summary(connection, service_date):','(service_date,)'),
          ('list_suspended','def list_suspended(connection, queue_control_id: int, service_date):','(queue_control_id, service_date)'),
          ('waiting_preview','def waiting_preview(connection, service_date, limit=3):','(control[0], category, service_date, limit)')):
            a=s.index('def '+name+'(');m=re.search(r'\n\ndef \w+\(',s[a+1:]);b=a+1+m.start() if m else len(s)
            t=s[a:b]
            new_sig=signature.replace(name+'(',name+'_shift(').replace('limit=3','shift_id, limit=3') if name=='waiting_preview' else signature.replace(name+'(',name+'_shift(')[:-2]+', shift_id):'
            t=one(t,signature,new_sig)
            t=one(t,'AND t.service_date=%s',"""AND t.service_date=%s AND t.final_status='AKTIF'
            AND EXISTS(SELECT 1 FROM sirasa.ticket_capacity_reservations rr JOIN sirasa.clinic_sessions ss ON ss.id=rr.clinic_session_id
                WHERE rr.ticket_id=t.id AND ss.service_date=t.service_date AND ss.shift_id=%s)""")
            if name=='queue_summary':t=one(t,params,'(service_date, shift_id)')
            elif name=='waiting_preview':t=one(t,params,'(control[0], category, service_date, shift_id, limit)')
            else:t=one(t,params,'(queue_control_id, service_date, shift_id)')
            s=s[:b]+'\n\n'+t+s[b:]
        # Check reactivation against original reservation before moving it.
        return s+'''\n\ndef ticket_matches_shift(connection, queue_id, shift_id):
    with connection.cursor() as cur:
        cur.execute("""SELECT EXISTS(SELECT 1 FROM sirasa.queue_entries q
          JOIN sirasa.ticket_capacity_reservations rr ON rr.ticket_id=q.ticket_id
          JOIN sirasa.clinic_sessions ss ON ss.id=rr.clinic_session_id
          WHERE q.id=%s AND ss.shift_id=%s)""",(queue_id,shift_id))
        return bool(cur.fetchone()[0])
'''
    if path=='app/services/loket_service.py':
        s=one(s,'    observed_at: datetime | None = None','''    observed_at: datetime | None = None
    shift_id: int | None = None
    preparation: bool = False
    soft_closing: bool = False
    issue_window: bool | None = None
    rest_window: bool = False
    rest_used: bool = False
    rest_until: datetime | None = None
    checkout_seconds: int | None = None
    raw_availability: str | None = None

    @property
    def can_issue(self) -> bool:
        return self.can_work and self.in_shift and self.issue_window is not False

    @property
    def can_rest(self) -> bool:
        return self.can_work and self.in_shift and self.rest_window and not self.rest_used''')
        s=one(s,'return (self.in_shift and self.counter_active and self.shift_active\n                and self.attendance_id is None)','return ((self.in_shift or self.preparation) and self.counter_active and self.shift_active\n                and self.attendance_id is None)')
        s=one(s,'return (self.in_shift and self.counter_active and self.shift_active\n                and self.attendance_id is not None','return ((self.in_shift or self.soft_closing) and self.counter_active and self.shift_active\n                and self.attendance_id is not None')
        s=one(s,'work_date=row.get("work_date"), observed_at=row.get("observed_at"),','''work_date=row.get("work_date"), observed_at=row.get("observed_at"),
        shift_id=row.get("shift_id"), preparation=bool(row.get("preparation")), soft_closing=bool(row.get("soft_closing")),
        issue_window=row.get("issue_window"), rest_window=bool(row.get("rest_window")), rest_used=bool(row.get("rest_used")),
        rest_until=row.get("rest_until"),checkout_seconds=row.get("checkout_seconds"),raw_availability=row.get("raw_availability"),''')
        s=one(s,'    if not duty.in_shift:\n        raise LoketValidationError("Sekarang di luar jam shift Loket.")','''    if lock and not (duty.in_shift or duty.preparation or duty.soft_closing):
        raise LoketValidationError("Sekarang di luar jam shift Loket.")''')
        s=one(s,'    duty = _periksa_penugasan_loket(conn, session, assignment_id)\n    if not duty.can_work:', '''    repo.capacity_lock(conn)
    duty = _periksa_penugasan_loket(conn, session, assignment_id)
    if not duty.can_work:''')
        s=one(s,'    if repo.lock_attendance(conn, duty.attendance_id) != ("AKTIF", None):','''    if duty.raw_availability == 'ISTIRAHAT' and duty.availability == 'AKTIF':
        from ..repositories.operational_repo import normalize_loket
        normalize_loket(conn,duty.attendance_id)
    if repo.lock_attendance(conn, duty.attendance_id) != ("AKTIF", None):''')
        s=one(s,'        repo.capacity_lock(conn)\n        duty = _pastikan_loket_siap(conn, session, assignment_id)','        duty = _pastikan_loket_siap(conn, session, assignment_id)',2)
        s=one(s,'        result = repo.issue_ticket(conn, category, duty.attendance_id, duty.counter_id, clinic_id)','''        if not duty.can_issue:raise LoketValidationError('Penerbitan tiket ditutup: persiapan, soft closing atau cutoff H-10.')
        result = repo.issue_ticket(conn, category, duty.attendance_id, duty.counter_id, clinic_id)''')
        s=one(s,'        duty = _periksa_penugasan_loket(conn, session, assignment_id)\n        if duty.checked_out:', '''        repo.capacity_lock(conn)
        duty = _periksa_penugasan_loket(conn, session, assignment_id)
        if duty.checked_out:''')
        s=one(s,'        attendance_id = repo.insert_checkin(conn, assignment_id)','''        if not duty.can_check_in:raise LoketValidationError('Check-in dibuka H-15 sampai akhir shift.')
        attendance_id = repo.insert_checkin(conn, assignment_id)''')
        s=one(s,'        if not duty.can_work:\n            raise LoketValidationError("Petugas belum siap menerbitkan tiket.")','        if not duty.can_issue:\n            raise LoketValidationError("Penerbitan tiket ditutup pada cutoff H-10 atau di luar shift.")')
        s=one(s,'"can_work": duty.can_work,"waiting_reguler":','"can_work": duty.can_work,"can_issue": duty.can_issue,"waiting_reguler":')
        # Preserve test-double behavior for old tests where shift_id is absent.
        s=one(s,'priority_streak: int, service_date: date) -> dict:', 'priority_streak: int, service_date: date, shift_id=None) -> dict:')
        s=one(s,'    row = repo.next_waiting(conn, queue_id, first, service_date)\n    if row is None:\n        row = repo.next_waiting(conn, queue_id, second, service_date)', '''    def pick(category):
        if shift_id is None:return repo.next_waiting(conn,queue_id,category,service_date)
        return repo.next_waiting_shift(conn,queue_id,category,service_date,shift_id)
    row=pick(first)
    if row is None:row=pick(second)''')
        s=one(s,'_pilih_nomor_menunggu(conn, queue_id, streak, duty.work_date)','_pilih_nomor_menunggu(conn, queue_id, streak, duty.work_date, duty.shift_id)')
        s=one(s,'summary = repo.queue_summary(conn, duty.work_date)','summary = (repo.queue_summary_shift(conn,duty.work_date,duty.shift_id) if duty.shift_id is not None else repo.queue_summary(conn,duty.work_date))',2)
        s=one(s,'streak, rows = repo.waiting_preview(conn, duty.work_date)','streak, rows = (repo.waiting_preview_shift(conn,duty.work_date,duty.shift_id) if duty.shift_id is not None else repo.waiting_preview(conn,duty.work_date))')
        s=one(s,'return repo.list_suspended(conn, int(ctl[0]), duty.work_date)','return (repo.list_suspended_shift(conn,int(ctl[0]),duty.work_date,duty.shift_id) if duty.shift_id is not None else repo.list_suspended(conn,int(ctl[0]),duty.work_date))')
        s=one(s,'        if record is None:\n            raise LoketValidationError("Nomor tidak ditangguhkan atau sudah selesai.")','''        if record is None:
            raise LoketValidationError("Nomor tidak ditangguhkan atau sudah selesai.")
        if duty.shift_id is not None and not repo.ticket_matches_shift(conn,queue_id,duty.shift_id):
            raise LoketValidationError('Nomor bukan reservasi shift ini.')''')
        return s+'''\n\ndef rest(session,assignment_id):
    """One timed rest on the current shift; no rest during soft closing."""
    _require_loket(session)
    from ..repositories.operational_repo import rest_loket
    with open_connection(load_settings()) as conn:
        duty=_pastikan_loket_siap(conn,session,_pastikan_id_positif(assignment_id,'Penugasan'))
        if not duty.can_rest:raise LoketValidationError('Istirahat tidak tersedia: sisa shift atau jatah istirahat.')
        try:rest_loket(conn,duty.attendance_id)
        except ValueError as exc:raise LoketValidationError(str(exc)) from exc
        repo.log_action(conn,session.user_id,'LOKET_REST','attendances',duty.attendance_id,'Istirahat 15 menit')
'''
    if path=='app/services/checkout_service.py':
        return one(s,'        _account(conn, session.user_id, role)\n        duty = repo.lock_assignment','        from ..repositories.operational_repo import lock\n        lock(conn)\n        _account(conn, session.user_id, role)\n        duty = repo.lock_assignment')
    if path=='app/repositories/clinical_repo.py':
        s=one(s,' statement_timestamp() AS now,',''' statement_timestamp() AS now,
 sirasa.operational_clear_rev006(d.id,statement_timestamp()) AS operational_clear,
 sirasa.operational_pending_rev006(a.id) AS pending,
 (SELECT seconds_left FROM sirasa.operational_status_rev006(a.id)) AS checkout_seconds,''')
        return one(s,'AND w.starts_at<=statement_timestamp() AND statement_timestamp()<w.ends_at','''AND w.starts_at<=statement_timestamp() AND (statement_timestamp()<w.ends_at OR sirasa.operational_pending_rev006(a.id)>0)
       AND sirasa.operational_clear_rev006(d.id,statement_timestamp())''')
    if path=='app/services/clinical_service.py':
        s=one(s,"or not d['available']:","or not d['available'] or not d.get('operational_clear',True):")
        s=one(s,"    return 'ENDED'","    if d.get('pending',0)>0 and d['attendance_id'] is not None and d['checked_out_at'] is None:return 'SOFT'\n    return 'ENDED'")
        s=one(s,"    allowed=('OPEN','PREP') if prepare else ('OPEN',)","    allowed=('OPEN','PREP','SOFT') if prepare else ('OPEN','SOFT')")
        s=one(s,'def _start_rest(conn,session,d):\n    _active(d)','def _start_rest(conn,session,d):\n    _active(d)\n    if window_state(d)!=\'OPEN\':raise ClinicalError(\'Istirahat hanya selama shift resmi.\')')
        s=one(s,"elif window_state(d)=='OPEN':","elif window_state(d) in ('OPEN','SOFT'):")
        return one(s,"if session.role=='DOKTER' and window_state(d) in ('OPEN','PREP'):","if session.role=='DOKTER' and window_state(d) in ('OPEN','PREP','SOFT'):")
    if path=='app/ui/menu_clinical.py':
        s=one(s,"'ENDED':'Shift telah berakhir'","'ENDED':'Shift telah berakhir','SOFT':'Soft Closing · hanya pasien yang sudah diterima'")
        s=one(s,"    lines=card_lines('INFORMASI PENUGASAN',context)",'''    if d.get('checkout_seconds') is not None:context.append(line(f"Auto check-out: {d['checkout_seconds']} detik",'warning'))
    elif state=='ENDED' and d['attendance_id'] is not None and d['checked_out_at'] is None:context.append(line('Menunggu validasi executor.','muted'))
    lines=card_lines('INFORMASI PENUGASAN',context)''')
        s=one(s,"return data['state']=='OPEN' and d['attendance_id']", "return data['state'] in ('OPEN','SOFT') and d['attendance_id']")
        s=one(s,"and data['state'] in ('PREP','OPEN') and d['availability']", "and data['state'] in ('PREP','OPEN','SOFT') and d['availability']")
        return one(s,"if can_work(data) and not d['rest_used']", "if data['state']=='OPEN' and can_work(data) and not d['rest_used']")
    if path=='app/ui/menu_loket.py':
        s=one(s,"    if not d.in_shift:\n        return 'Di luar jam shift'",'''    if d.soft_closing:return 'Soft Closing · selesaikan tiket shift asal'
    if d.checkout_seconds is not None:return f'Auto check-out: {d.checkout_seconds} detik'
    if d.preparation:return 'Persiapan H-15 · belum boleh melayani'
    if not d.in_shift:
        return 'Di luar jam shift' ''')
        s=one(s,"    return Page('Dashboard Loket', monitor(info) + active + card_lines('ANTREAN SELANJUTNYA', upcoming)","    closing = [line('SOFT CLOSING · hanya tiket shift asal', 'warning')] if d.soft_closing else ([line('Penerbitan tiket ditutup H-10', 'warning')] if not d.can_issue else [])\n    return Page('Dashboard Loket', monitor(info) + closing + active + card_lines('ANTREAN SELANJUTNYA', upcoming)")
        s=one(s,"    if info.get('can_work'):\n        lines.append(line('Pilih kategori pasien baru.', 'title'))", "    if info.get('can_issue',info.get('can_work')):\n        lines.append(line('Pilih kategori pasien baru.', 'title'))")
        s=one(s,"line('Penugasan tidak aktif. Penerbitan tiket tidak tersedia.', 'warning')","line('Penerbitan tiket tidak tersedia (cutoff H-10, soft closing atau penugasan tidak aktif).', 'warning')")
        s=one(s,"                if d.attendance_id is not None and not d.checked_out:\n                    choices.append(Choice('Selesai Bertugas / Check-out', 'checkout'))", "                if d.can_rest:choices.append(Choice('Istirahat 15 menit', 'rest'))\n                if d.attendance_id is not None and not d.checked_out:\n                    choices.append(Choice('Selesai Bertugas / Check-out', 'checkout'))")
        return one(s,"            if result == 'checkout':\n                await self.check_out_selected(self.selected_id)","            if result == 'rest':\n                if await self.confirm('Konfirmasi Istirahat', [], 'Mulai istirahat 15 menit?'):\n                    await self.read(loket.rest,self.selected_id)\n            if result == 'checkout':\n                await self.check_out_selected(self.selected_id)")
    if path=='app/ui/admin_monitor.py':
        return one(s,"('logout','Logout')]\n\n\ndef label", "('operational','09  Monitoring Soft Closing & Auto Checkout'),('logout','Logout')]\n\n\ndef label")
    if path=='app/ui/admin_controller.py':
        return one(s,"elif action=='attendance': await admin_monitor.MonitoringController(self).live('attendance')", "elif action=='attendance': await admin_monitor.MonitoringController(self).live('attendance')\n                    elif action=='operational':\n                        from .admin_operational import show\n                        await show(self)")
    if path=='app/main.py':
        return one(s,'    try:\n        jalankan()','    from .services.operational_service import OperationalExecutor\n    try:\n        with OperationalExecutor():\n            jalankan()')
    if path=='app/services/schema_contract.py':
        s=one(s,'"staff_readiness_history",','"staff_readiness_history", "operational_checkout_countdowns",')
        s=one(s,'    "clinical_availability_rev006", "clinical_ready_since_rev006", "guard_clinical_busy_rev006", "guard_clinical_exam_rev006",','''    "clinical_availability_rev006", "clinical_ready_since_rev006", "guard_clinical_busy_rev006", "guard_clinical_exam_rev006",
    "operational_pending_rev006", "operational_clear_rev006", "operational_status_rev006", "operational_countdown_step_rev006",
    "guard_operational_checkout_rev006", "clear_operational_countdown_rev006", "operational_tick_rev006", "guard_operational_call_rev006",''')
        return one(s,'    "check_readiness_history_rev006", "capture_readiness_rev006", "check_clinical_busy_rev006", "check_clinical_exam_rev006",','''    "check_readiness_history_rev006", "capture_readiness_rev006", "check_clinical_busy_rev006", "check_clinical_exam_rev006",
    "check_operational_checkout_rev006", "clear_operational_countdown_rev006", "check_operational_call_rev006",''')
    if path=='tests/test_rev006_release_integration_001.py':return one(s,'assert len(contract.EXPECTED_TABLES)==37','assert len(contract.EXPECTED_TABLES)==38')
    raise ValueError(path)


def build(target):
    parts=[]
    for path in PATHS:
        a=(target/path).read_bytes().decode('utf-8');b=transform(path,a);compile(b,path,'exec')
        if a==b:raise ValueError('No diff '+path)
        parts.append(f'diff --git a/{path} b/{path}\n'+''.join(unified_diff(a.splitlines(True),b.splitlines(True),fromfile='a/'+path,tofile='b/'+path)))
    for path,name in NEW.items():
        if (target/path).exists():raise ValueError('New path exists: '+path)
        b=(TEMPLATES/name).read_bytes().decode('utf-8');compile(b,path,'exec')
        parts.append(f'diff --git a/{path} b/{path}\nnew file mode 100644\n'+''.join(unified_diff([],b.splitlines(True),fromfile='/dev/null',tofile='b/'+path)))
    return ''.join(parts).encode('utf-8')
