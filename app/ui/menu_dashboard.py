"""ALUR: dari sesi login pilih menu sesuai role ADMIN/LOKET/POLI/DOKTER.
Tidak ada SQL dan logika antrean di router ini."""
from __future__ import annotations

import questionary
from rich.align import Align
from rich.markup import escape
from rich.panel import Panel

from ..session import UserSession
from .console import STYLE, clear_and_header, console

ROLE_LABELS = {
    "ADMIN": "Administrator",
    "LOKET": "Petugas Loket (sesuai penugasan)",
    "POLI": "Petugas Poli (sesuai penugasan)",
    "DOKTER": "Dokter (sesuai penugasan)",
}


def run_dashboard(session: UserSession, *, show_opening=True) -> None:
    """Sesi lokal tiap terminal; modul Admin baru diaktifkan untuk ADMIN."""
    if session.role == "ADMIN":
        from .menu_admin import run_admin_dashboard
        run_admin_dashboard(session)
        return
    if session.role == "LOKET":
        from .menu_loket import run_loket_dashboard
        if show_opening:
            run_loket_dashboard(session)
        else:
            run_loket_dashboard(session, show_opening=False)
        return

    if session.role in ("POLI", "DOKTER"):
        from .menu_clinical import run_clinical_dashboard
        run_clinical_dashboard(session, show_opening=show_opening)
        return

    while True:
        clear_and_header("DASHBOARD PETUGAS", "DEV-004C — Antrean Poli aktif")
        name = escape(session.full_name)
        role = ROLE_LABELS.get(session.role, "Role tidak dikenal")
        console.print(Align.center(Panel(
            f"[bold]Halo, {name}[/bold]\n"
            f"Role: [cyan]{escape(role)}[/cyan]\n\n"
            "[dim]Dashboard operasional role ini masih dalam pengembangan.\n"
            "Akun dan penugasan dapat dikelola Admin.[/dim]",
            title=" Sesi Login ", border_style="cyan",
            width=min(78, max(38, console.width - 2)),
        )))
        action = questionary.select(
            "Menu petugas", choices=[
                questionary.Choice("Segarkan dashboard", value="refresh"),
                questionary.Choice("Logout", value="logout"),
            ], qmark=">", pointer=">", style=STYLE,
        ).ask()
        if action in (None, "logout"):
            return
