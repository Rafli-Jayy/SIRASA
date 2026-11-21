"""MOTION-CENTER-012: efek berada di card, bukan footer; UI tetap satu layar."""
import asyncio
from dataclasses import replace
from time import monotonic

import pytest
from prompt_toolkit.input import create_pipe_input
from app.ui.animations import Motion, INTRO_SECONDS, SPINNER
from app.ui.loket_workspace import Workspace, MenuState
from app.ui import menu_loket as ui
from test_loket_workspace_009 import ScreenOutput, snapshot
from test_loket_motion_011 import Clock
from workspace_fakes import ACTIVE, info, current


def rendered_rows(view):
    return [''.join(t for _, t in row) for row in view._menu_rows()[0]]


@pytest.mark.parametrize('effect,page_factory,label', [
    ('call', lambda: ui.queue_page(info(current=current())), 'Panggilan tercatat'),
    ('success', lambda: ui.Page('Dashboard Loket', ui.duty_lines(ACTIVE), [ui.BACK]), '✓ Berhasil'),
])
def test_effect_inside_card_and_stable_menu(effect, page_factory, label):
    with create_pipe_input() as pipe:
        view = Workspace('Rafli', input=pipe, output=ScreenOutput(30,100), motion_enabled=True)
        clock = Clock(); view.motion = Motion(clock=clock)
        view.mode = 'menu'; view.state = MenuState(page_factory())
        view.footer = '↑ ↓ Pilih | Enter Konfirmasi | Esc Kembali | Data otomatis'
        view.effect_slot = effect; view.motion.announce(effect)
        clock.now = .4
        before = rendered_rows(view)
        assert any(label in row and '│' in row for row in before)
        assert label not in ''.join(t for _,t in view._footer())
        clock.now = 3
        after = rendered_rows(view)
        assert len(before) == len(after)
        assert next(i for i,r in enumerate(before) if '❯' in r) == next(i for i,r in enumerate(after) if '❯' in r)


def test_busy_spinner_only_in_work_area():
    with create_pipe_input() as pipe:
        view = Workspace('Rafli', input=pipe, output=ScreenOutput(30,100), motion_enabled=True)
        clock = Clock(); view.motion = Motion(clock=clock)
        view.state = MenuState(ui.queue_page(info(current=current())))
        view.mode = 'busy'; view.processing_start('Menerbitkan tiket...'); clock.now = .4
        first = '\n'.join(rendered_rows(view))
        clock.now = .7
        second = '\n'.join(rendered_rows(view))
        assert 'Menerbitkan tiket...' in first and 'NOMOR AKTIF' in first
        assert any(ch in first for ch in SPINNER) and 'PROSES SISTEM' not in first
        assert first != second and 'Menerbitkan tiket...' not in ''.join(t for _,t in view._footer())


@pytest.mark.parametrize('enabled', [True, False])
def test_intro_can_be_skipped_without_consuming_menu_choice(enabled):
    with create_pipe_input() as pipe:
        out = ScreenOutput(30,100)
        view = Workspace('Rafli', input=pipe, output=out, motion_enabled=enabled)
        frames = []; result = []; start = monotonic(); entered = []
        def after(_):
            frame = snapshot(view,out.size); frames.append(frame)
            if 'SELAMAT DATANG' in frame and not entered:
                entered.append(True); pipe.send_text('\r')
            if '❯ Kembali' in frame and not result:
                pipe.send_text('\r')
        view.app.after_render += after
        async def controller():
            result.append(await asyncio.wait_for(view.menu(ui.Page('Dashboard', [], [ui.Choice('Kembali','back')])), 2))
        view.run(controller)
        assert result == [('back',None)]
        assert bool(entered) == enabled
        assert monotonic()-start < INTRO_SECONDS + .4
        assert out.entered == out.exited == 1
        assert any('Dashboard' in f for f in frames)


def test_failed_page_no_success_mark():
    with create_pipe_input() as pipe:
        view = Workspace('Rafli', input=pipe, output=ScreenOutput(30,100), motion_enabled=True)
        view.mode = 'menu'; view.state = MenuState(replace(ui.queue_page(info()), failed=True, notice='Ditolak'))
        assert not any('✓ Berhasil' in row for row in rendered_rows(view))
