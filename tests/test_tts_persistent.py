"""Uji worker Piper persistent menggunakan proses tiruan yang memakai JSON-lines.

Tidak memerlukan piper.exe, PostgreSQL, atau speaker Windows.
"""
from __future__ import annotations

import subprocess
import sys
import textwrap
import wave
from pathlib import Path

import pytest

from app.utils.tts_engine import (
    PiperConfig, PersistentPiperVoiceEngine, VoiceEngineError, valid_wav,
)
from app.voice_worker import build_parser


def files_for_test(tmp_path):
    binary = tmp_path / "bin" / "piper.exe"
    model = tmp_path / "models" / "id_ID-news_tts-medium.onnx"
    binary.parent.mkdir()
    model.parent.mkdir()
    binary.write_bytes(b"bukan exe asli")
    model.write_bytes(b"model-palsu")
    model.with_name(model.name + ".json").write_text("{}", encoding="utf-8")
    return PiperConfig(binary, model, timeout_seconds=8)


def fake_process_factory(tmp_path, behavior="normal"):
    runner = tmp_path / "fake_json_piper.py"
    runner.write_text(textwrap.dedent('''
        import json, sys, wave
        from pathlib import Path
        for line in sys.stdin:
            if not line.strip():
                continue
            if %(behavior)r == 'fail':
                print('failed', flush=True)
                sys.exit(1)
            request = json.loads(line)
            target = Path(request['output_file'])
            with wave.open(str(target), 'wb') as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(22050)
                audio.writeframes(request['text'].encode('utf-8') + b'\\0')
            print(str(target), flush=True)
    ''' % {'behavior': behavior}), encoding="utf-8")
    processes = []

    def run_popen(command, **kwargs):
        assert "--json-input" in command
        assert "--model" in command
        child = subprocess.Popen([sys.executable, "-u", str(runner)], **kwargs)
        processes.append(child)
        return child

    return run_popen, processes


def fake_cold_runner(command, **kwargs):
    target = Path(command[command.index("--output_file") + 1])
    with wave.open(str(target), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(22050)
        output.writeframes(b"\0\0" * 120)
    return subprocess.CompletedProcess(command, 0)


def test_reuses_one_process_for_two_different_numbers(tmp_path):
    popen, processes = fake_process_factory(tmp_path)
    spoken = []
    with PersistentPiperVoiceEngine(files_for_test(tmp_path), popen_factory=popen,
                                    player=lambda wav: spoken.append(wav.read_bytes())) as engine:
        engine.start()
        engine.speak("Nomor antrean nol nol satu")
        engine.speak("Nomor antrean nol nol dua")
        assert engine.using_legacy_fallback is False
        assert len(processes) == 1
        assert len(spoken) == 2
        assert spoken[0] != spoken[1]
    assert processes[0].poll() is not None


def test_benchmark_synthesizes_two_fresh_wavs_without_cache(tmp_path):
    popen, processes = fake_process_factory(tmp_path)
    with PersistentPiperVoiceEngine(files_for_test(tmp_path), popen_factory=popen,
                                    player=lambda _: None) as engine:
        files = [tmp_path / "a.wav", tmp_path / "b.wav"]
        engine.synthesize_wav("Satu", files[0])
        engine.synthesize_wav("Dua", files[1])
        assert all(valid_wav(item) for item in files)
        assert len(processes) == 1


def test_failed_process_falls_back_once_and_never_plays_old_audio(tmp_path, caplog):
    popen, processes = fake_process_factory(tmp_path, behavior="fail")
    spoken = []
    with PersistentPiperVoiceEngine(files_for_test(tmp_path), popen_factory=popen,
                                    runner=fake_cold_runner,
                                    player=lambda wav: spoken.append(wav.read_bytes())) as engine:
        engine.speak("Nomor antrean nol nol satu")
        assert engine.using_legacy_fallback is True
        engine.speak("Nomor antrean nol nol dua")
        assert len(spoken) == 2
        assert len(processes) == 1
        assert "Menggunakan Piper biasa" in caplog.text
    assert processes[0].poll() is not None


def test_invalid_text_never_spawns_piper(tmp_path):
    popen, processes = fake_process_factory(tmp_path)
    with PersistentPiperVoiceEngine(files_for_test(tmp_path), popen_factory=popen,
                                    player=lambda _: None) as engine:
        with pytest.raises(VoiceEngineError, match="tidak valid"):
            engine.speak("\n")
        assert processes == []


def test_parser_supports_persistent_benchmark():
    assert build_parser().parse_args(["--test-persistent"]).test_persistent
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--test-persistent", "--test-voice"])
