"""Focused regression for Admin menu scope + active REV006 scheduling readers.
No live PostgreSQL or mutation. Existing service tests cover transaction doubles.
"""
import asyncio
from datetime import date, time
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from app.ui import admin_monitor
from app.ui.admin_controller import AdminController
from app.ui.admin_preview import PreviewService
from app.session import UserSession
from app.repositories import shift_time_edit_repo as edit_repo
from app.services import shift_time_edit_service as edit_service
from app.services import scheduling_management_service as management
from test_shift_append_004a import scenario, preview, a, DAY, ADMIN
from test_routine_publish_004 import db, ui004, NOW, f
from test_schedule_calendar_003 import report, cal


def test_admin_dashboard_eight_active_menus():
    session = UserSession(1, 'admin', 'Admin Fiktif', 'ADMIN')
    page = admin_monitor.dashboard_page(PreviewService().monitoring_snapshot(session, 'dashboard'))
    assert [k for k, _ in page.choices] == ['monitor', 'users', 'facilities', 'schedules', 'attendance', 'history', 'voice', 'rollover', 'hsc', 'logout']


def test_removed_actions_cannot_dispatch(monkeypatch):
    from app.ui import admin_hsc, admin_operational
    hsc = AsyncMock(); operational = AsyncMock()
    monkeypatch.setattr(admin_hsc, 'show', hsc)
    monkeypatch.setattr(admin_operational, 'show', operational)
    actions = iter(['hsc', 'operational', 'logout'])
    class View:
        async def menu(self, *args, **kwargs): return next(actions)
    ctrl = AdminController(ADMIN, View())
    monkeypatch.setattr(ctrl, 'dashboard', lambda: object())
    asyncio.run(ctrl.run())
    hsc.assert_called_once_with(ctrl); operational.assert_not_called()


@pytest.mark.parametrize('ready', [True, False])
def test_edit_gate_checks_active_rev006_chain(ready):
    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, sql): self.sql = sql
        def fetchone(self): return (ready,)
    cur = Cursor()
    assert edit_repo.database_ready(SimpleNamespace(cursor=lambda:cur)) is ready
    assert cur.sql.lstrip().startswith('SELECT')
    assert "'sirasa.issue_counter_ticket(character varying,bigint,bigint,bigint)'" in cur.sql
    assert "'sirasa.issue_counter_ticket(character varying,bigint,bigint)'" not in cur.sql
    assert "'sirasa.capacity_loket_context_rev006(bigint,bigint)'" in cur.sql
    assert "'sirasa.capacity_quote_rev006(date,bigint,bigint,bigint,timestamp with time zone)'" in cur.sql
    assert 'SIRASA daily time edit 001' in cur.sql
    assert cur.sql.count("position('sirasa.effective_shift_window_004b3(' IN prosrc)>0") == 2
    assert cur.sql.count("position('sirasa.capacity_quote_rev006(' IN prosrc)>0") == 2


def test_append_active_holiday_denied_before_writes(scenario):
    _, state, calls = scenario
    state['protected'] = {DAY: ('Hari libur resmi',)}
    calls.clear()
    with pytest.raises(a.AppendError, match='hari libur'):
        preview()
    assert not any(c[0] in ('append', 'assignment', 'need') for c in calls)


def test_append_holiday_declared_after_preview_rolls_back(scenario):
    _, state, calls = scenario
    p = preview(); calls.clear()
    state['protected'] = {DAY: ('Hari libur resmi',)}
    with pytest.raises(a.AppendError, match='hari libur'):
        a.save(ADMIN, p, confirmed=True)
    assert calls[-1] == ('rollback',)
    assert not any(c[0] in ('append','assignment','need','notify') for c in calls)


def test_edit_active_holiday_denied(monkeypatch):
    from app.repositories import holiday_repo
    monkeypatch.setattr(edit_service.base.management, '_authorized', lambda *args:None)
    monkeypatch.setattr(edit_service.repo, 'source_ready', lambda:True)
    monkeypatch.setattr(edit_service.repo, 'database_ready', lambda c:True)
    monkeypatch.setattr(holiday_repo, 'dates', lambda *args:{DAY:'Libur fiktif'})
    def no(*args, **kwargs): pytest.fail('Pembacaan dampak tidak boleh dilanjutkan')
    monkeypatch.setattr(edit_service.base.generator, 'database_now', no)
    with pytest.raises(ValueError, match='hari libur'):
        edit_service._prepare(object(), ADMIN, DAY, 8, time(7), time(12))


@pytest.mark.parametrize('name',['Pagi\nBaru','Pagi\tBaru','Pagi\x1bBaru'])
def test_create_shift_rejects_control_chars(name, monkeypatch):
    def no(): pytest.fail('Nama tidak valid harus ditolak sebelum koneksi')
    monkeypatch.setattr(management, '_connect', no)
    with pytest.raises(management.ManagementError, match='ditampilkan'):
        management.create_shift(ADMIN, name, time(7), time(12), confirmed=True)


def test_bad_special_date_stays_in_creation_menu(ui004):
    actions=iter(['special','back']); pages=[]; messages=[]
    class View:
        async def menu(self,p): pages.append(p.title);return next(actions)
        async def form(self,*args):return {'day':'2026-02-30'}
    class Parent:
        view=View()
        async def call(self,fn,*args,**kw):
            assert fn is ui004.policy.snapshot
            return {'today': DAY}
    ctrl=ui004.ScheduleFlowController(Parent())
    async def message(title, text, **kwargs): messages.append((title,text,kwargs))
    ctrl.message=message
    asyncio.run(ctrl.choose())
    assert pages==['BUAT JADWAL PELAYANAN']*2
    assert messages[0][0]=='TANGGAL TIDAK VALID'


def test_past_special_date_stays_in_creation_menu(ui004):
    actions=iter(['special','back']); pages=[]; messages=[]
    class View:
        async def menu(self,p): pages.append(p.title);return next(actions)
        async def form(self,*args):return {'day':'2026-11-01'}
    class Parent:
        view=View()
        async def call(self,fn,*args,**kw):
            if fn is ui004.policy.snapshot:return {'today':DAY}
            assert fn is f.dates
            from app.services.routine_allocation_service import target_dates
            return target_dates(DAY,*args)
    ctrl=ui004.ScheduleFlowController(Parent())
    async def message(title,text,**kwargs): messages.append(title)
    ctrl.message=message
    asyncio.run(ctrl.choose())
    assert pages==['BUAT JADWAL PELAYANAN']*2 and messages==['TANGGAL TIDAK VALID']


def test_invalid_calendar_jump_preserves_week(ui004):
    actions=iter(['date','back','back']); pages=[]; dates=[]
    class View:
        async def menu(self,p): pages.append(p.title);return next(actions)
        async def form(self,*args):return {'day':'2026-13-01'}
    class Parent:
        view=View()
        async def call(self,fn,*args,**kw):
            assert fn is cal.read_week;dates.append(args[0]);return report()
    asyncio.run(ui004.ScheduleCalendarController(Parent()).choose(DAY))
    assert pages==['JADWAL PELAYANAN','TANGGAL TIDAK VALID','JADWAL PELAYANAN']
    assert dates==[DAY,DAY]
