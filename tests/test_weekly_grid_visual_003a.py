"""All master rows visible; unsupported hours remain safely unavailable."""
import asyncio
from datetime import time, timedelta
from types import SimpleNamespace, ModuleType
import sys
import pytest
from prompt_toolkit.utils import get_cwidth
from app.ui.admin_weekly_grid import WeeklyDraft, grid_fragments, viewport, weekly_grid
from app.services import routine_policy_service as policy
from test_routine_policy_002b import db, ADMIN, DAY
from test_weekly_grid_002b import MASTERS, START

FULL = dict(id=3, name='Layanan Harian', start_time=time(0), end_time='24:00', is_active=True)
INACTIVE = dict(id=8, name='Nonaktif', start_time=time(8), end_time=time(10), is_active=False)
NIGHT = dict(id=9, name='Malam', start_time=time(22), end_time=time(6), is_active=True)


def test_snapshot_keeps_all_but_generator_list_filtered(db):
    db['masters'].extend([FULL, INACTIVE, NIGHT])
    data = policy.snapshot(ADMIN)
    assert {r['id'] for r in data['masters']} == {1,2}
    assert {r['id'] for r in data['all_masters']} == {1,2,3,8,9}
    assert not db['writes']
    with pytest.raises(ValueError):
        policy.preview(ADMIN, DAY, {1:{3}})
    assert not db['writes']


@pytest.mark.parametrize('master',[FULL, INACTIVE, NIGHT])
def test_blocked_row_visible_and_cannot_select(master):
    draft = WeeklyDraft((*MASTERS, master), {1:{1}}, set(), str(START))
    draft.move(dr=3)
    assert draft.blocked_reason()
    assert draft.toggle() is False
    assert draft.apply(range(1,8)) is False
    assert draft.selection[1] == {1}
    assert all(master['id'] not in ids for ids in draft.selection.values())
    lines = ''.join(t for _,t in grid_fragments(draft,68)).splitlines()
    assert master['name'] in lines[-1] and lines[-1].count('—') >= 7
    assert all(get_cwidth(line)==68 for line in lines)
    assert draft.validate(str(START),START)[1][1] == {1}


def test_existing_unsupported_selection_requires_explicit_removal():
    original = {1:{1,3},2:{3}}
    draft = WeeklyDraft((*MASTERS,FULL), original, set(), str(START))
    draft.move(dr=3)
    assert '[!]' in ''.join(t for _,t in grid_fragments(draft,68))
    with pytest.raises(ValueError): draft.validate(str(START),START)
    assert draft.toggle() and draft.apply(())
    assert draft.validate(str(START),START)[1][1] == {1}
    assert original == {1:{1,3},2:{3}}


def test_columns_align_and_have_gutters():
    draft=WeeklyDraft((*MASTERS,FULL,NIGHT),{},set(),str(START))
    text=''.join(t for _,t in grid_fragments(draft,68)).splitlines()
    assert text[0].index('Jam')==text[1].index('07:00')==text[4].index('00:00')
    label,_,_=viewport(draft,68,8)
    assert text[0][label+1:label+4]=='Sen'
    assert text[0][label+6:label+9]=='Sel'
    assert 'Layanan Harian' in text[4]
    assert all(get_cwidth(s)==68 for s in text)


@pytest.mark.parametrize('embedded',[False,True])
def test_editor_receives_all_master_rows(monkeypatch,embedded):
    from app.ui import admin_weekly_grid
    ws=ModuleType('app.ui.admin_workspace')
    ws.Field=lambda *a,**kw:None
    monkeypatch.setitem(sys.modules,'app.ui.admin_workspace',ws)
    from app.ui.admin_routine_policy_002b import RoutinePolicyController
    seen=[]
    async def grid(*a,**kw):seen.append(kw);return None
    monkeypatch.setattr(admin_weekly_grid,'weekly_grid',grid)
    ctl=RoutinePolicyController(SimpleNamespace(view=object()))
    data=dict(masters=MASTERS, all_masters=(*MASTERS,FULL), today=DAY-timedelta(days=1), versions=[])
    assert asyncio.run(ctl.prepare(data,embedded=embedded)) is None
    assert [r['id'] for r in seen[0]['masters']]==[1,2,4,3]
    assert not any(seen[0]['selection'].values())


def test_keyboard_blocked_row_visible_and_not_saved(monkeypatch):
    from prompt_toolkit.application import Application
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput
    from prompt_toolkit.data_structures import Size
    from prompt_toolkit.layout import Layout,DynamicContainer,Window
    from prompt_toolkit.key_binding import KeyBindings
    ws=ModuleType('app.ui.admin_workspace')
    ws.Page=lambda title,**kw:SimpleNamespace(title=title,**kw)
    monkeypatch.setitem(sys.modules,'app.ui.admin_workspace',ws)
    class Output(DummyOutput):
        def get_size(self):return Size(rows=40,columns=80)
    async def run():
        with create_pipe_input() as pipe:
            view=SimpleNamespace(body=Window(),motion=SimpleNamespace(announce=lambda _:None))
            kb=KeyBindings()
            @kb.add('tab')
            def tab(e):e.app.layout.focus_next()
            view.app=Application(layout=Layout(DynamicContainer(lambda:view.body)),key_bindings=kb,input=pipe,output=Output(),full_screen=True)
            view.finish=lambda v:view.future.set_result(v) if not view.future.done() else None
            result=[];screens=[]
            async def flow():
                try:result.append(await weekly_grid(view,masters=(*MASTERS,FULL),selection={1:{4}},batch={4},effective=START,earliest=START,breadcrumb='Test'))
                except Exception as exc:view.app.exit(exception=exc);return
                view.app.exit()
            async def keys():
                await asyncio.sleep(.12)
                pipe.send_text('\x1b[B\r')
                await asyncio.sleep(.12)
                screen=view.app.renderer.last_rendered_screen
                screens.extend(''.join(screen.data_buffer[y][x].char for x in range(80)).rstrip() for y in range(40))
                pipe.send_text('\t\t\r') # all days: blocked, returns to grid
                await asyncio.sleep(.05)
                pipe.send_text('\t'*5+'\r')
            def start():view.app.create_background_task(flow());view.app.create_background_task(keys())
            await asyncio.wait_for(view.app.run_async(pre_run=start),5)
            return result[0],screens
    result,screen=asyncio.run(run())
    assert any('4 master' in s and '3 dapat dipilih' in s for s in screen),screen
    assert any('Layanan Harian' in s and '—' in s for s in screen),screen
    assert any('kurang dari 24 jam' in s for s in screen),screen
    assert result[1][1]=={4} and all(3 not in ids for ids in result[1].values())


def test_almost_full_day_is_valid_on_one_weekday():
    allowed=dict(FULL,end_time=time(23,59))
    draft=WeeklyDraft((allowed,),{},set(),str(START))
    assert not draft.blocked_reason()
    assert draft.toggle()
    assert draft.validate(str(START),START)[1][1]=={3}
    # Even valid individual shifts must respect cross-day separation.
    assert draft.apply((1,2))
    with pytest.raises(ValueError): draft.validate(str(START),START)
