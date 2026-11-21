"""Memuat dan memvalidasi konfigurasi aplikasi dari environment."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class ConfigurationError(ValueError):
    """Konfigurasi aplikasi tidak lengkap atau tidak valid."""


@dataclass(frozen=True)
class Settings:
    db_host: str
    db_port: int
    db_name: str
    db_user: str
    db_password: str
    db_connect_timeout: int
    app_name: str
    db_schema: str = "sirasa"

    def connection_params(self) -> dict[str, object]:
        """Parameter koneksi psycopg; password tidak dicatat pada log."""
        return {
            "host": self.db_host,
            "port": self.db_port,
            "dbname": self.db_name,
            "user": self.db_user,
            "password": self.db_password,
            "connect_timeout": self.db_connect_timeout,
            "application_name": "sirasa-dev002a",
        }


def _positive_int(raw: str, label: str) -> int:
    try:
        number = int(raw)
    except (TypeError, ValueError) as exc:
        raise ConfigurationError(f"{label} harus berupa angka bulat.") from exc
    if number <= 0:
        raise ConfigurationError(f"{label} harus lebih besar dari nol.")
    return number


def _required_text(env: Mapping[str, str], key: str, default: str) -> str:
    value = env.get(key, default).strip()
    if not value:
        raise ConfigurationError(f"{key} tidak boleh kosong.")
    return value


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Memuat `.env` saat dijalankan biasa; mapping eksplisit untuk unit test."""
    if env is None:
        load_dotenv(PROJECT_ROOT / ".env", override=False)
        env = os.environ

    port = _positive_int(env.get("DB_PORT", "5432"), "DB_PORT")
    if port > 65535:
        raise ConfigurationError("DB_PORT maksimum 65535.")

    timeout = _positive_int(env.get("DB_CONNECT_TIMEOUT", "5"), "DB_CONNECT_TIMEOUT")

    return Settings(
        db_host=_required_text(env, "DB_HOST", "localhost"),
        db_port=port,
        db_name=_required_text(env, "DB_NAME", "sirasa_db"),
        db_user=_required_text(env, "DB_USER", "postgres"),
        # Kosong diperbolehkan untuk setup PostgreSQL dengan trusted authentication.
        db_password=env.get("DB_PASSWORD", ""),
        db_connect_timeout=timeout,
        app_name=env.get("APP_NAME", "SIRASA").strip() or "SIRASA",
    )
