"""V5H: lima belas indikator final. Tes renderer offline tanpa DB/speaker."""
import pytest
from prompt_toolkit.utils import get_cwidth
from app.ui import admin_components as c
from app.ui.animations import WAVES


# kind, status, detail, label, cuplikan frame pertama
PHASES = [
    ('ready_rails', None, '', 'SIAP MELAYANI', '━━────────────━━'),
    ('unready_fade', None, 'NOT_READY', 'BELUM SIAP', '(((◉)))'),
    ('pending_braille', 'DIPANGGIL', 'Menunggu giliran pengumuman suara', 'MENUNGGU AUDIO', '⠁⠂⠄⡀⢀⠠⠐⠈'),
    ('preparing_morph', 'DIPANGGIL', 'Menyiapkan audio', 'MENYIAPKAN AUDIO', '░▒▓█▓▒░'),
    ('waiting_ripple', 'DIPANGGIL', '✓ Audio selesai', 'MENUNGGU HADIR', '─────◎─────'),
    ('registering_chevron', 'DILAYANI', '', 'PENDAFTARAN AKTIF', '≫≫──────────────'),
    ('audio_failed_collapse', 'DIPANGGIL', 'Pengumuman suara gagal', 'AUDIO GAGAL', '(((×)))'),
    ('audio_skipped_ripple', 'DIPANGGIL', 'Pengumuman suara dilewati', 'AUDIO DILEWATI', '◉ ◎ ◌ ◌'),
    ('result_success', 'HASIL', 'PENDAFTARAN BERHASIL', 'PENDAFTARAN BERHASIL', '✧ ⋆ ✦ ⋆ ✧'),
    ('result_cancel', 'HASIL', 'PENDAFTARAN DIBATALKAN', 'PENDAFTARAN DIBATALKAN', '──────────────≪≪'),
    ('result_capacity', 'HASIL', 'PENDAFTARAN GAGAL', 'PENDAFTARAN GAGAL', '〈       〉'),
    ('result_return', 'HASIL', 'ANTREAN DIKEMBALIKAN', 'ANTREAN DIKEMBALIKAN', '(((↶)))'),
    ('result_suspended', 'HASIL', 'PASIEN DITANGGUHKAN', 'PASIEN DITANGGUHKAN', '◉ ◎ ◌'),
    ('result_absent', 'HASIL', 'TIDAK HADIR', 'TIDAK HADIR', '(((◉)))'),
]


def source_lines(status, detail):
    if status is None:
        return ['Belum ada pasien aktif', 'Aktivitas: belum ada nomor aktif',
                'Kesiapan: SIAP' if detail != 'NOT_READY' else 'Kesiapan: BELUM SIAP',
                'Fasilitas aktif', 'Petugas · AKTIF']
    return [f'008 · REGULER · {status} · {detail}', 'Aktivitas: event terbukti',
            'Kesiapan: SIAP', 'Fasilitas aktif', 'Petugas · AKTIF']


def render(lines, at, width=49, wave=None):
    rows = c.make_card('Loket 1', lines, width, kind='status',
                       motion_time=at, voice_wave=wave)
    assert all(get_cwidth(''.join(t for _, t in row)) == width for row in rows)
    return '\n'.join(''.join(t for _, t in row) for row in rows), len(rows)


@pytest.mark.parametrize('kind,status,detail,label,first', PHASES)
def test_fourteen_preselected_animations(kind, status, detail, label, first):
    lines = source_lines(status, detail)
    assert c.loket_animation_kind(lines) == kind
    period = c.LOKET_FRAME_SECONDS[kind]
    first_frame, first_height = render(lines, 0.0)
    second_frame, second_height = render(lines, period + 0.001)
    assert first_frame != second_frame
    assert label in first_frame and first in first_frame
    assert first_height == second_height == 10
    assert 'Aktivitas: event terbukti' not in first_frame
    assert WAVES[0] not in first_frame


def test_voice_playback_is_fifteenth_animation_and_is_separate_from_tts():
    lines = source_lines('DIPANGGIL', 'Pengumuman sedang diputar')
    assert c.loket_animation_kind(lines) == 'wave'
    a, _ = render(lines, 0, wave=WAVES[0])
    b, _ = render(lines, .1, wave=WAVES[1])
    assert 'MEMANGGIL PASIEN' in a
    assert WAVES[0] in a and WAVES[1] in b and a != b
    waiting, _ = render(source_lines('DIPANGGIL', 'Menyiapkan audio'), 0, wave=WAVES[0])
    assert WAVES[0] not in waiting and 'MEMANGGIL PASIEN' not in waiting


@pytest.mark.parametrize('width', [21, 28, 38, 49, 60, 80])
def test_indicators_remain_one_row_with_fixed_card_height(width):
    for kind, status, detail, _, _ in PHASES:
        lines = source_lines(status, detail)
        periods = [0, c.LOKET_FRAME_SECONDS[kind], c.LOKET_FRAME_SECONDS[kind] * 2]
        heights = {render(lines, t, width=width)[1] for t in periods}
        assert len(heights) == 1, (kind, width)


def test_old_claim_and_unknown_stay_static():
    old = source_lines('DIPANGGIL', 'Klaim tanggal lama')
    unknown = source_lines('DIPANGGIL', 'Tidak diketahui')
    for lines in (old, unknown):
        assert c.loket_animation_kind(lines) is None
        assert render(lines, 0) == render(lines, 12)


def test_motion_disabled_freezes_all_phase_frames():
    # Workspace mengirim motion_time=0.0 ketika SIRASA_NO_MOTION=1.
    for _, status, detail, _, _ in PHASES:
        lines = source_lines(status, detail)
        assert render(lines, 0) == render(lines, 0)
