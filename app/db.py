"""Buka koneksi PostgreSQL; pisahkan kesalahan koneksi dari bug aplikasi."""
from __future__ import annotations

from .config import Settings

try:
    import psycopg
except ImportError:  # Tetap dapat menguji logika tanpa driver terpasang.
    psycopg = None

    class PsycopgError(Exception):
        """Pengganti tipe error hanya saat psycopg belum terpasang."""
else:
    PsycopgError = psycopg.Error


class DatabaseDependencyError(RuntimeError):
    """Driver PostgreSQL belum terpasang."""


class DatabaseConnectionError(RuntimeError):
    """Koneksi ke PostgreSQL gagal."""


def open_connection(settings: Settings):
    """Menghasilkan connection psycopg; pemanggil wajib menutupnya."""
    if psycopg is None:
        raise DatabaseDependencyError(
            "Driver psycopg belum terpasang. Jalankan pip install -r requirements.txt."
        )

    try:
        return psycopg.connect(**settings.connection_params())
    except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
        # Pesan asli dapat berisi host, akun, bahkan string koneksi: tidak ditampilkan.
        raise DatabaseConnectionError("Koneksi ke PostgreSQL gagal.") from exc
