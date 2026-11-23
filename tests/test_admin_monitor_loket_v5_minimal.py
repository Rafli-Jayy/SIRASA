"""UI-ADMIN-LOKET-V5: fase tunggal/indikator tunggal tanpa mengubah bisnis.

Test offline memverifikasi data/renderer dari fungsi murni. Bukan tes speaker/DB.
"""
from datetime import date

import pytest
from prompt_toolkit.utils import get_cwidth

from app.services.admin_monitor_service import annotate_voice_playback
from app.ui.admin_monitor import loket_page
from app.ui.admin_components import make_card
from app.ui.animations import WAVES

DAY = date(2026, 11, 22)


def counter(status='DIPANGGIL', voice='DIPUTAR', *, num=8, ident=1):
    return dict(id=ident, name=f'Loket {ident}', is_active=True,
                daily_number=num, category='REGULER', status=status,
                service_date=DAY, voice_state=voice, voice_tts_id=41)


def duty(ident=1, *, state='AKTIF', in_shift=True):
    return dict(counter_id=ident, role='LOKET', staff=f'Petugas {ident}',
                state=state, in_shift=in_shift, assignment_status='TERJADWAL')


def page(item, *, attend=None):
    return loket_page(dict(day=DAY, now=None, counters=[item],
                           groups=[], upcoming=[], blocked=False,
                           attendance=[] if attend is None else attend), 0)


def render(p, *, width=48, frame=WAVES[0]):
    title, lines = p.cards[2]
    rows = make_card(title, lines, width, kind='status', voice_wave=frame)
    assert all(get_cwidth(''.join(t for _, t in row)) == width for row in rows)
    return '\n'.join(''.join(t for _, t in row) for row in rows), len(rows)


@pytest.mark.parametrize('voice,phase,indicator,animated', [
    ('MENUNGGU', 'MENUNGGU AUDIO', '⠁⠂⠄⡀⢀⠠⠐⠈', True),
    ('DIPROSES', 'MENYIAPKAN AUDIO', '░▒▓█▓▒░', True),
    ('DIPUTAR', 'MENUNGGU HADIR', '─────◎─────', True),
    ('GAGAL', 'AUDIO GAGAL', '(((×)))', False),
    ('DILEWATI', 'AUDIO DILEWATI', '◉ ◎ ◌ ◌', False),
    (None, 'PANGGILAN AKTIF', '—', False),
])
def test_one_phase_and_one_indicator(voice, phase, indicator, animated):
    p = page(counter(voice=voice), attend=[duty()])
    txt, height = render(p)
    assert phase in txt and indicator in txt
    assert height == 10
    assert ('DIPANGGIL' not in txt and 'Panggilan awal' not in txt
            and 'Durasi:' not in txt and 'MENUNGGU KONFIRMASI' not in txt)
    assert (2 in p.voice_cards) == animated
    assert 'Fasilitas aktif' in txt and 'Petugas 1 · AKTIF' in txt


def test_playing_has_wave_only_for_matching_event():
    c = counter(voice='DIPROSES')
    annotate_voice_playback([c], dict(fresh=True, phase='PLAYING', event_id=41), DAY)
    p = page(c, attend=[duty()])
    a, h1 = render(p, frame=WAVES[0])
    b, h2 = render(p, frame=WAVES[2])
    assert 'MEMANGGIL PASIEN' in a and WAVES[0] in a and WAVES[2] in b
    assert a != b and h1 == h2 == 10
    assert 'DIPANGGIL' not in a


def test_no_false_playing_for_old_heartbeat():
    c = counter(voice='DIPROSES')
    annotate_voice_playback([c], dict(fresh=False, phase='PLAYING', event_id=41), DAY)
    p = page(c)
    a, _ = render(p)
    assert 'MENYIAPKAN AUDIO' in a and 'MEMANGGIL PASIEN' not in a


def test_registration_shimmer_and_static_waiting():
    registering = page(counter(status='DILAYANI', voice=None), attend=[duty()])
    a, h1 = render(registering, frame=WAVES[0])
    b, h2 = render(registering, frame=WAVES[2])
    assert 'PENDAFTARAN AKTIF' in a and '≫≫' in a
    assert a != b and h1 == h2 == 10
    finished = page(counter(voice='DIPUTAR'), attend=[duty()])
    done_a, hd_a = render(finished, frame=WAVES[0])
    done_b, hd_b = render(finished, frame=WAVES[2])
    assert done_a != done_b and hd_a == hd_b == 10
    assert 'MENUNGGU HADIR' in done_a and '((◎))' in done_b
    assert '✓ Audio selesai' not in done_a


@pytest.mark.parametrize('active,state,expected', [
    (True, 'AKTIF', 'SIAP MELAYANI'),
    (True, 'ISTIRAHAT', 'BELUM SIAP'),
    (True, 'BELUM CHECK-IN', 'BELUM SIAP'),
    (False, 'AKTIF', 'BELUM SIAP'),
])
def test_idle_ready_only_if_facility_and_duty_active(active,state,expected):
    c=counter(status=None,voice=None,num=None)
    c['is_active'] = active
    c['service_date'] = None
    p=page(c,attend=[duty(state=state)])
    txt, height=render(p)
    assert expected in txt and height == 10
    assert 2 not in p.voice_cards


def test_legacy_metrics_next_queue_and_two_card_band_unchanged():
    a=counter()
    b=counter(status='DILAYANI',voice=None,ident=2,num=14)
    p=loket_page(dict(day=DAY,now=None,counters=[a,b],groups=[],upcoming=[],
                      blocked=False,attendance=[duty(1),duty(2)]),0)
    assert p.card_bands == [(0,), (1,), (2,3)]
    assert p.cards[1][0]=='PERKIRAAN ANTREAN SELANJUTNYA'
    assert (('loket_detail', 1), 'Rincian Loket 1') in p.choices
    for i in (2,3):
        txt, h=render(p if i==2 else _single_for_card(p, i))
        assert h == 10


def _single_for_card(p, index):
    """Minimal fake page for rendering arbitrary card."""
    class P:
        cards=[p.cards[index]]
    # render helper indexes 2, so preserve card index.
    class Wrapper:
        cards=[None,None,p.cards[index]]
    return Wrapper()
