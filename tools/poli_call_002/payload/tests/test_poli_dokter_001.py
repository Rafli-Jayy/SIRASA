"""Offline: pure rules + service transactions + UI page contracts; no real database."""
from contextlib import contextmanager
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
import pytest
from app.services import clinical_service as s
from app.ui import menu_clinical as ui
from app.utils.permissions import AccessDenied

WIB=timezone(timedelta(hours=7)); NOW=datetime(2026,12,1,9,tzinfo=WIB)
POLI=SimpleNamespace(role='POLI',user_id=3)
DOC=SimpleNamespace(role='DOKTER',user_id=4)
ADMIN=SimpleNamespace(role='ADMIN',user_id=1)


def duty(role='POLI',**kw):
    return dict(dict(assignment_id=7,role=role,work_date=NOW.date(),shift_id=1,shift_name='Pagi',clinic_id=2,clinic_name='Poli Umum',room_id=5 if role=='DOKTER' else None,room_name='Ruang 1' if role=='DOKTER' else None,
       starts_at=NOW-timedelta(hours=1),ends_at=NOW+timedelta(hours=3),now=NOW,is_active=True,daily_status='TERBUKA',location_active=True,qualified=True,available=True,
       attendance_id=9,checked_in_at=NOW-timedelta(hours=1),checked_out_at=None,raw='SIAP' if role=='DOKTER' else 'AKTIF',availability='SIAP' if role=='DOKTER' else 'AKTIF',rest_until=None,rest_used=False),**kw)


def doctor(**kw):return dict(dict(allowed=True,availability='SIAP',raw='SIAP',claimed=False,examining=False,ready_since=NOW,attendance_id=9,room_id=5,room_name='Ruang 1',doctor_name='Dokter Demo',checked_out_at=None),**kw)


def patient(**kw):return dict(dict(queue_id=11,ticket_id=12,visit_id=13,category='REGULER',daily_number=1,queue_order=1024,status='MENUNGGU',visit_status='MENUNGGU_POLI',call_cycles=0,called_at=None,call_id=None,attempt_number=3,room_id=5,room_name='Ruang 1',accepted=False,examination_id=None,examiner_id=None,simulated_nik='123456',full_name='Pasien Demo'),**kw)


@pytest.mark.parametrize('offset,expected',[(-16,'EARLY'),(-15,'PREP'),(-1,'PREP'),(0,'OPEN'),(240,'ENDED')])
def test_h15(offset,expected):
    assert s.window_state(duty(now=NOW+timedelta(minutes=offset),starts_at=NOW,ends_at=NOW+timedelta(hours=4)))==expected


def test_closed_and_unqualified():
    assert s.window_state(duty(daily_status='DITUTUP'))=='BLOCKED'
    assert s.window_state(duty('DOKTER',qualified=False))=='BLOCKED'


def test_oldest_ready_and_busy_exclusion():
    rows=[doctor(attendance_id=1,ready_since=NOW-timedelta(hours=1),claimed=True),doctor(attendance_id=2,ready_since=NOW-timedelta(minutes=5)),doctor(attendance_id=3,ready_since=NOW-timedelta(minutes=9))]
    assert s.select_doctor(rows)['attendance_id']==3
    assert s.select_doctor([doctor(examining=True),doctor(allowed=False),doctor(availability='ISTIRAHAT')]) is None


def test_priority_2_to_1_fifo():
    rows=[patient(queue_id=1,category='REGULER'),patient(queue_id=2,category='PRIORITAS',queue_order=2048),patient(queue_id=3,category='PRIORITAS',queue_order=1024)]
    assert s.select_patient(rows,[],NOW)['queue_id']==3
    assert s.select_patient(rows,['PRIORITAS','PRIORITAS'],NOW)['queue_id']==1
    assert s.select_patient(rows[1:],['PRIORITAS','PRIORITAS'],NOW)['queue_id']==3


def test_suspended_requires_manual_reactivation_and_maximum():
    row=patient(status='DITANGGUHKAN',call_cycles=1,called_at=NOW)
    assert s.select_patient([row],[],NOW+timedelta(minutes=5,seconds=-1)) is None
    assert s.select_patient([row],[],NOW+timedelta(minutes=5)) is None
    assert s.select_patient([dict(row,status='MENUNGGU')],[],NOW)==dict(row,status='MENUNGGU')
    assert s.select_patient([dict(row,call_cycles=3)],[],NOW+timedelta(minutes=10)) is None


@pytest.fixture
def tx(monkeypatch):
    events=[];state={'d':duty(),'rows':[],'doctors':[doctor()]}
    @contextmanager
    def connect(_):
        events.append('begin')
        try:yield object()
        except Exception:events.append('rollback');raise
        else:events.append('commit')
    monkeypatch.setattr(s,'load_settings',lambda:None)
    monkeypatch.setattr(s,'open_connection',connect)
    monkeypatch.setattr(s,'begin_read_only',lambda *_:events.append('read_only'))
    monkeypatch.setattr(s.repo,'lock',lambda *_:events.append('lock'))
    monkeypatch.setattr(s.repo,'account',lambda c,uid:('DOKTER' if uid==4 else 'POLI',True))
    monkeypatch.setattr(s.repo,'duty',lambda *a,**k:state['d'])
    monkeypatch.setattr(s.repo,'queue_control',lambda *_:1)
    monkeypatch.setattr(s.repo,'ready_doctors',lambda *a,**k:state['doctors'])
    monkeypatch.setattr(s.repo,'patients',lambda *a,**k:state['rows'])
    monkeypatch.setattr(s.repo,'recent_categories',lambda *a:[])
    monkeypatch.setattr(s.repo,'insert_checkin',lambda *a:events.append('checkin') or 9)
    monkeypatch.setattr(s.repo,'set_availability',lambda c,aid,v:events.append(('availability',aid,v)))
    monkeypatch.setattr(s.repo,'event',lambda c,aid,kind,qid=None:events.append((kind,aid,qid)))
    monkeypatch.setattr(s.repo,'audit',lambda c,uid,action,*a:events.append(action))
    monkeypatch.setattr(s.repo,'create_call',lambda c,row,doc,d:events.append(('call',row['queue_id'],doc['room_id'])) or 21)
    monkeypatch.setattr(s.repo,'arrive',lambda *a:events.append('arrive'))
    monkeypatch.setattr(s.repo,'miss',lambda c,row,status,order:events.append(('miss',status,order)))
    monkeypatch.setattr(s.repo,'recall',lambda c,row,d,attempt:events.append(('recall',attempt)) or 23)
    monkeypatch.setattr(s.repo,'reactivate',lambda c,qid,order:events.append(('reactivate',qid,order)))
    monkeypatch.setattr(s.repo,'start_exam',lambda *a:events.append('start') or 30)
    def finish(*a):events.append('finish');state['rows']=[];return 30
    monkeypatch.setattr(s.repo,'finish_exam',finish)
    from app.services import exam_service
    monkeypatch.setattr(exam_service,'finalize_record',lambda c,eid,version:events.append(('record_final',eid,version)))
    monkeypatch.setattr(s.repo,'checkout',lambda *a:events.append('checkout'))
    monkeypatch.setattr(s.repo,'ongoing_poli',lambda *a:False)
    monkeypatch.setattr(s.voice,'check_before_absence',lambda *a:events.append('voice'))
    monkeypatch.setattr(s.voice,'speaker_snapshot',lambda *a:{})
    monkeypatch.setattr(s.voice,'call_snapshot',lambda *a:{'state':'DIPUTAR'})
    return events,state


def test_wrong_role_before_connection(tx):
    with pytest.raises(AccessDenied):s.call_next(DOC,7)
    with pytest.raises(AccessDenied):s.list_duties(ADMIN)
    assert not tx[0]


def test_checkin_h15_no_service(tx):
    events,state=tx;state['d']=duty(attendance_id=None,starts_at=NOW+timedelta(minutes=15))
    assert s.check_in(POLI,7)
    assert events==['begin','lock','checkin','POLI_CHECK_IN','commit']
    state['d']=duty(starts_at=NOW+timedelta(minutes=15))
    with pytest.raises(s.ClinicalError):s.call_next(POLI,7)
    assert events[-1]=='rollback'


def test_call_atomic_and_no_manual_room(tx):
    events,state=tx;state['rows']=[patient()]
    result=s.call_next(POLI,7)
    assert result==dict(number=1,room_name='Ruang 1',queue_id=11,cycle=1)
    assert events==['begin','lock',('call',11,5),'POLI_CALL','commit']


def test_no_ready_no_call(tx):
    events,state=tx;state['doctors']=[doctor(claimed=True)]
    with pytest.raises(s.ClinicalError,match='Dokter SIAP'):s.call_next(POLI,7)
    assert events==['begin','lock','rollback']


def test_identity_before_handover(tx):
    events,state=tx;state['rows']=[patient(status='DIPANGGIL',call_cycles=1,visit_status='DIPANGGIL_POLI')];state['doctors']=[doctor(claimed=True)]
    with pytest.raises(s.ClinicalError,match='Identitas'):s.confirm_arrival(POLI,7,11,1,('000000','Demo'))
    assert 'arrive' not in events
    assert s.confirm_arrival(POLI,7,11,1,('123456','Pasien Demo'))==1
    assert events[-3:]==['arrive','POLI_ARRIVED','commit']


@pytest.mark.parametrize('cycle,status,order',[(1,'MENUNGGU',1024),(2,'DITANGGUHKAN',None),(3,'TIDAK_HADIR',None)])
def test_absence_releases_doctor_and_final_only_on_third(tx,cycle,status,order):
    events,state=tx;state['rows']=[patient(status='DIPANGGIL',call_cycles=cycle,call_id=22,visit_status='DIPANGGIL_POLI')];state['doctors']=[doctor(claimed=True)]
    s.mark_absent(POLI,7,11,cycle,22)
    assert events[-5:]==['voice',('miss',status,order),('AVAILABLE',9,None),'POLI_ABSENT','commit']


def test_stale_cycle_and_voice_guard(tx):
    events,state=tx;state['rows']=[patient(status='DIPANGGIL',call_cycles=2,call_id=22,visit_status='DIPANGGIL_POLI')]
    with pytest.raises(s.ClinicalError):s.mark_absent(POLI,7,11,1,22)
    assert 'voice' not in events
    with pytest.raises(s.ClinicalError):s.mark_absent(POLI,7,11,2,21)
    assert 'voice' not in events


def test_accept_before_exam_and_same_ticket(tx):
    events,state=tx;state['d']=duty('DOKTER');state['rows']=[patient(status='DILAYANI',call_cycles=1,visit_status='DIPANGGIL_POLI')]
    with pytest.raises(s.ClinicalError,match='Terima pasien'):s.start_exam(DOC,7,11,1)
    s.accept(DOC,7,11,1)
    assert ('ACCEPT',9,11) in events
    state['rows'][0]['accepted']=True
    assert s.start_exam(DOC,7,11,1)==30
    state['rows'][0].update(examination_id=30,examiner_id=9,visit_status='SEDANG_DIPERIKSA')
    assert s.finish_exam(DOC,7,11,1,record_version=5)==1
    assert events[-5:]==[('record_final',30,5),'finish',('AVAILABLE',9,None),'DOKTER_FINISH','commit']


def test_finish_and_rest_one_transaction(tx):
    events,state=tx;state['d']=duty('DOKTER');state['rows']=[patient(status='DILAYANI',call_cycles=1,visit_status='SEDANG_DIPERIKSA',examination_id=30,examiner_id=9,accepted=True)]
    assert s.finish_exam(DOC,7,11,1,take_rest=True,record_version=5)==1
    assert events[-7:]==[('record_final',30,5),'finish',('availability',9,'ISTIRAHAT'),('REST',9,None),'DOKTER_REST','DOKTER_FINISH','commit']


def test_rest_busy_or_used_rejected(tx):
    events,state=tx;state['d']=duty('DOKTER');state['rows']=[patient(status='DILAYANI')]
    with pytest.raises(s.ClinicalError,match='pasien aktif'):s.rest(DOC,7)
    state['rows']=[];state['d']['rest_used']=True
    with pytest.raises(s.ClinicalError,match='sudah digunakan'):s.rest(DOC,7)
    assert not any(isinstance(e,tuple) and e[0]=='availability' for e in events)


def test_checkout_doctor_with_claim_rejected(tx):
    events,state=tx;state['d']=duty('DOKTER',now=NOW+timedelta(hours=4));state['rows']=[patient(status='DILAYANI')]
    with pytest.raises(s.ClinicalError,match='pasien aktif'):s.check_out(DOC,7)
    assert 'checkout' not in events


def test_read_only_ui_refresh(tx):
    events,state=tx;state['rows']=[patient(status='DIPANGGIL',call_cycles=1,call_id=22)]
    data=s.overview(POLI,7)
    assert events==['begin','read_only','commit']
    page=ui.detail_page(data,11)
    assert [c.value for c in page.choices]==['arrive','absent','back']
    assert page.data['daily_number']==1


def test_doctor_page_requires_accept_and_24h():
    d=duty('DOKTER',starts_at=NOW.replace(hour=20),ends_at=(NOW+timedelta(days=1)).replace(hour=0));assert ui.clock(d)=='20.00–24.00 WIB'
    data=dict(duty=duty('DOKTER'),state='OPEN',patients=[patient(status='DILAYANI',call_cycles=1)],doctors=[],speaker=None)
    assert [c.value for c in ui.detail_page(data,11).choices]==['accept','back']
    data['patients'][0]['accepted']=True
    assert [c.value for c in ui.detail_page(data,11).choices]==['start','back']


def test_public_only_number_room_time(tx,monkeypatch):
    events,state=tx
    monkeypatch.setattr(s.repo,'public_calls',lambda *a:[dict(ticket_number='001',room_name='Ruang 1',called_at=NOW,full_name='Pasien Demo',simulated_nik='123456')])
    assert s.public_screen(POLI,7)==[dict(ticket_number='001',room_name='Ruang 1',called_at=NOW)]
    assert events==['begin','read_only','commit']
