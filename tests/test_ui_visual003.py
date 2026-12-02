"""UI-VISUAL-003: visual Rich berbasis data asli dari service, tanpa SQL di UI."""
from __future__ import annotations

from datetime import date
from io import StringIO
from rich.console import Console

from app.session import UserSession


def _fake_console(width=80):
    out = StringIO()
    return Console(file=out, width=width, color_system=None), out


def test_visual_metrics_menjadi_kartu_dan_bisa_tampil_dalam_terminal_80():
    from app.ui.visual_components import baris_kartu
    c, out = _fake_console(80)
    c.print(baris_kartu([
        ('LOKET TERJADWAL', 1, 'penugasan', 'cyan'),
        ('POLI TERJADWAL', 0, 'penugasan', 'green'),
        ('DOKTER TERJADWAL', 0, 'penugasan', 'magenta'),
    ], lebar=80))
    shown = out.getvalue()
    assert any(top in shown and bottom in shown for top, bottom in [('╭','╰'),('┌','└')])
    assert 'LOKET TERJADWAL' in shown and 'POLI TERJADWAL' in shown
    assert 'DOKTER TERJADWAL' in shown
    assert all(len(line) <= 80 for line in shown.splitlines())


def test_dashboard_admin_memberi_info_penugasan_bukan_kehadiran(monkeypatch):
    from app.ui import menu_admin
    c, out = _fake_console(80)
    monkeypatch.setattr(menu_admin, 'console', c)
    monkeypatch.setattr(menu_admin, 'clear_and_header', lambda *args: None)
    report = {
        'active_staff': 10, 'total_staff': 10,
        'active_counters': 2, 'active_clinics': 2,
        'active_rooms': 2, 'active_shifts': 3,
        'today_date': date(2026, 11, 16),
        'assignment_by_role': {'LOKET': 1, 'POLI': 0, 'DOKTER': 0},
        'today_assignments': [
            {'staff_name': 'Fajar Pradana', 'location_name': 'Loket 1',
             'shift': 'Pagi', 'duty_type': 'LOKET', 'status': 'DITUGASKAN'},
        ],
    }
    menu_admin._tampilkan_ringkasan_admin(UserSession(1, 'seto', 'Seto Aji', 'ADMIN'), report)
    shown = out.getvalue()
    assert 'Seto Aji' in shown and 'Fajar Pradana' in shown
    assert 'Belum ada penugasan Poli hari ini' in shown
    assert 'Belum ada penugasan Dokter hari ini' in shown
    assert 'Penugasan ≠ kehadiran' in shown
    assert all(len(line) <= 80 for line in shown.splitlines())


def test_loket_angka_besar_dan_aksi_berikutnya_tampil(monkeypatch):
    from app.ui import panel_kerja
    c, out = _fake_console(80)
    monkeypatch.setattr(panel_kerja, 'console', c)
    panel_kerja.tampilkan_ringkasan(
        petugas='Fajar Pradana', lokasi='Loket 1', shift='Pagi',
        status='Siap melayani', angka=(('Prioritas', 2), ('Reguler', 5)),
        nomor_aktif='003 · Sedang dipanggil',
        langkah='Pasien hadir? Mulai pendaftaran.',
    )
    shown = out.getvalue()
    assert 'POS PELAYANAN' in shown
    assert 'PRIORITAS' in shown and 'REGULER' in shown
    assert 'NOMOR AKTIF' in shown and '003' in shown
    assert 'LANGKAH BERIKUTNYA' in shown and 'Mulai pendaftaran' in shown
    assert all(len(line) <= 80 for line in shown.splitlines())


def test_visual_dapat_menghadapi_data_teks_bermarkup_tanpa_injeksi(monkeypatch):
    from app.ui import panel_kerja
    c, out = _fake_console(80)
    monkeypatch.setattr(panel_kerja, 'console', c)
    panel_kerja.tampilkan_ringkasan(
        petugas='[red]Nama[/red]', lokasi='Loket [1]', shift='Pagi',
        status='Siap melayani', nomor_aktif='', langkah='Periksa [1] tugas.',
    )
    shown = out.getvalue()
    assert '[red]Nama[/red]' in shown
    assert 'Loket [1]' in shown
    assert 'Periksa [1]' in shown
