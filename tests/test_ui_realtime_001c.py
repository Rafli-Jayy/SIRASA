"""UI-LATENCY-001C-A: unit test tanpa PostgreSQL, speaker, atau terminal nyata."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from pathlib import Path
import importlib.util

import pytest

from app.realtime import CHANNEL, ChangeSignal, publish_change, listen_changes


class Cursor:
    def __init__(self):
        self.statements = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, query, params=()):
        self.statements.append((query, params))


class Connection:
    def __init__(self):
        self.cursor_object = Cursor()

    def cursor(self):
        return self.cursor_object


def test_pub_notification_parameterized_no_patient_data():
    conn = Connection()
    publish_change(conn, "LOKET")
    assert conn.cursor_object.statements == [
        ("SELECT pg_notify(%s, %s)", (CHANNEL, "LOKET"))
    ]
    with pytest.raises(ValueError):
        publish_change(conn, "012:Nama Pasien")
    assert len(conn.cursor_object.statements) == 1


def test_signal_wakes_without_waiting_full_poll_interval():
    async def scenario():
        signal = ChangeSignal()
        seen = signal.version
        task = asyncio.create_task(signal.wait(seen, 5))
        await asyncio.sleep(.01)
        signal.mark()
        return await asyncio.wait_for(task, .2)

    assert asyncio.run(scenario()) == 1


def test_signal_preserves_notice_before_wait_and_falls_back_on_timeout():
    async def scenario():
        signal = ChangeSignal()
        signal.mark()
        assert await signal.wait(0, 5) == 1
        assert await signal.wait(1, .01) == 1
        signal.mark()
        assert await signal.wait(1, 5) == 2
    asyncio.run(scenario())


def test_listener_respects_disable_switch(monkeypatch):
    monkeypatch.setenv("SIRASA_NO_REALTIME", "1")
    asyncio.run(listen_changes(ChangeSignal()))


def test_listener_reads_real_pg_notification_with_mock_driver(monkeypatch):
    import sys
    import threading
    from types import ModuleType
    db = ModuleType("app.db")
    config = ModuleType("app.config")
    monkeypatch.setitem(sys.modules, "app.db", db)
    monkeypatch.setitem(sys.modules, "app.config", config)

    entered = threading.Event()
    issued = []

    class FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def execute(self, sql):
            issued.append(sql)

        def notifies(self, *, timeout, stop_after):
            entered.set()
            if len(issued) == 1:
                issued.append("NOTIFY SENT")
                yield SimpleNamespace(channel="unrelated")
                yield SimpleNamespace(channel=CHANNEL)
            else:
                threading.Event().wait(.03)
                yield from ()

    class FakeDriver:
        @staticmethod
        def connect(**kwargs):
            assert kwargs["autocommit"] is True
            return FakeConnection()

    monkeypatch.delenv("SIRASA_NO_REALTIME", raising=False)
    db.psycopg = FakeDriver
    config.load_settings = lambda: SimpleNamespace(connection_params=lambda: {})

    async def scenario():
        signal = ChangeSignal()
        listener = asyncio.create_task(listen_changes(signal))
        try:
            assert await asyncio.wait_for(signal.wait(0, .5), 1) >= 1
            assert await asyncio.wait_for(signal.wait(1, .5), 1) >= 2
            assert issued[0] == f"LISTEN {CHANNEL}"
            assert "NOTIFY SENT" in issued
            assert signal.listener_connected
        finally:
            listener.cancel()
            await asyncio.gather(listener, return_exceptions=True)

    asyncio.run(scenario())


def test_repeated_interface_error_keeps_polling_and_terminal_clean(monkeypatch, capsys):
    import sys
    from types import ModuleType
    import app.realtime as realtime
    db = ModuleType("app.db")
    config = ModuleType("app.config")
    monkeypatch.setitem(sys.modules, "app.db", db)
    monkeypatch.setitem(sys.modules, "app.config", config)
    monkeypatch.setattr(realtime, "RETRY_SECONDS", .01)
    monkeypatch.delenv("SIRASA_NO_REALTIME", raising=False)

    class InterfaceError(Exception):
        pass

    class BrokenDriver:
        calls = 0
        @classmethod
        def connect(cls, **kwargs):
            cls.calls += 1
            raise InterfaceError("ProactorEventLoop unsupported")

    db.psycopg = BrokenDriver
    config.load_settings = lambda: SimpleNamespace(connection_params=lambda: {})

    async def scenario():
        signal = ChangeSignal()
        listener = asyncio.create_task(listen_changes(signal))
        try:
            for _ in range(50):
                if signal.listener_error:
                    break
                await asyncio.sleep(.01)
            assert signal.listener_error == "InterfaceError"
            assert signal.listener_connected is False
            assert await signal.wait(signal.version, .01) == signal.version
        finally:
            listener.cancel()
            await asyncio.gather(listener, return_exceptions=True)

    asyncio.run(scenario())
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == ""
    assert BrokenDriver.calls >= 1


def load_patcher():
    filename = Path(__file__).resolve().parents[1] / "TERAPKAN_PATCH_001C.py"
    spec = importlib.util.spec_from_file_location("patch_001c", filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_installer_rejects_conflicting_local_file_without_overwrite(tmp_path, monkeypatch):
    patch = load_patcher()
    (tmp_path / "app").mkdir()
    (tmp_path / "app/realtime.py").write_text("# installed", encoding="utf-8")
    # Tidak menimpa source yang belum cocok dengan hash baseline.
    (tmp_path / "app/ui").mkdir()
    mismatch = tmp_path / "app/ui/admin_workspace.py"
    mismatch.write_text("# local changes", encoding="utf-8")
    with pytest.raises(ValueError):
        patch.install(tmp_path)
    assert mismatch.read_text() == "# local changes"
    assert not (tmp_path / ".sirasa_patch_backups").exists()


def test_repo_patch_inserts_single_notification_after_audit():
    patch = load_patcher()
    samples = {
        "LOKET": (
            "from typing import Any\n" +
            "                    (user_id, action, entity, entity_id, reason))\n\n\ndef queue_summary(connection):\n    pass\n",
            "publish_change(connection, 'LOKET')",
        ),
        "POLI": (
            "from typing import Any\n" +
            '                    "VALUES (%s,%s,%s,%s,%s)", (user_id,action,entity,entity_id,reason))\n',
            "publish_change(connection, 'POLI')",
        ),
        "ADMIN": (
            "from typing import Any\n" +
            "            (user_id, action, entity_name, entity_id, reason))\n",
            "publish_change(connection, 'ADMIN')",
        ),
    }
    for scope, (source, expected) in samples.items():
        revised = patch.update_repo(source, scope=scope, filename=scope)
        assert revised.count(expected) == 1
        assert "from ..realtime import publish_change" in revised


def test_ui_polling_preserved_and_listen_hook_installed():
    patch = load_patcher()
    root = Path(__file__).resolve().parents[1]
    for name, transform in (("admin_workspace.py", patch.update_ui_admin),
                            ("loket_workspace.py", patch.update_ui_loket)):
        path = root / "app" / "ui" / name
        if not path.exists():
            pytest.skip("File UI asli hanya ada setelah dipasang di root project SIRASA")
        raw = path.read_text(encoding="utf-8")
        if "listen_changes(self._realtime)" not in raw:
            new = transform(raw)
        else:
            new = raw
        assert "_realtime.wait(seen, delay)" in new
        assert "listen_changes(self._realtime)" in new
        assert "asyncio.to_thread(load)" in new
        compile(new, str(path), "exec")
