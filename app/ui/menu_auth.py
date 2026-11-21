"""Controller autentikasi: renderer -> auth_service -> repository."""
from __future__ import annotations

from ..config import ConfigurationError
from ..db import DatabaseConnectionError, DatabaseDependencyError, PsycopgError
from ..services.auth_service import InvalidCredentials, login
from ..utils.security import CryptoDependencyError
from .auth_workspace import AuthWorkspace


def authenticate(username, password):
    """Hasil sesi atau pesan aman; validasi dan bcrypt tetap milik service."""
    try:
        return login(username, password), ''
    except InvalidCredentials:
        return None, 'Username atau password tidak valid.'
    except (ConfigurationError, CryptoDependencyError, DatabaseDependencyError, DatabaseConnectionError) as exc:
        return None, str(exc)
    except PsycopgError:
        return None, 'Login gagal karena masalah database. Periksa schema dan hak akses.'


def run_login(*, opening=True):
    return AuthWorkspace(authenticate, opening=opening).run()
