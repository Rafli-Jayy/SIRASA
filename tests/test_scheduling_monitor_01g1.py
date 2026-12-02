"""Pure planning and simulated read-only transaction tests, no live DB."""
from datetime import date, datetime, time, timedelta
from dataclasses import replace
from contextlib import contextmanager
from types import SimpleNamespace
import pytest
from app.services import scheduling_monitor_service as m
from app.services.scheduling_inputs_service import DemandSlot, WeekInputs
from app.services.scheduling_generator_service import ExistingDuty
from app.services.scheduling_rules import WIB, ShiftWindow, week_bounds
from app.utils.permissions import AccessDenied

DAY = date(2026,12,7)
NOW = datetime(2026,11,25,12,tzinfo=WIB)
ADMIN = SimpleNamespace(role='ADMIN', user_id=1)


def slot(day=DAY, role='LOKET', shift=1, loc=1, needed=1, available=(3,4), start=time(7), end=time(12), blockers=()):
    return DemandSlot(day,role,shift,loc,needed,'OVERRIDE' if not needed else 'MINGGUAN',1,
                      f'Shift {shift}',f'Lokasi {loc}',ShiftWindow(day,start,end),blockers,available)


def snapshot(*slots, day=DAY):
    begin,end=week_bounds(day)
    return WeekInputs(begin,end,tuple(slots),len(slots),0,0)


def duty(s, uid=3, id=61):
    return ExistingDuty(id,uid,s.shift_id,s.duty_type,s.location_id,s.window)


def monitor(*slots, existing=(), now=NOW, mapping=None, day=DAY):
    return m.build_monitor(snapshot(*slots,day=day), now, existing, mapping)


def test_no_demand_not_holiday_or_ready():
    p=monitor();assert p.coverage=='TIDAK ADA KEBUTUHAN' and p.counts==(0,0,0,0)


def test_proposals_not_counted_as_published():
    p=monitor(slot());assert p.plan.slots[0].state=='USULAN';assert p.counts==(1,0,0,0)
    assert p.coverage=='BELUM LENGKAP / PERLU REVIEW'


def test_filled():
    s=slot();p=monitor(s,existing=[duty(s)])
    assert p.coverage=='TERISI SESUAI VALIDASI' and p.counts==(1,1,0,0)


def test_closed_slot():
    p=monitor(slot(needed=0));assert p.coverage=='SEMUA SLOT TUTUP' and p.counts==(0,0,1,0)


def test_closed_with_duty_is_review():
    s=slot(needed=0);p=monitor(s,existing=[duty(s)])
    assert p.plan.slots[0].state=='REVIEW' and p.counts==(0,0,0,0)


def test_mixed_filled_closed():
    s=slot();p=monitor(s,slot(loc=2,needed=0),existing=[duty(s)])
    assert p.coverage=='TERISI SESUAI VALIDASI' and p.counts==(1,1,1,0)


def test_outside_duty():
    s=slot();p=monitor(existing=[duty(s)])
    assert p.coverage=='PERLU REVIEW' and p.outside[0].assignment_id==61 and p.counts==(0,0,0,1)


def test_doctor_requires_mapping():
    s=slot(role='DOKTER');p=monitor(s,existing=[duty(s)])
    assert p.coverage=='BELUM LENGKAP / PERLU REVIEW'
    assert monitor(s,existing=[duty(s)],mapping={1:{3}}).coverage=='TERISI SESUAI VALIDASI'


def test_excess_not_hidden():
    s=slot();p=monitor(s,existing=[duty(s),duty(s,4,62)])
    assert p.counts==(1,2,0,0) and p.plan.slots[0].state=='REVIEW'


def test_past_counts_not_readiness():
    s=slot();p=monitor(s,existing=[duty(s)],now=datetime(2026,12,8,12,tzinfo=WIB))
    assert p.plan.slots[0].state=='LEWAT' and p.counts==(1,1,0,0)


def test_time_sort_and_filter():
    late=slot(shift=1,start=time(13),end=time(18));early=slot(shift=3)
    p=monitor(late,early,slot(day=DAY+timedelta(days=1)))
    assert [x.slot.shift_id for x in p.slots_on(DAY)]==[3,1]
    assert len(p.slots_on(DAY+timedelta(days=1)))==1


@pytest.mark.parametrize('delta,ready,expected',[(3,False,True),(4,False,False),(0,False,True),(3,True,False)])
def test_h3(delta,ready,expected):
    current_day=DAY-timedelta(days=7);s=slot();end=week_bounds(current_day)[1]
    now=datetime.combine(end-timedelta(days=delta),time(12),WIB)
    p=m.PeriodMonitor(monitor(day=current_day,now=now),monitor(s,existing=[duty(s)] if ready else [],now=now))
    assert p.reminder_due is expected


@pytest.fixture
def db(monkeypatch):
    events=[];state={'status':('ADMIN',True),'events':events}
    @contextmanager
    def conn():
        events.append('open');yield 'same-connection';events.append('close')
    monkeypatch.setattr(m.management,'_connect',conn)
    monkeypatch.setattr(m.inputs,'begin_read_only',lambda c:events.append(('read-only',c)))
    monkeypatch.setattr(m.inputs,'account_status',lambda c,u:state['status'])
    monkeypatch.setattr(m.repo,'database_now',lambda c:NOW)
    def load(c,session,day):
        events.append(('load',c,day));return snapshot(day=day)
    monkeypatch.setattr(m,'_load_week_snapshot',load)
    monkeypatch.setattr(m.repo,'existing_assignments',lambda *args:[])
    monkeypatch.setattr(m.repo,'stored_windows',lambda *args:[])
    return state


def test_week_default(db):
    p=m.read_week(ADMIN);assert p.plan.begin==date(2026,11,23)
    assert db['events'][:2]==['open',('read-only','same-connection')]


def test_week_explicit(db):
    assert m.read_week(ADMIN,DAY).plan.begin==DAY


def test_periods_single_snapshot(db):
    p=m.read_periods(ADMIN)
    assert p.current.plan.begin==date(2026,11,23) and p.following.plan.begin==date(2026,11,30)
    assert db['events'].count('open')==1
    assert [e[1] for e in db['events'] if isinstance(e,tuple) and e[0]=='load']==['same-connection']*2


def test_role(db):
    with pytest.raises(AccessDenied):m.read_periods(SimpleNamespace(role='LOKET',user_id=3))
    assert db['events']==[]


def test_inactive(db):
    db['status']=('ADMIN',False)
    with pytest.raises(AccessDenied):m.read_periods(ADMIN)
    assert not any(isinstance(e,tuple) and e[0]=='load' for e in db['events'])


def test_invalid_day(db):
    with pytest.raises(ValueError):m.read_week(ADMIN,NOW)
    assert db['events']==[]


@pytest.fixture
def ui(monkeypatch):
    import sys, importlib.util
    from pathlib import Path
    from types import ModuleType
    workspace=ModuleType('app.ui.admin_workspace')
    workspace.Page=lambda title,**kw:SimpleNamespace(title=title,**kw)
    workspace.Field=lambda *a,**kw:a
    monkeypatch.setitem(sys.modules,workspace.__name__,workspace)
    spec=importlib.util.spec_from_file_location('app.ui._test_monitor_01g1',Path(__file__).resolve().parents[1]/'app/ui/admin_scheduling_monitor_01g1.py')
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    return mod


def test_ui_day_closed_and_open(ui):
    s=slot();p=monitor(s,slot(loc=2,needed=0),existing=[duty(s)])
    lines=ui._slot_lines(p,DAY)
    assert any('1/1 terjadwal' in x for x in lines)
    assert any('0/0 terjadwal · TUTUP' in x for x in lines)


def test_ui_empty_not_holiday(ui):
    assert 'Bukan bukti hari libur global.' in ui._slot_lines(monitor(),DAY)


def test_ui_daily_cancel(ui):
    import asyncio
    class View:
        async def form(self,*a):return None
    async def call(*a):raise AssertionError('cancel must not read')
    asyncio.run(ui.DailyScheduleController(SimpleNamespace(view=View(),call=call)).daily())


def test_ui_period_refresh(ui):
    import asyncio
    pages=[];calls=[];actions=iter(['refresh','back'])
    class View:
        async def menu(self,page):pages.append(page);return next(actions)
    async def call(fn):
        calls.append(fn);return m.PeriodMonitor(monitor(),monitor())
    asyncio.run(ui.DailyScheduleController(SimpleNamespace(view=View(),call=call)).periods())
    assert calls==[m.read_periods,m.read_periods] and all(p.title=='CAKUPAN PERIODE' for p in pages)
