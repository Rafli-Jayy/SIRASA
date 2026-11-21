"""Tes autentikasi dengan repository palsu, tanpa mengakses database lokal."""
from __future__ import annotations

import pytest

from app.core.permissions import AccessDenied, require_role
from app.core.session import UserSession
from app.repositories.user_repo import StoredUser
from app.services import auth_service


class FakeConnection:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


@pytest.fixture
def auth_stub(monkeypatch):
    monkeypatch.setattr(auth_service, "load_settings", lambda: object())
    monkeypatch.setattr(auth_service, "open_connection", lambda _: FakeConnection())
    monkeypatch.setattr(auth_service, "verify_password", lambda password, stored: password == "valid_password")
    monkeypatch.setattr(auth_service, "find_by_username", lambda *_: StoredUser(
        101, "poli01", "Petugas Poli", "POLI", True, "fake-hash"
    ))


def test_login_success(auth_stub):
    session = auth_service.login("poli01", "valid_password")
    assert session == UserSession(101, "poli01", "Petugas Poli", "POLI")


def test_login_username_ditrim(auth_stub, monkeypatch):
    seen = []
    def find(_, username):
        seen.append(username)
        return StoredUser(101, "poli01", "Petugas Poli", "POLI", True, "fake-hash")
    monkeypatch.setattr(auth_service, "find_by_username", find)
    auth_service.login("  poli01 ", "valid_password")
    assert seen == ["poli01"]


@pytest.mark.parametrize("username,password", [('', 'valid_password'), ('  ', 'valid_password'), ('poli01', '')])
def test_login_input_kosong_ditolak(auth_stub, username, password):
    with pytest.raises(auth_service.InvalidCredentials):
        auth_service.login(username, password)


def test_login_password_salah(auth_stub):
    with pytest.raises(auth_service.InvalidCredentials, match="Username atau password tidak valid"):
        auth_service.login("poli01", "wrong")


def test_login_akun_tidak_ada(auth_stub, monkeypatch):
    monkeypatch.setattr(auth_service, "find_by_username", lambda *_: None)
    with pytest.raises(auth_service.InvalidCredentials, match="Username atau password tidak valid"):
        auth_service.login("other", "wrong")


def test_login_akun_nonaktif(auth_stub, monkeypatch):
    monkeypatch.setattr(auth_service, "find_by_username", lambda *_: StoredUser(
        101, "poli01", "Petugas Poli", "POLI", False, "fake-hash"
    ))
    with pytest.raises(auth_service.InvalidCredentials, match="Username atau password tidak valid"):
        auth_service.login("poli01", "valid_password")


def test_izin_role(auth_stub):
    session = auth_service.login("poli01", "valid_password")
    require_role(session, "POLI", "DOKTER")
    with pytest.raises(AccessDenied):
        require_role(session, "ADMIN")


def test_izin_tidak_ada_role(auth_stub):
    session = auth_service.login("poli01", "valid_password")
    with pytest.raises(AccessDenied):
        require_role(session)
