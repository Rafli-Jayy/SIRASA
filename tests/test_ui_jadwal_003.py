"""Unit test UI-JADWAL-003 tanpa koneksi ke database.

Gunakan fake UI; tidak mengimpor app asli supaya modul lain tidak terpengaruh.
"""
from __future__ import annotations

import asyncio
import importlib.util
import sys
import tempfile
import types
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / 'app/ui/admin_schedule_hub.py'
INSTALLER = ROOT / 'PASANG_UI_JADWAL_003.py'


class FakePage:
    def __init__(self, title, **kwargs):
        self.title = title
        self.__dict__.update(kwargs)


class FakeField:
    def __init__(self, key, label, default=None, options=None):
        self.key, self.label, self.default, self.options = key, label, default, options


class FakeSchedule:
    def __init__(self, parent):
        self.p = parent

    async def generate(self):
        self.p.routes.append('generate')

    async def sessions(self):
        self.p.routes.append('sessions')


class FakeAuto:
    def __init__(self, parent):
        self.p = parent

    async def run(self):
        self.p.routes.append('auto')


def load_module():
    """Isolasi namespace test sendiri agar tidak menimpa app SIRASA."""
    base = 'ui_jadwal_003_fake'
    pkg = types.ModuleType(base)
    pkg.__path__ = []
    sys.modules[base] = pkg
    ui = types.ModuleType(base + '.ui')
    ui.__path__ = []
    sys.modules[base + '.ui'] = ui
    workspace = types.ModuleType(base + '.ui.admin_workspace')
    workspace.Page, workspace.Field = FakePage, FakeField
    sys.modules[workspace.__name__] = workspace
    auto = types.ModuleType(base + '.ui.admin_auto_schedule')
    auto.AutoScheduleController = FakeAuto
    sys.modules[auto.__name__] = auto
    schedule = types.ModuleType(base + '.ui.admin_schedule')
    schedule.BACK, schedule.BREAD = ('back', 'Kembali'), 'Admin / Jadwal & Penugasan'
    schedule.ScheduleController, schedule.today_wib = FakeSchedule, lambda: date(2026, 11, 24)
    sys.modules[schedule.__name__] = schedule
    name = base + '.ui.admin_schedule_hub'
    spec = importlib.util.spec_from_file_location(name, MODULE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


MOD = load_module()


def record(id, day, role='LOKET', status='TERJADWAL', staff=None):
    return {'id': id, 'work_date': day, 'duty_type': role,
            'status': status, 'staff_name': staff or f'Petugas {id}',
            'username': f'user{id}', 'shift': 'Pagi', 'location_name': 'Loket 1'}


class FakeView:
    def __init__(self, menu_actions=None, table_actions=None, forms=None):
        self.menus = list(menu_actions or [])
        self.tables = list(table_actions or [])
        self.forms = list(forms or [])
        self.pages = []
        self.table_pages = []

    async def menu(self, page, **kwargs):
        self.pages.append(page)
        return self.menus.pop(0) if self.menus else 'back'

    async def table_menu(self, page):
        self.table_pages.append(page)
        return self.tables.pop(0) if self.tables else 'back'

    async def form(self, title, fields, **kwargs):
        return self.forms.pop(0) if self.forms else None


class FakeParent:
    def __init__(self, rows=(), view=None):
        self.rows = list(rows)
        self.view = view or FakeView()
        self.calls = []
        self.routes = []

    async def call(self, method, *args):
        self.calls.append((method, args))
        if method == 'list_data' and args == ('daily',):
            return list(self.rows)
        raise AssertionError('Panggilan service yang tidak diminta')

    async def manage(self, kind):
        self.routes.append(kind)

    async def message(self, title, text, **kwargs):
        self.routes.append(('message', title))


class UIJadwalTests(unittest.TestCase):
    def test_filter_seven_days_and_saved_only(self):
        first = date(2026, 11, 24)
        entries = [
            record(1, first),
            record(2, first + timedelta(days=6), role='POLI'),
            record(3, first + timedelta(days=7)),
            record(4, first, status='DIBATALKAN'),
        ]
        out = MOD._visible_records(entries, first)
        self.assertEqual([r['id'] for r in out], [1, 2])
        self.assertEqual([r['id'] for r in MOD._visible_records(entries, first, 'LOKET')], [1])
        self.assertEqual([r['id'] for r in MOD._visible_records(entries, first, include_history=True)], [1, 4, 2])

    def test_overview_daily_not_legacy_generator(self):
        day = date(2026, 11, 24)
        cards = MOD._overview([record(1, day), record(2, day, status='DIGANTIKAN'),
                               record(3, day + timedelta(days=1), role='POLI')], day)
        self.assertIn('LOKET 1', cards[0][1][0])
        self.assertIn('POLI 1', cards[0][1][1])
        self.assertNotIn('Preview Generator', repr(cards))

    def test_main_menu_only_four_actions(self):
        parent = FakeParent([record(1, date(2026, 11, 24))], FakeView(menu_actions=['back']))
        asyncio.run(MOD.ScheduleHubController(parent).run())
        names = [key for key, label in parent.view.pages[0].choices]
        self.assertEqual(names, ['auto', 'list', 'manage', 'settings', 'back'])
        self.assertEqual(parent.calls, [('list_data', ('daily',))])

    def test_list_shows_real_saved_rows_and_detail(self):
        parent = FakeParent([record(2, date(2026, 11, 25), staff='Nisa Kirana')],
                            FakeView(menu_actions=['back'], table_actions=[0, 'back']))
        asyncio.run(MOD.ScheduleHubController(parent).list_saved())
        page = parent.view.table_pages[0]
        self.assertEqual(page.table_rows[0][1]['staff'], 'Nisa Kirana')
        self.assertIn('JADWAL PETUGAS TERSIMPAN', page.title)
        self.assertEqual(parent.view.pages[0].title, 'RINCIAN JADWAL PETUGAS')
        self.assertTrue(all(method == 'list_data' for method, _ in parent.calls))

    def test_empty_state_and_filters(self):
        day = date(2026, 11, 24)
        parent = FakeParent([record(1, day, status='DIBATALKAN')],
                            FakeView(table_actions=['status', 'back']))
        asyncio.run(MOD.ScheduleHubController(parent).list_saved())
        self.assertTrue(parent.view.table_pages[0].empty)
        self.assertFalse(parent.view.table_pages[1].empty)
        self.assertEqual(parent.view.table_pages[1].table_rows[0][1]['status'], 'DIBATALKAN')

    def test_settings_keeps_legacy_actions(self):
        parent = FakeParent(view=FakeView(menu_actions=['shifts', 'weekly', 'daily',
                                                      'generate', 'sessions', 'back']))
        asyncio.run(MOD.ScheduleHubController(parent).settings())
        self.assertEqual(parent.routes, ['shifts', 'weekly', 'daily', 'generate', 'sessions'])

    def test_auto_route(self):
        parent = FakeParent(view=FakeView(menu_actions=['auto', 'back']))
        asyncio.run(MOD.ScheduleHubController(parent).run())
        self.assertEqual(parent.routes, ['auto'])

    def test_invalid_date_does_not_save(self):
        parent = FakeParent(view=FakeView(table_actions=['date', 'back'],
                                          forms=[{'begin': 'salah'}]))
        asyncio.run(MOD.ScheduleHubController(parent).list_saved())
        self.assertIn(('message', 'TANGGAL TIDAK VALID'), parent.routes)


class InstallerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location('ui_jadwal_003_installer', INSTALLER)
        cls.installer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.installer)

    def make_root(self, root, with_002=True):
        ui = root / 'app/ui'
        ui.mkdir(parents=True)
        old = "from .admin_schedule_manage import ScheduleManageController\nclass AdminController:\n    async def group(self,key):\n        pass\n"
        (ui / 'admin_controller.py').write_text(old, encoding='utf-8')
        (ui / 'admin_auto_schedule.py').write_text('x=1\n', encoding='utf-8')
        if with_002:
            (ui / 'admin_schedule_manage.py').write_text('x=1\n', encoding='utf-8')
        return old

    def test_installer_backup_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            old = self.make_root(root)
            self.installer.install(root, ROOT)
            new = (root/'app/ui/admin_controller.py').read_text(encoding='utf-8')
            self.assertIn('ScheduleHubController(self).run()', new)
            self.assertIn('ScheduleManageController', new)
            self.assertEqual((root/'.sirasa_patch_backups/UI-JADWAL-003/admin_controller.py').read_text(), old)
            self.assertTrue((root/'app/ui/admin_schedule_hub.py').is_file())
            with self.assertRaisesRegex(RuntimeError, 'tidak akan ditimpa'):
                self.installer.install(root, ROOT)

    def test_installer_requires_patch_002(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            old = self.make_root(root, with_002=False)
            with self.assertRaisesRegex(RuntimeError, 'AUTO-SCHEDULE-002'):
                self.installer.install(root, ROOT)
            self.assertEqual((root/'app/ui/admin_controller.py').read_text(encoding='utf-8'), old)


if __name__ == '__main__':
    unittest.main()
