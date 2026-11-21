"""Tanya identitas secara interaktif untuk setup Admin pertama."""
from __future__ import annotations

import questionary

from .common import STYLE, clear_and_header, console


def ask_initial_admin() -> tuple[str, str, str] | None:
    clear_and_header("SETUP ADMIN PERTAMA", "Hanya untuk pemasangan awal yang tepercaya")
    console.print("[dim]Akun awal dibuat sekali. Jangan gunakan password demo bersama.[/dim]\n")
    full_name = questionary.text("Nama lengkap:", qmark=">", style=STYLE).ask()
    if full_name is None:
        return None
    username = questionary.text("Username (huruf/angka/_):", qmark=">", style=STYLE).ask()
    if username is None:
        return None
    password = questionary.password("Password (minimal 12 karakter):", qmark=">", style=STYLE).ask()
    if password is None:
        return None
    confirm = questionary.password("Ulangi password:", qmark=">", style=STYLE).ask()
    if confirm is None:
        return None
    if password != confirm:
        console.print("[red]Konfirmasi password tidak cocok; setup dibatalkan.[/red]")
        return None
    return username, full_name, password
