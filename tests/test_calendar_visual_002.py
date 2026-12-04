from datetime import timedelta
import asyncio
from types import SimpleNamespace

import pytest
from prompt_toolkit.utils import get_cwidth
from app.ui.admin_schedule_layout import (week_table, day_table, schedule_metric_card,
    schedule_table_widths, schedule_status_style, menu_label, WEEK_COLUMNS, DAY_COLUMNS)
from test_routine_publish_004 import ui004, DAY
from test_schedule_calendar_003 import report, daily, assignment
from app.services.routine_schedule_service import DAYS


def test_week_metrics_and_keys(ui004):
    r = report(assign=[assignment(), assignment(status='DIBATALKAN')])
    rows, metrics = week_table(r, ui004.ScheduleCalendarController.day_status, DAYS)
    assert list(rows) == list(r.days)
    assert rows[DAY][1]['shifts'] == 'Sore'
    assert rows[DAY][1]['status'] == 'Belum lengkap'
    assert rows[r.days[0]][0] == 1
    assert rows[r.days[-1]][0] == 7
    assert metrics[0][1] == metrics[1][1] == 1
    assert metrics[2][1] == sum(d >= r.observed_at.date() and d != DAY for d in r.days)
    assert menu_label('date','Lompat ke tanggal tertentu',7)[0] == '08   '


def test_closed_shift_excluded_from_metrics_but_not_detail(ui004):
    r=report(rows=[daily(2,'DITUTUP')],assign=[])
    rows, metrics=week_table(r,ui004.ScheduleCalendarController.day_status,DAYS)
    assert rows[DAY][1]['status']=='Shift ditutup'
    assert metrics[1][1]==0
    drows,dmetrics=day_table(r.on(DAY))
    assert drows[('shift',4)][1]['status']=='Ditutup'
    assert dmetrics[0][1]==0


def test_day_assignment_counts_and_index():
    r=report(rows=[daily(3)],assign=[assignment(role='LOKET'),assignment(role='DOKTER'),assignment(role='POLI',status='DIBATALKAN')])
    rows, metrics=day_table(r.on(DAY))
    assert rows[('shift',4)][1]==dict(shift='Shift 03 — Sore',hours='17:30–21:00',loket='1',poli='0',dokter='1',status='Belum lengkap')
    r_full=report(rows=[daily(3)],assign=[assignment(role='LOKET'),assignment(role='POLI'),assignment(role='DOKTER')])
    rows_full, _=day_table(r_full.on(DAY))
    assert rows_full[('shift',4)][1]['status']=='Terjadwal'
    assert [m[1] for m in metrics]==[1,1,0,1]


@pytest.mark.parametrize('width',[38,78,84])
def test_metric_card_width(width):
    metrics=[('Hari terjadwal',4,'class:number'),('Shift terjadwal',8,'class:number'),('Belum terjadwal',1,'class:warning')]
    rows=schedule_metric_card('23/11/2026 – 29/11/2026',metrics,[],width)
    assert all(sum(get_cwidth(t) for _,t in row)==width for row in rows)
    assert any('8' in ''.join(t for _,t in r) for r in rows)
    assert len(rows)<=12


def test_table_width_and_status_tone():
    spec=[('a','Hari',8),('status','Status',12)]
    widths=schedule_table_widths(spec,84,2)
    assert sum(n for _,_,n in widths)+3*len(widths)+4+2==84
    assert schedule_table_widths([],38,2)==[]
    assert schedule_status_style('Terjadwal')=='class:success'
    assert schedule_status_style('Belum terjadwal')=='class:warning'
    assert schedule_status_style('Belum lengkap')=='class:warning'
    assert schedule_status_style('Lewat · terjadwal')=='class:muted'


def test_calendar_pages_use_real_table_data(ui004):
    pages=[];actions=iter([DAY,'back','back'])
    class View:
        async def menu(self,p):
            pages.append(p);return next(actions)
    class Parent:
        view=View()
        async def call(self,fn,*args,**kw):return report()
    asyncio.run(ui004.ScheduleCalendarController(Parent()).choose(DAY))
    assert pages[0].table_columns==WEEK_COLUMNS
    assert len(pages[0].table_rows)==7
    assert pages[1].table_columns==DAY_COLUMNS
    assert ('shift',4) in pages[1].table_rows
    assert 'append' in dict(pages[1].choices)


def test_installed_workspace_calendar_renderer():
    # Full AdminWorkspace is not part of the isolated patch regression baseline.
    # On the user's complete repository this must run (not skip).
    ws=pytest.importorskip('app.ui.admin_workspace')
    from prompt_toolkit.output import DummyOutput
    from prompt_toolkit.input import DummyInput
    from prompt_toolkit.data_structures import Size
    from app.ui.admin_schedule_layout import schedule_page
    class Out(DummyOutput):
        def __init__(self,cols):self.cols=cols
        def get_size(self):return Size(rows=40,columns=self.cols)
    for cols in (40,80,200):
        view=ws.AdminWorkspace('Admin uji',input=DummyInput(),output=Out(cols),motion_enabled=False)
        r=report();rows,metrics=week_table(r,lambda r,d:'Terjadwal' if r.on(d) else 'Belum terjadwal',DAYS)
        view.page=schedule_page('JADWAL PELAYANAN',cards=[('MINGGU',[])],card_metrics={0:metrics},table_columns=WEEK_COLUMNS,table_rows=rows,choices=[(d,str(d)) for d in r.days]+[('date','Lompat ke tanggal tertentu'),('back','Kembali')])
        view.index=3
        rendered,cursor=view._rows()
        text=[''.join(t for _,t in row) for row in rendered]
        assert '❯' in text[cursor] and '04' in text[cursor]
        assert any('08' in line and 'Lompat' in line for line in text)
        assert any('Sore' in line for line in text)
        assert all(get_cwidth(line)<=cols for line in text)
