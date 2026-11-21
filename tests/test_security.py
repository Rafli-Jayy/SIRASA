"""Tes batas input bcrypt dan antarmuka hashing; bcrypt asli dicek terpisah."""
from __future__ import annotations

import hashlib
from types import SimpleNamespace

import pytest

from app.core import security


def fake_bcrypt():
    """Bukan crypto sungguhan; hanya menguji wiring hash/check dan validasi."""
    def hashpw(raw, salt):
        return b"test$" + hashlib.sha256(salt + raw).hexdigest().encode("ascii")
    def checkpw(raw, encoded):
        return encoded == hashpw(raw, b"salt")
    return SimpleNamespace(hashpw=hashpw, checkpw=checkpw, gensalt=lambda rounds: b"salt")


def test_hash_verify_delegasi(monkeypatch):
    monkeypatch.setattr(security, "bcrypt", fake_bcrypt())
    encoded = security.hash_password("RahasIaPanjang!_2026")
    assert encoded.startswith("test$")
    assert security.verify_password("RahasIaPanjang!_2026", encoded)
    assert not security.verify_password("RahasIaPanjang!_2027", encoded)


@pytest.mark.parametrize("password", ["singkat", " ada-spasi-di-awal", "spasi-di-akhir ", "é"*40])
def test_password_policy(password):
    with pytest.raises(security.PasswordPolicyError):
        security.validate_new_password(password)


def test_password_72_bytes_diperbolehkan():
    security.validate_new_password("a" * 72)


def test_password_lebih_72_bytes_ditolak(monkeypatch):
    monkeypatch.setattr(security, "bcrypt", fake_bcrypt())
    assert not security.verify_password("a" * 73, "fake-hash")


def test_hash_tidak_bisa_tanpa_paket(monkeypatch):
    monkeypatch.setattr(security, "bcrypt", None)
    with pytest.raises(security.CryptoDependencyError):
        security.hash_password("long-secret-123")
    with pytest.raises(security.CryptoDependencyError):
        security.verify_password("long-secret-123", "fake-hash")


def test_bcrypt_asli_jika_terpasang():
    pytest.importorskip("bcrypt", reason="Paket bcrypt tidak tersedia di runner")
    encoded = security.hash_password("RahasiaAsliYangPanjang!2026")
    assert encoded.startswith("$2")
    assert security.verify_password("RahasiaAsliYangPanjang!2026", encoded)
    assert not security.verify_password("password-lain", encoded)
