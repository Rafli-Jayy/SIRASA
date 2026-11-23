"""V4A: waveform muncul hanya jika audio event yang sama benar-benar PLAYING.

Semua tes offline/read-only; tidak membuka PostgreSQL atau speaker.
"""
from datetime import date
from pathlib import Path

import pytest
from prompt_toolkit.utils import get_cwidth

from app.services.admin_monitor_service import annotate_voice_playback
from app.ui.admin_monitor import loket_page
from app.ui.admin_components import make_card
from app.ui.animations import WAVES

DAY = date(2026, 11, 22)


def row(*, status='DIPANGGIL', state='DIPROSES', tts_id=41, service_date=DAY):
    return dict(id=1, name='Loket 1', is_active=True, daily_number=8,
                category='REGULER', service_date=service_date,
                status=status, voice_state=state, voice_tts_id=tts_id)


def page_for(item):
    return loket_page(dict(day=DAY, now=None, counters=[item], groups=[],
                           upcoming=[], blocked=False, attendance=[]), 0)


def visible(card, wave=None, width=49):
    name, lines = card
    rendered = make_card(name, lines, width, kind='status', voice_wave=wave)
    assert all(get_cwidth(''.join(txt for _, txt in line)) == width for line in rendered)
    return '\n'.join(''.join(txt for _, txt in line) for line in rendered)


def test_playback_wave_only_on_matched_fresh_tts_event():
    c = row()
    annotate_voice_playback([c], dict(fresh=True, phase='PLAYING', event_id=41), DAY)
    assert c['voice_phase'] == 'PLAYING'
    page = page_for(c)
    assert page.voice_cards == {2}
    a = visible(page.cards[2], WAVES[0])
    b = visible(page.cards[2], WAVES[1])
    assert 'MEMANGGIL PASIEN' in a
    assert 'Pengumuman sedang diputar' not in a
    assert WAVES[0] in a and WAVES[1] in b and a != b


@pytest.mark.parametrize('speaker,field', [
    (dict(fresh=False, phase='PLAYING', event_id=41), 'stale'),
    (dict(fresh=True, phase='PLAYING', event_id=88), 'wrong event'),
    (dict(fresh=True, phase='PLAYING', event_id=None), 'no event'),
])
def test_never_claim_playback_on_stale_or_wrong_speaker(speaker, field):
    c = row()
    annotate_voice_playback([c], speaker, DAY)
    assert c['voice_phase'] is None, field
    p = page_for(c)
    s = visible(p.cards[2], WAVES[0])
    assert 'MEMANGGIL PASIEN' not in s
    assert WAVES[0] not in s
    assert 'MENYIAPKAN AUDIO' in s


@pytest.mark.parametrize('c', [
    row(service_date=date(2026, 11, 21)),
    row(status='DILAYANI'),
    row(state='DIPUTAR'),
])
def test_old_or_completed_or_registration_never_has_playing_phase(c):
    annotate_voice_playback([c], dict(fresh=True, phase='PLAYING', event_id=41), DAY)
    assert c['voice_phase'] is None


def test_audio_finished_is_ripple_without_claiming_speaker_playing():
    c = row(state='DIPUTAR')
    page = page_for(c)
    assert page.voice_cards == {2}
    a, b = visible(page.cards[2], WAVES[0]), visible(page.cards[2], WAVES[3])
    assert a != b
    assert 'MENUNGGU HADIR' in a
    assert '─────◎─────' in a
    assert '✓ Audio selesai' not in a
    assert not any(x in a for x in WAVES)
    assert '●··' not in a


def test_synthesizing_uses_digital_morph_not_wave():
    c = row()
    annotate_voice_playback([c], dict(fresh=True, phase='SYNTHESIZING', event_id=41), DAY)
    p = page_for(c)
    assert p.voice_cards == {2}
    s = visible(p.cards[2], WAVES[2])
    assert 'MENYIAPKAN AUDIO' in s
    assert '▓█████▓' in s and not any(w in s for w in WAVES)


def test_schema_query_only_reads_existing_tts_id():
    source = (Path(__file__).resolve().parents[1] / 'app/repositories/admin_monitor_repo.py').read_text(encoding='utf-8')
    assert 'voice.tts_id AS voice_tts_id' in source
    assert 'te.id AS tts_id' in source
    assert 'ce.cycle_number=q.call_cycles' in source
    assert 'UPDATE sirasa' not in source.split('def loket(connection, day):')[1].split('def poli(')[0]


def test_two_counters_only_matching_voice_event_moves():
    first = row(tts_id=41)
    second = row(tts_id=42)
    second.update(id=2, name='Loket 2', daily_number=9)
    annotate_voice_playback([first, second], dict(fresh=True, phase='PLAYING', event_id=42), DAY)
    assert first['voice_phase'] is None
    assert second['voice_phase'] == 'PLAYING'
    data = dict(day=DAY, now=None, counters=[first, second], groups=[],
                upcoming=[], blocked=False, attendance=[])
    p = loket_page(data, 0)
    assert p.voice_cards == {2, 3}  # Pending audio + playback, beda animasi per card.
    assert 'MENYIAPKAN AUDIO' in visible(p.cards[2], WAVES[0])
    assert WAVES[0] not in visible(p.cards[2], WAVES[0])
    assert WAVES[0] in visible(p.cards[3], WAVES[0])
