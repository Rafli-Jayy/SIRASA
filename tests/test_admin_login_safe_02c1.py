"""02C1: tes terisolasi untuk memastikan login ADMIN tidak generate jadwal.

Tes ini mengeksekusi method run aktual melalui AST supaya tidak memerlukan
PostgreSQL, prompt_toolkit, maupun paket GUI/voice.
"""
from __future__ import annotations

import ast
import asyncio
import unittest
from pathlib import Path
from types import SimpleNamespace

CONTROLLER = Path(__file__).resolve().parents[1] / 'app' / 'ui' / 'admin_controller.py'


class Denied(Exception):
    pass


class ForbiddenScheduleController:
    """Generator otomatis tidak boleh disentuh selama login/menu navigasi."""

    def __init__(self, *_):
        raise AssertionError('ScheduleController dipanggil tanpa tindakan ADMIN')


def actual_run():
    tree = ast.parse(CONTROLLER.read_text(encoding='utf-8'))
    controller = next(node for node in tree.body
                      if isinstance(node, ast.ClassDef) and node.name == 'AdminController')
    method = next(node for node in controller.body
                  if isinstance(node, ast.AsyncFunctionDef) and node.name == 'run')
    namespace = {
        'asyncio': asyncio,
        'AccessDenied': Denied,
        'ERRORS': (ValueError,),
        'ScheduleController': ForbiddenScheduleController,
        'GROUPS': {'schedules': ()},
        'error_message': str,
    }
    code = compile(ast.fix_missing_locations(ast.Module(body=[method], type_ignores=[])),
                   str(CONTROLLER), 'exec')
    exec(code, namespace)
    return namespace['run']


class DummyView:
    def __init__(self, actions):
        self.actions = list(actions)
        self.received = []

    async def menu(self, page, *, load=None):
        self.received.append(page)
        return self.actions.pop(0)


class DummyAdmin:
    def __init__(self, role='ADMIN', actions=('logout',)):
        self.session = SimpleNamespace(role=role)
        self.view = DummyView(actions)
        self.messages = []
        self.groups = []
        self.dashboard_calls = 0

    def dashboard(self):
        self.dashboard_calls += 1
        return 'DASHBOARD'

    async def message(self, title, content, **kwargs):
        self.messages.append((title, content, kwargs))

    async def group(self, selection):
        self.groups.append(selection)


class SafeAdminLogin02C1Tests(unittest.TestCase):
    def test_admin_login_only_loads_dashboard(self):
        app = DummyAdmin()
        asyncio.run(actual_run()(app))
        self.assertEqual(app.view.received, ['DASHBOARD'])
        self.assertEqual(app.dashboard_calls, 1)
        self.assertEqual(app.groups, [])
        self.assertEqual(app.messages, [])

    def test_navigating_schedule_does_not_auto_generate(self):
        app = DummyAdmin(actions=('schedules', 'logout'))
        asyncio.run(actual_run()(app))
        self.assertEqual(app.groups, ['schedules'])
        self.assertEqual(app.dashboard_calls, 2)

    def test_non_admin_rejected_before_dashboard(self):
        app = DummyAdmin(role='LOKET')
        asyncio.run(actual_run()(app))
        self.assertEqual(app.view.received, [])
        self.assertEqual(app.dashboard_calls, 0)
        self.assertEqual(len(app.messages), 1)
        self.assertEqual(app.messages[0][0], 'AKSES DITOLAK')

    def test_no_auto_generator_call_inside_login(self):
        code = CONTROLLER.read_text(encoding='utf-8')
        tree = ast.parse(code)
        controller = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name=='AdminController')
        run = next(n for n in controller.body if isinstance(n, ast.AsyncFunctionDef) and n.name=='run')
        self.assertFalse(any(isinstance(n, ast.Attribute) and n.attr == 'auto'
                             for n in ast.walk(run)))
        # Perbaikan login tidak menghapus submenu generator yang dipilih manual.
        self.assertIn("('auto', 'Buat Jadwal Otomatis')", code)


if __name__ == '__main__':
    unittest.main()
