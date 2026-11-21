"""Adapter Piper TTS offline: sintesis WAV terpisah dari pemutaran speaker.

Lapisan ini tidak mengetahui pasien, antrean, database, maupun lokasi cache.
"""
from __future__ import annotations

import json
import array
import sys
import logging
import os
import queue
import subprocess
import tempfile
import threading
import time
import wave
from dataclasses import dataclass
from pathlib import Path


class VoiceEngineError(RuntimeError):
    """Mesin suara belum siap, gagal menyintesis, atau gagal memutar audio."""


@dataclass(frozen=True)
class PiperConfig:
    executable: Path
    model: Path
    length_scale: float = 1.1
    timeout_seconds: int = 45
    volume: int = 100

    def validate(self) -> None:
        if not self.executable.is_file():
            raise VoiceEngineError("piper.exe belum ada di folder assets/tts/bin.")
        if not self.model.is_file():
            raise VoiceEngineError("Model Bahasa Indonesia Piper belum tersedia.")
        if not self.model.with_name(self.model.name + ".json").is_file():
            raise VoiceEngineError("Konfigurasi model ONNX (.onnx.json) belum tersedia.")
        if not 0.5 <= self.length_scale <= 2.0:
            raise VoiceEngineError("TTS_LENGTH_SCALE harus di antara 0.5 dan 2.0.")
        if type(self.volume) is not int or not 0 <= self.volume <= 100:
            raise VoiceEngineError("Volume harus 0–100 persen.")
        if not 1 <= self.timeout_seconds <= 300:
            raise VoiceEngineError("TTS_TIMEOUT_SECONDS harus di antara 1 dan 300.")


def valid_wav(path: Path) -> bool:
    """Hanya menerima WAV yang dapat dibuka dan berisi sampel suara."""
    if not path.is_file():
        return False
    try:
        with wave.open(str(path), "rb") as wav:
            return (wav.getnframes() > 0 and wav.getframerate() > 0
                    and wav.getnchannels() > 0 and wav.getsampwidth() > 0)
    except (OSError, EOFError, wave.Error):
        return False


def scale_pcm16(source: Path, destination: Path, volume: int) -> None:
    """Piper PCM16 little-endian; tidak mengubah volume OS atau sumber WAV."""
    if type(volume) is not int or not 0 <= volume <= 100:
        raise VoiceEngineError("Volume harus 0–100 persen.")
    try:
        with wave.open(str(source), 'rb') as src:
            if src.getsampwidth()!=2 or src.getcomptype()!='NONE':
                raise VoiceEngineError("Volume memerlukan WAV PCM16.")
            with wave.open(str(destination), 'wb') as dst:
                dst.setparams(src.getparams())
                while True:
                    frames=src.readframes(8192)
                    if not frames: break
                    samples=array.array('h'); samples.frombytes(frames)
                    if sys.byteorder!='little': samples.byteswap()
                    scaled=array.array('h',(int(x*volume/100) for x in samples))
                    if sys.byteorder!='little': scaled.byteswap()
                    dst.writeframesraw(scaled.tobytes())
    except (OSError, EOFError, ValueError, wave.Error) as exc:
        raise VoiceEngineError("Audio tidak dapat disesuaikan volumenya.") from exc


class PiperVoiceEngine:
    def __init__(self, config: PiperConfig, *, runner=None, player=None):
        self.config = config
        self._runner = runner or subprocess.run
        self._player = player

    def _check_message(self, message: str) -> None:
        self.config.validate()
        if not isinstance(message, str) or not message.strip() or len(message) > 500:
            raise VoiceEngineError("Teks pengumuman tidak valid.")

    def _check_player(self) -> None:
        if self._player is None and os.name != "nt":
            raise VoiceEngineError("Pemutar audio Piper SIRASA memerlukan Windows.")

    def validate_request(self, message: str) -> None:
        """Pastikan teks, model, dan pemutar siap sebelum mulai."""
        self._check_message(message)
        self._check_player()

    def synthesize_wav(self, message: str, wav_path: Path) -> None:
        """Jalankan Piper sekali untuk menghasilkan satu WAV yang valid."""
        self._check_message(message)
        command = [
            str(self.config.executable), "--model", str(self.config.model),
            "--output_file", str(wav_path), "--length_scale",
            str(self.config.length_scale),
        ]
        try:
            result = self._runner(
                command, input=message, text=True, encoding="utf-8",
                capture_output=True, timeout=self.config.timeout_seconds,
                cwd=str(self.config.executable.parent), check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise VoiceEngineError("Piper gagal dijalankan atau melewati batas waktu.") from exc
        if result.returncode != 0 or not wav_path.is_file():
            raise VoiceEngineError("Piper tidak berhasil menghasilkan audio.")
        if not valid_wav(wav_path):
            raise VoiceEngineError("File audio WAV tidak valid.")

    def play_wav(self, wav_path: Path) -> None:
        if self.config.volume == 100:
            self._play_file(wav_path)
            return
        with tempfile.TemporaryDirectory(prefix="sirasa_volume_") as folder:
            adjusted = Path(folder) / "volume.wav"
            scale_pcm16(wav_path, adjusted, self.config.volume)
            self._play_file(adjusted)

    def _play_file(self, wav_path: Path) -> None:
        """Putar WAV yang sudah ada tanpa memuat ulang model Piper."""
        self._check_player()
        if not valid_wav(wav_path):
            raise VoiceEngineError("File audio WAV tidak valid.")
        try:
            if self._player is not None:
                self._player(wav_path)
            else:
                import winsound
                winsound.PlaySound(
                    str(wav_path), winsound.SND_FILENAME | winsound.SND_SYNC
                )
        except (OSError, RuntimeError) as exc:
            raise VoiceEngineError("Audio gagal diputar melalui speaker Windows.") from exc

    def speak(self, message: str) -> None:
        """Alur produksi tetap: sintesis WAV sementara, lalu pemutaran sinkron."""
        self.validate_request(message)
        with tempfile.TemporaryDirectory(prefix="sirasa_tts_") as folder:
            wav_path = Path(folder) / "announcement.wav"
            self.synthesize_wav(message, wav_path)
            self.play_wav(wav_path)


# Mode ini dipakai oleh worker antrean, bukan oleh cache --test-voice.
# Piper menerima satu objek JSON per baris dan mengembalikan path WAV di stdout.
_LOG = logging.getLogger(__name__)


class PersistentPiperVoiceEngine(PiperVoiceEngine):
    """Satu proses Piper untuk banyak pengumuman.

    Setiap request mendapat file WAV sendiri. Proses stdout dibaca oleh thread
    khusus agar request dapat diberi timeout meski Piper macet pada Windows.
    Jika proses bermasalah saat pengumuman LIVE, pemutaran turun ke mode lama;
    tidak pernah memutar WAV lama atau file yang belum selesai dibuat.
    """

    def __init__(self, config: PiperConfig, *, popen_factory=None,
                 runner=None, player=None):
        super().__init__(config, runner=runner, player=player)
        self._popen_factory = popen_factory or subprocess.Popen
        self._process = None
        self._reader = None
        self._lines = queue.Queue()
        self._lock = threading.RLock()
        self._legacy_mode = False
        self.phase_callback = None  # Opsional: pelaporan runtime launcher.

    @property
    def using_legacy_fallback(self) -> bool:
        return self._legacy_mode

    def start(self) -> None:
        """Nyalakan Piper satu kali (loading model selesai saat request pertama)."""
        with self._lock:
            self.config.validate()
            if self._legacy_mode:
                return  # Mode cadangan aktif hingga worker di-restart.
            if self._process is not None and self._process.poll() is None:
                return
            self._stop_process()
            command = [
                str(self.config.executable),
                "--model", str(self.config.model),
                "--length_scale", str(self.config.length_scale),
                "--json-input",
            ]
            try:
                process = self._popen_factory(
                    command,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    encoding="utf-8",
                    bufsize=1,
                    cwd=str(self.config.executable.parent),
                )
            except OSError as exc:
                raise VoiceEngineError("Piper persistent tidak dapat dijalankan.") from exc
            if process.stdin is None or process.stdout is None:
                try:
                    process.terminate()
                except OSError:
                    pass
                raise VoiceEngineError("Pipa masukan/keluaran Piper tidak tersedia.")
            self._process = process
            self._lines = queue.Queue()
            self._reader = threading.Thread(
                target=self._read_stdout,
                args=(process, self._lines),
                name="sirasa-piper-output",
                daemon=True,
            )
            self._reader.start()

    @staticmethod
    def _read_stdout(process, lines: queue.Queue) -> None:
        """Baca output Piper di thread terpisah supaya timeout berlaku di Windows."""
        try:
            for line in process.stdout:
                lines.put(line.rstrip("\r\n"))
        except (OSError, ValueError):
            pass  # Proses ditutup ketika worker selesai atau timeout.
        finally:
            lines.put(None)  # EOF: Piper telah keluar / koneksi terputus.

    def synthesize_wav(self, message: str, wav_path: Path) -> None:
        """Satu request JSON -> satu WAV; tidak menutup proses Piper."""
        with self._lock:
            self._check_message(message)
            wav_path = Path(wav_path).resolve()
            self.start()
            try:
                wav_path.unlink(missing_ok=True)  # Jangan sampai memutar file lama.
                request = json.dumps({
                    "text": message,
                    "output_file": str(wav_path),
                }, ensure_ascii=False)
                self._process.stdin.write(request + "\n")
                self._process.stdin.flush()
            except (OSError, ValueError, BrokenPipeError) as exc:
                self._stop_process()
                raise VoiceEngineError("Tidak dapat mengirim teks ke Piper persistent.") from exc

            deadline = time.monotonic() + self.config.timeout_seconds
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._stop_process()
                    raise VoiceEngineError("Piper persistent melewati batas waktu sintesis.")
                try:
                    output = self._lines.get(timeout=remaining)
                except queue.Empty as exc:
                    self._stop_process()
                    raise VoiceEngineError("Piper persistent melewati batas waktu sintesis.") from exc
                if output is None:
                    self._stop_process()
                    raise VoiceEngineError("Piper persistent berhenti saat membuat audio.")
                # Piper C++ mengirim nama file WAV setelah penulisan selesai.
                if os.path.normcase(os.path.abspath(output.strip('"'))) != os.path.normcase(str(wav_path)):
                    continue
                if not valid_wav(wav_path):
                    self._stop_process()
                    raise VoiceEngineError("WAV keluaran Piper persistent rusak/kosong.")
                return

    def _phase(self, phase: str) -> None:
        if self.phase_callback is not None:
            self.phase_callback(phase)

    def _prepare_wav(self, message: str, wav_path: Path) -> None:
        self._phase("SYNTHESIZING")
        if self._legacy_mode:
            super().synthesize_wav(message, wav_path)
        else:
            try:
                self.synthesize_wav(message, wav_path)
            except VoiceEngineError as exc:
                self._legacy_mode = True
                self._stop_process()
                _LOG.warning("Piper persistent gagal (%s). Menggunakan Piper biasa untuk "
                             "panggilan berikutnya juga.", exc)
                super().synthesize_wav(message, wav_path)

    def warm_up(self) -> None:
        """Sintesis senyap; tidak memutar audio atau membuat event database."""
        message = "Persiapan suara SIRASA."
        with self._lock:
            self.validate_request(message)
            with tempfile.TemporaryDirectory(prefix="sirasa_tts_warmup_") as folder:
                wav=Path(folder) / "warmup.wav"
                self._prepare_wav(message, wav)
                if self.config.volume != 100:
                    scale_pcm16(wav,Path(folder)/"scaled.wav",self.config.volume)

    def speak(self, message: str) -> None:
        """Pengumuman live: persistent lebih dulu, mode lama sebagai cadangan."""
        with self._lock:
            self.validate_request(message)
            with tempfile.TemporaryDirectory(prefix="sirasa_tts_") as folder:
                wav_path = Path(folder) / "announcement.wav"
                self._prepare_wav(message, wav_path)
                self._phase("PLAYING")
                self.play_wav(wav_path)

    def preview(self, message: str, before_play) -> bool:
        """Uji suara: ulangi cek antrean setelah sintesis, sebelum playback."""
        with self._lock:
            self.validate_request(message)
            with tempfile.TemporaryDirectory(prefix="sirasa_tts_preview_") as folder:
                wav_path = Path(folder) / "preview.wav"
                self._prepare_wav(message, wav_path)
                if not before_play():
                    return False
                self._phase("PLAYING")
                self.play_wav(wav_path)
                return True

    def _stop_process(self) -> None:
        """Tutup proses tanpa membiarkannya berjalan setelah worker dihentikan."""
        process = self._process
        self._process = None
        if process is None:
            return
        try:
            if process.stdin is not None:
                process.stdin.close()
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
        finally:
            if process.stdout is not None:
                try:
                    process.stdout.close()
                except OSError:
                    pass

    def close(self) -> None:
        with self._lock:
            self._stop_process()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()
