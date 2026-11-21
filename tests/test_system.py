"""Tes service tanpa koneksi PostgreSQL; validasi status dan jenis error."""

import pytest

from app.config import ConfigurationError, load_settings
from app.repositories.system_repo import DatabaseInventory
from app.services import schema_contract, system_service


class FakeConnection:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _fake_inventory(**overrides):
    fields = dict(
        database="sirasa_db",
        schema_exists=True,
        tables=schema_contract.EXPECTED_TABLES,
        views=schema_contract.EXPECTED_VIEWS,
        functions=schema_contract.EXPECTED_FUNCTIONS,
        triggers=schema_contract.EXPECTED_TRIGGERS,
    )
    fields.update(overrides)
    return DatabaseInventory(**fields)


@pytest.fixture
def stub_connection(monkeypatch):
    monkeypatch.setattr(system_service, "load_settings", lambda: load_settings({}))
    monkeypatch.setattr(system_service, "open_connection", lambda settings: FakeConnection())


def test_seluruh_objek_wajib_ada_berarti_siap(stub_connection, monkeypatch):
    monkeypatch.setattr(system_service, "inspect_database", lambda conn, schema: _fake_inventory())
    report = system_service.check_database()
    assert report.connected and report.ready
    assert report.table_count == 25
    assert report.view_count == 4
    assert report.function_count == 13
    assert report.trigger_count == 11


def test_tabel_hilang_menandai_belum_siap(stub_connection, monkeypatch):
    inventory = _fake_inventory(tables=schema_contract.EXPECTED_TABLES - {"visits"})
    monkeypatch.setattr(system_service, "inspect_database", lambda conn, schema: inventory)
    report = system_service.check_database()
    assert report.connected and not report.ready
    assert report.missing_tables == ("visits",)


@pytest.mark.parametrize("field,missing_field,obj", [
    ("views", "missing_views", "v_queue_monitor"),
    ("functions", "missing_functions", "issue_ticket"),
    ("triggers", "missing_triggers", "ticket_to_loket"),
])
def test_objek_bukan_tabel_juga_wajib(stub_connection, monkeypatch, field, missing_field, obj):
    expected = getattr(schema_contract, f"EXPECTED_{field.upper()}")
    inventory = _fake_inventory(**{field: expected - {obj}})
    monkeypatch.setattr(system_service, "inspect_database", lambda conn, schema: inventory)
    report = system_service.check_database()
    assert report.connected and not report.ready
    assert getattr(report, missing_field) == (obj,)


def test_schema_tidak_ada(stub_connection, monkeypatch):
    monkeypatch.setattr(system_service, "inspect_database", lambda conn, schema: _fake_inventory(
        schema_exists=False, tables=frozenset(), views=frozenset(),
        functions=frozenset(), triggers=frozenset(),
    ))
    report = system_service.check_database()
    assert report.connected and not report.ready
    assert "belum ada" in report.message


def test_error_konfigurasi_menjadi_laporan(monkeypatch):
    def bad_settings():
        raise ConfigurationError("DB_HOST tidak boleh kosong")

    monkeypatch.setattr(system_service, "load_settings", bad_settings)
    report = system_service.check_database()
    assert not report.connected and not report.ready
    assert "DB_HOST" in report.message


def test_error_koneksi_tidak_termasuk_error_query(monkeypatch):
    monkeypatch.setattr(system_service, "load_settings", lambda: load_settings({}))

    def bad_connect(settings):
        raise system_service.DatabaseConnectionError("Koneksi ke PostgreSQL gagal.")

    monkeypatch.setattr(system_service, "open_connection", bad_connect)
    report = system_service.check_database()
    assert not report.connected and not report.ready
    assert "Koneksi" in report.message


def test_error_query_bukan_error_koneksi(stub_connection, monkeypatch):
    def bad_inspect(conn, schema):
        raise system_service.PsycopgError("query gagal, kemungkinan berisi data sensitif")

    monkeypatch.setattr(system_service, "inspect_database", bad_inspect)
    report = system_service.check_database()
    assert report.connected and not report.ready
    assert "pembacaan metadata" in report.message
    assert "sensitif" not in report.message


def test_bug_program_tidak_disembunyikan(stub_connection, monkeypatch):
    def bad_inspect(conn, schema):
        raise ValueError("bug program")

    monkeypatch.setattr(system_service, "inspect_database", bad_inspect)
    with pytest.raises(ValueError, match="bug program"):
        system_service.check_database()
