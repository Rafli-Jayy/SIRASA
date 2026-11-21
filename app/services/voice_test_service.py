"""Tes Piper tanpa database: sekali sintesis, berikutnya pakai WAV lokal.

Cache hanya dipakai oleh --test-voice. Pengumuman pasien tetap dibuat dari
panggilan baru agar hasilnya tidak tertukar dengan nomor antrean lain.
"""
from __future__ import annotations

import hashlib
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from ..utils.tts_engine import PiperVoiceEngine, VoiceEngineError, valid_wav


TEST_MESSAGE = (
    "Tes suara SIRASA. Nomor antrean nol nol satu. "
    "Silakan menuju Loket satu."
)


@dataclass(frozen=True)
class VoiceTestResult:
    from_cache: bool
    preparation_seconds: float
    playback_seconds: float


def default_cache_directory() -> Path:
    """Folder cache tetap per pengguna Windows; tidak menyentuh folder proyek."""
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return Path(base) / "SIRASA" / "tts-cache"


def _cache_file_for(engine: PiperVoiceEngine, message: str, folder: Path) -> Path:
    """Ganti nama cache jika teks, model, executable, atau kecepatan berubah."""
    config = engine.config
    config_file = config.model.with_name(config.model.name + ".json")
    fingerprints = []
    for file in (config.executable, config.model, config_file):
        stat = file.stat()
        fingerprints.append((str(file.resolve()), stat.st_size, stat.st_mtime_ns))
    key = hashlib.sha256(repr((message, config.length_scale, fingerprints)).encode("utf-8"))
    return folder / ("test-" + key.hexdigest()[:24] + ".wav")


def test_voice(engine: PiperVoiceEngine, cache_dir: Path | None = None,
               message: str = TEST_MESSAGE) -> VoiceTestResult:
    """Ukur waktu menyiapkan audio hingga sebelum speaker mulai diputar.

    Saat cache tidak bisa ditulis, tes tetap berfungsi melalui WAV sementara.
    """
    start = time.perf_counter()
    engine.validate_request(message)
    folder = cache_dir if cache_dir is not None else default_cache_directory()
    try:
        cache_file = _cache_file_for(engine, message, folder)
        if valid_wav(cache_file):
            before_play = time.perf_counter()
            engine.play_wav(cache_file)
            return VoiceTestResult(True, before_play - start, time.perf_counter() - before_play)
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="build-", dir=folder) as temp_dir:
            wav_path = Path(temp_dir) / "test.wav"
            engine.synthesize_wav(message, wav_path)
            try:
                os.replace(wav_path, cache_file)  # Berkas cache tidak pernah setengah jadi.
            except OSError:
                # Boleh saja tes sekali tanpa cache (mis. folder Windows dibatasi).
                before_play = time.perf_counter()
                engine.play_wav(wav_path)
                return VoiceTestResult(False, before_play - start, time.perf_counter() - before_play)
        before_play = time.perf_counter()
        engine.play_wav(cache_file)
        return VoiceTestResult(False, before_play - start, time.perf_counter() - before_play)
    except OSError:
        # Akses folder cache mungkin ditolak. Jangan menggagalkan fitur tes suara.
        with tempfile.TemporaryDirectory(prefix="sirasa_tts_") as temp_dir:
            wav_path = Path(temp_dir) / "test.wav"
            engine.synthesize_wav(message, wav_path)
            before_play = time.perf_counter()
            engine.play_wav(wav_path)
            return VoiceTestResult(False, before_play - start, time.perf_counter() - before_play)
