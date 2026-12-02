"""Required objects vs canonical FINAL export (offline, names only).

The live SCHEMA-SYNC-003 audit additionally checks signatures, definitions,
indexes and constraints. This test does not prove migration/body parity.
"""
from pathlib import Path
import re

from app.services.schema_contract import (
    EXPECTED_FUNCTIONS, EXPECTED_TABLES, EXPECTED_TRIGGERS, EXPECTED_VIEWS,
)

SQL_REFERENCE = Path(__file__).resolve().parents[1] / 'sql/SIRASA_SCHEMA_FINAL.sql'


def _names(kind):
    sql = SQL_REFERENCE.read_text(encoding='utf-8-sig')
    # pg_dump uses CREATE FUNCTION (not necessarily OR REPLACE), schema-qualified
    # views, and CREATE CONSTRAINT TRIGGER for deferred guards.
    prefix = r'^\s*CREATE\s+(?:OR\s+REPLACE\s+)?'
    if kind == 'TRIGGER':
        prefix += r'(?:CONSTRAINT\s+)?'
    qualified = '' if kind == 'TRIGGER' else r'sirasa\.'
    pattern = prefix + kind + r'\s+' + qualified + r'([a-z_][a-z_0-9]*)\b'
    return frozenset(re.findall(pattern, sql, flags=re.IGNORECASE | re.MULTILINE))


def test_daftar_tabel_sesuai_skema_referensi():
    assert _names('TABLE') == EXPECTED_TABLES


def test_daftar_view_sesuai_skema_referensi():
    assert _names('VIEW') == EXPECTED_VIEWS


def test_daftar_function_sesuai_skema_referensi():
    # Runtime readiness requires a subset; FINAL also has helper functions.
    names = _names('FUNCTION')
    assert not EXPECTED_FUNCTIONS - names
    assert len(names) == 66  # 67 signatures, issue_counter_ticket overloaded


def test_daftar_trigger_sesuai_skema_referensi():
    names = _names('TRIGGER')
    assert not EXPECTED_TRIGGERS - names
    assert len(names) == 47
