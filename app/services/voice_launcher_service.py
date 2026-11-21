"""Supervisor lokal worker: tidak mengelola worker dari terminal/database lain."""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

from ..config import PROJECT_ROOT

# Nilai sederhana untuk UI. None berarti launcher tidak dipakai.
_STATE = None
_LABELS = {
    "CLIENT": ("muted", "TTS eksternal: belum diketahui"),
    "STARTING": ("warning", "TTS memulai"),
    "WARMING": ("warning", "TTS menyiapkan model"),
    "READY": ("success", "TTS siap sintesis"),
    "READY_FALLBACK": ("warning", "TTS siap (fallback)"),
    "SYNTHESIZING": ("number", "TTS sintesis"),
    "PLAYING": ("number", "TTS memutar"),
    "EVENT_FAILED": ("error", "TTS terakhir gagal"),
    "FAILED": ("error", "TTS tidak siap; cek log"),
    "LOG_FAILED": ("error", "TTS gagal membuka log"),
    "EXTERNAL": ("warning", "TTS lock dimiliki worker lain"),
    "STOPPING": ("muted", "TTS berhenti"),
}


def local_status():
    """Status terakhir yang dilaporkan worker lokal, bukan health check global."""
    return _LABELS.get(_STATE)


def set_state(value):
    global _STATE
    _STATE = value


class ManagedVoice:
    def __init__(self, *, root=PROJECT_ROOT, shutdown_timeout=150,
                 command=None, restart_limit=1):
        self.root = Path(root)
        self.shutdown_timeout = shutdown_timeout
        self.command = command or [sys.executable, '-u', '-m', 'app.voice_worker', '--managed']
        self.restart_limit = restart_limit
        self.stop = threading.Event()
        self._finished = threading.Event()
        self.thread = None
        self.log_path = None
        self.log = logging.Logger('sirasa-voice-launcher')

    def __enter__(self):
        set_state('STARTING')
        try:
            folder = self.root / 'logs'
            folder.mkdir(exist_ok=True)
            self.log_path = folder / f'voice-worker-{os.getpid()}-{time.time_ns()}.log'
            handler = RotatingFileHandler(self.log_path, maxBytes=1_000_000,
                                          backupCount=2, encoding='utf-8')
            handler.setFormatter(logging.Formatter('%(asctime)s %(message)s'))
            self.log.addHandler(handler)
        except OSError:
            set_state('LOG_FAILED')
            return self
        self.thread = threading.Thread(target=self._run_supervisor, name='sirasa-voice-supervisor')
        self.thread.start()
        return self

    def _run_supervisor(self):
        try:
            self._supervise()
        finally:
            self._finished.set()

    def _read(self, process):
        for raw in process.stdout:
            line = raw.rstrip('\r\n')
            if line.startswith('@SIRASA_VOICE '):
                state = line.split(' ', 1)[1]
                if state in _LABELS:
                    set_state(state)
            self.log.info('%s', line)

    def _shutdown(self, process):
        # Pipe EOF meminta worker berhenti setelah event berjalan selesai.
        if process.stdin is not None:
            try:
                process.stdin.close()
            except OSError:
                pass
        try:
            process.wait(timeout=self.shutdown_timeout)
        except subprocess.TimeoutExpired:
            if process.poll() is not None:
                return
            self.log.warning('Timeout shutdown; menghentikan tree proses milik launcher.')
            if os.name == 'nt':
                try:
                    subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                                   capture_output=True, timeout=10, check=False,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            else:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if process.poll() is None:
                process.kill()
            process.wait()

    def _supervise(self):
        child = None
        try:
            for attempt in range(self.restart_limit + 1):
                if self.stop.is_set():
                    break
                set_state('STARTING')
                options = ({'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt'
                           else {'start_new_session': True})
                try:
                    child = subprocess.Popen(self.command, cwd=self.root, stdin=subprocess.PIPE,
                                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                             text=True, encoding='utf-8', errors='replace',
                                             env={**os.environ, 'PYTHONIOENCODING':'utf-8'},
                                             bufsize=1, **options)
                except OSError:
                    self.log.error('Proses worker tidak dapat dijalankan.')
                    set_state('FAILED')
                    break
                reader = threading.Thread(target=self._read, args=(child,), daemon=True)
                reader.start()
                while child.poll() is None and not self.stop.wait(.2):
                    pass
                if self.stop.is_set() and child.poll() is None:
                    set_state('STOPPING')
                    self._shutdown(child)
                code = child.wait()
                reader.join(timeout=2)
                if child.stdin and not child.stdin.closed:
                    child.stdin.close()
                if not reader.is_alive():
                    child.stdout.close()
                self.log.info('Worker selesai (kode %s).', code)
                if self.stop.is_set():
                    break
                if code == 2:
                    set_state('EXTERNAL' if _STATE == 'EXTERNAL' else 'FAILED')
                    break  # Jangan rebut lock atau restart terus-menerus.
                set_state('FAILED')
                if code in (0, 1) or attempt >= self.restart_limit:
                    break  # Kesalahan konfigurasi/koneksi tidak diulang otomatis.
                self.log.warning('Worker crash; satu percobaan restart terbatas.')
                if self.stop.wait(2):
                    break
        except Exception:
            self.log.error('Supervisor gagal mengelola worker; periksa log dan proses lokal.')
            set_state('FAILED')
        finally:
            if child is not None and child.poll() is None:
                try:
                    self._shutdown(child)
                except OSError:
                    self.log.error('Penghentian worker tidak berhasil; periksa proses lokal.')

    def __exit__(self, *_):
        # Tunggu cleanup supervisor, bukan join yang langsung terputus oleh Ctrl+C.
        # Jangan melepas handler sebelum cleanup selesai.
        announced = False
        while True:
            try:
                self.stop.set()
                if self.thread is not None and not self._finished.is_set():
                    if not announced:
                        announced = True
                        print("Menutup Voice Worker; menunggu pengumuman dan cleanup selesai.", flush=True)
                    if not self._finished.wait(timeout=.2):
                        continue
                if self.thread is not None:
                    self.thread.join()  # Supervisor telah menyelesaikan cleanup.
                break
            except KeyboardInterrupt:
                if not announced:
                    announced = True
                    print("Menutup Voice Worker; menunggu pengumuman dan cleanup selesai.", flush=True)
                # Ctrl+C tambahan tidak boleh membatalkan penghentian teratur.
        for handler in self.log.handlers[:]:
            handler.close()
            self.log.removeHandler(handler)
        set_state(None)
