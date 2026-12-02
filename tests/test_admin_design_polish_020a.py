"""Visual regression: terminal cell geometry, real key navigation, existing data."""
import asyncio
from threading import Thread, Event
import time
import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.utils import get_cwidth
from app.ui.admin_workspace import AdminWorkspace, Page
from app.ui.admin_components import make_card, table_columns, wrap_cells
from app.ui.admin_controller import AdminController
from app.ui.admin_monitor import dashboard_page, loket_page
from app.ui.admin_preview import PreviewService
from app.session import UserSession
from test_loket_workspace_009 import ScreenOutput, snapshot
from test_admin_workspace_019 import View

SESSION=UserSession(1,'demo','Admin','ADMIN')

def render(page,cols,selected=0):
    with create_pipe_input() as pipe:
        v=AdminWorkspace('Admin',input=pipe,output=ScreenOutput(40,cols),motion_enabled=False)
        v.page=page;v.index=selected
        rows,cursor=v._rows()
        assert all(sum(get_cwidth(t) for _,t in row)<=cols for row in rows)
        return [''.join(t for _,t in row) for row in rows],cursor

@pytest.mark.parametrize('cols',[60,80,100,140])
def test_dashboard_grid_responsive(cols):
    page=dashboard_page(PreviewService().monitoring_snapshot(SESSION,'dashboard'))
    lines,_=render(page,cols)
    assert any('PETUGAS' in l and 'PELAYANAN HARI INI' in l for l in lines)==(cols>=80)
    assert any('MENUNGGU LOKET' in l and 'MENUNGGU POLI' in l for l in lines)==(cols>=80)
    assert any('akun aktif' in l for l in lines)
    for line in lines:
        if '┌' in line or '└' in line:assert line.count('┌')==line.count('┐') and line.count('└')==line.count('┘')

def test_grid_equal_height_and_idle():
    page=loket_page(PreviewService().monitoring_snapshot(SESSION,'loket'),0)
    lines,_=render(page,100)
    assert any('Loket 1' in l and 'Loket 2' in l for l in lines)
    assert any('└' in l and l.count('└')==2 for l in lines)
    assert any('BELUM SIAP' in l for l in lines)
    assert 'Tidak ada penugasan pada shift' in '\n'.join(lines)

def test_menu_number_alignment_and_safe_confirm_order():
    p=Page('Menu',choices=[('a','01  Kelola Loket'),('b','Kelola Ruang Pemeriksaan'),('back','Kembali')])
    lines,cursor=render(p,100,1)
    a=next(l for l in lines if 'Kelola Loket' in l);b=next(l for l in lines if 'Kelola Ruang' in l)
    assert a.index('01')==b.index('02') and a.index('Kelola')==b.index('Kelola')
    assert '❯ 02' in lines[cursor]
    assert any('─' in l for l in lines)
    p=Page('Konfirmasi',choices=[('back','Kembali'),('confirm','Ya, simpan')])
    lines,cursor=render(p,80);assert '❯' in lines[cursor] and 'Kembali' in lines[cursor]

@pytest.mark.parametrize('cols',[38,60,80,100])
def test_table_keeps_status_and_alignment(cols):
    s=PreviewService();s.rows['users'][1]['full_name']='Nama Petugas Sangat Panjang 測試'
    s.rows['users'][1]['is_active']=False
    v=View(['back']);asyncio.run(AdminController(SESSION,v,s).records('users'))
    p=v.pages[0];lines,cursor=render(p,cols,1)
    assert 'Nonaktif' in '\n'.join(lines)
    assert '❯' in lines[cursor]
    if cols>=60:
        head=next(l for l in lines if 'Nama petugas' in l and 'Status' in l)
        row=next(l for l in lines if 'Nonaktif' in l)
        assert head.index('Status')==row.index('Nonaktif') or get_cwidth(head[:head.index('Status')])==get_cwidth(row[:row.index('Nonaktif')])
    assert p.table_rows[1][1]['full_name'].endswith('測試')

def test_card_info_align_and_animation_geometry():
    rows=make_card('INFORMASI',['Nama: Nama panjang sekali','Role: LOKET','Status: Aktif'],40,kind='info')
    lines=[''.join(t for _,t in row) for row in rows]
    assert lines[3].index(':')==lines[4].index(':')==lines[5].index(':')
    assert {get_cwidth(l) for l in lines}=={40}
    assert wrap_cells('·  ✓  ·',15)==['·  ✓  ·']
    frames=[make_card('Loket',['011 · REGULER · DIPANGGIL'],40,kind='status',changed=True,phase=p,number_reveal='011') for p in (0,.5,1)]
    assert frames[0]!=frames[1]!=frames[2]
    for frame in frames:
        assert '011' in ''.join(t for row in frame for _,t in row)
        assert all(sum(get_cwidth(t) for _,t in row)==40 for row in frame)

@pytest.mark.parametrize('key,expected',[('\x1b[C','next'),('\x1b[D','prev')])
def test_real_keyboard_page_arrows(key,expected):
    out=ScreenOutput(24,80);ready=Event();result=[]
    with create_pipe_input() as pipe:
        v=AdminWorkspace('Admin',input=pipe,output=out,motion_enabled=False)
        def render_frame(_):
            if 'Halaman berikutnya' in snapshot(v,out.size):ready.set()
        v.app.after_render+=render_frame
        async def controller():result.append(await v.menu(Page('Daftar',choices=[('prev','Halaman sebelumnya'),('next','Halaman berikutnya'),('back','Kembali')])))
        def send():
            if ready.wait(2):pipe.send_text(key)
            time.sleep(.3)
            if v.app.is_running:v.app.loop.call_soon_threadsafe(v.app.exit)
        t=Thread(target=send,daemon=True);t.start();v.run(controller);t.join(3)
    assert result==[expected]
