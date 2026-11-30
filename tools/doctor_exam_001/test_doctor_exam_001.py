"""Offline field, ownership, transaction and wizard tests. No PostgreSQL or real patient data."""
import asyncio
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
import pytest
from app.services import exam_fields as f, exam_service as exam, clinical_service as s
from app.ui import doctor_workspace as ui
from app.utils.permissions import AccessDenied
from test_poli_dokter_001 import DOC,POLI,NOW,duty,patient,tx


def fields(step,**kw):return dict({k:None for k,_,_ in f.STEPS[step-1][1]},**kw)
def record(**kw):return dict(dict(examination_id=30,revision=5,saved_mask=31,resume_step=6,finalized_at=None,chief_complaint='Keluhan simulasi',conclusion='Kesimpulan simulasi',follow_up_kind='COMPLETE'),**kw)
def active(**kw):return patient(**dict(dict(status='DILAYANI',call_cycles=1,visit_status='SEDANG_DIPERIKSA',examination_id=30,examiner_id=9,accepted=True,started_at=NOW-timedelta(minutes=3)),**kw))
def snap(**kw):return dict(duty=duty('DOKTER'),patient=active(),record=record(**kw),history=[])

@pytest.mark.parametrize('step,key',[(1,'chief_complaint'),(4,'conclusion'),(5,'follow_up_kind')])
def test_required(step,key):
    with pytest.raises(f.RecordError,match='wajib'):f.validate_step(step,fields(step))
    assert f.validate_step(step,fields(step),complete=False)[key] is None

@pytest.mark.parametrize('bad',['0','-2','NaN','inf','1e3','1.234','10000000','abc',True])
def test_invalid_weight(bad):
    with pytest.raises(f.RecordError):f.validate_step(2,fields(2,weight_kg=bad))


def test_optional_and_decimal_comma():
    r=f.validate_step(2,fields(2,weight_kg='63,25',spo2='98',systolic='120',diastolic='80'))
    assert r['weight_kg']==Decimal('63.25') and r['height_cm'] is None and r['systolic']==120
    assert f.validate_step(2,fields(2))==fields(2)


def test_pair_and_allergy():
    with pytest.raises(f.RecordError):f.validate_step(2,fields(2,systolic='120'))
    with pytest.raises(f.RecordError):f.validate_step(1,fields(1,chief_complaint='Demo',allergy_status='KNOWN'))
    assert f.validate_step(1,fields(1,chief_complaint='Demo',allergy_status='KNOWN',allergy_note='Catatan fiktif'))['allergy_status']=='KNOWN'


def test_invalid_option_and_unknown_key():
    with pytest.raises(f.RecordError):f.validate_step(5,fields(5,follow_up_kind='OTHER'))
    with pytest.raises(f.RecordError):f.validate_step(1,fields(1,doctor_id=1))
    with pytest.raises(f.RecordError):f.validate_step(1,fields(1,chief_complaint='x\x1b[2J'))


def test_final_all_steps_and_required():
    f.validate_final(record())
    for r in (record(saved_mask=30),record(chief_complaint=''),record(follow_up_kind='OTHER')):
        with pytest.raises(f.RecordError):f.validate_final(r)


def test_cross_role_no_connection(tx):
    with pytest.raises(AccessDenied):exam.load(POLI,7,11,1)
    with pytest.raises(AccessDenied):exam.own_history(POLI)
    with pytest.raises(AccessDenied):exam.save(POLI,7,11,1,30,0,1,fields(1))
    assert not tx[0]


def test_owner_context_and_read_only(tx,monkeypatch):
    events,state=tx;state['d']=duty('DOKTER');state['rows']=[active()]
    monkeypatch.setattr(exam.records,'load',lambda *a,**k:record())
    assert exam.load(DOC,7,11,1)['record']['revision']==5
    assert events==['begin','read_only','commit']
    state['rows']=[active(examiner_id=77)]
    with pytest.raises(s.ClinicalError,match='Bukan pemeriksaan'):exam.load(DOC,7,11,1)
    assert events[-1]=='rollback'


def test_history_patient_scoped(tx,monkeypatch):
    events,state=tx;state['d']=duty('DOKTER');state['rows']=[active()]
    monkeypatch.setattr(exam.records,'load',lambda *a,**k:record())
    monkeypatch.setattr(exam.records,'patient_history',lambda c,vid:[vid])
    monkeypatch.setattr(exam.records,'own_history',lambda c,uid:[uid])
    assert exam.load(DOC,7,11,1,history=True)['history']==[13]
    assert exam.own_history(DOC)==[4]
    assert 'lock' not in events


def test_save_version_and_partial_resume(tx,monkeypatch):
    events,state=tx;state['d']=duty('DOKTER');state['rows']=[active()]
    monkeypatch.setattr(exam.records,'load',lambda *a,**k:record(revision=0,saved_mask=0))
    monkeypatch.setattr(exam.records,'save',lambda c,eid,rev,step,values,complete,resume:events.append((eid,rev,step,complete,resume)) or 1)
    assert exam.save(DOC,7,11,1,30,0,1,fields(1),complete=False)==1
    assert events[-3:]==[(30,0,1,False,1),'DOKTER_DRAFT','commit']
    with pytest.raises(f.RecordError,match='berubah'):exam.save(DOC,7,11,1,30,5,1,fields(1,chief_complaint='Demo'))
    with pytest.raises(f.RecordError,match='sebelumnya'):exam.save(DOC,7,11,1,30,0,2,fields(2))
    with pytest.raises(f.RecordError,match='Pemeriksaan berubah'):exam.save(DOC,7,11,1,31,0,1,fields(1,chief_complaint='Demo'))
    assert events[-1]=='rollback'


def test_real_finalize_record_gate(tx,monkeypatch):
    # The legacy transaction fixture mocks finalization; call the real function loaded before fixture patch.
    monkeypatch.setattr(exam,'finalize_record',REAL_FINALIZE)
    events,state=tx;state['d']=duty('DOKTER');state['rows']=[active()]
    monkeypatch.setattr(exam.records,'load',lambda *a,**k:record())
    monkeypatch.setattr(exam.records,'finalize',lambda *a:events.append('final_record') or 30)
    for ver in (None,4):
        with pytest.raises(f.RecordError):s.finish_exam(DOC,7,11,1,record_version=ver)
        assert events[-1]=='rollback' and 'finish' not in events
    assert s.finish_exam(DOC,7,11,1,record_version=5)==1
    assert events[-5:]==['final_record','finish',('AVAILABLE',9,None),'DOKTER_FINISH','commit']

REAL_FINALIZE=exam.finalize_record


def test_finalization_fails_without_all_stages(tx,monkeypatch):
    monkeypatch.setattr(exam,'finalize_record',REAL_FINALIZE)
    events,state=tx;state['d']=duty('DOKTER');state['rows']=[active()]
    monkeypatch.setattr(exam.records,'load',lambda *a,**k:record(saved_mask=15))
    with pytest.raises(f.RecordError):s.finish_exam(DOC,7,11,1,record_version=5)
    assert 'finish' not in events and events[-1]=='rollback'


def test_review_and_dashboard():
    page=ui.review_page(snap());assert 'finish' in [c.value for c in page.choices]
    assert 'finish' not in [c.value for c in ui.review_page(snap(saved_mask=15)).choices]
    data=dict(duty=duty('DOKTER'),state='OPEN',patients=[active()],speaker=None,doctors=[])
    assert ui.dashboard(data).choices[0].value==('patient',11)
    data['patients']=[active(status='DIPANGGIL',accepted=False,examination_id=None)]
    assert not any(isinstance(c.value,tuple) for c in ui.dashboard(data).choices)


def test_review_long_notes_paginated():
    long='A'*2000
    pages=ui.section_pages(record(physical_findings=long),3)
    assert len(pages)>1
    assert sum(t.count('A') for page in pages for style,t in page if style=='' and set(t)=={'A'})==2000


def test_motion_static_and_dynamic():
    assert ui.glyph(2,0,False)==ui.glyph(2,4,False)
    assert ui.glyph(2,0)!=ui.glyph(2,.3)


class WizardView:
    def __init__(self,forms,menus):self.forms=iter(forms);self.menus=iter(menus);self.seen=[]
    async def exam_form(self,snapshot,step,values,focus,notice):
        self.seen.append(('form',step,dict(values),notice));a,v=next(self.forms);return a,dict(values,**v),0
    async def menu(self,page,*a):self.seen.append(('menu',page.title));return next(self.menus),None


def controller(view,events):
    c=ui.DoctorController(DOC,view)
    async def action(fn,*a,**kw):
        events.append((fn.__name__,a,kw))
        if fn==exam.save:return True,a[4]+1
        if fn==s.finish_exam:return True,24
        raise AssertionError(fn.__name__)
    c.action=action
    return c


def test_wizard_sequential_and_final():
    v=WizardView([('next',{'chief_complaint':'Demo'}),('next',{}),('next',{}),('next',{'conclusion':'Demo'}),('next',{'follow_up_kind':'COMPLETE'})],['finish','yes','back']);events=[]
    asyncio.run(controller(v,events).wizard(7,11,1,snap(saved_mask=0,revision=0,resume_step=1)))
    assert [x[1] for x in v.seen if x[0]=='form']==[1,2,3,4,5]
    assert events[-1][0]=='finish_exam' and events[-1][2]['record_version']==5
    assert [e[0] for e in events]==['save']*5+['finish_exam']


def test_review_edit_returns_directly():
    v=WizardView([('next',{'weight_kg':'50.00'})],[('edit',2),'edit','back']);events=[]
    asyncio.run(controller(v,events).wizard(7,11,1,snap()))
    assert [x[1] for x in v.seen if x[0]=='form']==[2]
    assert events[0][2]['resume']==6
    assert v.seen[-1]==('menu','06 / Review & Finalisasi')


def test_escape_saves_and_returns():
    v=WizardView([('exit',{'chief_complaint':'Draft demo'})],['save_exit']);events=[]
    asyncio.run(controller(v,events).wizard(7,11,1,snap(saved_mask=0,resume_step=1)))
    assert len(events)==1 and events[0][2]['resume']==1


def test_error_keeps_unsaved_fields():
    v=WizardView([('next',{'chief_complaint':'Draft demo'}),('exit',{})],['continue','save_exit']);events=[]
    # First failure preserves text. Second exit confirmation resumes same form; add another attempt.
    v.forms=iter([('next',{'chief_complaint':'Draft demo'}),('exit',{}),('exit',{})])
    c=controller(v,events);original=c.action
    async def action(fn,*a,**kw):
        if not events:events.append(('error',));c.notice='Versi berubah';return False,None
        return await original(fn,*a,**kw)
    c.action=action
    asyncio.run(c.wizard(7,11,1,snap(saved_mask=0,resume_step=1)))
    forms=[r for r in v.seen if r[0]=='form'];assert forms[1][2]['chief_complaint']=='Draft demo' and forms[1][3]=='Versi berubah'


def test_actual_workspace_keyboard():
    # Actual prompt_toolkit widget path. Locally, the partial source snapshot has only a stub.
    from app.ui import loket_workspace as ws
    if not hasattr(ws,'info_rows'):pytest.skip('Requires actual candidate Workspace on laptop')
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput
    async def scenario(pipe):
        v=ui.DoctorWorkspace('Dokter Demo',input=pipe,output=DummyOutput(),role_label='Dokter',motion_enabled=False)
        async def flow():
            try:
                task=asyncio.create_task(v.exam_form(snap(),1,fields(1,chief_complaint='Demo')))
                await asyncio.sleep(.05)
                pipe.send_text('\x1b[15~') # F5
                result=await asyncio.wait_for(task,2)
                v.app.exit(result=result)
            except BaseException as exc:v.app.exit(exception=exc)
        result=await asyncio.wait_for(v.app.run_async(pre_run=lambda:v.app.create_background_task(flow())),4)
        assert result[0]=='save' and result[1]['chief_complaint']=='Demo'
    with create_pipe_input() as pipe:asyncio.run(scenario(pipe))
