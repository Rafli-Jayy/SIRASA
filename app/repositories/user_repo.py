"""Query tabel sirasa.users. Tidak mengelola navigasi ataupun password plaintext."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class StoredUser:
    id: int
    username: str
    full_name: str
    role: str
    is_active: bool
    password_hash: str


def find_by_username(connection, username: str) -> StoredUser | None:
    """Username case-insensitive, sesuai indeks unik di schema 14 November."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT id, username, full_name, role, is_active, password_hash "
            "FROM sirasa.users WHERE lower(username) = lower(%s)",
            (username,),
        )
        row = cursor.fetchone()
    return StoredUser(*row) if row else None


def lock_admin_bootstrap(connection) -> None:
    """Kunci transaksi antar-terminal agar dua bootstrap tidak sama-sama lolos."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", (20261114, 2002))


def admin_exists(connection) -> bool:
    """Termasuk Admin nonaktif, agar bootstrap tidak dapat diulang."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT EXISTS (SELECT 1 FROM sirasa.users WHERE role = %s)", ("ADMIN",))
        return bool(cursor.fetchone()[0])


def create_initial_admin(connection, username: str, full_name: str, password_hash: str) -> int:
    """Memasukkan Admin pertama saja; service wajib memanggil lock & cek dulu."""
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO sirasa.users (username, password_hash, full_name, role, is_active) "
            "VALUES (%s, %s, %s, 'ADMIN', TRUE) RETURNING id",
            (username, password_hash, full_name),
        )
        return int(cursor.fetchone()[0])
