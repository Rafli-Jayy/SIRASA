"""Geometry regressions: measured terminal cells, not visual substring alone."""
import asyncio
import pytest
from prompt_toolkit.utils import get_cwidth
from prompt_toolkit.input import create_pipe_input
from app.ui.admin_components import make_card, metric_card
from app.ui.admin_workspace import Page, AdminWorkspace
from app.ui.admin_controller import AdminController
from app.ui.admin_monitor import HISTORY_COLUMNS, MonitoringController, loket_page, dashboard_page, attendance_page, poli_page, room_page
from app.ui.admin_preview import PreviewService
from test_admin_workspace_019 import View, SESSION
from test_loket_workspace_009 import ScreenOutput
from test_admin_design_polish_020a import render


def positions(line, chars):
    return [get_cwidth(line[:i]) for i,c in enumerate(line) if c in chars]


def assert_grid(lines,table_only=False):
    top=next(i for i,l in enumerate(lines) if '┬' in l and (not table_only or '┌' in l))
    bottom=next(i for i,l in enumerate(lines[top+1:],top+1) if '┴' in l)
    target=positions(lines[top],'┌┬┐├┤')
    for l in lines[top+1:bottom]:
        assert positions(l,'│├┼┤')==target, l
    assert positions(lines[bottom],'└┴┘')==target


@pytest.mark.parametrize('kind',list(HISTORY_COLUMNS))
def test_all_five_history_tables(kind):
    service=PreviewService(); view=View(['back']);ctrl=AdminController(SESSION,view,service)
    asyncio.run(MonitoringController(ctrl).history(kind))
    page=view.pages[0]
    assert page.table_columns==HISTORY_COLUMNS[kind]
    assert len(page.table_columns)>1
    for cols in (60,80,100,140):
        lines,cursor=render(page,cols)
        assert_grid(lines,table_only=True)
        assert '❯' in lines[cursor]
    if kind=='attendance':
        lines,_=render(page,100,5)
        assert 'Arif Pratama' in '\n'.join(lines)
        assert '—' in '\n'.join(lines)


@pytest.mark.parametrize('kind',['users','clinics','rooms','counters','shifts','weekly','daily'])
def test_master_table_geometry_or_schedule_routing_boundary(kind):
    service=PreviewService()
    view=View(['back'])
    controller=AdminController(SESSION,view,service)
    if kind in ('shifts','weekly','daily'):
        from app.services.admin_service import AdminValidationError
        with pytest.raises(AdminValidationError):
            asyncio.run(controller.records(kind))
        assert not view.pages
        return
    asyncio.run(controller.records(kind))
    page=view.pages[0]
    for cols in (60,80,100,140):
        lines,_=render(page,cols)
        assert_grid(lines)


def test_table_numbers_unicode_and_focus_do_not_move_borders():
    p=Page('Data',choices=[(0,'a'),(1,'b'),('back','Kembali')],table_columns=[('name','Nama',22,8,False),('state','Status',10,6,False)],table_rows={0:(99,{'name':'Nama sangat panjang 測試 Nama lagi','state':'Aktif'}),1:(100,{'name':'A','state':'Nonaktif'})})
    a,_=render(p,60,0);b,cursor=render(p,60,1)
    assert_grid(a);assert_grid(b)
    assert positions(a[next(i for i,l in enumerate(a) if '┬' in l)],'┌┬┐')==positions(b[next(i for i,l in enumerate(b) if '┬' in l)],'┌┬┐')
    assert '100' in b[cursor] and '❯' in b[cursor]


@pytest.mark.parametrize('width',[38,60,76,99])
def test_metric_delta_keeps_geometry(width):
    args=('ANTREAN LOKET',[('REGULER',7,'class:number'),('PRIORITAS',2,'class:warning'),('Ditangguhkan',2,'class:muted')],[],width)
    frames=[metric_card(*args,deltas={'REGULER':1},phase=p) for p in (0,.5,1)]
    plain=metric_card(*args)
    for frame in [plain,*frames]:
        assert len(frame)==len(plain)
        assert all(sum(get_cwidth(t) for _,t in row)==width for row in frame)
    assert '+1' in ''.join(t for row in frames[0] for _,t in row)
    if width>=60:assert frames[0]!=frames[1]!=frames[2]


def test_menu_action_label_origin_and_confirmation_order():
    p=Page('Menu',choices=[('prev','Halaman sebelumnya'),('a','Kelola Loket'),('back','Kembali')])
    lines,_=render(p,100,2)
    offsets=[next(l.index(s) for l in lines if s in l) for s in ('Halaman sebelumnya','Kelola Loket','Kembali')]
    assert len(set(offsets))==1


def test_long_label_continuation_and_colon():
    lines=[''.join(t for _,t in row) for row in make_card('INFO',['Nama: Nama sangat panjang sekali','Lokasi penugasan sangat panjang: Loket 1','Status: Aktif'],38,kind='info')]
    assert len(set(l.index(':') for l in lines if ':' in l))==1
    assert all(get_cwidth(l)==38 for l in lines)


def test_loket_next_alignment_and_pagination_after_cards():
    page=loket_page(PreviewService().monitoring_snapshot(SESSION,'loket'),0)
    lines,_=render(page,100)
    items=[l for l in lines if any(f'{i}. ' in l for i in (1,2,3)) and '│' in l]
    assert len(items)==3
    assert len(set(l.index('·') for l in items))==1
    assert next(i for i,l in enumerate(lines) if 'Halaman 1/1' in l)>next(i for i,l in enumerate(lines) if 'Loket 2' in l)
    # The metric card has an inner divided band (not a divided outer border).
    start=next(i for i,l in enumerate(lines) if '┬' in l)
    end=next(i for i,l in enumerate(lines[start+1:],start+1) if '┴' in l)
    target=positions(lines[start],'├┬┤')
    assert len(target)==4
    for line in lines[start+1:end]:
        assert positions(line,'│')==target
    assert positions(lines[end],'├┴┤')==target


@pytest.mark.parametrize('cols',[38,60,81,100,140])
def test_all_monitor_pages_fit(cols):
    svc=PreviewService()
    for kind,build in [('dashboard',dashboard_page),('loket',lambda d:loket_page(d,0)),('poli',lambda d:poli_page(d,0)),('poli',lambda d:room_page(d,1,0)),('attendance',lambda d:attendance_page(d,0))]:
        p=build(svc.monitoring_snapshot(SESSION,kind));render(p,cols)
