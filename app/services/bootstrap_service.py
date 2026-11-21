"""Pembuatan Admin pertama melalui perintah setup, bukan registrasi publik."""
from __future__ import annotations

import re

from ..config import load_settings
from ..utils.security import hash_password
from ..db import open_connection
from ..repositories import user_repo

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_]{3,50}$")


class BootstrapAdminExists(ValueError):
    """Admin sudah ada; setup awal ditutup."""


class BootstrapValidationError(ValueError):
    """Input identitas Admin pertama tidak valid."""


def _validate_identity(username: str, full_name: str) -> tuple[str, str]:
    username = username.strip()
    full_name = full_name.strip()
    if not USERNAME_PATTERN.fullmatch(username):
        raise BootstrapValidationError("Username harus 3–50 karakter: huruf, angka, atau underscore.")
    if not full_name or len(full_name) > 120:
        raise BootstrapValidationError("Nama lengkap wajib diisi (maksimal 120 karakter).")
    return username, full_name


def bootstrap_first_admin(username: str, full_name: str, password: str) -> int:
    """Satu transaksi: kunci global, periksa Admin, lalu buat hash + INSERT."""
    username, full_name = _validate_identity(username, full_name)
    # Hash dibuat sebelum memulai transaksi agar waktu kunci singkat.
    password_hash = hash_password(password)
    settings = load_settings()
    with open_connection(settings) as connection:
        user_repo.lock_admin_bootstrap(connection)
        if user_repo.admin_exists(connection):
            raise BootstrapAdminExists(
                "Akun Admin sudah ada. Setup awal tidak dapat dijalankan lagi."
            )
        return user_repo.create_initial_admin(connection, username, full_name, password_hash)
