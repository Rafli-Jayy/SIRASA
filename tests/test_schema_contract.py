"""Kontrak aplikasi tidak boleh menyimpang dari SQL referensi 14 November."""

from pathlib import Path
import re

from app.services.schema_contract import (
    EXPECTED_FUNCTIONS,
    EXPECTED_TABLES,
    EXPECTED_TRIGGERS,
    EXPECTED_VIEWS,
)

SQL_REFERENCE = Path(__file__).resolve().parents[1] / "sql" / "schema_reference_14nov.sql"
LOKET_MIGRATION = Path(__file__).resolve().parents[1] / "sql" / "migrations" / "20261115_loket_tiket.sql"


def _names(pattern: str) -> frozenset[str]:
    sql = SQL_REFERENCE.read_text(encoding="utf-8") + "\n" + LOKET_MIGRATION.read_text(encoding="utf-8")
    sql += "\n" + (SQL_REFERENCE.parent / "migrations" / "20261120_dev023_voice.sql").read_text(encoding="utf-8")
    return frozenset(re.findall(pattern, sql, flags=re.IGNORECASE))


def test_daftar_tabel_sesuai_skema_referensi():
    assert _names(r"\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:sirasa\.)?([a-z_]+)") == EXPECTED_TABLES


def test_daftar_view_sesuai_skema_referensi():
    assert _names(r"\bCREATE\s+VIEW\s+([a-z_]+)") == EXPECTED_VIEWS


def test_daftar_function_sesuai_skema_referensi():
    assert _names(r"\bCREATE\s+OR\s+REPLACE\s+FUNCTION\s+(?:sirasa\.)?([a-z_]+)") == EXPECTED_FUNCTIONS


def test_daftar_trigger_sesuai_skema_referensi():
    assert _names(r"\bCREATE\s+TRIGGER\s+([a-z_]+)") == EXPECTED_TRIGGERS
