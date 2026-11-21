"""UI COMPACT 004: dashboard tidak melebar mengikuti jendela terminal."""
from datetime import date
from io import StringIO

import pytest
from rich.console import Console

from app.session import UserSession
from app.ui.visual_components import baris_kartu, cetak_terbatas, lebar_konten


@pytest.mark.parametrize('terminal_width,expected', [(60,56),(80,76),(120,88),(160,88)])
def test_lebar_konten_tidak_full_stretch(terminal_width, expected):
    assert lebar_konten(terminal_width) == expected


@pytest.mark.parametrize('terminal_width', [60, 80, 120, 160])
def test_kartu_ringkas_panjang_tidak_ikut_lebar_terminal(terminal_width):
    output = StringIO()
    c = Console(file=output, width=terminal_width, color_system=None)
    cards = baris_kartu([
        ('Loket terjadwal', 1, 'penugasan hari ini', 'cyan'),
        ('Poli terjadwal', 0, 'penugasan hari ini', 'green'),
        ('Dokter terjadwal', 0, 'penugasan hari ini', 'magenta'),
    ], lebar=terminal_width)
    cetak_terbatas(c, cards)
    result = output.getvalue()
    assert 'loket' in result.lower() and 'dokter' in result.lower()
    assert max(len(line.rstrip()) for line in result.splitlines()) <= lebar_konten(terminal_width)
    if terminal_width >= 80:
        # Kartu memiliki ukuran tetap, bukan sepertiga ukuran layar.
        assert '╭' in result
        assert max(len(line.rstrip()) for line in result.splitlines()) < 80


def test_dashboard_admin_lebar_besar_dibatasi(monkeypatch):
    from app.ui import menu_admin
    output = StringIO()
    c = Console(file=output, width=160, color_system=None)
    monkeypatch.setattr(menu_admin, 'console', c)
    monkeypatch.setattr(menu_admin, 'clear_and_header', lambda *_: None)
    report = {
        'active_staff': 10, 'total_staff': 10, 'active_counters': 2,
        'active_clinics': 2, 'active_rooms': 2, 'active_shifts': 3,
        'today_date': date(2026, 11, 16),
        'assignment_by_role': {'LOKET': 1, 'POLI': 0, 'DOKTER': 0},
        'today_assignments': [
            {'staff_name': 'Fajar Pradana', 'location_name': 'Loket 1',
             'shift': 'Pagi', 'duty_type': 'LOKET', 'status': 'DITUGASKAN'},
        ],
    }
    menu_admin._tampilkan_ringkasan_admin(
        UserSession(1, 'seto_aji', 'Seto Aji', 'ADMIN'), report
    )
    result = output.getvalue()
    assert 'Fajar Pradana' in result
    assert 'Belum ada penugasan Dokter' in result
    assert max(len(line.rstrip()) for line in result.splitlines()) <= 88


def test_dashboard_loket_lebar_besar_dibatasi(monkeypatch):
    from app.ui import panel_kerja
    output = StringIO()
    c = Console(file=output, width=160, color_system=None)
    monkeypatch.setattr(panel_kerja, 'console', c)
    panel_kerja.tampilkan_ringkasan(
        petugas='Fajar Pradana', lokasi='Loket 1', shift='Pagi',
        status='Siap melayani', angka=(('Prioritas', 2),('Reguler', 5)),
        nomor_aktif='003 · Sedang dipanggil', langkah='Mulai pendaftaran',
    )
    assert '003' in output.getvalue()
    assert max(len(line.rstrip()) for line in output.getvalue().splitlines()) <= 88
