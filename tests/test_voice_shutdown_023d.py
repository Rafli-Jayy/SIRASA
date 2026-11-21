"""Shutdown dengan child nyata; interrupt disuntikkan ke wait di thread utama."""
import sys
from unittest.mock import Mock

import pytest

from app.services.voice_launcher_service import ManagedVoice, local_status
from test_voice_launcher_022 import wait_until


SCRIPT = (
    "import sys,time; from pathlib import Path; "
    "print('@SIRASA_VOICE READY',flush=True); sys.stdin.read(); "
    "time.sleep(.35); Path('closed').write_text('ok')"
)


def test_shutdown_survives_repeated_keyboard_interrupt(tmp_path, monkeypatch, capsys):
    with ManagedVoice(root=tmp_path, command=[sys.executable, '-u', '-c', SCRIPT],
                      shutdown_timeout=3) as worker:
        wait_until(lambda: local_status() == ('success', 'TTS siap sintesis'))
        real_wait = worker._finished.wait
        wrapped = Mock(side_effect=[KeyboardInterrupt(), KeyboardInterrupt()])

        def interrupted_wait(*args, **kwargs):
            if wrapped.call_count < 2:
                return wrapped()
            return real_wait(*args, **kwargs)

        monkeypatch.setattr(worker._finished, 'wait', interrupted_wait)
    assert wrapped.call_count == 2
    assert (tmp_path / 'closed').read_text() == 'ok'
    assert not worker.thread.is_alive()
    assert 'kode 0' in worker.log_path.read_text()
    assert not worker.log.handlers
    assert local_status() is None
    assert capsys.readouterr().out.count('Menutup Voice Worker') == 1


def test_shutdown_does_not_swallow_original_error(tmp_path):
    with pytest.raises(ValueError, match='UI gagal'):
        with ManagedVoice(root=tmp_path, command=[sys.executable, '-u', '-c', SCRIPT],
                          shutdown_timeout=3) as worker:
            wait_until(lambda: local_status() == ('success', 'TTS siap sintesis'))
            raise ValueError('UI gagal')
    assert (tmp_path / 'closed').exists()
    assert local_status() is None


def test_shutdown_when_log_cannot_open(tmp_path):
    (tmp_path / 'logs').write_text('not a directory')
    with ManagedVoice(root=tmp_path) as worker:
        assert worker.thread is None
    assert local_status() is None
