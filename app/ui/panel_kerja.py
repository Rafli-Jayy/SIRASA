"""Dashboard kerja Loket & Poli: identitas, indikator, nomor aktif, langkah.

Dipanggil oleh menu_loket/menu_poli setelah service membaca data terbaru.
Tidak ada query maupun perubahan antrean di file ini.
"""
from __future__ import annotations

from collections.abc import Sequence
from rich import box
from rich.table import Table
from rich.panel import Panel
from rich.markup import escape

from .console import console
from .visual_components import (
    baris_kartu, data_konteks, panel_keterangan, panel_nomor_aktif,
)


def tampilkan_ringkasan(
    *, petugas: str, lokasi: str, shift: str, status: str,
    angka: Sequence[tuple[str, str | int]] = (),
    nomor_aktif: str = "", langkah: str = "", catatan: str = "",
) -> None:
    """Render satu dashboard visual. Menu dan penugasan tetap ditangani UI pemanggil."""
    warna_status = (
        "green" if status == "Siap melayani"
        else "yellow" if "check-in" in status.lower() or "luar" in status.lower()
        else "bright_black"
    )
    identitas = data_konteks([
        ("PETUGAS", petugas),
        ("STATUS", status),
        ("LOKASI", lokasi),
        ("SHIFT", shift),
    ])
    console.print(Panel(identitas, title=" POS PELAYANAN ", title_align="left",
                        border_style=warna_status, box=box.ROUNDED, padding=(0, 1)))
    if angka:
        warna = ("yellow", "cyan", "green")
        metrik = [(label, nilai, "", warna[i % len(warna)])
                  for i, (label, nilai) in enumerate(angka)]
        console.print(baris_kartu(metrik, lebar=console.width))
    if console.width >= 100:
        row = Table.grid(expand=True, padding=(0, 1))
        row.add_column(ratio=2)
        row.add_column(ratio=3)
        row.add_row(
            panel_nomor_aktif(nomor_aktif),
            panel_keterangan("LANGKAH BERIKUTNYA", langkah or "Pilih tindakan di bawah.", warna="blue"),
        )
        console.print(row)
    else:
        console.print(panel_nomor_aktif(nomor_aktif))
        if langkah:
            console.print(panel_keterangan("LANGKAH BERIKUTNYA", langkah, warna="blue"))
    if catatan:
        console.print(f"[dim]  {escape(catatan)}[/dim]")
    console.print()
