"""Kontrak visual CENTERED-010, tanpa mengakses PostgreSQL."""
from datetime import date
from threading import Event, Thread

import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.utils import get_cwidth

from app.ui import menu_loket as ui
from app.ui.loket_workspace import Workspace, MenuState, STYLE, info_rows, card_lines
from app.services.loket_service import Ticket
from test_loket_workspace_009 import ScreenOutput, snapshot
from workspace_fakes import info, current, ACTIVE


def text(row):
    return ''.join(t for _, t in row)


@pytest.mark.parametrize('cols', [120, 80, 60, 44, 32])
def test_card_monitor_responsif_dan_pilihan_terpusat(cols):
    output = ScreenOutput(28, cols)
    with create_pipe_input() as pipe:
        v = Workspace('Rafli Wijaya', input=pipe, output=output)
        v.state = MenuState(ui.queue_page(info(waiting_reguler=5, waiting_prioritas=2,
                                                suspended=1, current=current())))
        rows, cursor = v._menu_rows()
        rendered = [text(r) for r in rows]
        assert all(get_cwidth(r) <= cols for r in rendered)
        card_borders = [r for r in rendered if r.strip().startswith(('┌', '└'))]
        assert card_borders
        for r in card_borders:
            assert abs(get_cwidth(r) - (cols - len(r) + len(r.lstrip()))) <= 1
        assert rendered[cursor].strip().startswith('❯ Pasien Hadir')
        assert sum('❯' in r for r in rendered) == 1
        assert '5' in '\n'.join(rendered) and '001' in '\n'.join(rendered)
        assert any('Prioritas' in r for r in rendered)
        v.state.move(1)
        rows, cursor = v._menu_rows()
        assert text(rows[cursor]).strip().startswith('❯ Pasien Belum Hadir')


@pytest.mark.parametrize('style', ['selected', 'button.focused', 'radio-selected'])
def test_pilihan_tanpa_background_dan_reverse(style):
    attrs = STYLE.get_attrs_for_style_str('class:' + style)
    assert attrs.bgcolor in ('', 'default') and not attrs.reverse
    assert attrs.color == '67d4e8' and attrs.bold


def test_nomor_terbit_lokal_dibedakan_dari_global():
    ticket = Ticket(12, date(2026, 11, 20), 'REGULER', 'Loket 1')
    page = ui.ticket_page(info(total_issued=15, last_number=15), ticket)
    rendered = '\n'.join(text(r) for r in info_rows(page.lines, 78))
    assert 'TIKET TERBIT DI LOKET INI' in rendered
    assert '012' in rendered and 'Nomor terakhir seluruh loket: 015' in rendered
    page = ui.ticket_page(info(total_issued=12, last_number=12), ticket)
    assert '\n'.join(text(r) for r in info_rows(page.lines, 78)).count('012') == 1


@pytest.mark.parametrize('cols,rows', [(80,24),(60,18),(44,18)])
def test_renderer_asli_memusatkan_header_card_dan_menu(cols, rows):
    output = ScreenOutput(rows, cols)
    seen = Event()
    screens = []
    result = []
    with create_pipe_input() as pipe:
        v = Workspace('Rafli Wijaya', input=pipe, output=output)
        v.location = 'Loket 1'
        v.shift = 'Pagi'
        async def controller():
            result.append(await v.menu(ui.Page('Dashboard Loket', ui.duty_lines(ACTIVE),
                 [ui.Choice('Panggilan & Pendaftaran', 'calls'), ui.BACK])))
        def render(_):
            frame = snapshot(v, output.size)
            if '❯ Panggilan & Pendaftaran' in frame:
                screens.append(frame)
                seen.set()
        v.app.after_render += render
        def send():
            pipe.send_text('\r' if seen.wait(2) else '\x03')
        thread = Thread(target=send, daemon=True)
        thread.start()
        v.run(controller)
        thread.join(2)
    assert result == [('calls', None)] and output.entered == output.exited == 1
    screen = screens[0]
    for label in ('S I R A S A', 'Dashboard Loket'):
        row = next(r for r in screen.splitlines() if label in r)
        assert abs(len(row)- (cols - len(row) + len(row.lstrip()))) <= 1
    assert '┌' in screen and '└' in screen


def test_card_unicode_dan_teks_panjang_tidak_melebihi_lebar():
    rows = info_rows(card_lines('PASIEN TERDAFTAR', [('class:title', '漢字 ' * 40),
                    ('', 'Nama ' + 'A'*120)]), 32)
    assert all(get_cwidth(text(r)) == 32 for r in rows)
    assert ''.join(text(r) for r in rows).count('A') >= 120


def test_form_card_terpusat_dan_input_tetap_dapat_diisi():
    output = ScreenOutput(24, 80)
    ready = Event()
    screens = []
    result = []
    with create_pipe_input() as pipe:
        v = Workspace('Rafli Wijaya', input=pipe, output=output)
        async def controller():
            result.append(await v.form('Pendaftaran Pasien', ui.patient_lines(current('DILAYANI')),
                [('ID pasien (6 digit)', ''), ('Nama lengkap pasien', '')],
                clinics=[(1, 'Poli Umum'), (2, 'Poli Gigi'), (3, 'Poli Anak')]))
        def render(_):
            frame = snapshot(v, output.size)
            if 'ID pasien (6 digit)' in frame:
                screens.append(frame)
                ready.set()
        v.app.after_render += render
        def send():
            pipe.send_text('990001\tAdit Prasetyo\t\x1b[B\t\r' if ready.wait(2) else '\x03')
        thread = Thread(target=send, daemon=True)
        thread.start()
        v.run(controller)
        thread.join(2)
    assert result == [(['990001', 'Adit Prasetyo'], 1)]
    assert output.entered == output.exited == 1
    frame = screens[0]
    assert frame.count('┌') == frame.count('└') == 1
    assert '001' in frame and 'Poli tujuan' in frame and 'Periksa / lanjut' in frame
