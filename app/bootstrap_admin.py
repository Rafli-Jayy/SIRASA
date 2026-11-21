"""Jalankan sekali: `python -m app.bootstrap_admin` dari komputer tepercaya."""
from __future__ import annotations

from .config import ConfigurationError
from .utils.security import CryptoDependencyError, PasswordPolicyError
from .db import DatabaseConnectionError, DatabaseDependencyError, PsycopgError
from .services.bootstrap_service import (
    BootstrapAdminExists, BootstrapValidationError, bootstrap_first_admin,
)
from .ui.bootstrap import ask_initial_admin
from .ui.common import console


def main() -> int:
    values = ask_initial_admin()
    if values is None:
        console.print("[yellow]Setup dibatalkan; tidak ada akun dibuat.[/yellow]")
        return 1

    try:
        user_id = bootstrap_first_admin(*values)
    except (
        BootstrapAdminExists, BootstrapValidationError, PasswordPolicyError,
        CryptoDependencyError,
        ConfigurationError, DatabaseConnectionError, DatabaseDependencyError,
    ) as exc:
        console.print(f"[red]{exc}[/red]")
        return 1
    except PsycopgError:
        console.print("[red]Gagal menyimpan Admin. Periksa koneksi, izin, dan username yang tersedia.[/red]")
        return 1

    console.print(f"[green]Admin pertama berhasil dibuat (ID {user_id}).[/green]")
    console.print("[dim]Silakan jalankan `python -m app.main` untuk login.[/dim]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
