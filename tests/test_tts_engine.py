import subprocess
import wave
from pathlib import Path

import pytest

from app.core.tts_engine import PiperConfig, PiperVoiceEngine, VoiceEngineError


def make_cfg(tmp_path):
    bin_dir = tmp_path / "bin"
    model_dir = tmp_path / "models"
    bin_dir.mkdir()
    model_dir.mkdir()
    exe = bin_dir / "piper.exe"
    model = model_dir / "id_ID-news_tts-medium.onnx"
    exe.write_bytes(b"test executable")
    model.write_bytes(b"test model")
    (model_dir / "id_ID-news_tts-medium.onnx.json").write_text("{}")
    return PiperConfig(exe, model)


def test_piper_wav_playback_uses_safe_command_and_tempfile(tmp_path):
    cfg = make_cfg(tmp_path)
    heard = []
    checked = []

    def fake_runner(command, **kwargs):
        assert isinstance(command, list) and command[0] == str(cfg.executable)
        assert kwargs["input"] == "Nomor antrean, nol nol satu."
        assert kwargs["cwd"] == str(cfg.executable.parent)
        output = Path(command[command.index("--output_file") + 1])
        checked.append(output)
        with wave.open(str(output), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(22050)
            wav.writeframes(b"\x00\x00" * 40)
        return subprocess.CompletedProcess(command, 0)

    engine = PiperVoiceEngine(cfg, runner=fake_runner,
                              player=lambda wav: heard.append(wav.read_bytes()))
    engine.speak("Nomor antrean, nol nol satu.")
    assert len(heard) == 1 and len(heard[0]) > 44
    assert not checked[0].exists()  # WAV sementara otomatis dibersihkan


def test_missing_files(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg.model.unlink()
    with pytest.raises(VoiceEngineError, match="Model"):
        PiperVoiceEngine(cfg, player=lambda _: None).speak("Halo")


def test_engine_failure_never_replays_old_wav(tmp_path):
    cfg = make_cfg(tmp_path)
    played = []
    def failed(command, **kwargs):
        return subprocess.CompletedProcess(command, 2)
    with pytest.raises(VoiceEngineError, match="tidak berhasil"):
        PiperVoiceEngine(cfg, runner=failed, player=lambda p: played.append(p)).speak("Halo")
    assert played == []


def test_empty_wav_rejected(tmp_path):
    cfg = make_cfg(tmp_path)
    def empty(command, **kwargs):
        Path(command[command.index("--output_file")+1]).write_bytes(b"")
        return subprocess.CompletedProcess(command, 0)
    with pytest.raises(VoiceEngineError):
        PiperVoiceEngine(cfg, runner=empty, player=lambda _: None).speak("Halo")


def test_timeout_is_user_friendly(tmp_path):
    cfg = make_cfg(tmp_path)
    def timed_out(command, **kwargs):
        raise subprocess.TimeoutExpired(command, 3)
    with pytest.raises(VoiceEngineError, match="batas waktu"):
        PiperVoiceEngine(cfg, runner=timed_out, player=lambda _: None).speak("Halo")


def test_reject_long_text_and_invalid_settings(tmp_path):
    cfg = make_cfg(tmp_path)
    engine = PiperVoiceEngine(cfg, player=lambda _: None)
    with pytest.raises(VoiceEngineError, match="tidak valid"):
        engine.speak("A"*501)
    with pytest.raises(VoiceEngineError):
        PiperConfig(cfg.executable, cfg.model, length_scale=0.1).validate()
