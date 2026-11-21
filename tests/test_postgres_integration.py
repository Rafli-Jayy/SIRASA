"""Tes opsional ke PostgreSQL sungguhan (tanpa mengubah data)."""

import os

import pytest

from app.services.system_service import check_database


@pytest.mark.integration
def test_schema_sirasa_di_postgres_lokal():
    if os.environ.get("SIRASA_RUN_PG_TESTS") != "1":
        pytest.skip("Set SIRASA_RUN_PG_TESTS=1 untuk menguji PostgreSQL lokal")
    report = check_database()
    assert report.ready, report.message
