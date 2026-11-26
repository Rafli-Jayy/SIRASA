"""Kalimat pengumuman publik dan konfigurasi, tanpa akses database."""
from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from ..config import PROJECT_ROOT
from ..utils.tts_engine import PiperConfig


class VoiceValidationError(ValueError):
    """Data panggilan atau pengaturan suara tidak dapat digunakan."""


_DIGITS = ("nol", "satu", "dua", "tiga", "empat", "lima", "enam", "tujuh", "delapan", "sembilan")


@dataclass(frozen=True)
class VoiceSettings:
    piper: PiperConfig
    poll_seconds: float


def load_voice_settings(env: Mapping[str, str] | None = None) -> VoiceSettings:
    """Opsi TTS dapat ditaruh di .env; file itu tidak pernah ditimpa patch."""
    env = os.environ if env is None else env
    root = Path(env.get("TTS_ASSETS_DIR", "assets/tts")).expanduser()
    if not root.is_absolute():
        root = PROJECT_ROOT / root
    try:
        scale = float(env.get("TTS_LENGTH_SCALE", "1.1"))
        timeout = int(env.get("TTS_TIMEOUT_SECONDS", "45"))
        poll = float(env.get("TTS_POLL_SECONDS", "1.5"))
    except (TypeError, ValueError) as exc:
        raise VoiceValidationError("Konfigurasi TTS harus berupa angka yang valid.") from exc
    if not 0.2 <= poll <= 30:
        raise VoiceValidationError("TTS_POLL_SECONDS harus di antara 0.2 dan 30.")
    config = PiperConfig(
        executable=root / "bin" / "piper.exe",
        model=root / "models" / "id_ID-news_tts-medium.onnx",
        length_scale=scale,
        timeout_seconds=timeout,
    )
    return VoiceSettings(piper=config, poll_seconds=poll)


def announce_number(number: int) -> str:
    if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
        raise VoiceValidationError("Nomor antrean tidak valid.")
    # Membaca digit satu per satu membuat 001 tetap jelas sebagai nomor tiket.
    return " ".join(_DIGITS[int(d)] for d in f"{number:03d}")


def _location_name(raw: str) -> str:
    if not isinstance(raw, str):
        raise VoiceValidationError("Lokasi pemanggilan tidak tersedia.")
    clean = re.sub(r"\s+", " ", raw).strip()
    if not clean or len(clean) > 90:
        raise VoiceValidationError("Nama lokasi pemanggilan tidak valid.")
    # Buang pemisah/punctuation yang berisiko menghasilkan pengumuman aneh.
    clean = re.sub(r"[^\w\s./-]", "", clean, flags=re.UNICODE)
    clean = re.sub(r"\b\d+\b", lambda m: " ".join(_DIGITS[int(c)] for c in m.group()), clean)
    return clean


def _patient_name(raw: object) -> str:
    """Only a valid fictional patient name; use number-only on invalid data."""
    if not isinstance(raw, str) or len(raw) > 120:
        return ""
    name = " ".join(unicodedata.normalize("NFC", raw).split())
    if not name or not any(ch.isalpha() for ch in name):
        return ""
    if any(not (unicodedata.category(ch)[0] in ("L", "M") or ch in " .-'’") for ch in name):
        return ""
    return name


def announcement_for(event: Mapping[str, object]) -> str:
    """Variasi kalimat per percobaan; tidak mengubah antrean/engine TTS.

    attempt_number dimulai lagi dari 1 ketika sebuah kesempatan baru dimulai.
    Default 1 menjaga kompatibilitas pemanggil lama tanpa field tersebut.
    """
    attempt = event.get("attempt_number", 1)
    if type(attempt) is not int or not 1 <= attempt <= 3:
        raise VoiceValidationError("Urutan panggilan harus 1, 2, atau 3.")

    stage = event.get("stage")
    if stage == "LOKET":
        target = _location_name(event.get("counter_name"))
    elif stage == "POLI":
        target = _location_name(event.get("room_name"))
    else:
        raise VoiceValidationError("Tahap pemanggilan tidak dikenal.")
    number = announce_number(event["daily_number"])
    name = _patient_name(event.get("full_name")) if stage == "POLI" else ""
    if name:
        number = f"{number}, atas nama {name}"
    if attempt == 1:
        return f"Nomor antrean, {number}. Silakan menuju {target}."
    if attempt == 2:
        return f"Panggilan ulang pertama. Nomor antrean, {number}. Silakan menuju {target}."
    # Ketiga pada kesempatan ini, bukan penutupan permanen tiket.
    return f"Panggilan ulang kedua. Nomor antrean, {number}. Mohon segera menuju {target}."
