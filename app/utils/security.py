"""Operasi bcrypt. Aturan bisnis login tetap berada di service."""
from __future__ import annotations

try:
    import bcrypt
except ImportError:  # Beri error jelas jika dependensi belum dipasang.
    bcrypt = None

MIN_PASSWORD_LENGTH = 12
MAX_BCRYPT_BYTES = 72


class CryptoDependencyError(RuntimeError):
    """Paket bcrypt diperlukan untuk autentikasi."""


class PasswordPolicyError(ValueError):
    """Password tidak memenuhi persyaratan setup akun."""


def validate_new_password(password: str) -> None:
    """Cegah password lemah dan pemotongan diam-diam oleh bcrypt."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise PasswordPolicyError("Password minimal 12 karakter.")
    if len(password.encode("utf-8")) > MAX_BCRYPT_BYTES:
        raise PasswordPolicyError("Password maksimal 72 byte UTF-8 untuk bcrypt.")
    if password != password.strip():
        raise PasswordPolicyError("Password tidak boleh diawali/diakhiri spasi.")


def hash_password(password: str) -> str:
    validate_new_password(password)
    if bcrypt is None:
        raise CryptoDependencyError("Paket bcrypt belum terpasang. Instal requirements.txt.")
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    """Hash rusak atau input berlebihan dianggap tidak valid, bukan crash."""
    if len(password.encode("utf-8")) > MAX_BCRYPT_BYTES:
        return False
    if bcrypt is None:
        raise CryptoDependencyError("Paket bcrypt belum terpasang. Instal requirements.txt.")
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))
    except (UnicodeError, ValueError, TypeError):
        return False
