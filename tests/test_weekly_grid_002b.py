from datetime import date,time,timedelta
from types import SimpleNamespace,ModuleType
import asyncio,sys
import pytest
from app.ui.admin_weekly_grid import WeeklyDraft,grid_fragments,weekly_grid
from app.services import routine_policy_service as policy
from test_routine_publish_004 import db,ui004,DAY,ADMIN
from test_ui_flow_002 import controller

MASTERS=tuple(dict(id=i,name=n,start_time=a,end_time=b,is_active=True) for i,n,a,b in [(1,'Pagi',time(7),time(12)),(2,'Siang',time(12),time(17)),(4,'Sore',time(17,30),time(21))])
START=date(2026,11,30)

def test_draft_cells_and_bulk():
    original={1:{1}}
    draft=WeeklyDraft(MASTERS,original,{4},str(START))
    assert draft.active['id']==4
    draft.toggle();draft.apply(range(1,6))
    assert draft.selection[1]=={1,4} and draft.selection[2]=={4}
    assert draft.selection[6]==set() and original=={1:{1}}
    draft.apply(())
    assert draft.selection[1]=={1} and not draft.selection[2]

def test_conflict_and_date():
    draft=WeeklyDraft(MASTERS,{1:{1,2}},set(),str(START))
    with pytest.raises(ValueError,match='Senin'):draft.validate(str(START),START)
    with pytest.raises(ValueError,match='paling awal'):draft.validate('2026-11-29',START)
    with pytest.raises(ValueError,match='YYYY-MM-DD'):draft.validate('abc',START)

def test_render_full_and_narrow():
    draft=WeeklyDraft(MASTERS,{1:{4}},{4},str(START));
    for width in (40,90):
        text=''.join(t for _,t in grid_fragments(draft,width))
        assert 'Sen' in text and 'Min' in text and 'Sore' in text and '❯[x]' in text
        assert max(map(len,text.splitlines()))<=width

def test_previous_policy_loaded(ui004,db,monkeypatch):
    from app.ui import admin_weekly_grid
    data,_,_=db
    version=dict(id=1,effective_from=DAY)
    snap={'masters':data['masters'],'versions':[version],'today':DAY-timedelta(days=1)}
    rows=policy.preview(ADMIN,DAY,{2:[1]}).rows
    monkeypatch.setattr(policy,'detail',lambda *a:(version,rows))
    seen=[]
    async def grid(*a,**kw):seen.append(kw);return None
    monkeypatch.setattr(admin_weekly_grid,'weekly_grid',grid)
    c,_,calls=controller(ui004,[])
    assert asyncio.run(c.weekly_choice(snap,snap['masters'],{1},None)) is None
    assert seen[0]['selection'][2]=={1} and seen[0]['effective']==DAY+timedelta(days=1)
    assert policy.save not in calls

@pytest.mark.parametrize('mode',['cell','bulk','cancel'])
def test_real_prompt_toolkit_keyboard(monkeypatch,mode):
    from prompt_toolkit.application import Application
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput
    from prompt_toolkit.layout import Layout,DynamicContainer,Window
    from prompt_toolkit.key_binding import KeyBindings
    ws=ModuleType('app.ui.admin_workspace')
    ws.Page=lambda title,**kw:SimpleNamespace(title=title,**kw)
    monkeypatch.setitem(sys.modules,'app.ui.admin_workspace',ws)
    async def run():
        with create_pipe_input() as pipe:
            view=SimpleNamespace(body=Window(),motion=SimpleNamespace(announce=lambda _:None))
            kb=KeyBindings()
            @kb.add('tab')
            def tab(e):e.app.layout.focus_next()
            @kb.add('escape',eager=True)
            def esc(e):view.finish(None)
            view.app=Application(layout=Layout(DynamicContainer(lambda:view.body)),key_bindings=kb,input=pipe,output=DummyOutput(),full_screen=True)
            def finish(v):
                if not view.future.done():view.future.set_result(v)
            view.finish=finish
            result=[]
            async def flow():
                try:result.append(await weekly_grid(view,masters=MASTERS,selection={},batch={4},effective=START,earliest=START,breadcrumb='Test'))
                except Exception as e:view.app.exit(exception=e);return
                view.app.exit()
            async def keys():
                await asyncio.sleep(.1)
                if mode=='cancel':pipe.send_text('\x1b');return
                if mode=='bulk':
                    # Tab to weekdays, apply Sore, focus returns to grid.
                    pipe.send_text('\t\r\t\t\t\t\t\r')
                else:
                    # Mark Monday Sore; Tab x5 to submit.
                    pipe.send_text('\r\t\t\t\t\t\r')
            def start():view.app.create_background_task(flow());view.app.create_background_task(keys())
            await asyncio.wait_for(view.app.run_async(pre_run=start),3)
            return result[0]
    result=asyncio.run(run())
    if mode=='cancel':assert result is None
    elif mode=='bulk':assert result[0]==START and result[1]=={i:({4} if i<6 else set()) for i in range(1,8)}
    else:assert result[0]==START and result[1][1]=={4}
