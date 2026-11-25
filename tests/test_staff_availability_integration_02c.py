"""02C regression; original AUTO-SCHEDULE-003 fixture is imported locally."""
from __future__ import annotations

import asyncio
import importlib
import sys
import types
import unittest
from datetime import datetime, time, timedelta
from unittest.mock import AsyncMock, patch

from test_auto_schedule_multi_003 import MON, fixture, assigned, mod, single


def exclusion(user_id, day=MON, start=7, end=12):
    return {
        'id': 4,
        'staff_user_id': user_id,
        'starts_at': datetime.combine(day, time(start)),
        'ends_at': datetime.combine(day, time(end)),
    }


class GeneratorAvailability02CTests(unittest.TestCase):
    def test_single_rejects_first_unavailable_candidate(self):
        p, snap = fixture(staff_per_role=2)
        sn = {
            'users': snap['users'], 'shifts': snap['shifts'],
            'locations': snap['counters'], 'daily': snap['daily'],
            'weekly': [], 'sessions': [],
            'unavailability': [exclusion(100)],
        }
        params = single.validate('LOKET', MON, MON, today=MON)
        planned = single.propose(params, sn)
        self.assertEqual(len(planned.new), 1)
        self.assertEqual(planned.new[0].user_id, 101)
        self.assertTrue(planned.safe_to_save)

    def test_multi_filters_only_affected_role(self):
        params, snap = fixture(staff_per_role=2)
        snap['unavailability'] = [exclusion(100)]
        planned = mod.propose(params, snap)
        self.assertTrue(planned.safe_to_save)
        self.assertEqual([x.user_id for x in planned.new if x.role == 'LOKET'], [101])
        self.assertEqual([x.user_id for x in planned.new if x.role == 'POLI'], [200])
        self.assertEqual([x.user_id for x in planned.new if x.role == 'DOKTER'], [300])

    def test_all_loket_unavailable_blocks_atomic_save(self):
        params, snap = fixture(staff_per_role=2)
        snap['unavailability'] = [exclusion(100), exclusion(101)]
        planned = mod.propose(params, snap)
        self.assertFalse(planned.safe_to_save)
        self.assertTrue(any('LOKET' in m for m in planned.missing))

    def test_ends_at_shift_start_does_not_block(self):
        params, snap = fixture(staff_per_role=2)
        snap['unavailability'] = [{
            **exclusion(100), 'starts_at': datetime.combine(MON - timedelta(days=1), time(20)),
            'ends_at': datetime.combine(MON, time(7)),
        }]
        planned = mod.propose(params, snap)
        self.assertTrue(planned.safe_to_save)
        self.assertEqual([x.user_id for x in planned.new if x.role == 'LOKET'], [100])

    def test_existing_assignment_flagged_never_changed(self):
        params, snap = fixture(daily=[assigned('LOKET')], staff_per_role=2)
        snap['unavailability'] = [exclusion(100)]
        before = repr(snap)
        planned = mod.propose(params, snap)
        self.assertFalse(planned.safe_to_save)
        self.assertTrue(any('PERLU PENGGANTI' in msg for msg in planned.issues))
        self.assertEqual(repr(snap), before)
        self.assertEqual(snap['daily'][0]['status'], 'TERJADWAL')

    def test_change_after_preview_prevents_persistence(self):
        params, snap = fixture(staff_per_role=2)
        before = mod.propose(params, snap)
        changed = {**snap, 'unavailability': [exclusion(100)]}
        events = []

        class Conn:
            def __enter__(self): return self
            def __exit__(self, *args): return False

        session = types.SimpleNamespace(role='ADMIN', user_id=1)
        with patch.object(mod, 'open_connection', return_value=Conn()), \
             patch.object(mod.repo, 'lock_for_generate', side_effect=lambda c: events.append('LOCK')), \
             patch.object(mod.repo, 'snapshot', return_value=changed), \
             patch.object(mod, 'validate', return_value=params), \
             patch.object(mod.repo, 'save_assignment', side_effect=lambda *args: events.append('INSERT')):
            with self.assertRaisesRegex(ValueError, 'berubah sejak preview'):
                mod.generate(session, before)
        self.assertEqual(events, ['LOCK'])

    def test_multi_lock_checks_availability_table(self):
        class Cursor:
            def __init__(self): self.sql = []
            def execute(self, sql): self.sql.append(sql)
            def __enter__(self): return self
            def __exit__(self, *args): return False
        cursor = Cursor()
        connection = types.SimpleNamespace(cursor=lambda: cursor)
        with patch.object(mod.repo.schedule_repo, 'lock_generation', create=True):
            mod.repo.lock_for_generate(connection)
        self.assertEqual(cursor.sql, [
            'LOCK TABLE sirasa.staff_unavailability IN SHARE MODE'])


class AvailabilityUiSmoke02CTests(unittest.IsolatedAsyncioTestCase):
    async def test_submenu_has_separate_actions(self):
        sys.modules['app.db'].PsycopgError = Exception  # fixture stub used by 02B import
        ui = importlib.import_module('app.ui.admin_staff_availability_02c')
        pages = []

        async def menu(page):
            pages.append(page)
            return 'back'

        parent = types.SimpleNamespace(view=types.SimpleNamespace(menu=menu))
        await ui.StaffAvailabilityController(parent).run()
        self.assertEqual(pages[0].title, 'KETERSEDIAAN PETUGAS')
        labels = {value for key, value in pages[0].choices}
        self.assertTrue(any('Catat Tidak Tersedia' in s for s in labels))
        self.assertTrue(any('Cabut Catatan' in s for s in labels))

    async def test_cancel_form_does_not_write(self):
        sys.modules['app.db'].PsycopgError = Exception
        ui = importlib.import_module('app.ui.admin_staff_availability_02c')
        parent = types.SimpleNamespace(
            session=types.SimpleNamespace(role='ADMIN', user_id=9),
            call=AsyncMock(return_value=[{'id': 1, 'full_name': 'Fiktif',
                                          'role': 'LOKET', 'is_active': True}]),
            view=types.SimpleNamespace(form=AsyncMock(return_value=None)),
        )
        with patch.object(ui.storage, 'register_unavailability') as register:
            await ui.StaffAvailabilityController(parent).create()
        register.assert_not_called()


if __name__ == '__main__':
    unittest.main()
