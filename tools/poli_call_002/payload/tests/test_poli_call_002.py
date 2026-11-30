"""Regresi POLI-CALL-002: aturan murni, transaksi mock dan controller."""
from decimal import Decimal
import asyncio
import pytest
from test_poli_dokter_001 import patient, doctor, NOW, POLI, DOC, tx
from test_poli_ui_001 import data, called, choices, labels, FakeView
from app.services import clinical_service as s
from app.ui import poli_workspace as ui
from app.utils.permissions import AccessDenied


def configure(tx,monkeypatch,active,other=()):
    events,state=tx;state['doctors']=[doctor(claimed=True)]
    rows=[active,*other];state['rows']=rows
    monkeypatch.setattr(s.repo,'patients',lambda c,d,**k:[r for r in rows if k.get('queue_id') in (None,r['queue_id'])])
    return events


@pytest.mark.parametrize('count,expected',[(0,1024),(3,4096),(5,6144),(7,5632)])
def test_first_cycle_after_five(tx,monkeypatch,count,expected):
    active=called(attempt_number=3)
    waiting=[patient(queue_id=100+i,queue_order=1024*(i+1)) for i in range(count)]
    extras=[patient(queue_id=99,category='PRIORITAS',queue_order=1),patient(queue_id=98,status='DITANGGUHKAN',queue_order=2)]
    events=configure(tx,monkeypatch,active,waiting+extras)
    s.mark_absent(POLI,7,11,1,22)
    assert ('miss','MENUNGGU',Decimal(expected)) in events
    assert ('AVAILABLE',9,None) in events and events[-1]=='commit'


@pytest.mark.parametrize('attempt',[1,2])
def test_recall_same_cycle_and_room(tx,monkeypatch,attempt):
    row=called(attempt_number=attempt);events=configure(tx,monkeypatch,row)
    def recall(c,r,d,a):
        assert r['queue_id']==11 and r['room_id']==5 and r['call_cycles']==1
        events.append(('recall',a));return 55
    monkeypatch.setattr(s.repo,'recall',recall)
    assert s.recall_current(POLI,7,11,1,22)==dict(number=1,attempt=attempt+1)
    assert events[-4:]==['voice',('recall',attempt+1),'POLI_RECALL','commit']
    assert not any(isinstance(e,tuple) and e[0]=='AVAILABLE' for e in events)


def test_attempt_limit_and_stale(tx,monkeypatch):
    row=called(attempt_number=2);events=configure(tx,monkeypatch,row)
    with pytest.raises(s.ClinicalError,match='dua panggilan'):s.mark_absent(POLI,7,11,1,22)
    with pytest.raises(s.ClinicalError,match='berubah'):s.recall_current(POLI,7,11,1,21)
    row['attempt_number']=3
    with pytest.raises(s.ClinicalError,match='Maksimal'):s.recall_current(POLI,7,11,1,22)
    assert 'voice' not in events and 'POLI_RECALL' not in events and 'POLI_ABSENT' not in events


def test_reactivation_tail_and_same_number(tx,monkeypatch):
    row=patient(status='DITANGGUHKAN',call_cycles=2,room_id=None)
    events=configure(tx,monkeypatch,row,[patient(queue_id=12,queue_order=2048),patient(queue_id=13,category='PRIORITAS',queue_order=99999)])
    assert s.reactivate(POLI,7,11,2)==1
    assert events[-3:]==[('reactivate',11,Decimal(3072)),'POLI_REACTIVATE','commit']
    with pytest.raises(AccessDenied):s.reactivate(DOC,7,11,2)
    with pytest.raises(s.ClinicalError):s.reactivate(POLI,7,11,1)


def test_voice_guard_and_doctor_guard(tx,monkeypatch):
    row=called(attempt_number=1);events=configure(tx,monkeypatch,row)
    def denied(*args):raise s.voice.VoiceActionError('Tunggu suara selesai')
    monkeypatch.setattr(s.voice,'check_before_absence',denied)
    with pytest.raises(s.ClinicalError,match='Tunggu suara'):s.recall_current(POLI,7,11,1,22)
    assert 'POLI_RECALL' not in events and events[-1]=='rollback'


def test_ui_submenu_and_suspended():
    assert choices(ui.absence_page(called(attempt_number=1,voice={'state':'DIPUTAR'})))==['recall','back']
    assert choices(ui.absence_page(called(attempt_number=3,voice={'state':'DIPUTAR'})))==['miss','back']
    p=patient(status='DITANGGUHKAN',call_cycles=2,room_id=None)
    snapshot=data([p]);assert 'next' not in choices(ui.patient_page(snapshot))
    assert 'suspended' in choices(ui.patient_page(snapshot))
    assert ('activate',11,2) in choices(ui.suspended_page(snapshot))
    assert 'Recall paling awal' not in labels(ui.queue_page(snapshot))


def test_recall_controller_and_no_duplicate():
    row=called(attempt_number=1,voice={'state':'DIPUTAR'});actions=[]
    v=FakeView(['absent','recall','back']);c=ui.PoliController(POLI,v);c.data=lambda ident:data([row])
    async def action(fn,*a,**kw):actions.append((fn,a,kw));row['attempt_number']=2;row['call_id']=23;return True,{}
    c.action=action;asyncio.run(c.detail(7,11))
    assert actions==[(s.recall_current,(7,11,1,22),{'manual':False})]


def test_cancel_reactivation_no_mutation():
    v=FakeView([('activate',11,2),'no','back']);c=ui.PoliController(POLI,v)
    c.data=lambda ident:data([patient(status='DITANGGUHKAN',call_cycles=2,room_id=None)])
    async def forbidden(*a,**kw):raise AssertionError('No mutation on cancel')
    c.action=forbidden;asyncio.run(c.suspended(7))
