"""Preview login tanpa DB. Gunakan hanya kredensial fiktif contoh."""
from .auth_workspace import AuthWorkspace
from ..session import UserSession


def authenticate_demo(username, password):
    if username == 'demo' and password == 'sirasa-demo':
        return UserSession(0, 'demo', 'Petugas Simulasi', 'LOKET'), ''
    return None, 'Preview: gunakan demo / sirasa-demo.'


def main():
    AuthWorkspace(authenticate_demo, preview=True).run()


if __name__ == '__main__':
    main()
