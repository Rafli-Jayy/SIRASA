"""Dashboard-015: preview read-only, rasio yang sama, layout dan frame renderer."""
from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime, date, timezone, timedelta
import asyncio

import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.utils import get_cwidth

from app.services import loket_service as service
from app.repositories import loket_repo as repo
from app.ui import menu_loket as ui
from app.ui.animations import Motion
from app.ui.loket_workspace import info_rows, queue_idle_state, dashboard_signature, Workspace
from app.ui.motion_preview import preview_page
from workspace_fakes import SESSION, ACTIVE, info, current, View
from test_loket_motion_011 import Clock
from test_loket_repo import FakeConnection
from test_loket_workspace_009 import ScreenOutput, snapshot


def row(n, cat, cycles=0):
    return dict(queue_id=n, daily_number=n, category=cat, call_cycles=cycles)


def fixture_rows():
    # FIFO order in each category deliberately differs from numeric order.
    return [row(14,'REGULER'),row(10,'REGULER'),row(12,'REGULER'),
            row(13,'PRIORITAS'),row(11,'PRIORITAS'),row(15,'PRIORITAS')]


@pytest.mark.parametrize('streak,expected',[(0,[13,11,14]),(1,[13,14,11]),(2,[14,13,11])])
def test_project_matches_call_policy(monkeypatch,streak,expected):
    rows=fixture_rows(); original=[dict(r) for r in rows]
    preview,blocked=service.project_waiting(rows,streak)
    assert not blocked and [r['daily_number'] for r in preview]==expected
    assert rows==original
    # Compare real selection helper, with an in-memory repo ordered by queue_order.
    pending=list(rows)
    monkeypatch.setattr(repo,'next_waiting',lambda conn,ident,cat,day:next((r for r in pending if r['category']==cat),None))
    for predicted in preview:
        chosen=service._pilih_nomor_menunggu(None,1,streak,date(2026,11,20))
        assert chosen==predicted
        pending.remove(chosen)
        streak=service._hitung_jatah_prioritas(chosen,streak)


def test_fallback_and_blocked_head():
    regular=[row(4,'REGULER'),row(2,'REGULER')]
    result,blocked=service.project_waiting(regular,0)
    assert result==regular and not blocked
    result,blocked=service.project_waiting([row(6,'PRIORITAS',3),*regular],0)
    assert not result and blocked
    assert service.project_waiting([],2)==([],False)


def test_readonly_snapshot_and_sql():
    conn=FakeConnection([])
    repo.readonly_snapshot(conn)
    assert 'REPEATABLE READ, READ ONLY' in conn.cur.queries[0][0]
    # Cursor description is unused for empty candidates.
    class C(FakeConnection):
        def __init__(self):
            super().__init__([])
            self.cur.fetchone=lambda: (1,1)
    conn=C(); assert repo.waiting_preview(conn,date(2026,11,20))==(1,[])
    assert len(conn.cur.queries)==3
    for sql,args in conn.cur.queries[1:]:
        assert 'ORDER BY qe.queue_order,qe.id LIMIT %s' in sql
        assert 'FOR UPDATE' not in sql and 't.service_date=%s' in sql
        assert args in ((1,'REGULER',date(2026,11,20),3),(1,'PRIORITAS',date(2026,11,20),3))
    conn=FakeConnection([(4,1,2)])
    assert repo.attendance_totals(conn,9)==dict(success=4,active=1,failed=2)
    assert conn.cur.queries[0][1]==(9,)
    assert 'staff_attendance_id=%s' in conn.cur.queries[0][0]


def mock_reads(monkeypatch):
    monkeypatch.setattr(service,'load_settings',lambda:None)
    monkeypatch.setattr(service,'open_connection',lambda _:nullcontext(object()))
    monkeypatch.setattr(repo,'readonly_snapshot',lambda *_:None)
    monkeypatch.setattr(repo,'account_status',lambda *_:('LOKET',True))
    data=dict(vars(ACTIVE),user_active=True,user_role='LOKET',checked_out_at=None,work_date=date(2026,11,20))
    monkeypatch.setattr(repo,'read_duty',lambda *_:data)
    monkeypatch.setattr(repo,'queue_summary',lambda *_:dict(REGULER=3,PRIORITAS=3))
    monkeypatch.setattr(repo,'current_entry',lambda *_:current(number=9))
    monkeypatch.setattr(repo,'last_attempt',lambda *_:1)
    monkeypatch.setattr(service.voice.voice_config_repo,'available',lambda *_:False)
    monkeypatch.setattr(service.voice.tts_repo,'latest_call_voice',lambda *_:dict(call_id=1,tts_id=2,state='DIPUTAR'))
    monkeypatch.setattr(repo,'waiting_preview',lambda *_:(1,fixture_rows()))
    monkeypatch.setattr(repo,'monitoring_totals',lambda *_:dict(suspended=1,total_issued=9,last_number=15))
    monkeypatch.setattr(repo,'attendance_totals',lambda conn,ident:dict(success=ident,active=0,failed=0))
    for name in ('lock_duty','lock_attendance','queue_control_for_update','advance_call','log_action','issue_ticket'):
        monkeypatch.setattr(repo,name,lambda *_, n=name:pytest.fail(n))


def test_service_read_only_and_attendance_scope(monkeypatch):
    mock_reads(monkeypatch)
    result=service.dashboard_status(SESSION,4)
    assert result['current']['daily_number']==9 and result['current']['attempt']==1
    assert [x['daily_number'] for x in result['upcoming']]==[13,14,11]
    duty,totals=service.duty_details(SESSION,4)
    assert duty.attendance_id==9 and totals['success']==9
    with pytest.raises(ui.AccessDenied):
        service.dashboard_status(replace(SESSION,role='ADMIN'),4)


def page(number=9, upcoming=None):
    return ui.dashboard_page(info(duty=ACTIVE,current=current(number=number),waiting_reguler=3,waiting_prioritas=3,
                                  upcoming=fixture_rows()[:3] if upcoming is None else upcoming))


@pytest.mark.parametrize('width',[90,72,60,30,8])
def test_dashboard_layout_width_and_moved_duty(width):
    p=page(); rows=info_rows(p.lines,width,tall=width>=68)
    text=[''.join(t for _,t in r) for r in rows]
    assert all(get_cwidth(r)<=width for r in text)
    assert 'INFORMASI PENUGASAN' not in '\n'.join(text)
    if width>=72:
        assert any('NOMOR AKTIF' in r and 'ANTREAN SELANJUTNYA' in r for r in text)
    assert [c.value for c in p.choices]==['calls','tickets','shift','logout']


@pytest.mark.parametrize('waiting,kind',[(0,'empty'),(2,'ready')])
def test_idle_both_conditions(waiting,kind):
    clock=Clock(); motion=Motion(clock=clock)
    p=ui.queue_page(info(waiting_reguler=waiting))
    assert queue_idle_state(p.lines)==kind
    start=info_rows(p.lines,80,motion=motion)
    k1=motion.frame_key('menu',empty=not waiting,ready=bool(waiting))
    clock.now=.6
    end=info_rows(p.lines,80,motion=motion)
    assert start!=end and len(start)==len(end)
    assert k1!=motion.frame_key('menu',empty=not waiting,ready=bool(waiting))
    assert queue_idle_state(page().lines)==''
    assert queue_idle_state([('','Belum ada pasien aktif')])==''


def test_shift_time_and_statistics():
    zone=timezone(timedelta(hours=7)); now=datetime(2026,11,20,10,0,tzinfo=zone)
    d=replace(ACTIVE,work_date=date(2026,11,20),observed_at=now,checked_in_at=now-timedelta(hours=1))
    lines=ui.shift_lines(SESSION,d,dict(success=3,active=1,failed=1))
    text=' '.join(t for _,t in lines)
    assert '50% waktu shift berlalu' in text and 'Sisa shift: 2 jam 0 menit' in text
    assert 'Durasi sejak check-in: 1 jam 0 menit' in text
    assert '3/4 (75%)' in text
    assert 'INFORMASI PENUGASAN' in text
    for width in (90,60,30,8):
        assert all(get_cwidth(''.join(t for _,t in r))<=width for r in info_rows(lines,width))


def test_dashboard_poll_render_and_selection():
    out=ScreenOutput(34,100); screens=[]; result=[]; loads=[]
    with create_pipe_input() as pipe:
        v=Workspace('PREVIEW',input=pipe,output=out,interval=.35)
        v.app.after_render+=lambda _:screens.append(snapshot(v,out.size))
        async def flow():
            def load():
                loads.append(1); return page(11,[row(10,'REGULER')])
            async def send():
                await asyncio.sleep(1.15); pipe.send_text('\r')
            v.app.create_background_task(send())
            result.append(await asyncio.wait_for(v.menu(page(),load),2))
        v.run(flow)
    assert result[0][0]=='calls' and 1<=len(loads)<=4
    frames=[s for s in screens if 'ANTREAN SELANJUTNYA' in s]
    assert any('009' in s for s in frames) and any('011' in s for s in frames)
    assert len({s.count('█') for s in frames})>=3
    assert all('PROSES SISTEM' not in s for s in frames)
    assert out.entered==out.exited==1


@pytest.mark.parametrize('kind,mark',[('ready','›'),('empty','●')])
def test_idle_renderer_moves_without_polling(kind,mark):
    out=ScreenOutput(34,100); screens=[]
    with create_pipe_input() as pipe:
        v=Workspace('PREVIEW',input=pipe,output=out,interval=99)
        v.app.after_render+=lambda _:screens.append(snapshot(v,out.size))
        async def flow():
            p=preview_page(kind); p.choices=[ui.Choice('Kembali','back')]
            async def send():
                await asyncio.sleep(.85); pipe.send_text('\r')
            v.app.create_background_task(send())
            assert (await asyncio.wait_for(v.menu(p),2))[0]=='back'
        v.run(flow)
    # Only marker line inside the active number card, not header/footer.
    frames={r.strip() for s in screens if 'NOMOR AKTIF DI LOKET INI' in s
            for r in s.splitlines() if '│' in r and mark in r and '·' in r}
    assert len(frames)>=2
