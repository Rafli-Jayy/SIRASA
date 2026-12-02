"""021A: dashboard rendering, accuracy, authorization and no mutation."""
import asyncio
from contextlib import contextmanager
from datetime import date, datetime
from copy import deepcopy
import pytest
from app.session import UserSession
from app.utils.permissions import AccessDenied
from app.ui import admin_dashboards as ui
from app.ui.admin_controller import AdminController
from app.ui.admin_preview import PreviewService
from app.ui.admin_monitor import MonitoringController
from app.ui.admin_scheduling_01d2 import SchedulingController
from app.services import admin_dashboard_service as svc
from app.repositories import admin_dashboard_repo as repo
from test_admin_workspace_019 import View, SESSION
from test_admin_design_polish_020a import render


@pytest.mark.parametrize('kind',svc.KINDS)
def test_contextual_pages_render_without_mutation(kind):
    s=PreviewService();before=deepcopy(s.rows)
    p=AdminController(SESSION,View(),s).context_page(kind,kind.upper(),[('back','Kembali')])
    assert p.cards and p.card_metrics and not p.error
    for width in (38,60,80,100,140):
        lines,cursor=render(p,width)
        assert '❯' in lines[cursor]
        assert all(l.count('┌')==l.count('┐') and l.count('└')==l.count('┘') for l in lines)
    assert s.rows==before


def test_submenus_refresh_after_create():
    s=PreviewService();v=View(['create','back','back'],[dict(code='L3',name='Loket 3')])
    asyncio.run(AdminController(SESSION,v,s).manage('counters'))
    first,last=v.pages[0],v.pages[-1]
    assert first.card_metrics[0][0][1]==2 and last.card_metrics[0][0][1]==3


def test_schedule_dashboard_only_preview():
    s=PreviewService();before=deepcopy(s.rows)
    v=View(['back']);asyncio.run(SchedulingController(AdminController(SESSION,v,s)).choose())
    assert [key for key,_ in v.pages[0].choices]==['wizard','monitor','availability','settings','back']
    assert s.rows==before
    assert 'Pilih' in str(v.pages[0].cards) or 'PILIH' in str(v.pages[0].cards)


def test_history_aggregates_not_limit(monkeypatch):
    calls=[]
    def fetch(c,sql,params):
        calls.append((sql,params));return [dict(group0='DIPUTAR',count=151)]
    monkeypatch.setattr(repo,'fetch',fetch)
    for k in repo.DIMENSIONS:repo.history_counts(None,k,date(2026,11,20))
    assert len(calls)==5
    for sql,args in calls:
        assert 'LIMIT' not in sql and 'ORDER BY' not in sql and 'GROUP BY' in sql
        assert sql.count('%s')==len(args)==2
        assert 'password_hash' not in sql
    assert ui.history_metrics('tts',[dict(group0='DIPUTAR',count=151)])[0][1]==151


def test_history_same_snapshot_and_full_count(monkeypatch):
    log=[];conn=object();day=date(2026,11,20)
    @contextmanager
    def connection(_):yield conn
    monkeypatch.setattr(svc,'open_connection',connection);monkeypatch.setattr(svc,'load_settings',lambda:None)
    monkeypatch.setattr(svc,'readonly_snapshot',lambda c:log.append(('read_only',c)))
    monkeypatch.setattr(svc.admin,'_authorize',lambda c,s:log.append(('auth',c)))
    monkeypatch.setattr(svc.monitor,'history',lambda c,k,d:[{}]*101)
    monkeypatch.setattr(svc.repo,'history_counts',lambda c,k,d:[dict(group0='DIPUTAR',count=151)])
    out=svc.history(SESSION,'tts',str(day))
    assert len(out['rows'])==100 and out['truncated'] and ui.total(out['counts'])==151
    assert log==[('read_only',conn),('auth',conn)]


def test_role_and_kind_denied_before_connection(monkeypatch):
    monkeypatch.setattr(svc,'open_connection',lambda *args:pytest.fail('opened db'))
    with pytest.raises(AccessDenied):svc.snapshot(UserSession(2,'x','X','LOKET'),'users')
    with pytest.raises(svc.admin.AdminValidationError):svc.snapshot(SESSION,'invalid')


def test_service_pending_and_attendance_are_distinct():
    g=[dict(group0='SEDANG_PROSES',count=4),dict(group0='BERHASIL',count=8),dict(group0='DIBATALKAN',count=2)]
    assert [n for _,n,_ in ui.history_metrics('service',g)]==[14,8,4,2]
    g=[dict(group0='TERJADWAL',group1='CHECK-IN',count=2),dict(group0='DIBATALKAN',group1='BELUM CHECK-IN',count=5)]
    assert [n for _,n,_ in ui.history_metrics('attendance',g)]==[2,2,0,0]


def test_error_not_fake_zero():
    class Broken(PreviewService):
        def contextual_dashboard(self,*a):raise svc.admin.AdminValidationError('Data tidak tersedia')
    p=AdminController(SESSION,View(),Broken()).context_page('users','AKUN',[('back','Kembali')])
    assert p.error and not p.cards and not p.metrics and 'tidak tersedia' in p.notice


def test_session_summary_and_history_navigation(monkeypatch):
    # Active scheduling route: monitor opens the calendar, without the removed
    # legacy session controller. Verify routing without invoking its DB reads.
    from app.ui import admin_schedule_flow_004
    seen=[]
    class Calendar:
        def __init__(self,parent): self.parent=parent
        async def choose(self): seen.append(self.parent.session)
    monkeypatch.setattr(admin_schedule_flow_004,'ScheduleCalendarController',Calendar)
    s=PreviewService();before=deepcopy(s.rows)
    v=View(['monitor','back']);asyncio.run(SchedulingController(AdminController(SESSION,v,s)).choose())
    assert seen==[SESSION] and s.rows==before
    v=View(['tts','back','back']);asyncio.run(MonitoringController(AdminController(SESSION,v,s)).histories())
    assert all(p.card_metrics for p in v.pages)
