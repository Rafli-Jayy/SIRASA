"""Rendered-screen regressions: the pinned menu must not hug the footer."""
from threading import Thread, Event
import pytest
from prompt_toolkit.input import create_pipe_input
from app.ui.admin_workspace import AdminWorkspace
from app.ui.admin_controller import AdminController
from app.ui.admin_preview import PreviewService
from test_admin_workspace_019 import SESSION
from test_loket_workspace_009 import ScreenOutput, snapshot
from test_admin_compact_021b import CHOICES, TITLES


@pytest.mark.parametrize('kind', ['history', 'schedules'])
@pytest.mark.parametrize('height,width', [(24,80),(30,100),(46,130),(60,140)])
def test_pinned_menu_follows_content(kind,height,width):
    out=ScreenOutput(height,width)
    ready=Event(); moved=Event(); turned=Event(); results=[]; errors=[]; frames={}
    with create_pipe_input() as pipe:
        v=AdminWorkspace('Admin',input=pipe,output=out,motion_enabled=False)
        page=AdminController(SESSION,v,PreviewService()).context_page(kind,TITLES[kind],CHOICES[kind])
        def after(_):
            if v.mode!='menu':return
            frame=snapshot(v,out.size).splitlines()
            if not any('Kembali' in line for line in frame):return
            if v.dashboard_index==1:frames['turned']=frame;turned.set()
            elif v.index==1:frames['moved']=frame;moved.set()
            elif v.index==0:
                frames['first']=frame
                frames['height']=max(map(len,v._dashboard_pages()))+int(len(v._dashboard_pages())>1)
                frames['pages']=len(v._dashboard_pages());ready.set()
        v.app.after_render+=after
        async def go():results.append(await v.menu(page))
        def send():
            try:
                assert ready.wait(3)
                pipe.send_text('\x1b[B');assert moved.wait(3)
                if frames['pages']>1:
                    pipe.send_text('\x1b[6~');assert turned.wait(3)
                pipe.send_text('\x1b')
            except Exception as exc:errors.append(repr(exc))
            finally:
                if v.app.is_running:
                    # Escape may require key parser timeout; Ctrl-C is a safe exit.
                    pipe.send_text('\x03')
        t=Thread(target=send,daemon=True);t.start();v.run(go);t.join(5)
    assert not errors,errors
    def menu_y(frame):
        return next(i for i,line in enumerate(frame) if '01' in line and CHOICES[kind][0][1] in line)
    first=frames['first']; y=menu_y(first)
    assert y==4+frames['height'], '\n'.join(first)
    assert menu_y(frames['moved'])==y
    if 'turned' in frames:assert menu_y(frames['turned'])==y
    assert 'PgUp/PgDn' in first[-1]
    if height>=46:
        assert frames['pages']==1
        last_info=max(i for i,line in enumerate(first[:y]) if line.strip())
        assert y-last_info<=2
        assert any('Kembali' in line for line in first[y:y+10])
        assert not any(line.strip() for line in first[y+10:-1])
