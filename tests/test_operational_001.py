"""New offline operational tests, using the verified clinical fixture, no database/threads."""
from datetime import timedelta
from contextlib import contextmanager
from threading import Event
from types import SimpleNamespace
import pytest
from app.services import clinical_service as c,operational_service as s
from app.ui import menu_clinical as ui
from test_poli_dokter_001 import duty, doctor, patient, NOW, POLI, DOC, tx


def test_after_end_only_with_reserved_obligation():
    d=duty(now=NOW+timedelta(hours=4),pending=2)
    assert c.window_state(d)=='SOFT'
    assert c.window_state(dict(d,pending=0))=='ENDED'
    assert c.window_state(dict(d,attendance_id=None))=='ENDED'
    assert c.window_state(dict(d,operational_clear=False))=='BLOCKED'
    assert c.window_state(dict(d,checked_out_at=NOW))=='ENDED'


def test_soft_poli_drain_original_patient(tx):
    events,state=tx;state['d']=duty(now=NOW+timedelta(hours=4),pending=1)
    state['rows']=[patient()]
    result=c.call_next(POLI,7)
    assert result['queue_id']==11 and events[-1]=='commit'


def test_soft_no_new_work_when_empty(tx):
    events,state=tx;state['d']=duty(now=NOW+timedelta(hours=4),pending=0)
    state['rows']=[patient()]
    with pytest.raises(c.ClinicalError):c.call_next(POLI,7)
    assert events[-1]=='rollback'


def test_soft_accept_and_start_existing_claim(tx):
    events,state=tx;state['d']=duty('DOKTER',now=NOW+timedelta(hours=4),pending=1)
    state['rows']=[patient(status='DILAYANI',call_cycles=1,visit_status='DIPANGGIL_POLI')]
    c.accept(DOC,7,11,1);state['rows'][0]['accepted']=True
    assert c.start_exam(DOC,7,11,1)==30
    assert events[-1]=='commit'


def test_soft_no_rest(tx):
    events,state=tx;state['d']=duty(now=NOW+timedelta(hours=4),pending=1)
    with pytest.raises(c.ClinicalError,match='shift resmi'):c.rest(POLI,7)
    assert events[-1]=='rollback'


def test_soft_doctor_finish_keeps_team_ready(tx):
    events,state=tx;state['d']=duty('DOKTER',now=NOW+timedelta(hours=4),pending=2)
    state['rows']=[patient(status='DILAYANI',call_cycles=1,visit_status='SEDANG_DIPERIKSA',examination_id=30,examiner_id=9,accepted=True)]
    assert c.finish_exam(DOC,7,11,1,record_version=5)==1
    assert ('AVAILABLE',9,None) in events


def test_clinical_ui_soft_and_countdown():
    d=duty(now=NOW+timedelta(hours=4),pending=1)
    data=dict(duty=d,state='SOFT',patients=[patient()],doctors=[doctor()],speaker=None)
    assert ui.can_work(data)
    assert 'next' in [x.value for x in ui.patient_page(data).choices]
    assert any('Soft Closing' in x[1] for x in ui.summary(data))
    data.update(state='ENDED',duty=dict(d,pending=0,checkout_seconds=27),patients=[])
    assert not ui.can_work(data)
    assert any('27 detik' in x[1] for x in ui.summary(data))


@pytest.fixture
def worker(monkeypatch):
    events=[]
    @contextmanager
    def conn(_):
        events.append('open')
        try:yield object()
        except Exception:events.append('rollback');raise
        else:events.append('commit')
    monkeypatch.setattr(s,'load_settings',lambda:None)
    monkeypatch.setattr(s,'open_connection',conn)
    monkeypatch.setattr(s.repo,'schema_ready',lambda _:True)
    monkeypatch.setattr(s.repo,'candidates',lambda _:[1,2])
    monkeypatch.setattr(s.repo,'tick',lambda _,aid:events.append(aid))
    return events


def test_worker_separate_transaction_per_candidate(worker):
    s.cycle(Event())
    assert worker==['open','commit','open',1,'commit','open',2,'commit']


def test_worker_holds_on_missing_schema(worker,monkeypatch):
    monkeypatch.setattr(s.repo,'schema_ready',lambda _:False)
    monkeypatch.setattr(s.repo,'candidates',lambda _:pytest.fail('schema unavailable'))
    s.cycle(Event());assert worker==['open','commit']


def test_worker_failure_rollback_individual(worker,monkeypatch):
    def tick(_,aid):
        worker.append(aid)
        if aid==1:raise RuntimeError('simulated DB failure')
    monkeypatch.setattr(s.repo,'tick',tick)
    s.cycle(Event());assert worker==['open','commit','open',1,'rollback','open',2,'commit']


def test_worker_stopped_does_not_tick(worker):
    stop=Event();stop.set();s.cycle(stop)
    assert worker==['open','commit']
