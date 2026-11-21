"""Titik navigasi SIRASA: langsung login, lalu dashboard sesuai role."""
from __future__ import annotations

from .menu_auth import run_login
from .menu_dashboard import run_dashboard


def proses_login(*, opening=True) -> bool:
    """False berarti petugas memilih keluar; logout kembali ke form bersih."""
    session = run_login(opening=opening)
    if session is None:
        return False
    run_dashboard(session, show_opening=False)
    return True


def jalankan() -> None:
    opening = True
    while proses_login(opening=opening):
        opening = False


run = jalankan
