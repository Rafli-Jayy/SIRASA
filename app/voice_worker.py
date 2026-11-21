"""Titik masuk suara offline: python -m app.voice_worker [--once|--recover|--retry ID]."""
from __future__ import annotations

import argparse
import os
import sys
import threading
import time
import tempfile
from pathlib import Path

from .config import ConfigurationError, load_settings
from .utils.tts_engine import PiperVoiceEngine, PersistentPiperVoiceEngine, VoiceEngineError
from .db import (DatabaseConnectionError, DatabaseDependencyError,
                 PsycopgError, open_connection)
from .repositories import tts_repo as repo
from .services.voice_service import VoiceValidationError, load_voice_settings
from .services.voice_test_service import test_voice
from .services.voice_worker_service import process_one
from .repositories import voice_config_repo
from .services.voice_runtime_service import VoiceRuntime


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Pemutar pengumuman antrean offline SIRASA")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--managed", action="store_true", help=argparse.SUPPRESS)
    group.add_argument("--once", action="store_true", help="Proses maksimal satu event lalu keluar")
    group.add_argument("--check", action="store_true", help="Periksa keberadaan engine/model Piper")
    group.add_argument("--test-voice", action="store_true", help="Putar contoh audio tanpa database")
    group.add_argument("--test-persistent", action="store_true", help="Bandingkan dua nomor dengan satu proses Piper")
    group.add_argument("--recover", action="store_true", help="Tandai proses terputus menjadi GAGAL; tidak memutar")
    group.add_argument("--retry", type=int, metavar="ID", help="Antrekan ulang event GAGAL yang masih relevan")
    return parser


def run(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    stop = threading.Event()
    def status(value):
        if args.managed:
            print(f"@SIRASA_VOICE {value}", flush=True)
    if args.managed:
        # EOF dari launcher: selesai event aktif, jangan claim event berikutnya.
        def watch_parent():
            try:
                while os.read(sys.stdin.fileno(), 1):
                    pass
            except (OSError, ValueError):
                pass
            finally:
                stop.set()
        threading.Thread(target=watch_parent, daemon=True).start()
        status("STARTING")
    try:
        settings = load_settings()  # Memuat .env untuk koneksi DAN opsi TTS.
        voice_settings = load_voice_settings()
        if args.check:
            voice_settings.piper.validate()
            print("File Piper dan model Bahasa Indonesia ditemukan (audio belum diputar).")
            return 0
        if args.test_voice:
            engine = PiperVoiceEngine(voice_settings.piper)
            result = test_voice(engine)
            print("Audio tes dari cache lokal." if result.from_cache
                  else "Audio tes baru berhasil dibuat.")
            print(f"Waktu persiapan audio: {result.preparation_seconds:.2f} detik")
            print(f"Durasi pemutaran: {result.playback_seconds:.2f} detik")
            print("Pengujian audio selesai.")
            return 0
        if args.test_persistent:
            return test_persistent_voice(voice_settings.piper)
        if not args.recover and args.retry is None:
            voice_settings.piper.validate()
        engine = PersistentPiperVoiceEngine(voice_settings.piper)

        with open_connection(settings) as conn:
            if not repo.acquire_speaker_lock(conn):
                status("EXTERNAL")
                print("Worker suara lain sedang aktif. Hanya satu pemutar yang diperbolehkan.")
                return 2
            conn.commit()
            runtime = None
            try:
                if args.recover:
                    total = repo.recover_interrupted(conn)
                    conn.commit()
                    print(f"{total} event terputus ditandai GAGAL; tidak diputar ulang otomatis.")
                    return 0
                if args.retry is not None:
                    if args.retry <= 0:
                        print("ID event harus positif.")
                        return 2
                    updated = repo.retry_failed_if_current(conn, args.retry)
                    conn.commit()
                    print("Event dimasukkan ke antrean ulang." if updated
                          else "Event tidak ditemukan, bukan GAGAL, atau panggilan sudah tidak relevan.")
                    return 0 if updated else 2
                if args.managed:
                    if stop.is_set():
                        return 0
                    status("WARMING")
                    engine.warm_up()
                    engine.phase_callback = status
                    status("READY_FALLBACK" if engine.using_legacy_fallback else "READY")
                else:
                    engine.start()
                if not args.once and voice_config_repo.available(conn):
                    conn.commit()
                    if not args.managed:
                        engine.warm_up()
                    runtime = VoiceRuntime(conn, voice_settings.piper, engine, status,
                                           factory=PersistentPiperVoiceEngine,
                                           heartbeat_connection=lambda: open_connection(settings))
                    print("Runtime DEV-023E terdaftar; heartbeat independen aktif.", flush=True)
                elif not args.once:
                    print("Peringatan: migrasi suara belum tersedia; heartbeat terpusat nonaktif.", flush=True)
                conn.commit()
                print("SIRASA Voice Worker — satu speaker, Piper/Pocket/Sherpa. Ctrl+C untuk berhenti.")
                while not stop.is_set():
                    if runtime is not None:
                        engine = runtime.refresh()
                    result = process_one(conn, engine, on_event=runtime.set_event) if runtime else process_one(conn, engine)
                    if result != "idle":
                        print({"played":"Pengumuman diputar.", "skipped":"Panggilan lama dilewati.",
                               "failed":"Pengumuman gagal. Periksa status TTS."}[result])
                    if args.once:
                        if result == "idle":
                            print("Tidak ada panggilan menunggu.")
                        return 0
                    if result == "failed":
                        (runtime.report if runtime else status)("EVENT_FAILED")
                    elif result != "idle":
                        (runtime.report if runtime else status)("READY_FALLBACK" if engine.using_legacy_fallback else "READY")
                    if result == "idle":
                        if runtime is not None and not stop.is_set() and runtime.test_one():
                            continue
                        if args.managed:
                            stop.wait(voice_settings.poll_seconds)
                        else:
                            time.sleep(voice_settings.poll_seconds)
                status("STOPPING")
                return 0
            finally:
                if runtime is not None:
                    runtime.close()
                    engine = runtime.engine
                engine.close()
                # Advisory lock bersifat session-scoped. Koneksi akan melepasnya saat ditutup.
                try:
                    repo.release_speaker_lock(conn)
                    conn.commit()
                except PsycopgError:
                    pass
    except KeyboardInterrupt:
        print("\nWorker suara dihentikan.")
        return 0
    except (ConfigurationError, VoiceValidationError, VoiceEngineError,
            DatabaseDependencyError, DatabaseConnectionError) as exc:
        status("FAILED")
        print(f"Tidak dapat menjalankan suara: {exc}")
        return 1
    except PsycopgError:
        status("FAILED")
        print("Operasi database TTS gagal. Periksa koneksi dan skema PostgreSQL.")
        return 1
    except Exception as exc:
        if not args.managed:
            raise
        # Kode tersendiri untuk crash internal, tanpa mencetak data/koneksi.
        status("FAILED")
        print(f"Worker mengalami kesalahan internal ({type(exc).__name__}).")
        return 3


def test_persistent_voice(config) -> int:
    """Tes dua nomor yang BERBEDA tanpa database dan tanpa cache WAV."""
    messages = [
        "Nomor antrean, nol nol satu. Silakan menuju Loket satu.",
        "Nomor antrean, nol nol dua. Silakan menuju Loket satu.",
    ]
    with PersistentPiperVoiceEngine(config) as engine:
        print("Uji Piper persistent: dua nomor dengan satu proses (tanpa cache).")
        with tempfile.TemporaryDirectory(prefix="sirasa_persistent_test_") as folder:
            engine.start()
            for index, message in enumerate(messages, start=1):
                wav_path = Path(folder) / f"tes_{index}.wav"
                start = time.perf_counter()
                engine.synthesize_wav(message, wav_path)
                prepared = time.perf_counter()
                engine.play_wav(wav_path)
                played = time.perf_counter()
                print(f"Nomor {index}: sintesis {prepared-start:.2f}s, "
                      f"pemutaran {played-prepared:.2f}s")
    print("Uji selesai. Bandingkan waktu sintesis nomor 1 dan nomor 2.")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
