"""Beranda fondasi SIRASA tanpa menu operasional yang belum tersedia."""
from __future__ import annotations

from rich.align import Align
from rich.panel import Panel
from rich.table import Table

from ..services.schema_contract import (
    EXPECTED_FUNCTIONS,
    EXPECTED_TABLES,
    EXPECTED_TRIGGERS,
    EXPECTED_VIEWS,
)
from ..services.system_service import DatabaseReport
from .common import clear_and_header, console, pause


def _status_markup(report: DatabaseReport) -> str:
    if report.ready:
        return "[green]SIAP[/green]"
    if report.connected:
        return "[yellow]PERLU DIPERIKSA[/yellow]"
    return "[red]BELUM TERHUBUNG[/red]"


def show_home(report: DatabaseReport) -> None:
    clear_and_header("BERANDA", "Sistem antrean rawat jalan")
    content = (
        f"Database   : [bold]{report.database}[/bold]\n"
        f"Status     : {_status_markup(report)}\n"
        f"Tabel      : {report.table_count}/{len(EXPECTED_TABLES)} ditemukan\n\n"
        "[dim]Login, Admin, dan pelayanan Loket tersedia.\n"
        "Antrean dan pelayanan Poli tersedia; dashboard Dokter menyusul.[/dim]"
    )
    console.print(Align.center(Panel(
        content,
        title=" Status Sistem ",
        border_style="blue",
        width=min(78, max(38, console.width - 2)),
    )))
    console.print()


def show_database(report: DatabaseReport) -> None:
    clear_and_header("PEMERIKSAAN DATABASE", "Read-only: tidak mengubah data")
    rows = Table(show_header=False, box=None, padding=(0, 2))
    rows.add_column("Info", style="bold cyan")
    rows.add_column("Nilai")
    rows.add_row("Nama database", report.database)
    rows.add_row("Schema", report.schema)
    rows.add_row("PostgreSQL", "Terhubung" if report.connected else "Belum terhubung")
    rows.add_row("Tabel", f"{report.table_count} (wajib {len(EXPECTED_TABLES)})")
    rows.add_row("View", f"{report.view_count} (wajib {len(EXPECTED_VIEWS)})")
    rows.add_row("Function", f"{report.function_count} (wajib {len(EXPECTED_FUNCTIONS)})")
    rows.add_row("Trigger", f"{report.trigger_count} (wajib {len(EXPECTED_TRIGGERS)})")
    rows.add_row("Status", "Siap" if report.ready else "Perlu tindakan")
    console.print(Panel(rows, title=" Ringkasan ", border_style="cyan"))
    console.print("\n" + report.message)

    missing_groups = (
        ("Tabel", report.missing_tables),
        ("View", report.missing_views),
        ("Function", report.missing_functions),
        ("Trigger", report.missing_triggers),
    )
    for label, missing in missing_groups:
        if missing:
            console.print(f"\n[bold]{label} yang belum ditemukan:[/bold]")
            console.print(", ".join(missing))

    if not report.connected:
        console.print("\n[dim]Periksa .env, layanan PostgreSQL, dan izin koneksi.[/dim]")
    console.print()
    pause()


def show_about() -> None:
    clear_and_header("TENTANG SIRASA", "Sistem Informasi Rumah Sakit — simulasi antrean rawat jalan")
    console.print(Panel(
        "[bold]Modul aktif:[/bold] Login, Admin, Loket, Poli, dan antrian suara offline\n"
        "[bold]Teknologi:[/bold] Python, Rich, Questionary, PostgreSQL\n"
        "[bold]Arsitektur:[/bold] local modular monolith, CLI multi-terminal\n"
        "[bold]Database:[/bold] SIRASA 25 tabel (baseline + DEV-023)\n\n"
        "[dim]Belum tersedia: dashboard Dokter. Suara antrean menggunakan Voice Worker terpisah.\n"
        "Master data dapat dikelola melalui dashboard Admin.[/dim]",
        title=" Ruang Lingkup ", border_style="blue",
    ))
    console.print()
    pause()
