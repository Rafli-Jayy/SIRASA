"""Autentikasi: mengambil user lalu memeriksa password dan status akun."""
from __future__ import annotations

from ..config import load_settings
from ..utils.security import verify_password
from ..session import UserSession
from ..db import open_connection
from ..repositories.user_repo import find_by_username


class InvalidCredentials(ValueError):
    """Tidak membocorkan apakah username, password, atau status salah."""


def login(username: str, password: str) -> UserSession:
    """Buat sesi untuk proses CLI ini saja setelah kredensial diverifikasi."""
    if not username or not username.strip() or not password:
        raise InvalidCredentials("Username atau password tidak valid.")

    settings = load_settings()
    with open_connection(settings) as connection:
        user = find_by_username(connection, username.strip())

    if user is None or not user.is_active:
        raise InvalidCredentials("Username atau password tidak valid.")
    if not verify_password(password, user.password_hash):
        raise InvalidCredentials("Username atau password tidak valid.")
    return UserSession(
        user_id=user.id,
        username=user.username,
        full_name=user.full_name,
        role=user.role,
    )
