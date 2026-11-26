"""Titik masuk SIRASA: jalankan `python -m app.main`.

Alur yang bisa diikuti pembaca:
main() -> menu_utama.jalankan() -> menu per role -> service -> repository -> DB.
"""
from __future__ import annotations

from .ui.menu_utama import jalankan
from .ui.console import console


def main() -> None:
    """Menjalankan aplikasi dan menangani penghentian dari terminal."""
    from .services.operational_service import OperationalExecutor
    try:
        with OperationalExecutor():
            jalankan()
    except (KeyboardInterrupt, EOFError):
        console.print("\n[dim]SIRASA ditutup.[/dim]")


if __name__ == "__main__":
    main()
