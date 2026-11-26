"""Visual acceptance slices; no database or live user data."""
import asyncio
import sys
from datetime import timedelta
from types import ModuleType, SimpleNamespace
import pytest
from prompt_toolkit.data_structures import Size
from prompt_toolkit.utils import get_cwidth
from app.ui.admin_schedule_layout import menu_label, schedule_page
from app.ui.admin_weekly_grid import WeeklyDraft, grid_fragments, weekly_grid
from test_weekly_grid_002b import MASTERS, START
from test_routine_publish_004 import db, ui004, f, DAY, ADMIN


def test_numbering_single_owner():
    count = 0
    rendered=[]
    for key,label in [('current','01 Sisa Minggu Ini'),('next_period','02 Minggu Depan'),('both','03 Minggu Ini & Minggu Depan'),('special','04 Tanggal Tertentu')]:
        prefix, text, count = menu_label(key,label,count)
        rendered.append(prefix+text)
    assert rendered == ['01   Sisa Minggu Ini','02   Minggu Depan','03   Minggu Ini & Minggu Depan','04   Tanggal Tertentu']


def test_checkboxes_not_numbered():
    for key,label in [(1,'[ ] Pagi'),('weekly','[x] Gunakan juga sebagai pengaturan mingguan'),(DAY,'[ ] Kamis')]:
        assert menu_label(key,label,0) == ('',label,0)
    assert menu_label('done','Susun jadwal pelayanan',0) == ('01   ','Susun jadwal pelayanan',1)
    assert menu_label('prev','Minggu sebelumnya',7)[2] == 7
    assert menu_label('back','Kembali',7)[2] == 7


def test_schedule_page_opt_in(ui004):
    page=schedule_page('TEST',choices=[('back','Kembali')])
    assert page.schedule_compact is True


def test_review_summary_compact_and_full_details_available(ui004,db):
    days=tuple(DAY+timedelta(days=i) for i in range(7))
    plan=f.preview(ADMIN,f.Request(days,tuple((d,(1,4)) for d in days)))
    summary=ui004.proposal_summary(plan)
    assert len(summary)==len(plan.days)+sum(len(d.shifts) for d in plan.days)
    assert any('tidak terisi' in r for r in summary)
    assert max(map(len,summary))<84
    detail=[line for d in plan.days for line in ui004.detail_lines(d,dict(plan.names))]
    for d in plan.days:
        for s in d.shifts:
            for fac in s.facilities:
                if fac.user_id is None:
                    assert any(fac.name in r and fac.reason in r for r in detail)


@pytest.mark.parametrize('columns,rows',[(40,25),(80,40),(200,55)])
def test_real_grid_render_height_and_keyboard(monkeypatch,columns,rows):
    from prompt_toolkit.application import Application
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput
    from prompt_toolkit.layout import Layout,DynamicContainer,Window
    from prompt_toolkit.key_binding import KeyBindings
    ws=ModuleType('app.ui.admin_workspace')
    ws.Page=lambda title,**kw:SimpleNamespace(title=title,**kw)
    monkeypatch.setitem(sys.modules,'app.ui.admin_workspace',ws)
    class Output(DummyOutput):
        def get_size(self):return Size(rows=rows,columns=columns)
    async def run():
        with create_pipe_input() as pipe:
            view=SimpleNamespace(body=Window(),motion=SimpleNamespace(announce=lambda _:None))
            kb=KeyBindings()
            @kb.add('tab')
            def tab(e):e.app.layout.focus_next()
            @kb.add('escape',eager=True)
            def esc(e):view.finish(None)
            view.app=Application(layout=Layout(DynamicContainer(lambda:view.body)),key_bindings=kb,input=pipe,output=Output(),full_screen=True)
            def finish(v):
                if not view.future.done():view.future.set_result(v)
            view.finish=finish
            result=[];screens=[]
            async def flow():
                try:result.append(await weekly_grid(view,masters=MASTERS,selection={},batch={4},effective=START,earliest=START,breadcrumb='Test'))
                except Exception as e:view.app.exit(exception=e);return
                view.app.exit()
            async def keys():
                await asyncio.sleep(.12)
                screen=view.app.renderer.last_rendered_screen
                assert screen is not None
                lines=[''.join(screen.data_buffer[y][x].char for x in range(columns)).rstrip() for y in range(rows)]
                screens.extend(lines)
                pipe.send_text('\r\t\t\t\t\t\r')
            def start():view.app.create_background_task(flow());view.app.create_background_task(keys())
            await asyncio.wait_for(view.app.run_async(pre_run=start),4)
            return result[0],screens
    result,screen=asyncio.run(run())
    assert result[1][1]=={4}
    assert any('Sen' in line and 'Min' in line for line in screen)
    if rows>=40:
        border=[i for i,line in enumerate(screen) if '└' in line and '┘' in line]
        assert border and border[-1]<rows-4, screen
        assert any('Gunakan pengaturan mingguan' in line for line in screen)


def test_period_next_is_numbered_action_not_calendar_navigation(ui004,monkeypatch):
    from app.services import routine_policy_service as policy
    actions=iter(['period_next','back']);seen=[]
    class View:
        async def menu(self,p):
            seen.append(p)
            return next(actions)
    class Parent:
        view=View()
        async def call(self,fn,*a):
            if fn is policy.snapshot:return {'today':DAY}
            assert fn is f.dates and a==('next',None)
            return (DAY+timedelta(days=7),)
    async def work(self,request,**kw):assert request.days==(DAY+timedelta(days=7),)
    monkeypatch.setattr(ui004.ScheduleFlowController,'work',work)
    asyncio.run(ui004.ScheduleFlowController(Parent()).choose())
    count=0; prefixes=[]
    for key,label in seen[0].choices[:4]:
        prefix,_,count=menu_label(key,label,count);prefixes.append(prefix.strip())
    assert prefixes==['01','02','03','04']
