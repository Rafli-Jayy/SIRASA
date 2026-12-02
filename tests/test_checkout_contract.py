"""Pemeriksaan statis minimal, tidak menghubungkan database."""
import ast
from pathlib import Path


def test_checkout_files_parse():
    base = Path(__file__).resolve().parents[1]
    for name in ('app/services/checkout_service.py', 'app/repositories/checkout_repo.py', 'app/services/checkout_rules.py'):
        ast.parse((base / name).read_text(encoding='utf-8'))


def test_checkout_has_no_schema_write():
    base = Path(__file__).resolve().parents[1]
    code = (base / 'app/repositories/checkout_repo.py').read_text(encoding='utf-8').upper()
    assert 'DROP TABLE' not in code
    assert 'ALTER TABLE' not in code
    assert 'DELETE FROM' not in code
