"""Tes regresi CLEANUP-003: modul ADMIN tidak mengimpor generator yang dihapus."""
from __future__ import annotations

import ast
import asyncio
from datetime import datetime
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


def fake_module(name, **attributes):
    obj = types.ModuleType(name)
    for k, v in attributes.items():
        setattr(obj, k, v)
    return obj


def fake_packages():
    result = {}
    for name in ('app', 'app.services', 'app.repositories', 'app.ui', 'app.utils'):
        p = fake_module(name)
        p.__path__ = [str(ROOT / name.replace('.', '/'))]
        result[name] = p
    return result


def load_file(name, path):
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class AdminCleanup003(unittest.TestCase):
    def test_all_three_modules_parse(self):
        for path in ('app/services/admin_dashboard_service.py',
                     'app/ui/admin_table_pages.py', 'app/ui/admin_rollover.py'):
            with self.subTest(path=path):
                ast.parse((ROOT / path).read_text(encoding='utf-8'))

    def test_no_deleted_schedule_imports(self):
        for path in ('app/services/admin_dashboard_service.py',
                     'app/ui/admin_table_pages.py', 'app/ui/admin_rollover.py'):
            tree = ast.parse((ROOT / path).read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    self.assertNotIn('schedule', node.module or '', path)
                    self.assertFalse(any('schedule' in a.name for a in node.names), path)
                if isinstance(node, ast.Import):
                    self.assertFalse(any('schedule' in a.name for a in node.names), path)

    def test_monitoring_dashboard_works_without_schedule_repo(self):
        pkgs = fake_packages()
        clock = datetime(2026, 11, 25, 9, 30)
        cn = types.SimpleNamespace(__enter__=lambda s: s, __exit__=lambda *a: None)
        class Conn:
            def __enter__(self): return self
            def __exit__(self, *args): return False
        db = fake_module('app.db', open_connection=lambda _: Conn())
        require_role = Mock()
        auth = Mock()
        read_only = Mock()
        totals = Mock(return_value={'counters': 3})
        monitors = fake_module('app.repositories.admin_monitor_repo',
            clock=lambda _: clock, totals=totals,
            attendance=lambda _, d: [], HISTORY=('service','calls','tts','activity','attendance'),
            history=lambda *a: [])
        repo = fake_module('app.repositories.admin_dashboard_repo',
            queue_counts=lambda *a: [], old_claims=lambda *a: 0,
            history_counts=lambda *a: [])
        additions = dict(
            **pkgs,
            **{
                'app.config': fake_module('app.config', load_settings=lambda: object()),
                'app.db': db,
                'app.utils.permissions': fake_module('app.utils.permissions', require_role=require_role),
                'app.repositories.admin_repo': fake_module('app.repositories.admin_repo', list_records=lambda *a: []),
                'app.repositories.admin_monitor_repo': monitors,
                'app.repositories.admin_dashboard_repo': repo,
                'app.repositories.loket_repo': fake_module('app.repositories.loket_repo', readonly_snapshot=read_only),
                'app.services.admin_service': fake_module('app.services.admin_service',
                    _authorize=auth, AdminValidationError=ValueError, _date=lambda x, _: x),
                'app.services.admin_monitor_service': fake_module('app.services.admin_monitor_service',
                    summarize_attendance=lambda rows, now: rows, operational_day=lambda conn,now:now.date()),
            },
        )
        # No schedule_repo nor schedule_service stub exists: importing one will fail.
        with patch.dict(sys.modules, additions):
            mod = load_file('app.services.admin_dashboard_service',
                            ROOT / 'app/services/admin_dashboard_service.py')
            output = mod.snapshot(types.SimpleNamespace(role='ADMIN'), 'monitor')
            self.assertEqual(output['totals'], {'counters': 3})
            self.assertEqual(output['queue'], [])
            self.assertEqual(output['old_claims'], 0)
            auth.assert_called_once()
            read_only.assert_called_once()
            require_role.assert_called_once()
            with self.assertRaises(ValueError):
                mod.snapshot(types.SimpleNamespace(role='ADMIN'), 'schedules')

    def test_rollover_and_pager_import_without_deleted_module(self):
        pkgs = fake_packages()
        class Page:
            def __init__(self, title, **kwargs):
                self.title = title
                self.__dict__.update(kwargs)
        class Field:
            def __init__(self, *args, **kwargs): pass
        additions = dict(**pkgs, **{
            'app.ui.admin_workspace': fake_module('app.ui.admin_workspace', Page=Page, Field=Field),
            'app.services.rollover_service': fake_module('app.services.rollover_service', classify=lambda r: 'AMAN'),
            'app.services.admin_service': fake_module('app.services.admin_service', AdminValidationError=ValueError),
        })
        with patch.dict(sys.modules, additions):
            pager = load_file('app.ui.admin_table_pages', ROOT / 'app/ui/admin_table_pages.py')
            rollover = load_file('app.ui.admin_rollover', ROOT / 'app/ui/admin_rollover.py')
            self.assertTrue(hasattr(rollover, 'RolloverController'))
            self.assertTrue(hasattr(pager, 'AdminTablePages'))
            actions = []
            class View:
                async def table_menu(self, page):
                    actions.append(page)
                    return 'back'
                async def menu(self, page): return 'back'
            asyncio.run(pager.AdminTablePages(types.SimpleNamespace(view=View())).paginated(
                'Riwayat', [('waktu', 'admin')],
                [('at', 'Waktu', 22, 10, False), ('user', 'Admin', 18, 9, False)]))
            self.assertEqual(len(actions), 1)
            self.assertEqual(actions[0].title, 'Riwayat')
            self.assertEqual(actions[0].table_rows[0][1]['at'], 'waktu')

    def test_cleanup_controller_and_launcher_do_not_depend_on_schedule(self):
        controller = (ROOT / 'app/ui/admin_controller.py').read_text(encoding='utf-8')
        launcher = (ROOT / 'app/launcher.py').read_text(encoding='utf-8')
        self.assertNotIn('from .admin_schedule', controller)
        self.assertNotIn('schedule_autopilot_runner', launcher)


if __name__ == '__main__':
    unittest.main()
