"""Viewport, geometry and keyboard regression tests for 021B."""
import asyncio
from threading import Thread, Event
import time
from copy import deepcopy
import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.utils import get_cwidth
from app.ui.admin_controller import AdminController
from app.ui.admin_preview import PreviewService
from app.ui.admin_workspace import AdminWorkspace, Page
from app.ui.admin_components import compact_metric_card, calendar_card
from app.ui.admin_monitor import HISTORY_LABELS, MonitoringController
from app.ui.admin_scheduling_01d2 import SchedulingController
from test_admin_workspace_019 import SESSION, View
from test_loket_workspace_009 import ScreenOutput, snapshot

# Use the actual scheduling controller instead of the removed legacy group.
def runtime_page(kind, service=None):
    service = service or PreviewService()
    if kind == 'history':
        return AdminController(SESSION,View(),service).context_page(kind,'RIWAYAT & AKTIVITAS SISTEM',[*HISTORY_LABELS.items(),('back','Kembali')])
    view=View(['back'])
    asyncio.run(SchedulingController(AdminController(SESSION,view,service)).choose())
    return view.pages[0]

CHOICES={kind:runtime_page(kind).choices for kind in ('history','schedules')}
TITLES={kind:runtime_page(kind).title for kind in CHOICES}

def text(rows):return '\n'.join(''.join(t for _,t in r) for r in rows)

@pytest.mark.parametrize('kind',['history','schedules'])
@pytest.mark.parametrize('height,width',[(24,38),(24,60),(24,80),(24,100),(30,100),(40,140)])
def test_pinned_pages_fit_and_menu_remains(kind,height,width):
    s=PreviewService();before=deepcopy(s.rows)
    with create_pipe_input() as pipe:
        v=AdminWorkspace('Admin',input=pipe,output=ScreenOutput(height,width),motion_enabled=False)
        v.page=runtime_page(kind,s);v.mode='menu'
        pages=v._dashboard_pages(); budget=height-5-v._menu_height().preferred
        assert all(len(p)+(len(pages)>1)<=budget for p in pages)
        assert all(sum(get_cwidth(t) for _,t in r)<=width for p in pages for r in p)
        menu1=''.join(t for _,t in v._menu_text()); assert 'Kembali' in menu1
        menu_lines=menu1.splitlines()
        assert "❯" in menu_lines[v._cursor_position().y]
        v.index=len(v.page.choices)-1
        menu2=''.join(t for _,t in v._menu_text()); assert 'Kembali' in menu2
        assert '❯' in menu2 and len(menu2.splitlines())==len(menu1.splitlines())
        assert v._dashboard_pages()==pages
        assert s.rows==before
        for p in pages:
            flat=text(p)
            assert flat.count('┌')==flat.count('└')
            assert flat.count('┐')==flat.count('┘')
        if kind=='schedules':assert 'PILIH PEKERJAAN' in '\n'.join(map(text,pages))

@pytest.mark.parametrize('width',[36,58,76,98])
def test_compact_geometries(width):
    metrics=[('Total pendaftaran',100000,'class:number'),('Gagal',2,'class:error'),('Selesai',100,'class:success')]
    m=compact_metric_card('Statistik',metrics,[],width)
    c=calendar_card('Kesiapan',[f'{i:02d}/11: ✓ Sudah ada' for i in range(20,27)],width)
    for r in m+c:assert sum(get_cwidth(t) for _,t in r)==width
    assert text(c).count('✓')==8
    assert '100000' in text(m)

@pytest.mark.parametrize('kind',['history','schedules'])
def test_real_keyboard_pinned(kind):
    out=ScreenOutput(24,80); first=Event();last=Event();turned=Event();result=[];errors=[];frames=[]
    with create_pipe_input() as pipe:
        v=AdminWorkspace('Admin',input=pipe,output=out,motion_enabled=False)
        page=runtime_page(kind)
        def after(_):
            f=snapshot(v,out.size);frames.append(f)
            if v.mode=='menu' and 'Kembali' in f:
                if v.index==0 and v.dashboard_index==0:first.set()
                if v.index==len(page.choices)-1:last.set()
                if v.dashboard_index==1:turned.set()
        v.app.after_render+=after
        async def go():result.append(await v.menu(page))
        def send():
            try:
                assert first.wait(3)
                pipe.send_text('\x1b[A');assert last.wait(3)
                pipe.send_text('\x1b[6~')
                if len(v._dashboard_pages())>1:assert turned.wait(3)
                pipe.send_text('\r')
            except Exception as exc:errors.append(repr(exc))
            finally:
                time.sleep(.3)
                if v.app.is_running:v.app.loop.call_soon_threadsafe(v.app.exit)
        t=Thread(target=send,daemon=True);t.start();v.run(go);t.join(5)
        assert not errors and result==['back'],errors
        assert any('Kembali' in f and 'PgUp/PgDn' in f for f in frames)

@pytest.mark.parametrize('height',[24,30,40,50])
def test_capacity_uses_wrapped_rows(height):
    with create_pipe_input() as pipe:
        v=AdminWorkspace('Admin',input=pipe,output=ScreenOutput(height,80),motion_enabled=False)
        rows=[{'name':'Nama panjang sekali '* (1+i%4),'status':'Aktif'} for i in range(30)]
        def factory(start,stop,cap):
            chunk=rows[start:stop]
            return Page('Tabel',cards=[('DAFTAR DATA',['Halaman'])],compact=True,choices=[(i,'Rincian') for i in range(len(chunk))]+[('prev','Halaman sebelumnya'),('next','Halaman berikutnya'),('back','Kembali')],table_rows={i:(start+i+1,r) for i,r in enumerate(chunk)},table_columns=[('name','Nama',20,10,False),('status','Status',10,8,False)])
        cap=v.table_capacity(factory,len(rows)); assert 1<=cap<=12
        for start in range(0,len(rows),cap):
            v.page=v._table_variant(factory(start,min(len(rows),start+cap),cap),v.table_layout)
            assert len(v._rows()[0])<=height-5

@pytest.mark.parametrize('width',[38,60,80,100])
def test_actual_history_pages_short_terminal(width):
    with create_pipe_input() as pipe:
        v=AdminWorkspace('Admin',input=pipe,output=ScreenOutput(24,width),motion_enabled=False)
        class Capture(View):
            table_capacity=v.table_capacity
        s=PreviewService()
        for kind in HISTORY_LABELS:
            cv=Capture(['back'])
            asyncio.run(MonitoringController(AdminController(SESSION,cv,s)).history(kind))
            raw=cv.pages[0]
            v.page=v._table_variant(raw,v.table_layout);v.index=0
            assert len(v._rows()[0])<=19,kind
            assert raw.card_metrics
            if v.table_layout:assert 'stats' in dict(v.page.choices)
            assert 'Kembali' in text(v._rows()[0])


def test_table_stats_action_returns_to_original_record():
    class RecordingWorkspace(AdminWorkspace):
        async def menu(self,page,load=None):
            pages.append(page);return next(actions)
    pages=[];actions=iter(['stats','back',0])
    with create_pipe_input() as pipe:
        v=RecordingWorkspace('Admin',input=pipe,output=ScreenOutput(24,60),motion_enabled=False)
        v.table_layout=1
        p=Page('RIWAYAT',cards=[('RIWAYAT · hari ini',['Halaman 1/1','Statistik lengkap'])],card_metrics={0:[('Total',151,'class:number')]},choices=[(0,'Rincian'),('back','Kembali')],table_columns=[('name','Nama',20,10,False)],table_rows={0:(1,{'name':'Petugas'})})
        assert asyncio.run(v.table_menu(p))==0
        assert pages[1].card_metrics==p.card_metrics and pages[1].table_rows=={}
        assert pages[0].table_rows==pages[2].table_rows==p.table_rows
