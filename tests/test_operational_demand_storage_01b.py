"""Unit/mocking SCHEDULE-DEMAND-001B. Tidak menjalankan PostgreSQL nyata."""
from __future__ import annotations

import importlib
import sys
import types
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Sesuai pola test 01A: uji service murni tanpa driver dan rahasia DB.
for name in ('app', 'app.services', 'app.repositories', 'app.utils'):
    if name not in sys.modules:
        m=types.ModuleType(name)
        m.__path__=[str(ROOT.joinpath(*name.split('.')))]
        sys.modules[name]=m


def stub(name, **members):
    if name not in sys.modules:
        sys.modules[name]=types.ModuleType(name)
    vars(sys.modules[name]).update(members)


class AccessDenied(Exception):
    pass


def require_role(session, role):
    if session.role != role:
        raise AccessDenied('Akses ADMIN diperlukan.')


def parse_day(value, label):
    if isinstance(value, date):
        return value
    return date.fromisoformat(value)


stub('app.config', load_settings=lambda: None)
stub('app.db', open_connection=lambda settings: None)
stub('app.utils.permissions', require_role=require_role)
stub('app.services.admin_service', _authorize=lambda conn, session: None,
     _date=parse_day)
stub('app.repositories.admin_repo', log_action=lambda *args: None)
stub('app.repositories.schedule_repo', today=lambda conn: date(2026,11,24),
     lock_generation=lambda conn: None)

from app.services.operational_demand_service import (  # noqa: E402
    WeeklyDemand, DemandSlot, DemandPreview, OperationalDemandError,
)
mod = importlib.import_module('app.services.operational_demand_store_service')
repo_mod = importlib.import_module('app.repositories.operational_demand_repo')
TODAY = date(2026,11,24)
FUTURE = date(2026,11,30)


class Session:
    user_id=7
    role='ADMIN'


class FakeConnection:
    def __init__(self):
        self.sql=[]
        self.commands=[]
    def __enter__(self): return self
    def __exit__(self, exc_type, exc, tb): return False
    def cursor(self): return FakeCursor(self)


class FakeCursor:
    def __init__(self, conn): self.conn=conn
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def execute(self, sql, params=None):
        self.conn.sql.append((sql,params))
    def fetchone(self): return (True,)


def weekly_row(**changes):
    base=dict(id=1, weekday=1,duty_type='LOKET',shift_id=1,
              location_id=10, needed=1, valid_from=FUTURE,
              valid_until=None, is_active=True, shift_active=True, location_active=True)
    base.update(changes)
    return base


def override_row(**changes):
    base=dict(id=2,service_date=FUTURE,duty_type='LOKET',shift_id=1,
              location_id=10,needed=0,change_note='Perubahan layanan',
              shift_active=True,location_active=True)
    base.update(changes)
    return base


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.conn=FakeConnection()
        self.session=Session()

    def test_weekly_mapping(self):
        actual=mod._patterns([weekly_row()])
        self.assertEqual(actual[0], WeeklyDemand(1,'LOKET',1,10,1,FUTURE))

    def test_reject_disabled_shift_in_preview(self):
        with self.assertRaises(OperationalDemandError):
            mod._patterns([weekly_row(shift_active=False)])

    def test_override_zero_closes_existing_slot(self):
        p=DemandPreview(FUTURE,FUTURE,(DemandSlot(FUTURE,'LOKET',1,10,1),))
        value=mod._apply_overrides(p,[override_row()])
        self.assertEqual(value.total_positions,0)
        self.assertEqual(value.slots,())
        self.assertEqual(len(value.closed_slots),1)

    def test_override_can_open_slot_missing_in_weekly(self):
        p=DemandPreview(FUTURE,FUTURE,())
        value=mod._apply_overrides(p,[override_row(needed=1)])
        self.assertEqual(value.total_positions,1)
        self.assertEqual(value.closed_slots,())

    def test_duplicate_override_in_snapshot_rejected(self):
        p=DemandPreview(FUTURE,FUTURE,())
        with self.assertRaisesRegex(OperationalDemandError,'ganda'):
            mod._apply_overrides(p,[override_row(),override_row(id=9)])

    def test_preview_read_only_and_no_write(self):
        with patch.object(mod,'open_connection',return_value=self.conn),\
             patch.object(mod.repo,'weekly',return_value=[weekly_row()]),\
             patch.object(mod.repo,'overrides',return_value=[override_row()]):
            result=mod.preview(self.session,FUTURE,FUTURE)
        self.assertEqual(result.total_positions,0)
        self.assertIn('READ ONLY',str(self.conn.sql[0][0]))

    def test_create_weekly_no_change_to_existing_assignments(self):
        pattern=WeeklyDemand(1,'LOKET',1,10,1,FUTURE)
        with patch.object(mod,'open_connection',return_value=self.conn),\
             patch.object(mod.repo,'lock_write') as locked,\
             patch.object(mod.repo,'today',return_value=TODAY),\
             patch.object(mod.repo,'master_is_active',return_value=True),\
             patch.object(mod.repo,'create_weekly',return_value=5) as saved:
            got=mod.create_weekly(self.session,pattern)
        self.assertEqual(got,5)
        self.assertTrue(locked.called)
        saved.assert_called_once()

    def test_create_weekly_today_refused_before_save(self):
        pattern=WeeklyDemand(2,'LOKET',1,10,1,TODAY)
        with patch.object(mod,'open_connection',return_value=self.conn),\
             patch.object(mod.repo,'lock_write'),\
             patch.object(mod.repo,'today',return_value=TODAY),\
             patch.object(mod.repo,'create_weekly') as saved:
            with self.assertRaisesRegex(OperationalDemandError,'besok'):
                mod.create_weekly(self.session,pattern)
        saved.assert_not_called()

    def test_create_weekly_bad_master_refused(self):
        pattern=WeeklyDemand(1,'LOKET',1,10,1,FUTURE)
        with patch.object(mod,'open_connection',return_value=self.conn),\
             patch.object(mod.repo,'lock_write'),\
             patch.object(mod.repo,'today',return_value=TODAY),\
             patch.object(mod.repo,'master_is_active',return_value=False),\
             patch.object(mod.repo,'create_weekly') as saved:
            with self.assertRaises(OperationalDemandError):
                mod.create_weekly(self.session,pattern)
        saved.assert_not_called()

    def test_override_published_slot_refused(self):
        with patch.object(mod,'open_connection',return_value=self.conn),\
             patch.object(mod.repo,'lock_write'),\
             patch.object(mod.repo,'today',return_value=TODAY),\
             patch.object(mod.repo,'master_is_active',return_value=True),\
             patch.object(mod.repo,'has_published_assignment',return_value=True),\
             patch.object(mod.repo,'create_override') as saved:
            with self.assertRaisesRegex(OperationalDemandError,'sudah punya'):
                mod.create_day_override(self.session,FUTURE,'LOKET',1,10,0,'Ditutup khusus')
        saved.assert_not_called()

    def test_override_future_unscheduled_saved(self):
        with patch.object(mod,'open_connection',return_value=self.conn),\
             patch.object(mod.repo,'lock_write'),\
             patch.object(mod.repo,'today',return_value=TODAY),\
             patch.object(mod.repo,'master_is_active',return_value=True),\
             patch.object(mod.repo,'has_published_assignment',return_value=False),\
             patch.object(mod.repo,'create_override',return_value=17) as saved:
            result=mod.create_day_override(self.session,FUTURE,'LOKET',1,10,0,'Tutup sementara')
        self.assertEqual(result,17)
        saved.assert_called_once()

    def test_override_today_refused(self):
        with patch.object(mod,'open_connection',return_value=self.conn),\
             patch.object(mod.repo,'lock_write'),\
             patch.object(mod.repo,'today',return_value=TODAY),\
             patch.object(mod.repo,'create_override') as saved:
            with self.assertRaises(OperationalDemandError):
                mod.create_day_override(self.session,TODAY,'LOKET',1,10,0,'Tutup sementara')
        saved.assert_not_called()

    def test_override_bad_counts_refused(self):
        with self.assertRaises(OperationalDemandError):
            mod.create_day_override(self.session,FUTURE,'LOKET',1,10,2,'Tutup sementara')
        with self.assertRaises(OperationalDemandError):
            mod.create_day_override(self.session,FUTURE,'POLI',1,10,-1,'Tutup sementara')

    def test_non_admin_refused(self):
        other=types.SimpleNamespace(user_id=5,role='LOKET')
        with patch.object(mod,'open_connection') as conn:
            with self.assertRaises(AccessDenied):
                mod.preview(other,FUTURE,FUTURE)
            with self.assertRaises(AccessDenied):
                mod.create_day_override(other,FUTURE,'LOKET',1,10,0,'Tutup sementara')
        conn.assert_not_called()

    def test_preflight_does_not_install_extension_or_reset_database(self):
        sql=(ROOT/'sql/migrations/20261124_schedule_demand_01b.sql').read_text()
        import re
        stripped=re.sub(r'--[^\n]*','',sql).upper()
        self.assertNotRegex(stripped,r'\b(DROP\s+(TABLE|SCHEMA)|TRUNCATE\s+TABLE|DELETE\s+FROM|UPDATE\s+SIRASA\.)\b')
        self.assertNotIn('CREATE EXTENSION',stripped)
        self.assertIn('EXCLUDE USING GIST',stripped)
        self.assertIn('BEGIN;',stripped)
        self.assertIn('COMMIT;',stripped)

    def test_repo_has_published_assignment_parameterized(self):
        exists=repo_mod.has_published_assignment(self.conn,FUTURE,'LOKET',1,10)
        self.assertTrue(exists)
        sql, params=self.conn.sql[0]
        self.assertIn('counter_id=%s',sql)
        self.assertEqual(params,(FUTURE,'LOKET',1,10))
        self.assertNotIn('LOKET',sql)  # role value goes through parameters.


if __name__=='__main__':
    unittest.main()
