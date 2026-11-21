"""MOTION-013: frame yang terlihat, nomor asli utuh, navigasi tanpa loading."""
import asyncio
from prompt_toolkit.input import create_pipe_input
from app.ui.animations import Motion, LOGO, CHECK, number_art, reveal
from app.ui.motion_preview import preview_page
from app.ui.loket_workspace import Workspace, MenuState, Page, Choice, info_rows
from test_loket_workspace_009 import ScreenOutput, snapshot
from test_loket_motion_011 import Clock


def test_glyph_preserves_original_number_and_fixed_height():
    for number in ('001','012','987','1000'):
        art = number_art(number)
        assert len(art) == 5 and len(set(map(len, art))) == 1
        assert reveal(art, 1) == art
        assert all(len(x)==len(y) for x,y in zip(reveal(art,.2),art))
    assert not number_art('—')


def test_ticket_and_call_reveal_and_checkmark():
    for kind in ('ticket','call','success'):
        page = preview_page(kind)
        c = Clock(); m = Motion(clock=c); m.announce(page.motion)
        def frame():
            return info_rows(page.lines, 80, tall=True, motion=m, effect=m.active_effect(), effect_slot=page.motion)
        start = frame(); c.now = .4; mid = frame(); c.now = 1.0; end = frame()
        assert start != mid != end
        assert len(start) == len(mid) == len(end)
        text='\n'.join(''.join(t for _,t in row) for row in start)
        assert ('012' if kind=='ticket' else '002') in text
        assert any(('✓' if kind == 'success' else '█') in t for row in end for _,t in row)


def test_preview_opening_and_call_render_real_frames():
    output=ScreenOutput(34,100); screens=[]; results=[]
    with create_pipe_input() as pipe:
        v=Workspace('PREVIEW',input=pipe,output=output,motion_enabled=True)
        v.app.after_render += lambda _: screens.append(snapshot(v,output.size))
        async def flow():
            page=preview_page('call'); page.choices=[Choice('Kembali','back')]
            async def send():
                await asyncio.sleep(.8); pipe.send_text('\r')
            v.app.create_background_task(send())
            results.append(await asyncio.wait_for(v.menu(page),2))
        v.run(flow)
    intro=[s for s in screens if 'SELAMAT DATANG' in s]
    calls=[s for s in screens if 'NOMOR AKTIF' in s]
    assert len({s.count('█') for s in intro})>=3
    assert len({s.count('█') for s in calls})>=2
    assert all('PROSES SISTEM' not in s for s in screens)
    assert results == [('back',None)] and output.entered == output.exited == 1


def test_navigation_does_not_replace_body_or_accept_double_enter():
    with create_pipe_input() as pipe:
        v=Workspace('X',input=pipe,output=ScreenOutput(),motion_enabled=False)
        async def flow():
            v.future=asyncio.get_running_loop().create_future()
            v.state=MenuState(Page('Dashboard',[('', 'Menu lama')],[Choice('Pilih','yes')]))
            v.mode='menu'; body=v.body
            v._finish(('yes',None)); v._finish(('wrong',None))
            assert v.body is body and v.future.result()==('yes',None)
            assert any('Menu lama' in t for _,t in v._menu_text())
            assert not v.processing
        asyncio.run(flow())


def test_live_pulse_and_idle_have_no_io():
    c=Clock(); m=Motion(clock=c)
    assert not m.live_pulse()
    m.synced(); assert m.live_pulse()
    first=m.idle_mark(); c.now=.8
    assert m.idle_mark()!=first and not m.live_pulse()
