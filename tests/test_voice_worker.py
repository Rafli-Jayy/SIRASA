"""Tes orkestrasi status tanpa audio atau koneksi nyata."""
from unittest.mock import Mock

import pytest

from app.core.tts_engine import VoiceEngineError
from app.repositories import tts_repo
from app.services import voice_worker_service as worker


def fake_event(**overrides):
    record = {"tts_event_id": 24, "daily_number": 1, "stage": "LOKET",
              "counter_name": "Loket 1", "room_name": None, "relevant": True}
    record.update(overrides)
    return record


def test_worker_no_event(monkeypatch):
    connection = Mock()
    monkeypatch.setattr(tts_repo, "oldest_pending", lambda _: None)
    assert worker.process_one(connection, Mock()) == "idle"
    connection.commit.assert_called_once()


def test_worker_skips_old_calls(monkeypatch):
    events = []
    conn = Mock()
    monkeypatch.setattr(tts_repo, "oldest_pending", lambda _: fake_event(relevant=False))
    monkeypatch.setattr(tts_repo, "mark_finished", lambda *args: events.append(args[1:]))
    engine = Mock()
    assert worker.process_one(conn, engine) == "skipped"
    assert events == [(24, "DILEWATI", "Panggilan tidak aktif/terbaru")]
    engine.speak.assert_not_called()


def test_worker_speaks_only_latest_call(monkeypatch):
    conn = Mock()
    actions = []
    monkeypatch.setattr(tts_repo, "oldest_pending", lambda _: fake_event())
    monkeypatch.setattr(tts_repo, "mark_processing", lambda _conn, i: actions.append(("processing",i)))
    monkeypatch.setattr(tts_repo, "is_current_call", lambda _conn, _id: True)
    monkeypatch.setattr(tts_repo, "mark_finished", lambda _conn, i, s, note=None: actions.append((s,i)))
    engine = Mock()
    assert worker.process_one(conn, engine) == "played"
    engine.speak.assert_called_once_with("Nomor antrean, nol nol satu. Silakan menuju Loket satu.")
    assert actions == [("processing",24),("DIPUTAR",24)]
    assert conn.commit.call_count == 3


def test_call_changing_after_claim_is_not_read(monkeypatch):
    conn = Mock()
    actions=[]
    monkeypatch.setattr(tts_repo,"oldest_pending",lambda _:fake_event())
    monkeypatch.setattr(tts_repo,"mark_processing",lambda _conn,_id:actions.append("processing"))
    monkeypatch.setattr(tts_repo,"is_current_call",lambda _conn,_id:False)
    monkeypatch.setattr(tts_repo,"mark_finished",lambda _conn,i,s,note=None:actions.append(s))
    engine=Mock()
    assert worker.process_one(conn,engine)=="skipped"
    assert actions==["processing","DILEWATI"]
    engine.speak.assert_not_called()


def test_engine_failure_is_not_auto_retried(monkeypatch):
    conn = Mock()
    actions=[]
    monkeypatch.setattr(tts_repo,"oldest_pending",lambda _:fake_event())
    monkeypatch.setattr(tts_repo,"mark_processing",lambda *_:None)
    monkeypatch.setattr(tts_repo,"is_current_call",lambda *_:True)
    monkeypatch.setattr(tts_repo,"mark_finished",lambda _conn,i,s,note=None:actions.append((s,note)))
    engine=Mock()
    engine.speak.side_effect=VoiceEngineError("audio gagal")
    assert worker.process_one(conn,engine)=="failed"
    assert actions==[("GAGAL","audio gagal")]


def test_worker_bad_location_marks_failed(monkeypatch):
    conn=Mock()
    actions=[]
    monkeypatch.setattr(tts_repo,"oldest_pending",lambda _:fake_event(counter_name=None))
    monkeypatch.setattr(tts_repo,"mark_finished",lambda _conn,i,s,note=None:actions.append(s))
    engine=Mock()
    assert worker.process_one(conn,engine)=="failed"
    assert actions==["GAGAL"]
    engine.speak.assert_not_called()


def test_session_lock_queries(monkeypatch):
    class FakeCursor:
        def __init__(self):
            self.sql=""
        def __enter__(self): return self
        def __exit__(self,*_): pass
        def execute(self,sql,args):
            self.sql=sql
            assert args==(2026,4101)
        def fetchone(self): return [True]
    cursor=FakeCursor()
    class FakeConn:
        def cursor(self): return cursor
    assert tts_repo.acquire_speaker_lock(FakeConn()) is True
    assert "pg_try_advisory_lock" in cursor.sql
    tts_repo.release_speaker_lock(FakeConn())
    assert "pg_advisory_unlock" in cursor.sql


def test_worker_parser():
    from app.voice_worker import build_parser
    assert build_parser().parse_args(["--once"]).once
    assert build_parser().parse_args(["--test-voice"]).test_voice
    assert build_parser().parse_args(["--recover"]).recover
    assert build_parser().parse_args(["--retry", "13"]).retry == 13
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--recover", "--retry", "3"])
