"""CHECKOUT-GUARD-002: transaction guards and actual menu builders, offline only."""
import asyncio
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services import checkout_service as legacy, clinical_service as clinical
from app.services.checkout_rules import checkout_block, clinical_checkout_block
from app.services.loket_service import Duty
from app.services.poli_service import PoliDuty
from app.ui import menu_clinical, menu_loket, menu_poli, poli_complete
from app.ui.doctor_workspace import DoctorController
from app.ui.loket_workspace import MenuState
from app.ui.poli_layout import render
from app.repositories import checkout_repo
from app.utils.permissions import AccessDenied

WIB = timezone(timedelta(hours=7))
END = datetime(2026, 11, 27, 21, tzinfo=WIB)


def clinical_duty(role='POLI', **changes):
    return dict(dict(assignment_id=7, role=role, work_date=END.date(), shift_id=1,
        shift_name='Siang', clinic_id=2, clinic_name='Poli Umum', room_id=5 if role=='DOKTER' else None,
        room_name='U1' if role=='DOKTER' else None, starts_at=END-timedelta(hours=6), ends_at=END,
        now=END-timedelta(seconds=1), is_active=True, daily_status='TERBUKA', location_active=True,
        qualified=True, available=True, attendance_id=9, checked_in_at=END-timedelta(hours=6),
        checked_out_at=None, raw='SIAP' if role=='DOKTER' else 'AKTIF',
        availability='SIAP' if role=='DOKTER' else 'AKTIF', rest_until=None,
        rest_used=False, pending=0), **changes)


def connection_mock(monkeypatch, service, events):
    @contextmanager
    def connect(_):
        events.append('begin')
        try:
            yield object()
        except Exception:
            events.append('rollback')
            raise
        else:
            events.append('commit')
    monkeypatch.setattr(service, 'load_settings', lambda: None)
    monkeypatch.setattr(service, 'open_connection', connect)


@pytest.mark.parametrize('ended,pending,allowed', [(False,0,False),(True,1,False),
    (True,0,True),(None,0,False),(True,None,False),(True,-1,False),(True,False,False)])
def test_shared_policy_fail_closed(ended,pending,allowed):
    assert (checkout_block(ended,pending) is None) == allowed


@pytest.mark.parametrize('now,allowed', [(END-timedelta(microseconds=1),False),
    (END,True),(END+timedelta(seconds=1),True), (END.astimezone(timezone.utc),True),
    (END.replace(tzinfo=None),False),(None,False)])
def test_effective_end_boundary(now,allowed):
    assert (clinical_checkout_block(clinical_duty(now=now)) is None)==allowed


def test_midnight_uses_full_effective_timestamp():
    midnight=END.replace(hour=0)+timedelta(days=1)
    assert clinical_checkout_block(clinical_duty(now=midnight-timedelta(seconds=1),ends_at=midnight))
    assert clinical_checkout_block(clinical_duty(now=midnight,ends_at=midnight)) is None


@pytest.mark.parametrize('role',['POLI','DOKTER'])
@pytest.mark.parametrize('changes,allowed', [({},False),
    ({'availability':'ISTIRAHAT'},False),({'daily_status':'DITUTUP'},False),
    ({'now':END,'pending':1},False),({'now':END,'pending':None},False),
    ({'now':END,'checked_out_at':END},False),({'now':END,'attendance_id':None},False),
    ({'now':END},True)])
def test_clinical_transaction(monkeypatch,role,changes,allowed):
    events=[]; duty=clinical_duty(role,**changes); session=SimpleNamespace(role=role,user_id=3)
    connection_mock(monkeypatch,clinical,events)
    monkeypatch.setattr(clinical.repo,'lock',lambda c:events.append('lock'))
    monkeypatch.setattr(clinical.repo,'account',lambda *_:(role,True))
    def read(*args,locked=False):
        assert locked and 'lock' in events
        events.append('fresh_snapshot');return duty
    monkeypatch.setattr(clinical.repo,'duty',read)
    monkeypatch.setattr(clinical.repo,'queue_control',lambda *_:1)
    monkeypatch.setattr(clinical.repo,'ongoing_poli',lambda *_:False)
    monkeypatch.setattr(clinical.repo,'patients',lambda *a,**k:[])
    monkeypatch.setattr(clinical.repo,'checkout',lambda *_:events.append('checkout'))
    monkeypatch.setattr(clinical.repo,'audit',lambda *_:events.append('audit'))
    if allowed:
        assert clinical.check_out(session,7) is True
        assert events[-3:]==['checkout','audit','commit']
    else:
        with pytest.raises(clinical.ClinicalError):clinical.check_out(session,7)
        assert events[-1]=='rollback' and 'checkout' not in events and 'audit' not in events


@pytest.mark.parametrize('role',['LOKET','POLI'])
@pytest.mark.parametrize('status,allowed', [((False,0),False),((True,1),False),
    ((True,None),False),(None,False),((True,0),True)])
def test_legacy_transaction(monkeypatch,role,status,allowed):
    from app.repositories import operational_repo
    events=[]; session=SimpleNamespace(role=role,user_id=3)
    connection_mock(monkeypatch,legacy,events)
    monkeypatch.setattr(operational_repo,'lock',lambda *_:events.append('lock'))
    monkeypatch.setattr(legacy,'_account',lambda *_:None)
    monkeypatch.setattr(legacy.repo,'lock_assignment',lambda *_:{'clinic_id':2})
    monkeypatch.setattr(legacy.repo,'lock_attendance',lambda *_:(9,None))
    monkeypatch.setattr(legacy.repo,'ongoing_loket',lambda *_:False)
    monkeypatch.setattr(legacy.repo,'ongoing_poli',lambda *_:False)
    monkeypatch.setattr(legacy.repo,'lock_poli_queue',lambda *_:True)
    def status_read(conn, aid):
        assert aid==9 and 'lock' in events
        events.append('fresh_snapshot');return status
    monkeypatch.setattr(legacy.repo,'checkout_status',status_read)
    monkeypatch.setattr(legacy.repo,'set_checkout',lambda *_:events.append('checkout') or True)
    monkeypatch.setattr(legacy,'log_action',lambda *_:events.append('audit'))
    if allowed:
        assert legacy.check_out(session,7) is True
        assert events[-3:]==['checkout','audit','commit']
    else:
        with pytest.raises(legacy.CheckoutValidationError):legacy.check_out(session,7)
        assert events[-1]=='rollback' and 'checkout' not in events and 'audit' not in events


def test_status_repo_uses_parameter_and_existing_sql_function():
    class Cursor:
        def __enter__(self):return self
        def __exit__(self,*_):pass
        def execute(self,sql,args):
            assert 'operational_status_rev006(%s)' in sql and args==(9,)
        def fetchone(self):return (True,0)
    assert checkout_repo.checkout_status(SimpleNamespace(cursor=Cursor),9)==(True,0)


def snap(role='POLI', **kw):
    d=clinical_duty(role,**kw)
    return dict(duty=d,state=clinical.window_state(d),patients=[],doctors=[],speaker=None,recent_categories=[])


def actions(page):return [c.value for c in page.choices]


@pytest.mark.parametrize('changes,allowed', [({},False),({'daily_status':'DITUTUP'},False),
    ({'now':END,'pending':2},False),({'now':END},True),({'now':END,'checked_out_at':END},False)])
def test_poli_render_matches_guard(changes,allowed):
    page=poli_complete.shift_page(snap(**changes))
    assert ('checkout' in actions(page))==allowed
    text='\n'.join(''.join(t for _,t in row) for row in render(page,90,32,0,False))
    if not allowed and 'checked_out_at' not in changes: assert 'Check-out belum tersedia' in text


@pytest.mark.parametrize('changes,allowed', [({},False),({'daily_status':'DITUTUP'},False),
    ({'now':END,'pending':1},False),({'now':END},True)])
def test_doctor_inherited_shift_menu(changes,allowed):
    controller=DoctorController(SimpleNamespace(role='DOKTER'),object())
    controller.data=lambda _:snap('DOKTER',**changes)
    async def live(title,load):
        page=load()
        assert ('checkout' in actions(page))==allowed
        if not allowed:assert any('Check-out belum tersedia' in t for _,t in page.lines)
        return 'back',page.data
    controller.live=live
    asyncio.run(controller.shift(7))


def loket_duty(**kw):
    return replace(Duty(7,2,'LK01','Loket 1','Siang',time(15),time(21),True,9,False,'AKTIF',True,True),**kw)


@pytest.mark.parametrize('ended,pending,allowed', [(False,0,False),(True,1,False),(True,0,True),(None,0,False)])
def test_loket_gate_menu(ended,pending,allowed):
    d=loket_duty(checkout_ended=ended,checkout_pending=pending)
    controller=menu_loket.LoketController(SimpleNamespace(role='LOKET'),object())
    controller.current_duty=lambda:d
    async def live(title,load,**_):
        page=load();assert ('checkout' in actions(page))==allowed
        if not allowed:assert any('Check-out belum tersedia' in t for _,t in page.lines)
        return 'logout',d
    controller.live=live
    asyncio.run(controller.duty_gate(d,False))


def test_legacy_poli_menu_gate():
    d=PoliDuty(7,2,'Poli Umum',1,'Siang',time(15),time(21),False,9,False,'AKTIF',True,True,date(2026,11,27))
    for ended,pending,allowed in [(False,0,False),(True,2,False),(True,0,True)]:
        menu=menu_poli._pilihan_menu(replace(d,checkout_ended=ended,checkout_pending=pending),{})
        assert any(c.value=='checkout' for c in menu)==allowed


def test_refresh_removes_selected_checkout_instead_of_selecting_another_action():
    old=poli_complete.shift_page(snap(now=END));new=poli_complete.shift_page(snap(now=END,pending=1))
    state=MenuState(old);state.index=actions(old).index('checkout');state.update(new)
    assert state.selection() is None


def test_wrong_role_cannot_checkout():
    session=SimpleNamespace(role='ADMIN',user_id=1)
    with pytest.raises(AccessDenied):clinical.check_out(session,7)
    with pytest.raises(AccessDenied):legacy.check_out(session,7)
