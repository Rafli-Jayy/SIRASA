"""Build candidate 22 from verified FIX001 snapshot, never edit active tree."""
from difflib import unified_diff
from pathlib import Path
from hashlib import sha256


def one(s, a, b):
    if s.count(a) != 1:
        raise ValueError(f'Expected one anchor: {a[:120]!r}; found {s.count(a)}')
    return s.replace(a,b)


CANCEL_REPO = '''

def cancel_context(conn, day):
    rows = _rows(conn, """SELECT id,reason,created_at,
        sirasa.holiday_opening_rev006(service_date) AS opening,
        sirasa.holiday_cancel_clear_rev006(service_date) AS clear
        FROM sirasa.operational_holidays WHERE service_date=%s AND cancelled_at IS NULL""", (day,))
    if len(rows)>1:
        raise ValueError('Riwayat libur aktif ganda.')
    return rows[0] if rows else None


def cancel(conn, holiday_id, day, actor, reason):
    with conn.cursor() as cur:
        cur.execute("""UPDATE sirasa.operational_holidays
            SET cancelled_by=%s,cancelled_at=clock_timestamp(),cancellation_reason=%s
            WHERE id=%s AND service_date=%s AND cancelled_at IS NULL RETURNING id""",
            (actor,reason,holiday_id,day))
        row=cur.fetchone()
        if row is None:raise ValueError('Status libur berubah. Periksa ulang.')
        return int(row[0])
'''
CANCEL_SERVICE = '''

@dataclass(frozen=True)
class CancelPlan:
    day: date
    holiday_id: int
    original_reason: str
    created_at: datetime
    reason: str
    deadline: datetime


def _prepare_cancel(conn, session, day, reason):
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
    if now>cutoff:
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
'''

UI_METHODS = '''    async def set_holiday(self,day):
        from ..services import holiday_service as holidays
        value=await self.view.form('TETAPKAN HARI LIBUR',[Field('reason','Alasan hari libur','')])
        if value is None:return False
        try:
            plan=await self.parent.call(holidays.preview,day,value['reason'])
            lines=[f'{day:%d/%m/%Y}',f'{len(plan.closures)} shift ditutup.',
                f'{plan.assignment_count} penugasan dibatalkan.',f'Alasan: {plan.reason}',
                f'Batas: {plan.deadline:%d/%m/%Y %H:%M} WIB',
                'Riwayat tetap ada. Generator melewati tanggal ini.']
            action=await self.view.menu(Page('KONFIRMASI HARI LIBUR',cards=[('DAMPAK',lines)],choices=[('confirm','Tetapkan hari libur'),BACK],breadcrumb=CAL_BREAD))
            if action!='confirm':return False
            await self.parent.call(holidays.save,plan,confirmed=True)
        except ValueError as exc:
            await self.view.menu(Page('HARI LIBUR BELUM DITETAPKAN',notice=str(exc),choices=[BACK],breadcrumb=CAL_BREAD));return False
        return True

    async def cancel_holiday(self,day):
        from ..services import holiday_service as holidays
        value=await self.view.form('BATALKAN HARI LIBUR',[Field('reason','Alasan pembatalan','')])
        if value is None:return False
        try:
            plan=await self.parent.call(holidays.preview_cancel,day,value['reason'])
            lines=[f'{day:%d/%m/%Y}',f'Libur awal: {plan.original_reason}',f'Alasan: {plan.reason}',
                f'Batas: {plan.deadline:%d/%m/%Y %H:%M} WIB',
                'Tidak membuat jadwal otomatis. Susun dan validasi jadwal baru secara eksplisit.']
            action=await self.view.menu(Page('KONFIRMASI PEMBATALAN LIBUR',cards=[('DAMPAK',lines)],choices=[('confirm','Batalkan hari libur'),BACK],breadcrumb=CAL_BREAD))
            if action!='confirm':return False
            await self.parent.call(holidays.save_cancel,plan,confirmed=True)
        except ValueError as exc:
            await self.view.menu(Page('LIBUR BELUM DIBATALKAN',notice=str(exc),choices=[BACK],breadcrumb=CAL_BREAD));return False
        return True

'''

PATHS = ('app/repositories/holiday_repo.py','app/services/holiday_service.py',
    'app/services/shift_closure_service.py','app/repositories/routine_allocation_repo.py',
    'app/services/routine_allocation_service.py','app/services/schedule_calendar_service.py',
    'app/services/scheduling_inputs_service.py','app/services/scheduling_generator_service.py',
    'app/services/scheduling_wizard_service.py',
    'app/ui/admin_schedule_flow_004.py','app/ui/admin_schedule_layout.py','app/services/schema_contract.py',
    'tests/test_rev006_release_integration_001.py')


def transform(path,s):
    if path.endswith('/holiday_repo.py'):
        return one(s,'WHERE service_date BETWEEN %s AND %s ORDER BY service_date','WHERE service_date BETWEEN %s AND %s AND cancelled_at IS NULL ORDER BY service_date')+CANCEL_REPO
    if path.endswith('/holiday_service.py'):
        s=one(s,'from .scheduling_rules import WIB, HOLIDAY_LEAD','from .scheduling_rules import WIB, HOLIDAY_LEAD, EDIT_LEAD')
        return s+CANCEL_SERVICE
    if path.endswith('/shift_closure_service.py'):
        s=one(s,'reason, snapshot_verified=False):','reason, snapshot_verified=False, holiday_deadline=None):')
        s=one(s,'    validate_normal_change(now,old=window)','    if holiday_deadline is None:\n        validate_normal_change(now,old=window)\n    elif holiday_deadline.utcoffset() is None or now.astimezone(WIB)>holiday_deadline:\n        raise ClosureError("Batas konfirmasi hari libur telah lewat.")')
        s=one(s,'    if not keys:\n','    if not keys and holiday_deadline is None:\n')
        s=one(s,'def _prepare(conn, session, day, daily_id, reason):','def _prepare(conn, session, day, daily_id, reason, *, holiday_deadline=None):')
        return one(s,'reason=reason,snapshot_verified=verified)','reason=reason,snapshot_verified=verified,holiday_deadline=holiday_deadline)')
    if path.endswith('/routine_allocation_repo.py'):
        return one(s,"ORDER BY 1,2''', (begin,end)*5)","UNION SELECT service_date, 'Hari libur resmi'\n        FROM sirasa.operational_holidays WHERE service_date BETWEEN %s AND %s AND cancelled_at IS NULL\n        ORDER BY 1,2''', (begin,end)*6)")
    if path.endswith('/routine_allocation_service.py'):
        return one(s,"            result.append(DayProposal(day,'DIPERTAHANKAN',notes=tuple(protected[day])+tuple(notes)));continue","            state='LIBUR' if 'Hari libur resmi' in protected[day] else 'DIPERTAHANKAN'\n            result.append(DayProposal(day,state,notes=tuple(protected[day])+tuple(notes)));continue")
    if path.endswith('/schedule_calendar_service.py'):
        s=one(s,'    protected: frozenset[date]','    protected: frozenset[date]\n    holidays: tuple = ()')
        s=one(s,'def build_calendar(now, begin, end, daily, assignments, protected):','def build_calendar(now, begin, end, daily, assignments, protected, holidays=()):')
        s=one(s,'frozenset(protected))','frozenset(protected),tuple(holidays))')
        # Use existing query result (also mocked by existing tests); no extra DB call.
        return one(s,'        return build_calendar(now,begin,end,daily,assignments,allocation.protected_dates(conn,begin,end))',"        protected=allocation.protected_dates(conn,begin,end)\n        holidays=tuple((d,'Hari libur resmi') for d,reasons in protected.items() if 'Hari libur resmi' in reasons)\n        return build_calendar(now,begin,end,daily,assignments,protected,holidays)")
    if path.endswith('/scheduling_inputs_service.py'):
        s=one(s,'from ..repositories import scheduling_inputs_repo as repo','from ..repositories import scheduling_inputs_repo as repo\nfrom ..repositories import holiday_repo')
        s=one(s,'    unavailability_count: int','    unavailability_count: int\n    holidays: tuple[date,...] = ()')
        s=one(s,'window_overrides: dict[tuple[date, int], ShiftWindow] | None = None) -> WeekInputs:', 'window_overrides: dict[tuple[date, int], ShiftWindow] | None = None, holidays=()) -> WeekInputs:')
        s=one(s,'len(overrides), len(periods))','len(overrides), len(periods), tuple(sorted(set(holidays))))')
        return one(s,'window_overrides=window_overrides)','window_overrides=window_overrides, holidays=holiday_repo.dates(conn,begin,end))')
    if path.endswith('/scheduling_generator_service.py'):
        s=one(s,'closed = frozenset(holidays)','closed = frozenset(holidays) | frozenset(inputs.holidays)')
        s=one(s,'if s.needed > 0 and s.window is not None:', 'if s.day not in closed and s.needed > 0 and s.window is not None:')
        return s.replace('Hari libur skenario.','Hari libur.')
    if path.endswith('/scheduling_wizard_service.py'):
        s=one(s,'from ..repositories import scheduling_inputs_repo as inp','from ..repositories import scheduling_inputs_repo as inp\nfrom ..repositories import holiday_repo')
        s=one(s,'    begin, end = week_bounds(day)\n    now = gen.database_now(conn).astimezone(WIB)','    begin, end = week_bounds(day)\n    holidays = holiday_repo.dates(conn,begin,end)\n    if day in holidays:raise WizardError("Tanggal merupakan hari libur.")\n    now = gen.database_now(conn).astimezone(WIB)')
        return one(s,'staff=staff,periods=periods)','staff=staff,periods=periods,holidays=holidays)')
    if path.endswith('/admin_schedule_flow_004.py'):
        s=one(s,"labels={'DIPERTAHANKAN':", "labels={'LIBUR':'Hari libur','DIPERTAHANKAN':")
        s=one(s,"if initial.days[0].state=='DIPERTAHANKAN':", "if initial.days[0].state in ('DIPERTAHANKAN','LIBUR'):")
        s=one(s,"('DIPERTAHANKAN','LEWAT','PERLU DIKELOLA')", "('DIPERTAHANKAN','LIBUR','LEWAT','PERLU DIKELOLA')")
        s=one(s,'    def day_status(report,day):\n        rows=report.on(day)',"    def day_status(report,day):\n        if day in dict(report.holidays):return 'Hari libur'\n        rows=report.on(day)")
        s=one(s,'            shifts=report.on(day)\n            cards=[]','            shifts=report.on(day)\n            holiday=day in dict(report.holidays)\n            cards=[]')
        s=one(s,"            if day<report.observed_at.date():notice='Tanggal sudah berlalu; hanya dapat dilihat.'", "            if holiday:notice='Hari libur resmi; jadwal lama tidak diaktifkan.'\n            elif day<report.observed_at.date():notice='Tanggal sudah berlalu; hanya dapat dilihat.'")
        s=one(s,'            if (day>=report.observed_at.date() and len(opened)>1','            if (not holiday and day>=report.observed_at.date() and len(opened)>1')
        s=one(s,"            action=await self.view.menu(Page('JADWAL HARIAN'", "            if day>=report.observed_at.date():\n                if holiday:choices.append(('cancel_holiday','Batalkan hari libur'))\n                elif all(s.daily_id is not None for s in shifts):choices.append(('holiday','Tetapkan hari libur'))\n            action=await self.view.menu(Page('JADWAL HARIAN'")
        s=one(s,"            elif action=='create':\n                creator=ScheduleFlowController", "            elif action=='holiday':\n                if await self.set_holiday(day):saved=None\n            elif action=='cancel_holiday':\n                if await self.cancel_holiday(day):saved=None\n            elif action=='create':\n                creator=ScheduleFlowController")
        s=one(s,'    async def close_day(self,day):',UI_METHODS+'    async def close_day(self,day):')
        s=one(s,"if s.daily_id is not None and s.status=='TERBUKA' and report.observed_at<=s.deadline:","if day not in dict(report.holidays) and s.daily_id is not None and s.status=='TERBUKA' and report.observed_at<=s.deadline:")
        return s.replace('Ubah jam dan hari libur belum tersedia.','Ubah jam melalui detail shift.')
    if path.endswith('/admin_schedule_layout.py'):
        s=one(s,"    if value == 'Terjadwal':", "    if value == 'Hari libur':return 'class:warning'\n    if value == 'Terjadwal':")
        return one(s,"        if active:\n            status = 'Lewat · terjadwal'", "        if active and status != 'Hari libur':\n            status = 'Lewat · terjadwal'")
    if path.endswith('/schema_contract.py'):
        s=one(s,'    "routine_service_policies", "routine_service_policy_shifts", "staff_unavailability",','    "routine_service_policies", "routine_service_policy_shifts", "staff_unavailability",\n    "operational_holidays",')
        s=one(s,'    "guard_daily_shift_01g2a", "require_loket_ticket_024h",','    "guard_daily_shift_01g2a", "require_loket_ticket_024h",\n    "guard_holiday_record_rev006", "block_holiday_schedule_rev006",\n    "lock_holiday_day_rev006", "holiday_opening_rev006", "holiday_cancel_clear_rev006",')
        return one(s,'    "require_loket_ticket_024h",\n})','    "require_loket_ticket_024h",\n    "check_holiday_record_rev006", "block_holiday_daily_rev006", "block_holiday_duty_rev006",\n    "block_holiday_override_rev006", "block_holiday_session_rev006", "block_holiday_ticket_rev006",\n    "block_holiday_attendance_rev006",\n})')
    if path=='tests/test_rev006_release_integration_001.py':
        return one(s,'assert len(contract.EXPECTED_TABLES)==33','assert len(contract.EXPECTED_TABLES)==34')
    raise ValueError(path)


def build(target, test_src):
    from preflight_schedule_rev006_regression_001 import APP_HASHES
    result=[]
    for path in PATHS:
        old=(target/path).read_bytes()
        # The parent bridge verifies the exact full 21-patch snapshot. Only schema_contract changed at 21.
        if path in APP_HASHES and not path.endswith('/schema_contract.py') and sha256(old).hexdigest()!=APP_HASHES[path]:
            raise ValueError('Source drift '+path)
        a=old.decode('utf-8');b=transform(path,a)
        compile(b,path,'exec')
        result.append(f'diff --git a/{path} b/{path}\n'+''.join(unified_diff(a.splitlines(True),b.splitlines(True),fromfile='a/'+path,tofile='b/'+path)))
    path='tests/test_holiday_rev006_001.py'
    if (target/path).exists():raise ValueError('Test already exists')
    compile(test_src,path,'exec')
    result.append(f'diff --git a/{path} b/{path}\nnew file mode 100644\n'+''.join(unified_diff([],test_src.splitlines(True),fromfile='/dev/null',tofile='b/'+path)))
    return ''.join(result).encode('utf-8')
