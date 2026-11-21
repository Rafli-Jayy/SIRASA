"""UI Kios: hanya input dan menampilkan hasil, tanpa SQL atau aturan bisnis."""
from __future__ import annotations

import questionary
from rich.markup import escape

from ..config import ConfigurationError
from ..core.permissions import AccessDenied
from ..core.session import UserSession
from ..db import DatabaseConnectionError, DatabaseDependencyError, PsycopgError
from ..services import kiosk_service as kios
from .common import STYLE, clear_and_header, console, pause
from .components.formatters import date_label, time_label


def _choose(prompt: str, choices):
    return questionary.select(
        prompt, choices=choices, qmark=">", pointer=">", style=STYLE,
    ).ask()


def _handle_error(exc: Exception) -> None:
    if isinstance(exc, PsycopgError):
        code = getattr(exc, "sqlstate", None)
        if code == "P0001":
            message = "Database menolak penerbitan tiket. Periksa penugasan dan check-in."
        else:
            message = "Operasi database gagal. Tidak otomatis mengulang penerbitan tiket."
    else:
        message = str(exc)
    console.print(f"\n[yellow]{escape(message)}[/yellow]")
    pause()


def _show_duty(duty: kios.KioskDuty) -> None:
    console.print(f"Kios     : [bold]{escape(duty.station_name)}[/bold] ({escape(duty.station_code)})")
    console.print(f"Shift    : {escape(duty.shift_name)}  ·  "
                  f"{time_label(duty.start_time)}–{time_label(duty.end_time)} WIB")
    if not duty.station_active:
        status = "[yellow]Kios nonaktif — hubungi Admin[/yellow]"
    elif not duty.shift_active:
        status = "[yellow]Shift nonaktif — hubungi Admin[/yellow]"
    elif not duty.in_shift:
        status = "[yellow]Di luar jam shift[/yellow]"
    elif duty.checked_out:
        status = "[yellow]Sudah check-out[/yellow]"
    elif duty.attendance_id is None:
        status = "[yellow]Belum check-in[/yellow]"
    elif duty.can_issue:
        status = "[green]Siap menerbitkan tiket[/green]"
    else:
        status = "[yellow]Status petugas tidak aktif[/yellow]"
    console.print(f"Status   : {status}\n")


def _show_ticket(receipt: kios.TicketReceipt) -> None:
    clear_and_header("TIKET DITERBITKAN", "Nomor antrean Loket")
    console.print(f"\n[bold cyan]              {receipt.display_number}[/bold cyan]\n")
    category = "Prioritas" if receipt.category == "PRIORITAS" else "Reguler"
    console.print(f"Kategori : {category}")
    console.print(f"Tanggal  : {date_label(receipt.service_date)}")
    console.print(f"Kios     : {escape(receipt.station_name)}")
    console.print("\n[dim]Simpan nomor ini dan tunggu panggilan di Loket.[/dim]\n")
    pause()


def run_kiosk_dashboard(session: UserSession) -> None:
    """Satu layar untuk satu tugas; status terbaru dibaca ulang tiap iterasi."""
    while True:
        clear_and_header("PETUGAS LOKET / KIOS", "Penerbitan tiket sesuai penugasan")
        try:
            duties = kios.list_kiosk_duties(session)
        except (AccessDenied, ConfigurationError, DatabaseDependencyError,
                DatabaseConnectionError, PsycopgError) as exc:
            _handle_error(exc)
            return

        if not duties:
            console.print("[yellow]Tidak ada penugasan sebagai penerbit tiket untuk hari ini.[/yellow]")
            console.print("[dim]Jika bertugas sebagai petugas Loket, modul pelayanan Loket "
                          "akan tersedia pada tahap berikutnya.[/dim]\n")
            choice = _choose("Menu petugas:", [
                questionary.Choice("Segarkan penugasan", value="refresh"),
                questionary.Choice("Logout", value="logout"),
            ])
            if choice in (None, "logout"):
                return
            continue

        if len(duties) == 1:
            duty = duties[0]
        else:
            selection = _choose("Pilih Kios sesuai penugasan:", [
                *[questionary.Choice(
                    f"{d.station_name} · {d.shift_name} "
                    f"({time_label(d.start_time)}–{time_label(d.end_time)})",
                    value=d.assignment_id,
                ) for d in duties],
                questionary.Choice("Logout", value="logout"),
            ])
            if selection in (None, "logout"):
                return
            duty = next(d for d in duties if d.assignment_id == selection)

        clear_and_header("KIOS PENERBIT TIKET", "Antrean Loket · nomor global harian")
        _show_duty(duty)
        choices = []
        if duty.can_check_in:
            choices.append(questionary.Choice("Check-in petugas", value="checkin"))
        if duty.can_issue:
            choices.append(questionary.Choice("Terbitkan tiket", value="issue"))
        choices.extend([
            questionary.Choice("Segarkan status", value="refresh"),
            questionary.Choice("Logout", value="logout"),
        ])
        action = _choose("Menu Kios:", choices)
        if action in (None, "logout"):
            return
        if action == "refresh":
            continue

        try:
            if action == "checkin":
                created = kios.check_in(session, duty.assignment_id)
                console.print("\n[green]Check-in berhasil.[/green]" if created
                              else "\n[dim]Petugas sudah check-in.[/dim]")
                pause()
            elif action == "issue":
                category = _choose("Jenis antrean:", [
                    questionary.Choice("Reguler", value="REGULER"),
                    questionary.Choice("Prioritas", value="PRIORITAS"),
                    questionary.Choice("Batal", value="cancel"),
                ])
                if category in (None, "cancel"):
                    continue
                confirmed = questionary.confirm(
                    f"Terbitkan 1 tiket {category.title()}?",
                    default=False, qmark=">", style=STYLE,
                ).ask()
                if confirmed:
                    receipt = kios.issue_ticket(session, duty.assignment_id, category)
                    _show_ticket(receipt)
        except (AccessDenied, kios.KioskValidationError, ConfigurationError,
                DatabaseDependencyError, DatabaseConnectionError, PsycopgError) as exc:
            _handle_error(exc)
            if isinstance(exc, AccessDenied):
                return
