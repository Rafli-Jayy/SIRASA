"""Buka koneksi PostgreSQL; pisahkan kesalahan koneksi dari bug aplikasi."""
from __future__ import annotations

from .config import Settings

try:
    import psycopg
except ImportError:  # Tetap dapat menguji logika tanpa driver terpasang.
    psycopg = None

    class PsycopgError(Exception):
        """Pengganti tipe error hanya saat psycopg belum terpasang."""
else:
    PsycopgError = psycopg.Error


class DatabaseDependencyError(RuntimeError):
    """Driver PostgreSQL belum terpasang."""


class DatabaseConnectionError(RuntimeError):
    """Koneksi ke PostgreSQL gagal."""


def open_connection(settings: Settings):
    """Menghasilkan connection psycopg; pemanggil wajib menutupnya."""
    if psycopg is None:
        raise DatabaseDependencyError(
            "Driver psycopg belum terpasang. Jalankan pip install -r requirements.txt."
        )

    try:
        return psycopg.connect(**settings.connection_params())
    except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
        # Pesan asli dapat berisi host, akun, bahkan string koneksi: tidak ditampilkan.
        raise DatabaseConnectionError("Koneksi ke PostgreSQL gagal.") from exc


def _collect_probe() -> tuple[bool, dict[str, str], dict[str, str], list[tuple[str, str, str]], str]:
    from time import perf_counter
    from .config import ConfigurationError, load_settings

    try:
        settings = load_settings()
    except ConfigurationError as exc:
        return False, {"Status": "GAGAL KONFIGURASI"}, {}, [("Latensi", "—", "#94a3b8")], str(exc)

    config_info = {
        "Endpoint": f"{settings.db_host}:{settings.db_port}",
        "Database": settings.db_name,
        "Pengguna": settings.db_user,
        "Schema": settings.db_schema,
        "Timeout": f"{settings.db_connect_timeout} detik",
    }

    started = perf_counter()
    try:
        with open_connection(settings) as conn:
            latency_ms = (perf_counter() - started) * 1000
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        current_database(),
                        current_user,
                        current_setting('server_version'),
                        current_setting('TimeZone'),
                        (
                            SELECT count(*)
                            FROM information_schema.tables
                            WHERE table_schema = %s
                              AND table_type = 'BASE TABLE'
                        ),
                        (
                            SELECT count(*)
                            FROM information_schema.views
                            WHERE table_schema = %s
                        ),
                        (
                            SELECT coalesce(string_agg(extname, ', ' ORDER BY extname), '—')
                            FROM pg_extension
                            WHERE extname IN ('plpgsql', 'pgcrypto', 'btree_gist')
                        )
                    """,
                    (settings.db_schema, settings.db_schema),
                )
                db_name, db_user, pg_ver, tz, tables, views, exts = cur.fetchone()
    except (DatabaseDependencyError, DatabaseConnectionError, PsycopgError) as exc:
        metrics = [
            ("Latensi", "—", "#f87171"),
            ("Tabel", "—", "#94a3b8"),
            ("View", "—", "#94a3b8"),
        ]
        return False, config_info, {}, metrics, str(exc)

    server_info = {
        "DB aktif": db_name,
        "Role aktif": db_user,
        "PostgreSQL": pg_ver,
        "Zona waktu": tz,
        "Ekstensi": exts,
    }
    latency_color = "#4ade80" if latency_ms < 100 else "#fbbf24"
    table_color = "#4ade80" if tables == 40 else "#fbbf24"
    metrics = [
        ("Latensi", f"{latency_ms:.1f} ms", latency_color),
        ("Tabel", str(tables), table_color),
        ("View", str(views), "#67d4e8"),
    ]
    note = "Siap dipakai operasional." if tables == 40 else f"Schema {settings.db_schema} memuat {tables} tabel (target penuh: 40)."
    return True, config_info, server_info, metrics, note


def _kv_text(items: dict[str, str]):
    from rich.text import Text

    body = Text()
    for idx, (label, value) in enumerate(items.items()):
        if idx:
            body.append("\n")
        body.append(f"{label:<12}", style="#94a3b8")
        body.append(value, style="#e2e8f0")
    return body


def _render_sirasa_probe(
    ok: bool,
    config_info: dict[str, str],
    server_info: dict[str, str],
    metrics: list[tuple[str, str, str]],
    note: str,
) -> None:
    try:
        from rich import box
        from rich.columns import Columns
        from rich.console import Console
        from rich.panel import Panel
        from rich.text import Text
    except ImportError:
        print("S I R A S A · DIAGNOSTIK DATABASE")
        print("Status:", "TERHUBUNG" if ok else "TERPUTUS")
        for section in (config_info, server_info):
            for k, v in section.items():
                print(f"{k:<12}: {v}")
        print("Catatan:", note)
        return

    console = Console()
    accent = "#4ade80" if ok else "#f87171"
    badge = "● TERHUBUNG" if ok else "● TERPUTUS"

    header = Text()
    header.append("S I R A S A\n", style="bold #67d4e8")
    header.append("Diagnostik Koneksi PostgreSQL  ·  ", style="#94a3b8")
    header.append(badge, style=f"bold {accent}")

    metric_cards = [
        Panel(
            Text(value, style=f"bold {color}"),
            title=f"[#94a3b8]{label.upper()}[/]",
            title_align="left",
            border_style="#475569",
            box=box.ROUNDED,
            width=22,
        )
        for label, value, color in metrics
    ]

    cards = [
        Panel(
            _kv_text(config_info),
            title="[bold #e2e8f0]KONFIGURASI KONEKSI[/]",
            title_align="left",
            border_style="#475569",
            box=box.ROUNDED,
            width=34,
        )
    ]
    if server_info:
        cards.append(
            Panel(
                _kv_text(server_info),
                title="[bold #e2e8f0]SERVER & SCHEMA[/]",
                title_align="left",
                border_style="#475569",
                box=box.ROUNDED,
                width=34,
            )
        )

    console.print()
    console.print(header)
    console.print("─" * 69, style="#475569")
    console.print(Columns(metric_cards, equal=True, expand=False))
    console.print(Columns(cards, equal=True, expand=False))
    console.print(
        Panel(
            Text(note, style=accent if ok else "#f87171"),
            title="[#94a3b8]RINGKASAN[/]",
            title_align="left",
            border_style=accent if ok else "#f87171",
            box=box.ROUNDED,
            width=69,
        )
    )
    console.print()


if __name__ == "__main__":
    ok, config_info, server_info, metrics, note = _collect_probe()
    _render_sirasa_probe(ok, config_info, server_info, metrics, note)
    raise SystemExit(0 if ok else 1)