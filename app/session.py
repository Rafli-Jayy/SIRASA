"""Identitas login berlaku hanya di satu proses CLI (tanpa penyimpanan token)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class UserSession:
    user_id: int
    username: str
    full_name: str
    role: str
