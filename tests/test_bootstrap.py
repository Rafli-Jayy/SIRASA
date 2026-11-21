"""Tes setup Admin pertama: satu transaksi, cek dan kunci sebelum INSERT."""
from __future__ import annotations

import pytest

from app.services import bootstrap_service


class FakeConnection:
    def __init__(self):
        self.events = []
        self.entered = False
        self.exited = False
    def __enter__(self):
        self.entered = True
        return self
    def __exit__(self, *args):
        self.exited = True
        return False


@pytest.fixture
def bootstrap_stub(monkeypatch):
    conn = FakeConnection()
    monkeypatch.setattr(bootstrap_service, "load_settings", lambda: object())
    monkeypatch.setattr(bootstrap_service, "open_connection", lambda _: conn)
    monkeypatch.setattr(bootstrap_service, "hash_password", lambda password: "hashed:TEST")
    monkeypatch.setattr(bootstrap_service.user_repo, "lock_admin_bootstrap", lambda c: c.events.append("lock"))
    monkeypatch.setattr(bootstrap_service.user_repo, "admin_exists", lambda c: c.events.append("exists") or False)
    monkeypatch.setattr(bootstrap_service.user_repo, "create_initial_admin", lambda c, u, n, h: c.events.append(("create", u, n, h)) or 1)
    return conn


def test_bootstrap_admin_berhasil(bootstrap_stub):
    user_id = bootstrap_service.bootstrap_first_admin(" Admin_01 ", " Admin SIRASA ", "long_secret_test")
    assert user_id == 1
    assert bootstrap_stub.entered and bootstrap_stub.exited
    assert bootstrap_stub.events == ["lock", "exists", ("create", "Admin_01", "Admin SIRASA", "hashed:TEST")]


def test_bootstrap_tidak_boleh_jika_admin_ada(bootstrap_stub, monkeypatch):
    monkeypatch.setattr(bootstrap_service.user_repo, "admin_exists", lambda c: c.events.append("exists") or True)
    with pytest.raises(bootstrap_service.BootstrapAdminExists):
        bootstrap_service.bootstrap_first_admin("Admin_01", "Admin SIRASA", "long_secret_test")
    assert bootstrap_stub.events == ["lock", "exists"]
    assert bootstrap_stub.exited


@pytest.mark.parametrize("username,name", [('', 'Admin'), ('ab', 'Admin'), ('a b c', 'Admin'), ('a'*51, 'Admin'), ('admin01', ''), ('admin01', 'x'*121)])
def test_invalid_identity_ditolak_sebelum_sql(bootstrap_stub, username, name):
    with pytest.raises(bootstrap_service.BootstrapValidationError):
        bootstrap_service.bootstrap_first_admin(username, name, "long_secret_test")
    assert bootstrap_stub.events == []
