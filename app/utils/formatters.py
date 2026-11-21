"""Mengubah nilai database menjadi teks yang mudah dipahami pengguna.

Seluruh fungsi di sini hanya mengatur tampilan; tidak mengubah data/database.
"""
from __future__ import annotations

from datetime import date, datetime, time

WEEKDAYS = ("Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu")
ROLES = {
    "ADMIN": "Administrator",
    "LOKET": "Petugas Loket",
    "POLI": "Petugas Poli",
    "DOKTER": "Dokter",
}
DUTIES = {
    "PENERBIT_TIKET": "Penerbit Tiket (Riwayat)",
    "LOKET": "Loket",
    "POLI": "Petugas Poli",
    "DOKTER": "Dokter",
}
STATUSES = {
    "TERJADWAL": "Terjadwal",
    "DIGANTIKAN": "Digantikan",
    "DIBATALKAN": "Dibatalkan",
}


def date_label(value: object) -> str:
    """Tanggal ringkas dalam urutan Indonesia tanpa ambigu (contoh 16 Nov 2026)."""
    if value is None or value == "":
        return "—"
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value)
        except ValueError:
            return value
    if not isinstance(value, date):
        return str(value)
    months = ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")
    return f"{value.day:02d} {months[value.month - 1]} {value.year}"


def time_label(value: object) -> str:
    if value is None or value == "":
        return "—"
    if isinstance(value, time):
        return value.strftime("%H:%M")
    text = str(value)
    return text[:5] if len(text) >= 5 and text[2] == ":" else text


def format_value(kind: str, field: str, record: dict) -> str:
    """Menyajikan kolom yang sudah dipilih; tidak pernah menampilkan ID FK mentah."""
    value = record.get(field)
    if field == "row_number":
        return str(record.get("row_number", "—"))
    if field == "weekday":
        try:
            day = int(value)
        except (TypeError, ValueError):
            return "—"
        return WEEKDAYS[day - 1] if 1 <= day <= 7 else "—"
    if field == "role":
        return ROLES.get(str(value), str(value)) if value is not None else "—"
    if field == "duty_type":
        return DUTIES.get(str(value), str(value).replace("_", " ").title()) if value is not None else "—"
    if field == "is_active":
        return "Aktif" if value is True else "Nonaktif" if value is False else "—"
    if field == "status":
        return STATUSES.get(str(value), str(value).replace("_", " ").title()) if value is not None else "—"
    if field == "estimated_exam_minutes" or field == "buffer_minutes":
        return f"{value} menit" if value is not None else "—"
    if field in {"start_time", "end_time"}:
        return time_label(value)
    if field in {"work_date", "valid_from", "valid_until"}:
        return date_label(value)
    if field == "location_name":
        return str(value) if value else "—"
    if field == "clinic" and kind == "rooms":
        return str(value) if value else "—"
    return str(value) if value is not None and value != "" else "—"
