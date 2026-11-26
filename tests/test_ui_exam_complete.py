"""UI-EXAM-COMPLETE: offline tests. No database or audio, no real patient data."""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from prompt_toolkit.data_structures import Size
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from prompt_toolkit.utils import get_cwidth

from app.services import exam_fields as f
from app.ui import doctor_exam_layout as layout, doctor_workspace as ui


def fields(step, **kw):
    return dict({k: None for k,_,_ in f.STEPS[step-1][1]}, **kw)


def snapshot(**kw):
    now=datetime.now(timezone.utc)
    rec=dict(examination_id=30,revision=5,saved_mask=31,resume_step=6,
             finalized_at=None,chief_complaint='Catatan fiktif',conclusion='Ringkasan fiktif',
             follow_up_kind='COMPLETE')
    rec.update(kw)
    return dict(record=rec, patient=dict(daily_number=7,category='REGULER',full_name='Pasien Fiktif',
        simulated_nik='123456',room_name='Ruang U1',started_at=now-timedelta(minutes=4)),
        duty=dict(now=now,starts_at=now-timedelta(hours=1),ends_at=now+timedelta(hours=1),rest_used=False))


@pytest.mark.parametrize('step',range(1,6))
def test_group_contract(step):
    keys=[key for _,keys in layout.GROUPS[step] for key in keys]
    expected=[key for key,_,_ in f.STEPS[step-1][1]]
    assert set(keys)==set(expected) and len(keys)==len(expected)


def test_validation_hints_use_original_contract():
    assert 'format' in layout.field_issue(2,'weight_kg','abc')
    assert layout.field_issue(2,'weight_kg','63,25')==''
    assert layout.field_issue(2,'weight_kg','')==''
    assert layout.field_issue(3,'physical_findings','a'*2001)
    assert layout.field_issue(5,'follow_up_kind','OTHER')
    form=layout.ExamForm(1,fields(1,allergy_status='KNOWN'),lambda:80,False)
    assert 'Wajib' in form.hint('allergy_note')[0][1]
    form=layout.ExamForm(2,fields(2,systolic='120'),lambda:80,False)
    assert 'bersama-sama' in form.hint('diastolic')[0][1]


def test_stepper_and_motion():
    stepper=layout.stepper(31,3,90)
    assert ('class:number','›3 Fisik') in stepper
    assert '›3' in ''.join(t for _,t in layout.stepper(31,3,30))
    for step in range(1,6):
        assert layout.glyph(step,0,False)==layout.glyph(step,3,False)
        assert layout.glyph(step,0)!=layout.glyph(step,.3)
        assert len({get_cwidth(x) for x in layout.FRAMES[step-1]})==1
    assert layout.success_glyph(2)==layout.success_glyph(0,False)
    assert get_cwidth(layout.success_glyph(0))==get_cwidth(layout.success_glyph(2))


def test_decision_cards_preserve_blank_and_original_values():
    cards=layout.DecisionCards('',lambda:90)
    assert cards.current_value==''
    for expected in ('COMPLETE','CONTROL','REFERRAL',''):
        cards.move(1)
        assert cards.current_value==expected
    cards.move(-1);assert cards.current_value=='REFERRAL'


def test_review_gate_and_success(monkeypatch):
    monkeypatch.setattr(ui.s,'window_state',lambda d:'OPEN')
    page=ui.review_page(snapshot())
    assert 'finish' in [c.value for c in page.choices]
    assert 'finish_rest' in [c.value for c in page.choices]
    for rec in (snapshot(saved_mask=15),snapshot(chief_complaint='')):
        assert 'finish' not in [c.value for c in ui.review_page(rec).choices]
    snap=snapshot();snap['duty']['rest_used']=True
    assert 'finish_rest' not in [c.value for c in ui.review_page(snap).choices]
    success=ui.success_page(snapshot(),7)
    assert success.motion=='success' and len(success.choices)==1
    assert any('007'==t for _,t in success.lines)


class SizedOutput(DummyOutput):
    def __init__(self,cols,rows):self.cols=cols;self.rows=rows
    def get_size(self):return Size(rows=self.rows,columns=self.cols)


async def wait_mode(view,mode):
    for _ in range(100):
        if view.mode==mode:return
        await asyncio.sleep(.01)
    raise AssertionError('Workspace tidak membuka form')


async def drive(pipe,view,scenario):
    async def flow():
        try:result=await scenario()
        except BaseException as exc:view.app.exit(exception=exc)
        else:view.app.exit(result=result)
    return await asyncio.wait_for(view.app.run_async(pre_run=lambda:view.app.create_background_task(flow())),8)


@pytest.mark.parametrize('cols,rows',[(120,35),(80,24),(42,20)])
@pytest.mark.parametrize('step',range(1,6))
def test_each_stage_real_keyboard(cols,rows,step):
    """Actual prompt_toolkit widgets; target repo uses real Workspace, no DB."""
    with create_pipe_input() as pipe:
        async def scenario():
            out=SizedOutput(cols,rows)
            view=ui.DoctorWorkspace('Dokter Demo',input=pipe,output=out,role_label='Dokter',motion_enabled=False)
            initial=fields(step)
            key=f.STEPS[step-1][1][0][0]
            initial[key]='63,25' if step==2 else 'Fiktif'
            async def work():
                task=asyncio.create_task(view.exam_form(snapshot(),step,initial))
                await wait_mode(view,'form')
                await asyncio.sleep(.10)
                screen=view.app.renderer.last_rendered_screen
                assert screen is not None
                rendered='\n'.join(''.join(screen.data_buffer[y][x].char for x in range(cols)) for y in range(rows))
                assert 'Window too small' not in rendered
                assert 'Pemeriksaan aktif' in rendered or cols<50
                pipe.send_text('\x1b[15~') # F5
                return await asyncio.wait_for(task,3)
            result=await drive(pipe,view,work)
            assert result[0]=='save' and result[1][key]==initial[key]
            assert set(result[1])==set(initial)
        asyncio.run(scenario())


def test_resize_reference_preserves_text_and_cursor():
    with create_pipe_input() as pipe:
        async def scenario():
            out=SizedOutput(120,34)
            view=ui.DoctorWorkspace('Dokter Demo',input=pipe,output=out,role_label='Dokter',motion_enabled=False)
            snap=snapshot();initial=fields(4,conclusion='ABCD')
            async def work():
                task=asyncio.create_task(view.exam_form(snap,4,initial))
                await wait_mode(view,'form');await asyncio.sleep(.1)
                pipe.send_text('\x1b[C\x1b[C') # Cursor two cells right from initial position
                await asyncio.sleep(.05)
                out.cols=42;out.rows=20;view.app.invalidate();await asyncio.sleep(.1)
                pipe.send_text('\x1bOS') # F4
                action,values,focus=await asyncio.wait_for(task,3)
                assert action=='reference' and values['conclusion']=='ABCD' and focus==0
                task=asyncio.create_task(view.exam_form(snap,4,values,focus))
                await wait_mode(view,'form');await asyncio.sleep(.1)
                pipe.send_text('X\x1b[15~')
                return await asyncio.wait_for(task,3)
            result=await drive(pipe,view,work)
            assert result[0]=='save' and result[1]['conclusion']=='ABXCD'
        asyncio.run(scenario())


def test_reference_controller_is_read_only():
    class View:
        def __init__(self):self.actions=iter([1,'back','back']);self.pages=[]
        async def menu(self,page,*a):
            self.pages.append(page);return next(self.actions),None
    v=View();c=ui.DoctorController(SimpleNamespace(),v)
    async def forbidden(*a,**kw):raise AssertionError('Referensi tidak boleh memanggil service')
    c.action=forbidden
    asyncio.run(c.reference(snapshot()['record'],4))
    assert v.pages[0].title=='Referensi Pemeriksaan'
    assert [x.value for x in v.pages[0].choices]==[1,2,3,'back']
    assert all(x.value!='edit' for x in v.pages[1].choices)


@pytest.mark.parametrize('cols,rows',[(120,35),(42,20)])
def test_decision_keyboard_selection(cols,rows):
    with create_pipe_input() as pipe:
        async def scenario():
            view=ui.DoctorWorkspace('Dokter Demo',input=pipe,output=SizedOutput(cols,rows),role_label='Dokter',motion_enabled=False)
            async def work():
                task=asyncio.create_task(view.exam_form(snapshot(),5,fields(5),1))
                await wait_mode(view,'form');await asyncio.sleep(.1)
                pipe.send_text('\x1b[C\x1b[C\x1b[15~')
                return await asyncio.wait_for(task,3)
            action,values,focus=await drive(pipe,view,work)
            assert action=='save' and values['follow_up_kind']=='CONTROL' and focus==1
        asyncio.run(scenario())


def test_wizard_reference_preserves_local_values_and_no_extra_save(monkeypatch):
    monkeypatch.setattr(ui.exam,'save',lambda *a,**kw:None,raising=False)
    calls=[]
    class View:
        def __init__(self):self.forms=0
        async def exam_form(self,snap,step,values,focus,notice):
            self.forms+=1
            assert step==4
            if self.forms==1:return 'reference',dict(values,conclusion='Catatan lokal'),1
            assert values['conclusion']=='Catatan lokal' and focus==1
            return 'exit',values,focus
        async def menu(self,page,*a):
            if page.title=='Referensi Pemeriksaan':return 'back',None
            if page.title=='Tinggalkan pemeriksaan?':return 'save_exit',None
            raise AssertionError(page.title)
    c=ui.DoctorController(SimpleNamespace(),View())
    async def action(fn,*args,**kw):
        assert fn is ui.exam.save
        calls.append((args,kw));return True,6
    c.action=action
    asyncio.run(c.wizard(1,2,3,snapshot(saved_mask=7,resume_step=4)))
    assert len(calls)==1
    args,kw=calls[0]
    assert args[-1]['conclusion']=='Catatan lokal' and kw['resume']==4
