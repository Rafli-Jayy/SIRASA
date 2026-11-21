"""Komponen visual Rich untuk dashboard SIRASA.

File ini HANYA membentuk tampilan: tidak membaca database, tidak menerima input,
dan tidak mengubah antrean. Gunakan dari menu_admin/menu_loket/menu_poli.
"""
from __future__ import annotations

from rich import box
from rich.columns import Columns
from rich.console import Group, RenderableType
from rich.panel import Panel
from rich.table import Table
from rich.text import Text


def kartu_angka(judul: str, nilai: str | int, keterangan: str = "", *, warna: str = "cyan") -> Panel:
    """Satu kartu indikator; tidak mengandung kesimpulan bisnis."""
    label = Text(judul.upper(), style="bold bright_white")
    angka = Text(str(nilai), style=f"bold {warna}", justify="left")
    baris = [label, angka]
    if keterangan:
        baris.append(Text(keterangan, style="dim", overflow="ellipsis", no_wrap=True))
    return Panel(Group(*baris), border_style=warna, padding=(0, 1), box=box.ROUNDED)


def baris_kartu(items: list[tuple[str, str | int, str, str]], *, lebar: int) -> RenderableType:
    """Metrik sejajar jika terminal cukup lebar; satu baris bergulir jika sempit."""
    if lebar >= 76:
        grid = Table.grid(expand=True, padding=(0, 1))
        for _ in items:
            grid.add_column(ratio=1)
        grid.add_row(*(kartu_angka(judul, nilai, keterangan, warna=warna)
                       for judul, nilai, keterangan, warna in items))
        return grid
    # Pada terminal sempit, satu tabel lebih hemat tinggi daripada panel bertumpuk.
    table = Table(box=box.SIMPLE_HEAVY, expand=True, show_header=False)
    table.add_column("Indikator", style="bold")
    table.add_column("Nilai", justify="right", style="bold cyan", no_wrap=True)
    for judul, nilai, _, _ in items:
        table.add_row(judul, str(nilai))
    return table


def panel_keterangan(judul: str, isi: str, *, warna: str = "cyan") -> Panel:
    """Panel ringkas untuk petunjuk operasional; teks di-escape oleh Text."""
    return Panel(Text(isi, style="white"), title=f" {judul} ", title_align="left",
                 border_style=warna, box=box.ROUNDED, padding=(0, 1))


def data_konteks(baris: list[tuple[str, str]], *, kolom: int = 2) -> Table:
    """Menampilkan label dan nilai dalam grid, tanpa markup dari database."""
    table = Table.grid(expand=True, padding=(0, 1))
    for index in range(kolom):
        table.add_column(ratio=1)
    for pos in range(0, len(baris), kolom):
        cells = []
        for key, value in baris[pos:pos+kolom]:
            cells.append(Text.assemble((f"{key}  ", "dim"), (str(value), "bold")))
        table.add_row(*cells)
    return table


def panel_nomor_aktif(nomor_aktif: str) -> Panel:
    """Nomor aktif dibuat dominan; daftar Poli tetap terbaca saat lebih dari satu."""
    if not nomor_aktif or nomor_aktif == "Tidak ada":
        content = Group(Text("—", style="bold bright_black"), Text("Belum ada panggilan aktif", style="dim"))
        warna = "bright_black"
    else:
        potongan = nomor_aktif.split(" · ", 1)
        # Tanda ; menandai lebih dari satu panggilan di dashboard Poli.
        if len(potongan) == 2 and potongan[0].isdigit() and ";" not in nomor_aktif:
            content = Group(Text(potongan[0], style="bold bright_cyan"),
                            Text(potongan[1], style="white"))
        else:
            content = Text(nomor_aktif, style="bold white")
        warna = "cyan"
    return Panel(content, title=" NOMOR AKTIF ", title_align="left",
                 border_style=warna, box=box.ROUNDED, padding=(0, 1))
