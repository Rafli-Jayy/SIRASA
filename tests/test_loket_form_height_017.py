"""Kontrak tinggi dinamis formulir pada renderer prompt_toolkit asli."""
import asyncio

import pytest
from prompt_toolkit.input import create_pipe_input

from app.ui import menu_loket as ui
from app.ui.loket_workspace import Workspace
from test_loket_workspace_009 import ScreenOutput, snapshot
from workspace_fakes import current


def render_form(count, rows=45, cols=100, *, notice='', last=False):
    output = ScreenOutput(rows, cols)
    frames = []
    results = []
    with create_pipe_input() as pipe:
        view = Workspace('Petugas Loket', input=pipe, output=output, motion_enabled=False)
        ready = asyncio.Event()
        last_visible = asyncio.Event()
        submit_visible = asyncio.Event()

        def render(_):
            frame = snapshot(view, output.size)
            if view.mode == 'form':
                frames.append(frame)
                if 'ID pasien (6 digit)' in frame:
                    ready.set()
                if "Poli 35" in frame:
                    last_visible.set()
                if any("❯" in row and "Periksa / lanjut" in row for row in frame.splitlines()):
                    submit_visible.set()

        view.app.after_render += render

        async def controller():
            async def send():
                await asyncio.wait_for(ready.wait(), 2)
                if last:
                    pipe.send_text('990001\tAdit\t' + '\x1b[B' * count)
                    await asyncio.wait_for(last_visible.wait(), 1)
                    pipe.send_text('\t')
                    await asyncio.wait_for(submit_visible.wait(), 1)
                    pipe.send_text('\r')
                else:
                    pipe.send_text('\x1b')
            task = asyncio.create_task(send())
            try:
                results.append(await asyncio.wait_for(view.form(
                    'Pendaftaran Pasien', ui.patient_lines(current('DILAYANI')) + ui.stage_lines(2)
                    + [ui.line('Gunakan identitas fiktif enam digit, bukan NIK asli.', 'muted')],
                    [('ID pasien (6 digit)', ''), ('Nama lengkap pasien', '')],
                    clinics=[(i, f'Poli {i:02}') for i in range(1, count+1)],
                    notice=notice), 4))
                await task
            finally:
                task.cancel()

        view.run(controller)
    assert output.entered == output.exited == 1
    return frames, results


def borders(frame):
    lines = frame.splitlines()
    top = next(i for i, row in enumerate(lines) if '┌' in row)
    bottom = next(i for i, row in enumerate(lines) if '└' in row)
    return top, bottom


@pytest.mark.parametrize('rows', [34, 55])
def test_card_pendek_tidak_mengisi_terminal(rows):
    frames, result = render_form(3, rows=rows)
    assert result == [None]
    frame = frames[0]
    top, bottom = borders(frame)
    lines = frame.splitlines()
    assert bottom - next(i for i, row in enumerate(lines) if 'Batal pengisian' in row) == 1
    assert bottom < rows-2
    assert all('│' not in row for row in lines[bottom+1:-1])
    assert top == 4


def test_tinggi_mengikuti_jumlah_poli_dan_notice():
    short, _ = render_form(3)
    long, _ = render_form(8)
    warning, _ = render_form(3, notice='Periksa kembali ID pasien.')
    def height(frames):
        top, bottom = borders(frames[0])
        return bottom-top+1
    assert height(long) == height(short)+5
    assert height(warning) == height(short)+1


@pytest.mark.parametrize('rows,cols', [(24,80), (18,60), (34,100)])
def test_poli_panjang_scroll_dan_submit_terakhir(rows, cols):
    frames, result = render_form(35, rows=rows, cols=cols, last=True)
    assert result == [(['990001', 'Adit'], 35)]
    assert 'Poli 01' in frames[0] or rows == 18
    assert any('Poli 35' in frame for frame in frames)
    assert any('Periksa / lanjut' in frame for frame in frames)
    for frame in frames:
        top, bottom = borders(frame)
        assert top == 4 and bottom < rows-1
