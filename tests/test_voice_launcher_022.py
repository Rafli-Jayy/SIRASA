"""Supervisor diuji dengan proses Python nyata, tanpa DB atau speaker."""
import sys
import time
from pathlib import Path
from unittest.mock import Mock

from app.services.voice_launcher_service import ManagedVoice, local_status, set_state
from app.utils.tts_engine import PersistentPiperVoiceEngine
from test_tts_persistent import files_for_test, fake_process_factory


def wait_until(predicate, timeout=6):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.02)
    assert predicate()


def test_managed_child_reports_ready_and_stops_on_eof(tmp_path):
    script = "import sys; from pathlib import Path; print('@SIRASA_VOICE READY',flush=True); sys.stdin.read(); Path('closed').write_text('ok')"
    with ManagedVoice(root=tmp_path, command=[sys.executable,'-u','-c',script], shutdown_timeout=3) as worker:
        wait_until(lambda: local_status() == ('success','TTS siap sintesis'))
        assert not (tmp_path/'closed').exists()
    assert (tmp_path/'closed').read_text() == 'ok'
    assert local_status() is None
    assert 'READY' in worker.log_path.read_text()
    assert 'kode 0' in worker.log_path.read_text()


def test_external_lock_no_restart(tmp_path):
    script = "import sys; print('@SIRASA_VOICE EXTERNAL',flush=True); sys.exit(2)"
    with ManagedVoice(root=tmp_path, command=[sys.executable,'-u','-c',script]) as worker:
        wait_until(lambda: worker.thread is not None and not worker.thread.is_alive())
        assert local_status()[1] == 'TTS lock dimiliki worker lain'
    assert worker.log_path.read_text().count('Worker selesai') == 1


def test_unexpected_exit_restarts_only_once(tmp_path):
    script = "import sys; from pathlib import Path; p=Path('count'); p.write_text(str(int(p.read_text())+1) if p.exists() else '1'); sys.exit(9)"
    with ManagedVoice(root=tmp_path, command=[sys.executable,'-u','-c',script]) as worker:
        wait_until(lambda: not worker.thread.is_alive())
        assert local_status()[0] == 'error'
    assert (tmp_path/'count').read_text() == '2'
    assert worker.log_path.read_text().count('restart terbatas') == 1


def test_expected_startup_failure_not_retried(tmp_path):
    with ManagedVoice(root=tmp_path,command=[sys.executable,'-c','raise SystemExit(1)']) as worker:
        wait_until(lambda: not worker.thread.is_alive())
        assert local_status()[0] == 'error'
    assert worker.log_path.read_text().count('Worker selesai') == 1


def test_warmup_silent_and_reuses_engine(tmp_path):
    factory, processes = fake_process_factory(tmp_path)
    events=[]; played=[]
    with PersistentPiperVoiceEngine(files_for_test(tmp_path), popen_factory=factory, player=lambda p: played.append(p.read_bytes())) as engine:
        engine.warm_up()
        assert played == []
        engine.phase_callback = events.append
        engine.speak('Nomor antrean satu')
        assert events == ['SYNTHESIZING','PLAYING']
        assert len(processes) == len(played) == 1
    assert processes[0].poll() is not None


def test_client_mode_no_worker(monkeypatch):
    from app import launcher, main
    seen=[]
    monkeypatch.setattr(main,'main',lambda:seen.append(local_status()))
    monkeypatch.setattr(launcher,'load_dotenv',lambda *a,**kw:None)
    start=Mock(side_effect=AssertionError('client tidak membuat worker'))
    monkeypatch.setattr(launcher,'ManagedVoice',start)
    launcher.run(['--client'])
    assert seen == [('muted','TTS eksternal: belum diketahui')]
    assert local_status() is None
    start.assert_not_called()


def test_managed_worker_parser_exclusive():
    import pytest
    from app.voice_worker import build_parser
    assert build_parser().parse_args(['--managed']).managed
    with pytest.raises(SystemExit):
        build_parser().parse_args(['--managed','--recover'])


def managed_worker_mocks(monkeypatch, *, lock):
    from app import voice_worker as w
    conn = Mock()
    manager = Mock()
    manager.__enter__=Mock(return_value=conn)
    manager.__exit__=Mock(return_value=False)
    engine=Mock(using_legacy_fallback=False)
    monkeypatch.setattr(w, 'load_settings', lambda: Mock())
    monkeypatch.setattr(w, 'load_voice_settings', lambda: Mock(poll_seconds=.2))
    monkeypatch.setattr(w, 'PersistentPiperVoiceEngine', lambda _: engine)
    monkeypatch.setattr(w, 'open_connection', lambda _: manager)
    monkeypatch.setattr(w.repo, 'acquire_speaker_lock', lambda _: lock)
    monkeypatch.setattr(w.voice_config_repo, 'available', lambda _: False)
    release = Mock()
    monkeypatch.setattr(w.repo, 'release_speaker_lock', release)
    monkeypatch.setattr(w.threading, 'Thread', lambda *a,**kw: Mock())
    return w, conn, engine, release


def test_managed_worker_lock_before_warmup(monkeypatch, capsys):
    w, conn, engine, release = managed_worker_mocks(monkeypatch, lock=False)
    assert w.run(['--managed']) == 2
    assert '@SIRASA_VOICE EXTERNAL' in capsys.readouterr().out
    engine.warm_up.assert_not_called()
    release.assert_not_called()


def test_managed_worker_ready_only_after_warmup(monkeypatch, capsys):
    w, conn, engine, release = managed_worker_mocks(monkeypatch, lock=True)
    def process(connection, voice):
        engine.warm_up.assert_called_once()
        voice.phase_callback('SYNTHESIZING')
        voice.phase_callback('PLAYING')
        raise KeyboardInterrupt
    monkeypatch.setattr(w,'process_one',process)
    assert w.run(['--managed']) == 0
    report=capsys.readouterr().out
    assert report.index('@SIRASA_VOICE WARMING') < report.index('@SIRASA_VOICE READY') < report.index('@SIRASA_VOICE PLAYING')
    release.assert_called_once_with(conn)
    engine.close.assert_called_once()
