"""Executor independent of UI polling. A heartbeat gap restarts countdown in SQL."""
import threading
from ..config import load_settings
from ..db import open_connection
from ..repositories import operational_repo as repo
from ..utils.permissions import require_role,AccessDenied
from ..repositories import loket_repo


def cycle(stop):
    # Do not hold a transaction across candidates; failure of one does not commit another's work.
    with open_connection(load_settings()) as conn:
        if not repo.schema_ready(conn):return
        ids=repo.candidates(conn)
    for aid in ids:
        if stop.is_set():break
        try:
            with open_connection(load_settings()) as conn:
                repo.tick(conn,aid)
        except Exception:
            # No writes when connection fails; server heartbeat expires. No terminal output.
            continue


class OperationalExecutor:
    """Managed by main, including --client. Database serializes concurrent executors."""
    def __init__(self):
        self.stop=threading.Event();self.thread=None
    def _loop(self):
        while not self.stop.is_set():
            try:cycle(self.stop)
            except Exception:pass  # DB unavailable/schema not installed: hold, retry.
            self.stop.wait(2)
    def __enter__(self):
        self.thread=threading.Thread(target=self._loop,name='sirasa-operational',daemon=True)
        self.thread.start();return self
    def __exit__(self,*_):
        self.stop.set();self.thread.join(timeout=5)


def monitoring(session):
    require_role(session,'ADMIN')
    with open_connection(load_settings()) as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        if loket_repo.account_status(conn,session.user_id)!=('ADMIN',True):raise AccessDenied('Akun Admin tidak aktif.')
        return repo.monitor(conn)
