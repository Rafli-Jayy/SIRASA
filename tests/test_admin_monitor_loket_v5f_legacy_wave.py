"""V5H: model terpilih dalam card minimal V5, waveform saat PLAYING.

Tes renderer offline; tidak mengakses speaker atau PostgreSQL.
"""
import pytest
from prompt_toolkit.utils import get_cwidth
from app.ui import admin_components as c
from app.ui.animations import WAVES


def _card(status='DIPANGGIL', detail='Pengumuman sedang diputar', *, wave=None, time=0):
    notes = ['Aktivitas: rekaman', 'Fasilitas aktif', 'Petugas Fiktif · AKTIF']
    lines = [f'008 · REGULER · {status} · {detail}', *notes]
    rendered = c.make_card('Loket 1', lines, 49, kind='status',
                           voice_wave=wave, motion_time=time)
    assert all(get_cwidth(''.join(t for _,t in row)) == 49 for row in rendered)
    return '\n'.join(''.join(t for _,t in row) for row in rendered)


def test_selected_motion_without_old_orbit_diamond():
    assert 'diamond' not in c._LOKET_FRAMES
    assert 'orbit' not in c._LOKET_FRAMES
    assert 'spinner' not in c._LOKET_FRAMES
    assert c._LOKET_FRAMES['pending_braille'][0] == '⠁⠂⠄⡀⢀⠠⠐⠈'
    assert c._LOKET_FRAMES['registering_chevron'][0] == '≫≫──────────────'


def test_audio_playing_uses_original_wave_and_changes_frames():
    first = _card(wave=WAVES[0])
    second = _card(wave=WAVES[1])
    assert 'MEMANGGIL PASIEN' in first
    assert WAVES[0] in first and WAVES[1] in second
    assert first != second


@pytest.mark.parametrize('detail,expected', [
    ('✓ Audio selesai', 'MENUNGGU HADIR'),
    ('Menyiapkan audio', 'MENYIAPKAN AUDIO'),
    ('Menunggu giliran', 'MENUNGGU AUDIO'),
    ('Pengumuman suara gagal', 'AUDIO GAGAL'),
])
def test_not_playing_does_not_draw_wave(detail,expected):
    visible = _card(detail=detail,wave=WAVES[0])
    assert expected in visible
    assert WAVES[0] not in visible


def test_v5d_result_animation_not_lost():
    phase, _, kind, _ = c._loket_phase('HASIL','PENDAFTARAN BERHASIL')
    assert phase == 'PENDAFTARAN BERHASIL'
    assert kind == 'result_success'
    assert len(c._LOKET_FRAMES[kind]) == 4


def test_idle_card_uses_light_rails():
    rows = c.make_card('Loket 1',[
        'Belum ada pasien aktif','Kesiapan: SIAP','Aktivitas: tidak ada',
        'Fasilitas aktif','Petugas Fiktif · AKTIF'],49,kind='status',motion_time=0)
    visible = '\n'.join(''.join(t for _,t in row) for row in rows)
    assert 'SIAP MELAYANI' in visible and '◇' not in visible
    assert '━━────────────━━' in visible
