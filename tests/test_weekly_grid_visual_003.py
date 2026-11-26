"""Regression: dynamic rows, fixed weekdays, keyboard and draft safety."""
import asyncio
import sys
from datetime import time
from types import ModuleType, SimpleNamespace

import pytest
from prompt_toolkit.utils import get_cwidth
from app.ui.admin_weekly_grid import WeeklyDraft, grid_fragments, viewport, weekly_grid, hours
from test_weekly_grid_002b import MASTERS, START


def many(n):
    return tuple(dict(id=i, name=f'Shift panjang {i:02d}', start_time=time(7),
                      end_time=time(12), is_active=True) for i in range(1,n+1))


@pytest.mark.parametrize('n',[3,5,10,50])
@pytest.mark.parametrize('width',[34,72,82])
def test_fixed_weekdays_and_dynamic_rows(n,width):
    draft=WeeklyDraft(many(n),{},set(),str(START))
    for r in range(n):
        draft.row=r
        draft.col=r%7
        label,days,rows=viewport(draft,width,6)
        assert len(days)==7 and r in rows and len(rows)<=6
        text=''.join(s for _,s in grid_fragments(draft,width,max_rows=6))
        assert len(text.splitlines())==1+len(rows)
        assert all(d in text.splitlines()[0] for d in ('Sen','Sel','Rab','Kam','Jum','Sab','Min'))
        assert all(get_cwidth(line)==width for line in text.splitlines())
        assert text.count('❯')==1


def test_new_master_does_not_change_existing_policy():
    original={1:{1},7:{4}}
    added=dict(id=9,name='Tambahan',start_time=time(13),end_time=time(16),is_active=True)
    draft=WeeklyDraft((*MASTERS,added),original,{4,9},str(START))
    assert all(9 not in s for s in draft.selection.values())
    draft.move(dr=1);assert draft.active['id']==9
    draft.apply(range(1,6))
    assert draft.selection[1]=={1,9} and draft.selection[7]=={4}
    draft.apply(range(1,8));assert draft.selection[7]=={4,9}
    draft.apply(());assert draft.selection[1]=={1} and draft.selection[7]=={4}
    assert original=={1:{1},7:{4}}


def test_very_narrow_viewport_follows_day():
    draft=WeeklyDraft(many(50),{},set(),str(START))
    draft.move(dr=49,dc=6)
    label,days,rows=viewport(draft,24,3)
    assert 6 in days and 49 in rows
    text=''.join(s for _,s in grid_fragments(draft,24,max_rows=3))
    assert all(get_cwidth(line)<=24 for line in text.splitlines())
    assert 'Min' in text.splitlines()[0]


def test_long_name_and_overnight_display_only():
    row=dict(id=9,name='夜間勤務 panjang sekali',start_time=time(22),end_time=time(6),is_active=True)
    assert hours(row)=='22:00–06:00 (+1)'
    draft=WeeklyDraft((row,),{1:{9}},set(),str(START))
    assert all(get_cwidth(line)==34 for line in ''.join(s for _,s in grid_fragments(draft,34)).splitlines())
    with pytest.raises(ValueError):draft.validate(str(START),START) # current backend still rejects overnight


@pytest.mark.parametrize('cancel',[False,True])
def test_keyboard_50_shifts_resize_and_cancel(monkeypatch,cancel):
    from prompt_toolkit.application import Application
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput
    from prompt_toolkit.data_structures import Size
    from prompt_toolkit.layout import Layout,DynamicContainer,Window,HSplit
    from prompt_toolkit.key_binding import KeyBindings
    ws=ModuleType('app.ui.admin_workspace')
    ws.Page=lambda title,**kw:SimpleNamespace(title=title,**kw)
    monkeypatch.setitem(sys.modules,'app.ui.admin_workspace',ws)
    class Output(DummyOutput):
        size=Size(rows=40,columns=80)
        def get_size(self):return self.size
    async def run():
        with create_pipe_input() as pipe:
            view=SimpleNamespace(body=Window(),motion=SimpleNamespace(announce=lambda _:None))
            kb=KeyBindings()
            @kb.add('tab')
            def tab(e):e.app.layout.focus_next()
            @kb.add('escape',eager=True)
            def esc(e):view.finish(None)
            out=Output()
            root=HSplit([Window(height=4),DynamicContainer(lambda:view.body),Window(height=1)])
            view.app=Application(layout=Layout(root),key_bindings=kb,input=pipe,output=out,full_screen=True)
            view.finish=lambda v:view.future.set_result(v) if not view.future.done() else None
            result=[];screens=[]
            async def flow():
                try:result.append(await weekly_grid(view,masters=many(50),selection={1:{1}},batch=set(),effective=START,earliest=START,breadcrumb='Test'))
                except Exception as exc:view.app.exit(exception=exc);return
                view.app.exit()
            async def keys():
                await asyncio.sleep(.12)
                pipe.send_text('\x1b[6~'*8+'\x1b[C'*6+'\r')
                await asyncio.sleep(.12)
                out.size=Size(rows=25,columns=40);view.app.invalidate()
                await asyncio.sleep(.12)
                screen=view.app.renderer.last_rendered_screen
                screens.extend(''.join(screen.data_buffer[y][x].char for x in range(40)).rstrip() for y in range(25))
                if cancel:pipe.send_text('\x1b')
                else:pipe.send_text('\t'*5+'\r')
            def start():view.app.create_background_task(flow());view.app.create_background_task(keys())
            await asyncio.wait_for(view.app.run_async(pre_run=start),5)
            return result[0],screens
    result,screen=asyncio.run(run())
    assert any('Sen' in line and 'Min' in line for line in screen), screen
    assert any('50' in line for line in screen),screen
    if cancel:assert result is None
    else:assert result[0]==START and result[1][1]=={1} and result[1][7]=={50}
