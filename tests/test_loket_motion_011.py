"""MOTION-011: state waktu deterministik dan render prompt_toolkit asli."""
import asyncio
from dataclasses import replace

import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.utils import get_cwidth

from app.ui.animations import Motion, SPINNER, CALL_SECONDS, SUCCESS_SECONDS, DELTA_SECONDS
from app.ui.loket_workspace import Workspace, info_rows, metric_values
from app.ui import menu_loket as ui
from workspace_fakes import ACTIVE, View, info, current, service
from test_loket_workspace_009 import ScreenOutput, snapshot


class Clock:
    now = 0.0
    def __call__(self):
        return self.now


def test_motion_duration_and_idle():
    clock = Clock()
    m = Motion(clock=clock)
    m.start()
    assert m.logo_count() == 1 and not m.spinner()
    clock.now = .2
    assert m.spinner() in SPINNER and m.logo_count() > 1
    m.announce('call')
    wave = m.wave()
    clock.now = .35
    assert m.wave() != wave
    clock.now = .2 + CALL_SECONDS + .01
    assert m.logo_count() == 6 and not m.wave()
    m.announce('success')
    assert m.active_effect() == 'success'
    clock.now += SUCCESS_SECONDS + .01
    assert not m.active_effect()
    key = m.frame_key('menu')
    clock.now = 20
    assert m.frame_key('menu') == key


def test_disabled_motion_is_static():
    clock = Clock()
    m = Motion(clock=clock, enabled=False)
    m.start(); m.announce('call'); m.observe({'a': 1}, {'a': 2})
    clock.now = 100
    assert m.logo_count() == 6 and not m.spinner() and not m.wave() and not m.active_deltas()


@pytest.mark.parametrize('width', [78, 42, 30, 8])
def test_metrics_keep_real_values_and_width(width):
    clock = Clock(); m = Motion(clock=clock)
    before = ui.queue_page(info(waiting_reguler=5, waiting_prioritas=2))
    after = ui.queue_page(info(waiting_reguler=6, waiting_prioritas=1))
    old, new = metric_values(before.lines), metric_values(after.lines)
    m.observe(old, new)
    assert sorted(m.active_deltas().values()) == [-1, 1]
    rows = info_rows(after.lines, width, deltas=m.active_deltas())
    assert all(get_cwidth(''.join(t for _, t in row)) <= width for row in rows)
    assert any(s == 'class:number' and '┌' in t for row in rows for s, t in row)
    assert metric_values(after.lines) == new
    clock.now = DELTA_SECONDS + .01
    assert not m.active_deltas()


def test_call_event_is_bound_to_correct_number(monkeypatch):
    state = service(monkeypatch)
    original = ui.loket.call_next
    def call(*args):
        original(*args)
        return dict(number=state['current']['daily_number'], cycle=1)
    monkeypatch.setattr(ui.loket, 'call_next', call)
    view = View(['next', 'back'])
    view.run('calls', ACTIVE)
    assert state['calls'] == 1
    assert [p.motion for p in view.pages] == ['', 'call']


def test_call_failure_does_not_animate(monkeypatch):
    service(monkeypatch)
    def fail(*_):
        raise ui.loket.LoketValidationError('Ditolak')
    monkeypatch.setattr(ui.loket, 'call_next', fail)
    view = View(['next', 'back']); view.run('calls', ACTIVE)
    assert view.pages[-1].failed and not any(p.motion for p in view.pages)


def test_ticket_success_only_after_service(monkeypatch):
    state = service(monkeypatch)
    view = View(['REGULER', 3, 'yes', 'back']); view.run('tickets', ACTIVE)
    assert state['issued'] == 1
    assert [p.motion for p in view.pages] == ['', '', '', 'success']


def test_checkin_noop_not_success(monkeypatch):
    monkeypatch.setattr(ui.loket, 'check_in', lambda *_: False)
    async def check():
        controller = View().controller()
        await controller.read(ui.loket.check_in, ACTIVE.assignment_id)
        assert controller.pending_motion is None
    asyncio.run(check())


def test_real_render_wave_poll_and_keyboard_without_loading_screen():
    output = ScreenOutput(30, 100)
    screens = []; reads = []; result = []
    with create_pipe_input() as pipe:
        view = Workspace('Rafli', input=pipe, output=output, interval=.5, motion_enabled=True)
        view.app.after_render += lambda _: screens.append(snapshot(view, output.size))
        def load():
            reads.append(1)
            return ui.queue_page(info(current=current(), waiting_reguler=6))
        async def controller():
            page = replace(ui.queue_page(info(current=current(), waiting_reguler=5)), motion='call')
            view.app.create_background_task(send())
            result.append(await asyncio.wait_for(view.menu(page, load), 2))
        async def send():
            # Satu polling; frame wave tidak memicu query tambahan.
            await asyncio.sleep(.75)
            pipe.send_text('\r')
        view.run(controller)
    wave_frames = {line.strip() for frame in screens for line in frame.splitlines() if 'Panggilan tercatat' in line}
    assert len(wave_frames) >= 2
    assert all('│' in line for line in wave_frames)
    assert all('Panggilan tercatat' not in frame.splitlines()[-1] for frame in screens if frame)
    assert any('SELAMAT DATANG' in frame and 'Ruang Kerja Loket' in frame for frame in screens if frame)
    assert all('PROSES SISTEM' not in frame for frame in screens)
    assert any('6 (+1)' in frame for frame in screens if frame)
    assert reads == [1] and result[0][0] == 'start'
    assert output.entered == output.exited == 1


def test_no_motion_env(monkeypatch):
    monkeypatch.setenv('SIRASA_NO_MOTION', '1')
    with create_pipe_input() as pipe:
        view = Workspace('Rafli', input=pipe, output=ScreenOutput())
        assert not view.motion.enabled
