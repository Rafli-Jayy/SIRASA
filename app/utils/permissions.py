"""Otorisasi dasar berdasarkan role. Pembatasan per Poli ditambahkan di DEV-003."""
from __future__ import annotations

from ..session import UserSession

ALLOWED_ROLES = frozenset({"ADMIN", "LOKET", "POLI", "DOKTER"})


class AccessDenied(PermissionError):
    """Role pada sesi tidak berhak menjalankan operasi."""


def require_role(session: UserSession, *allowed_roles: str) -> None:
    """Cek identitas dari sesi login, bukan input role bebas pengguna."""
    if not allowed_roles or session.role not in allowed_roles:
        raise AccessDenied("Akses ditolak untuk role ini.")
