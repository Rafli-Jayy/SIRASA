"""Konfigurasi harus jelas, valid, dan tidak menyebarkan password."""

import pytest

from app.config import ConfigurationError, load_settings


def test_konfigurasi_default():
    settings = load_settings({})
    assert settings.db_host == "localhost"
    assert settings.db_name == "sirasa_db"
    assert settings.db_port == 5432
    assert settings.db_schema == "sirasa"


def test_password_diteruskan_ke_driver():
    settings = load_settings({"DB_PASSWORD": "rahasia-test"})
    assert settings.connection_params()["password"] == "rahasia-test"
    assert "rahasia-test" not in repr(settings.connection_params().keys())


@pytest.mark.parametrize("invalid", ["abc", "0", "65536", "-1", " "])
def test_port_tidak_valid(invalid):
    with pytest.raises(ConfigurationError, match="DB_PORT"):
        load_settings({"DB_PORT": invalid})


@pytest.mark.parametrize("key", ["DB_HOST", "DB_NAME", "DB_USER"])
def test_konfigurasi_wajib_tidak_boleh_kosong(key):
    with pytest.raises(ConfigurationError, match=key):
        load_settings({key: "   "})


@pytest.mark.parametrize("value", ["0", "abc", "-1"])
def test_timeout_tidak_valid(value):
    with pytest.raises(ConfigurationError, match="DB_CONNECT_TIMEOUT"):
        load_settings({"DB_CONNECT_TIMEOUT": value})


def test_password_kosong_diperbolehkan_untuk_pg_trusted_auth():
    assert load_settings({"DB_PASSWORD": ""}).db_password == ""


def test_eksplisit_env_tidak_tergantung_file_dotenv(monkeypatch):
    def should_not_call(*args, **kwargs):
        raise AssertionError("Jangan baca .env untuk mapping eksplisit")

    monkeypatch.setattr("app.config.load_dotenv", should_not_call)
    assert load_settings({}).db_name == "sirasa_db"
