"""Tes cache WAV tanpa memerlukan Piper asli atau speaker Windows."""
import subprocess
import wave
from pathlib import Path

import pytest

from app.services.voice_test_service import TEST_MESSAGE, test_voice as play_test
from app.utils.tts_engine import PiperConfig, PiperVoiceEngine, VoiceEngineError


def make_engine(tmp_path):
    bin_folder = tmp_path / "bin"
    model_folder = tmp_path / "models"
    bin_folder.mkdir()
    model_folder.mkdir()
    binary = bin_folder / "piper.exe"
    model = model_folder / "id_ID-news_tts-medium.onnx"
    config_json = model_folder / (model.name + ".json")
    binary.write_bytes(b"mock-piper")
    model.write_bytes(b"mock-model-1")
    config_json.write_text("{}", encoding="utf-8")
    calls = []
    playback = []

    def fake_runner(command, **kwargs):
        calls.append(kwargs["input"])
        destination = Path(command[command.index("--output_file") + 1])
        with wave.open(str(destination), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(22050)
            out.writeframes(b"\0\0" * 100)
        return subprocess.CompletedProcess(command, 0)

    engine = PiperVoiceEngine(
        PiperConfig(binary, model), runner=fake_runner,
        player=lambda file: playback.append(file.read_bytes()),
    )
    return engine, calls, playback, model


def test_first_run_synthesizes_and_second_uses_cache(tmp_path):
    engine, calls, playback, _ = make_engine(tmp_path)
    cache = tmp_path / "cache"
    first = play_test(engine, cache)
    second = play_test(engine, cache)
    assert first.from_cache is False
    assert second.from_cache is True
    assert calls == [TEST_MESSAGE]
    assert len(playback) == 2 and playback[0] == playback[1]
    assert first.preparation_seconds >= 0 and second.playback_seconds >= 0


def test_corrupt_cached_wav_is_rebuilt(tmp_path):
    engine, calls, _, _ = make_engine(tmp_path)
    cache = tmp_path / "cache"
    play_test(engine, cache)
    file = next(cache.glob("*.wav"))
    file.write_bytes(b"corrupt")
    result = play_test(engine, cache)
    assert result.from_cache is False
    assert len(calls) == 2


def test_change_of_model_or_message_invalidates_cache(tmp_path):
    engine, calls, _, model = make_engine(tmp_path)
    cache = tmp_path / "cache"
    play_test(engine, cache)
    model.write_bytes(b"mock-model-2-but-different")
    play_test(engine, cache)
    play_test(engine, cache, message="Tes alternatif.")
    assert len(calls) == 3
    assert len(list(cache.glob("*.wav"))) == 3


def test_failed_synthesis_does_not_cache_broken_wav(tmp_path):
    engine, _, playback, _ = make_engine(tmp_path)
    def fail(command, **kwargs):
        return subprocess.CompletedProcess(command, 1)
    engine._runner = fail
    cache = tmp_path / "cache"
    with pytest.raises(VoiceEngineError, match="tidak berhasil"):
        play_test(engine, cache)
    assert not list(cache.rglob("*.wav"))
    assert playback == []


def test_cache_only_applies_to_test_not_normal_speak(tmp_path):
    engine, calls, _, _ = make_engine(tmp_path)
    cache = tmp_path / "cache"
    play_test(engine, cache)
    engine.speak("Nomor antrean nol nol dua")
    assert len(calls) == 2
    assert calls[1] == "Nomor antrean nol nol dua"


def test_invalid_message_never_uses_existing_cache(tmp_path):
    engine, _, _, _ = make_engine(tmp_path)
    with pytest.raises(VoiceEngineError, match="tidak valid"):
        play_test(engine, tmp_path / "cache", message="")
