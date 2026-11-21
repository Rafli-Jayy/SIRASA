"""Query metadata PostgreSQL read-only untuk memeriksa kesiapan SIRASA."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DatabaseInventory:
    """Objek yang ditemukan pada satu schema PostgreSQL."""

    database: str
    schema_exists: bool
    tables: frozenset[str]
    views: frozenset[str]
    functions: frozenset[str]
    triggers: frozenset[str]


def _fetch_names(cursor, query: str, schema: str) -> frozenset[str]:
    cursor.execute(query, (schema,))
    return frozenset(row[0] for row in cursor.fetchall())


def inspect_database(connection, schema: str) -> DatabaseInventory:
    """Baca katalog PostgreSQL tanpa mengubah tabel maupun data."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database()")
        database = cursor.fetchone()[0]

        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM pg_catalog.pg_namespace "
            "WHERE nspname = %s)",
            (schema,),
        )
        schema_exists = bool(cursor.fetchone()[0])

        tables = _fetch_names(
            cursor,
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = %s AND table_type = 'BASE TABLE'",
            schema,
        )
        views = _fetch_names(
            cursor,
            "SELECT c.relname FROM pg_catalog.pg_class c "
            "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = %s AND c.relkind = 'v'",
            schema,
        )
        functions = _fetch_names(
            cursor,
            "SELECT p.proname FROM pg_catalog.pg_proc p "
            "JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname = %s AND p.prokind = 'f'",
            schema,
        )
        triggers = _fetch_names(
            cursor,
            "SELECT t.tgname FROM pg_catalog.pg_trigger t "
            "JOIN pg_catalog.pg_class c ON c.oid = t.tgrelid "
            "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = %s AND NOT t.tgisinternal",
            schema,
        )

    return DatabaseInventory(
        database=database,
        schema_exists=schema_exists,
        tables=tables,
        views=views,
        functions=functions,
        triggers=triggers,
    )
