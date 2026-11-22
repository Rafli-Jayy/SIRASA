"""Notifikasi SIRASA: jalur PostgreSQL sinkron di thread listener khusus.

Patch UI-LATENCY-001C-WIN:
- Windows memakai ProactorEventLoop untuk prompt_toolkit; jangan ubah kebijakan event loop.
- Psycopg AsyncConnection tak kompatibel dengan ProactorEventLoop.
- Listener menggunakan psycopg.connect() pada thread daemon, sehingga UI tetap responsif.
- Gangguan jaringan tak mencetak pesan ke terminal fullscreen; polling UI tetap aktif.

Tidak menulis data pasien atau mengubah aturan bisnis.
"""
from __future__ import annotations

import asyncio
import os
import threading
from time import monotonic

CHANNEL = "sirasa_ui_v1"  # Nama kanal statis, bukan input petugas.
RETRY_SECONDS = 2.0
RETRY_MAX_SECONDS = 60.0
NOTIFY_TIMEOUT_SECONDS = 1.0


def publish_change(connection, scope: str) -> None:
    """Kirim notifikasi dalam transaksi audit. PostgreSQL mengirim sesudah COMMIT."""
    if scope not in ("ADMIN", "LOKET", "POLI"):
        raise ValueError("Jenis perubahan UI tidak dikenal")
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_notify(%s, %s)", (CHANNEL, scope))


class ChangeSignal:
    """Sinyal versi; event tetap dibaca ulang dari snapshot DB yang sah."""

    def __init__(self):
        self.version = 0
        self._event = asyncio.Event()
        # Diagnostik internal, tanpa menyisipkan output ke terminal interaktif.
        self.listener_connected = False
        self.listener_error: str | None = None

    def mark(self) -> None:
        self.version += 1
        self._event.set()

    def connected(self) -> None:
        self.listener_connected = True
        self.listener_error = None
        # Saat reconnect, minta refresh agar event yang terlewat ditangkap polling.
        self.mark()

    def disconnected(self, error_class: str) -> None:
        self.listener_connected = False
        self.listener_error = error_class

    async def wait(self, seen: int, timeout: float) -> int:
        """Wake-up oleh NOTIFY, atau oleh batas polling cadangan."""
        self._event.clear()
        if self.version != seen:
            return self.version
        try:
            await asyncio.wait_for(self._event.wait(), timeout=max(0.01, timeout))
        except asyncio.TimeoutError:
            pass
        return self.version


def _receive_changes(signal: ChangeSignal, loop, stop: threading.Event, psycopg, settings_factory) -> None:
    """Thread tunggal pemantau LISTEN; tidak menyentuh prompt_toolkit lintas-thread."""
    failures = 0

    def notify_ui(method, *args):
        try:
            loop.call_soon_threadsafe(method, *args)
        except RuntimeError:
            # Event loop sudah ditutup saat aplikasi keluar.
            stop.set()

    while not stop.is_set():
        connected_at = None
        try:
            params = settings_factory().connection_params()
            # Koneksi tambahan khusus LISTEN, terpisah dari transaksi pelayanan.
            with psycopg.connect(**params, autocommit=True) as conn:
                conn.execute(f"LISTEN {CHANNEL}")
                connected_at = monotonic()
                notify_ui(signal.connected)
                while not stop.is_set():
                    # Timeout pendek memungkinkan thread berhenti ketika UI ditutup.
                    for notice in conn.notifies(timeout=NOTIFY_TIMEOUT_SECONDS, stop_after=1):
                        if notice.channel == CHANNEL:
                            failures = 0
                            notify_ui(signal.mark)
        except Exception as exc:
            if stop.is_set():
                break
            # Tidak ada logging ke stdout/stderr: akan merusak layar prompt_toolkit.
            # Simpan HANYA nama kelas kesalahan, bukan DSN/password atau teks error.
            notify_ui(signal.disconnected, type(exc).__name__)
            if connected_at is not None and monotonic() - connected_at >= 15:
                failures = 0
            failures += 1
            delay = min(RETRY_SECONDS * (2 ** min(failures - 1, 5)), RETRY_MAX_SECONDS)
            stop.wait(delay)


async def listen_changes(signal: ChangeSignal) -> None:
    """Jalankan koneksi LISTEN sinkron di thread, tanpa mengubah event loop UI."""
    if os.getenv("SIRASA_NO_REALTIME", "").strip().lower() in ("1", "true", "yes"):
        return
    from .db import psycopg
    if psycopg is None:
        return
    from .config import load_settings

    loop = asyncio.get_running_loop()
    stop = threading.Event()
    worker = threading.Thread(
        target=_receive_changes,
        args=(signal, loop, stop, psycopg, load_settings),
        name="sirasa-ui-listen", daemon=True,
    )
    worker.start()
    try:
        # Task UI akan dibatalkan saat Application ditutup.
        await asyncio.Future()
    finally:
        stop.set()
        # Umumnya <= 1 detik karena notifies(timeout=1), bukan join tanpa batas.
        await asyncio.to_thread(worker.join, 2.0)
