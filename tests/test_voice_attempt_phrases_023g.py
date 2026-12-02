"""DEV-023G: kalimat panggilan 1/2/3, tanpa model, DB, atau speaker nyata."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.repositories import tts_repo
from app.services import voice_worker_service as worker
from app.services.voice_service import VoiceValidationError, announcement_for


@pytest.mark.parametrize('stage,place,field', [
    ('LOKET', 'Loket dua', 'counter_name'),
    ('POLI', 'Ruang Dokter tiga', 'room_name'),
])
@pytest.mark.parametrize('attempt,opening,ending', [
    (1, 'Nomor antrean,', 'Silakan menuju'),
    (2, 'Panggilan ulang pertama. Nomor antrean,', 'Silakan menuju'),
    (3, 'Panggilan ulang kedua. Nomor antrean,', 'Mohon segera menuju'),
])
def test_announcement_uses_attempt_and_location(stage, place, field, attempt, opening, ending):
    row = dict(stage=stage, daily_number=1, attempt_number=attempt,
               counter_name='Loket 2', room_name='Ruang Dokter 3',
               full_name='PASlEN RAHASIA')
    result = announcement_for(row)
    assert result.startswith(opening)
    assert f'{ending} {place}.' in result
    assert result.count('nol nol satu') == 1
    if stage == 'POLI':
        assert result.count('atas nama PASlEN RAHASIA') == 1
    else:
        assert 'RAHASIA' not in result
    assert len(result) <= 500


@pytest.mark.parametrize('invalid', [0, -1, 4, True, '2', 2.0, None])
def test_invalid_attempt_rejected(invalid):
    with pytest.raises(VoiceValidationError, match='Urutan panggilan'):
        announcement_for(dict(stage='LOKET', daily_number=1,
                              counter_name='Loket 1', attempt_number=invalid))


def test_restarted_cycle_uses_initial_phrase_not_terminal():
    row = dict(stage='LOKET', daily_number=25, counter_name='Loket 1',
               cycle_number=3, attempt_number=1)
    assert announcement_for(row) == 'Nomor antrean, nol dua lima. Silakan menuju Loket satu.'
    # Data dari stub/consumer lama tanpa attempt_number tetap menghasilkan awal.
    row.pop('attempt_number')
    assert announcement_for(row) == 'Nomor antrean, nol dua lima. Silakan menuju Loket satu.'


def test_repository_claim_selects_attempt_number_not_cycle_number():
    class Cursor:
        description = [SimpleNamespace(name=k) for k in
                       ('tts_event_id', 'daily_number', 'stage', 'attempt_number', 'relevant')]
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def execute(self, sql):
            self.sql = sql
        def fetchone(self): return (8, 1, 'LOKET', 3, True)
    cursor = Cursor()
    connection = SimpleNamespace(cursor=lambda:cursor)
    result = tts_repo.oldest_pending(connection)
    assert result['attempt_number'] == 3
    assert 'ce.attempt_number' in cursor.sql
    assert 'FOR UPDATE OF te SKIP LOCKED' in cursor.sql
    assert "te.state='MENUNGGU'" in cursor.sql


@pytest.mark.parametrize('attempt,word', [
    (1, 'Nomor antrean, nol nol satu.'),
    (2, 'Panggilan ulang pertama.'),
    (3, 'Panggilan ulang kedua.'),
])
def test_worker_dispatches_distinct_text_without_new_audio_flow(monkeypatch, attempt, word):
    event = dict(tts_event_id=19, relevant=True, daily_number=1,
                 stage='POLI', room_name='Ruang Dokter 3', attempt_number=attempt)
    monkeypatch.setattr(tts_repo, 'oldest_pending', lambda _:event)
    monkeypatch.setattr(tts_repo, 'is_current_call', lambda *_:True)
    processing, finished = Mock(), Mock()
    monkeypatch.setattr(tts_repo, 'mark_processing', processing)
    monkeypatch.setattr(tts_repo, 'mark_finished', finished)
    conn, engine = Mock(), Mock()
    assert worker.process_one(conn, engine) == 'played'
    text = engine.speak.call_args.args[0]
    assert word in text and text.endswith('menuju Ruang Dokter tiga.')
    assert processing.call_args.args[1] == 19
    assert finished.call_args.args[1:3] == (19, 'DIPUTAR')
    assert conn.commit.call_count == 3


def test_old_event_is_still_skipped(monkeypatch):
    monkeypatch.setattr(tts_repo, 'oldest_pending',lambda _:dict(
        tts_event_id=19, relevant=False, daily_number=1,
        stage='LOKET', counter_name='Loket 1', attempt_number=3))
    finished = Mock()
    monkeypatch.setattr(tts_repo, 'mark_finished', finished)
    engine = Mock()
    assert worker.process_one(Mock(), engine) == 'skipped'
    engine.speak.assert_not_called()
    assert finished.call_args.args[2] == 'DILEWATI'
