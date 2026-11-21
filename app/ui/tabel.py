"""Spesifikasi tabel Admin. Kode SQL dan label tampilan dipisahkan.

Kolom yang tidak muat dapat dilihat melalui pilihan "Lihat rincian".
"""
from __future__ import annotations

from dataclasses import dataclass

from rich import box
from rich.table import Table

from ..utils.formatters import format_value


@dataclass(frozen=True)
class Column:
    field: str
    label: str
    # 0: selalu diprioritaskan; 1: lebar standar; 2: layar lebar.
    priority: int = 0


DISPLAY_COLUMNS: dict[str, tuple[Column, ...]] = {
    "users": (
        Column("row_number", "No."), Column("full_name", "Nama Lengkap"),
        Column("username", "Username", 1), Column("role", "Jenis Petugas"),
        Column("is_active", "Status"),
    ),
    "clinics": (
        Column("row_number", "No."), Column("code", "Kode"),
        Column("name", "Nama Poli"), Column("estimated_exam_minutes", "Estimasi Periksa", 1),
        Column("is_active", "Status"),
    ),
    "rooms": (
        Column("row_number", "No."), Column("clinic", "Poli"),
        Column("code", "Kode", 1), Column("name", "Nama Ruangan"),
        Column("is_active", "Status"),
    ),
    "counters": (
        Column("row_number", "No."), Column("code", "Kode"),
        Column("name", "Nama Loket"), Column("is_active", "Status"),
    ),
    "shifts": (
        Column("row_number", "No."), Column("name", "Nama Shift"),
        Column("start_time", "Mulai"), Column("end_time", "Selesai"),
        Column("is_active", "Status", 1),
    ),
    "weekly": (
        Column("row_number", "No."), Column("staff_name", "Petugas"),
        Column("weekday", "Hari"), Column("shift", "Shift", 1),
        Column("duty_type", "Tugas", 2), Column("location_name", "Lokasi Tugas"),
        Column("is_active", "Status", 1),
    ),
    "daily": (
        Column("row_number", "No."), Column("work_date", "Tanggal"),
        Column("staff_name", "Petugas"), Column("shift", "Shift", 1),
        Column("duty_type", "Tugas", 2), Column("location_name", "Lokasi Tugas"),
        Column("status", "Status", 1),
    ),
}

# Detail tidak memuat id internal maupun foreign key mentah.
DETAIL_COLUMNS: dict[str, tuple[Column, ...]] = {
    kind: tuple(col for col in cols if col.field != "row_number")
    for kind, cols in DISPLAY_COLUMNS.items()
}
DETAIL_COLUMNS["clinics"] += (Column("buffer_minutes", "Cadangan Waktu"),)
DETAIL_COLUMNS["weekly"] += (
    Column("username", "Username"), Column("valid_from", "Berlaku Mulai"), Column("valid_until", "Berlaku Sampai"),
)

DETAIL_COLUMNS["daily"] += (Column("username", "Username"),)


def columns_for_width(kind: str, width: int) -> tuple[Column, ...]:
    """Jangan membuat tabel melebar ke samping pada terminal kecil."""
    max_priority = 0 if width < 77 else 1 if width < 112 else 2
    return tuple(c for c in DISPLAY_COLUMNS[kind] if c.priority <= max_priority)


def build_table(kind: str, records: list[dict], *, start: int = 1,
                width: int = 100) -> Table:
    """Membuat tabel Rich; tidak mengakses DB dan tidak mencetak langsung."""
    cols = columns_for_width(kind, width)
    table = Table(
        box=box.ROUNDED, show_header=True, header_style="bold cyan",
        show_lines=False, expand=False, pad_edge=True,
        row_styles=("", "dim"),
    )
    for col in cols:
        table.add_column(col.label, overflow="ellipsis", no_wrap=col.field != "name",
                         min_width=3)
    for index, item in enumerate(records, start):
        row = {**item, "row_number": index}
        table.add_row(*(format_value(kind, col.field, row) for col in cols))
    return table


def build_detail(kind: str, record: dict) -> Table:
    """Informasi yang tersembunyi di layar sempit tetap bisa dibaca."""
    table = Table(box=None, show_header=False, padding=(0, 2), expand=False)
    table.add_column("Informasi", style="cyan", no_wrap=True)
    table.add_column("Nilai", overflow="fold")
    for col in DETAIL_COLUMNS[kind]:
        table.add_row(col.label, format_value(kind, col.field, record))
    return table
