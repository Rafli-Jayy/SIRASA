"""Unit test offline: jadwal mingguan berulang tanpa PostgreSQL."""
from __future__ import annotations

import unittest
import ast
from pathlib import Path
from datetime import date, datetime, time
from types import SimpleNamespace
from unittest.mock import patch

from app.services.operational_demand_service import (DemandSlot, WeeklyDemand, build_demand_preview)
from app.services.operational_demand_store_service import _apply_overrides
from app.services.weekly_recurring_service_03 import (
    OperationalDemandError, propose, next_monday, week_range,
    weekdays_for, RecurringPlan, create_weekly_group,
)


DAY = date(2026, 11, 30)


def snapshot():
    return {
        'users': [
            {'id': 1, 'full_name': 'Raka', 'role': 'LOKET', 'is_active': True},
            {'id': 2, 'full_name': 'Nia', 'role': 'POLI', 'is_active': True},
            {'id': 3, 'full_name': 'Dodi', 'role': 'DOKTER', 'is_active': True},
        ],
        'shifts': [{'id': 5, 'name': 'Pagi', 'is_active': True,
                    'start_time': time(7), 'end_time': time(12)}],
        'counters': [{'id': 10, 'name': 'Loket 1', 'is_active': True}],
        'clinics': [{'id': 20, 'name': 'Poli Umum', 'is_active': True}],
        'rooms': [{'id': 30, 'name': 'Ruang A', 'clinic_id': 20, 'is_active': True}],
        'daily': [], 'unavailability': [], 'weekly': [], 'sessions': [],
    }


def demand(*slots):
    return SimpleNamespace(slots=slots, closed_slots=())


class WeekRecurringTest(unittest.TestCase):
    def test_periode_tanpa_input_tanggal(self):
        self.assertEqual(next_monday(date(2026, 11, 25)), DAY)
        self.assertEqual(week_range(date(2026, 11, 25), 1),
                         (DAY, date(2026, 12, 6)))
        self.assertEqual(week_range(date(2026, 11, 25), 4),
                         (DAY, date(2026, 12, 27)))
        self.assertEqual(next_monday(DAY), date(2026, 12, 7))
        with self.assertRaises(OperationalDemandError):
            week_range(DAY, 8)

    def test_hari_berulang_tidak_perlu_input_satu_satu(self):
        self.assertEqual(weekdays_for('weekday'), (1, 2, 3, 4, 5))
        self.assertEqual(weekdays_for('single', 7), (7,))
        with self.assertRaises(OperationalDemandError):
            weekdays_for('single', 0)

    def test_pola_senin_berulang_empat_minggu(self):
        pattern = WeeklyDemand(1, 'LOKET', 5, 10, 1, DAY)
        preview = build_demand_preview([pattern], DAY, date(2026, 12, 27))
        self.assertEqual([s.day for s in preview.slots], [
            date(2026, 11, 30), date(2026, 12, 7),
            date(2026, 12, 14), date(2026, 12, 21),
        ])
        plan = propose(DAY, date(2026, 12, 27), snapshot(),
                       demand(*preview.slots))
        self.assertEqual(plan.total, 4)
        self.assertEqual(len(plan.new), 4)
        self.assertTrue(plan.safe_to_save)

    def test_tanggal_khusus_tutup_hanya_satu_minggu(self):
        pattern = WeeklyDemand(1, 'LOKET', 5, 10, 1, DAY)
        preview = build_demand_preview([pattern], DAY, date(2026, 12, 27))
        row = {'id': 8, 'service_date': date(2026, 12, 7),
               'duty_type': 'LOKET', 'shift_id': 5, 'location_id': 10,
               'needed': 0, 'shift_active': True, 'location_active': True}
        effective = _apply_overrides(preview, [row])
        self.assertEqual(len(effective.slots), 3)
        self.assertEqual(len(effective.closed_slots), 1)
        self.assertNotIn(date(2026, 12, 7), [x.day for x in effective.slots])
        self.assertIn(date(2026, 12, 14), [x.day for x in effective.slots])

    def test_tanpa_pola_tidak_menjadwalkan_semua_fasilitas(self):
        plan = propose(DAY, DAY, snapshot(), demand())
        self.assertFalse(plan.safe_to_save)
        self.assertEqual(plan.total, 0)
        self.assertEqual(plan.new, ())
        self.assertTrue(any('Belum ada pola' in x for x in plan.issues))

    def test_hanya_slot_yang_diminta_dan_semua_role(self):
        plan = propose(DAY, DAY, snapshot(), demand(
            DemandSlot(DAY, 'LOKET', 5, 10, 1),
            DemandSlot(DAY, 'POLI', 5, 20, 1),
            DemandSlot(DAY, 'DOKTER', 5, 30, 1),
        ))
        self.assertTrue(plan.safe_to_save, plan.issues + plan.missing)
        self.assertEqual(plan.total, 3)
        self.assertEqual(plan.covered, 3)
        self.assertEqual(len(plan.new), 3)
        self.assertEqual(len(plan.sessions), 1)
        self.assertEqual({a.role for a in plan.new}, {'LOKET', 'POLI', 'DOKTER'})

    def test_tidak_tersedia_mencegah_penugasan(self):
        snap = snapshot()
        snap['unavailability'] = [{
            'staff_user_id': 1,
            'starts_at': datetime(2026, 11, 30, 7),
            'ends_at': datetime(2026, 11, 30, 12),
        }]
        plan = propose(DAY, DAY, snap, demand(DemandSlot(DAY, 'LOKET', 5, 10, 1)))
        self.assertFalse(plan.safe_to_save)
        self.assertEqual(plan.new, ())
        self.assertTrue(plan.missing)

    def test_existing_tidak_digandakan(self):
        snap = snapshot()
        snap['daily'] = [{
            'id': 99, 'user_id': 1, 'role': 'LOKET', 'duty_type': 'LOKET',
            'work_date': DAY, 'shift_id': 5, 'counter_id': 10,
            'clinic_id': None, 'room_id': None,
            'start_time': time(7), 'end_time': time(12), 'status': 'TERJADWAL',
            'staff': 'Raka', 'shift': 'Pagi', 'location': 'Loket 1',
            'is_active': True, 'account_active': True, 'shift_active': True,
            'location_active': True,
        }]
        plan = propose(DAY, DAY, snap, demand(DemandSlot(DAY, 'LOKET', 5, 10, 1)))
        self.assertEqual(plan.new, ())
        self.assertEqual(plan.covered, 1)
        self.assertFalse(plan.safe_to_save)
        self.assertEqual(plan.display_rows[0][-1], 'SUDAH ADA')

    def test_poli_tanpa_dokter_ditolak(self):
        plan = propose(DAY, DAY, snapshot(), demand(DemandSlot(DAY, 'POLI', 5, 20, 1)))
        self.assertFalse(plan.safe_to_save)
        self.assertIn('memerlukan pola Dokter', plan.issues[0])

    def test_menu_mingguan_ada_di_controller_admin(self):
        controller = (Path(__file__).resolve().parents[1] / 'app' / 'ui'
                      / 'admin_controller.py').read_text(encoding='utf-8')
        nodes = ast.walk(ast.parse(controller))
        values = []
        for node in nodes:
            if isinstance(node, ast.Tuple):
                try:
                    values.append(ast.literal_eval(node))
                except (ValueError, TypeError, RecursionError):
                    pass
        self.assertIn(('recurring', 'Jadwal Mingguan Berulang'), values)
        self.assertIn('WeeklyRecurringController(self).run()', controller)

    def test_login_admin_tidak_generate_diam_diam(self):
        controller = (Path(__file__).resolve().parents[1] / 'app' / 'ui'
                      / 'admin_controller.py').read_text(encoding='utf-8')
        tree = ast.parse(controller)
        admin_class = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                           and node.name == 'AdminController')
        login = next(node for node in admin_class.body if isinstance(node, ast.AsyncFunctionDef)
                     and node.name == 'run')
        run_text = ast.unparse(login)
        self.assertNotIn('ScheduleController(self).auto()', run_text)

    def test_create_group_all_in_one_transaction(self):
        snap = snapshot()
        conn = SimpleNamespace()
        cm = unittest.mock.MagicMock()
        cm.__enter__.return_value = conn
        session = SimpleNamespace(role='ADMIN', user_id=5)
        with patch('app.services.weekly_recurring_service_03.open_connection', return_value=cm), \
             patch('app.services.weekly_recurring_service_03._authorize') as authorize, \
             patch('app.services.weekly_recurring_service_03.demand_repo.lock_write'), \
             patch('app.services.weekly_recurring_service_03.demand_repo.today', return_value=date(2026, 11, 25)), \
             patch('app.services.weekly_recurring_service_03.demand_repo.master_is_active', return_value=True), \
             patch('app.services.weekly_recurring_service_03.demand_repo.create_weekly', side_effect=range(11, 16)) as insert:
            ids = create_weekly_group(session, role='LOKET', shift_id=5,
                                      location_id=10, needed=1, preset='weekday')
        authorize.assert_called_once_with(conn, session)
        self.assertEqual(ids, (11, 12, 13, 14, 15))
        self.assertEqual(insert.call_count, 5)
        for call in insert.call_args_list:
            self.assertEqual(call.args[1].valid_from, DAY)


if __name__ == '__main__':
    unittest.main()
