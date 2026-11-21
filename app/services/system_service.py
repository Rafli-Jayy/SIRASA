"""Menilai kesiapan schema; tidak menjalankan migrasi atau mengubah data."""
from __future__ import annotations

from dataclasses import dataclass

from ..config import ConfigurationError, load_settings
from ..db import (
    DatabaseConnectionError,
    DatabaseDependencyError,
    PsycopgError,
    open_connection,
)
from ..repositories.system_repo import DatabaseInventory, inspect_database
from .schema_contract import (
    EXPECTED_FUNCTIONS,
    EXPECTED_TABLES,
    EXPECTED_TRIGGERS,
    EXPECTED_VIEWS,
)


@dataclass(frozen=True)
class DatabaseReport:
    connected: bool
    ready: bool
    database: str
    schema: str
    table_count: int
    view_count: int
    function_count: int
    trigger_count: int
    missing_tables: tuple[str, ...]
    missing_views: tuple[str, ...]
    missing_functions: tuple[str, ...]
    missing_triggers: tuple[str, ...]
    message: str


def _empty_report(database: str, schema: str, message: str, connected: bool = False) -> DatabaseReport:
    return DatabaseReport(
        connected=connected,
        ready=False,
        database=database,
        schema=schema,
        table_count=0,
        view_count=0,
        function_count=0,
        trigger_count=0,
        missing_tables=(),
        missing_views=(),
        missing_functions=(),
        missing_triggers=(),
        message=message,
    )


def _evaluate_inventory(inventory: DatabaseInventory, schema: str) -> DatabaseReport:
    missing_tables = tuple(sorted(EXPECTED_TABLES - inventory.tables))
    missing_views = tuple(sorted(EXPECTED_VIEWS - inventory.views))
    missing_functions = tuple(sorted(EXPECTED_FUNCTIONS - inventory.functions))
    missing_triggers = tuple(sorted(EXPECTED_TRIGGERS - inventory.triggers))

    ready = inventory.schema_exists and not any((
        missing_tables, missing_views, missing_functions, missing_triggers,
    ))
    if not inventory.schema_exists:
        message = f"Koneksi berhasil, tetapi schema '{schema}' belum ada."
    elif ready:
        message = "Koneksi berhasil. Semua objek wajib SIRASA terdeteksi."
    else:
        missing_total = sum(map(len, (
            missing_tables, missing_views, missing_functions, missing_triggers,
        )))
        message = f"Koneksi berhasil, tetapi {missing_total} objek wajib belum ditemukan."

    return DatabaseReport(
        connected=True,
        ready=ready,
        database=inventory.database,
        schema=schema,
        table_count=len(inventory.tables),
        view_count=len(inventory.views),
        function_count=len(inventory.functions),
        trigger_count=len(inventory.triggers),
        missing_tables=missing_tables,
        missing_views=missing_views,
        missing_functions=missing_functions,
        missing_triggers=missing_triggers,
        message=message,
    )


def check_database() -> DatabaseReport:
    """Pemeriksaan read-only; error program yang tak dikenal tidak disembunyikan."""
    try:
        settings = load_settings()
    except ConfigurationError as exc:
        return _empty_report("-", "sirasa", str(exc))

    try:
        with open_connection(settings) as connection:
            inventory = inspect_database(connection, settings.db_schema)
    except (DatabaseDependencyError, DatabaseConnectionError) as exc:
        return _empty_report(settings.db_name, settings.db_schema, str(exc))
    except PsycopgError:
        # Error SQL/perizinan berbeda dari koneksi gagal. Jangan tampilkan data sensitif.
        return _empty_report(
            settings.db_name,
            settings.db_schema,
            "Koneksi berhasil, tetapi pembacaan metadata gagal. Periksa izin database.",
            connected=True,
        )

    return _evaluate_inventory(inventory, settings.db_schema)
