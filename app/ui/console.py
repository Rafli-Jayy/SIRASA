"""Komponen tampilan bersama untuk CLI SIRASA."""
from __future__ import annotations

import questionary
from questionary import Choice
from rich.console import Console
from rich.panel import Panel
from rich.text import Text
from rich import box

from app import __version__

console = Console()

STYLE = questionary.Style([
    ("qmark", "fg:#65BDD4 bold"),
    ("question", "fg:#DFEAF1 bold"),
    ("pointer", "fg:#65BDD4 bold"),
    ("highlighted", "fg:#65BDD4 bold"),
    ("selected", "fg:#9DD8BC"),
    ("instruction", "fg:#8899A6"),
])


def clear_and_header(page: str, subtitle: str) -> None:
    """Header visual satu layar, tanpa alternate screen/menumpuk scrollback."""
    console.clear()
    title = Text.assemble(("SIRASA  ", "bold bright_cyan"), (page, "bold bright_white"))
    body = Text(subtitle, style="dim")
    console.print(Panel(
        body, title=title, title_align="left",
        border_style="blue", box=box.HEAVY, padding=(0, 1),
    ))


def choose_menu() -> str | None:
    return questionary.select(
        "Menu utama",
        choices=[
            Choice("Login petugas", value="login"),
            Choice("Periksa koneksi database", value="database"),
            Choice("Informasi proyek", value="about"),
            Choice("Keluar", value="exit"),
        ],
        qmark=">", pointer=">", style=STYLE,
        instruction="(gunakan panah dan Enter)",
    ).ask()


def pause() -> None:
    questionary.text("Enter untuk kembali ke menu...", qmark=">", style=STYLE).ask()
