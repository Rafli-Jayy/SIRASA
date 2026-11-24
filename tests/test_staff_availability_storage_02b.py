"""STAFF-AVAIL-02B tests: pure unit/mock, NO PostgreSQL connection/write."""
from __future__ import annotations

import importlib
import sys
import types
import unittest
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

for package in ('app', 'app.services', 'app.repositories', 'app.utils'):
    if package not in sys.modules:
        module = types.ModuleType(package)
        module.__path__ = [str(ROOT.joinpath(*package.split('.')))]
        sys.modules[package] = module


def stub(name, **members):
    if name not in sys.modules:
        sys.modules[name] = types.ModuleType(name)
    vars(sys.modules[name]).update(members)


class AccessDenied(Exception):
    pass


def require_role(session, role):
    if session.role != role:
        raise AccessDenied('Khusus ADMIN')


stub('app.config', load_settings=lambda: None)
class FakePsycopgError(Exception):
    sqlstate = None

stub('app.db', open_connection=lambda *args: None, PsycopgError=FakePsycopgError)
stub('app.utils.permissions', require_role=require_role)
stub('app.services.admin_service', _authorize=lambda *args: None,
     _date=lambda x, label: date.fromisoformat(x) if isinstance(x, str) else x)
stub('app.repositories.admin_repo', log_action=lambda *args: None)

rules = importlib.import_module('app.services.staff_availability_rules_02a')
store = importlib.import_module('app.services.staff_availability_store_02b')
repo = importlib.import_module('app.repositories.staff_availability_repo_02b')
NOW = datetime(2026, 11, 24, 8, 0)
START = datetime(2026, 11, 25, 7, 0)
END = datetime(2026, 11, 25, 12, 0)


class Session:
    role = 'ADMIN'
    user_id = 100


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self.description = [types.SimpleNamespace(name='id')]

    def __enter__(self): return self
    def __exit__(self, *args): return False
    def execute(self, sql, params=None): self.conn.executed.append((sql, params))
    def fetchall(self): return []
    def fetchone(self): return (91,)


class FakeConn:
    def __init__(self):
        self.executed = []
        self.exit_error = None

    def __enter__(self): return self
    def __exit__(self, kind, error, traceback):
        self.exit_error = kind
        return False
    def cursor(self): return FakeCursor(self)


class Storage02BTests(unittest.TestCase):
    def call_register(self, **overrides):
        args = dict(staff_id=5, starts_at=START, ends_at=END)
        args.update(overrides)
        return store.register_unavailability(Session(), **args)

    def happy_patches(self, connection=None, *, assignments=()):
        conn = connection or FakeConn()
        patches = [
            patch.object(store, 'open_connection', return_value=conn),
            patch.object(repo, 'lock_staff', return_value={'id':5, 'role':'POLI', 'is_active':True}),
            patch.object(repo, 'now_wib', return_value=NOW),
            patch.object(repo, 'active_in_period', return_value=[]),
            patch.object(repo, 'create', return_value=91),
            patch.object(repo, 'published_assignments', return_value=list(assignments)),
            patch.object(store.admin_repo, 'log_action'),
        ]
        return patches

    def test_register_success_flags_existing_assignment_without_changes(self):
        assignments = ({'assignment_id':801,'staff_user_id':5,'work_date':START.date(),
                        'start_time':time(7), 'end_time':time(11), 'status':'TERJADWAL'},)
        managers = self.happy_patches(assignments=assignments)
        for manager in managers: manager.start()
        try:
            result = self.call_register()
            self.assertEqual((result.record_id, result.assignments_needing_review), (91, (801,)))
            self.assertEqual(store.admin_repo.log_action.call_count, 1)
            self.assertFalse(hasattr(repo, 'update_assignment'))
        finally:
            for manager in reversed(managers): manager.stop()

    def test_register_ignores_unaffected_assignment(self):
        tasks = ({'assignment_id':802,'staff_user_id':5,'work_date':START.date(),
                  'start_time':time(12), 'end_time':time(16), 'status':'TERJADWAL'},)
        managers=self.happy_patches(assignments=tasks)
        for manager in managers: manager.start()
        try:
            self.assertEqual(self.call_register().assignments_needing_review, ())
        finally:
            for manager in reversed(managers): manager.stop()

    def test_non_admin_cannot_register(self):
        class Staff: role='LOKET'; user_id=1
        with self.assertRaises(AccessDenied):
            store.register_unavailability(Staff(), 5, START, END)

    def test_reject_bad_staff_id(self):
        for value in (0, -1, True, '2', None):
            with self.subTest(value=value), self.assertRaises(rules.AvailabilityRuleError):
                self.call_register(staff_id=value)

    def test_reject_timezone_aware_datetime(self):
        with self.assertRaises(rules.AvailabilityRuleError):
            self.call_register(starts_at=START.replace(tzinfo=timezone.utc))

    def test_reject_invalid_text_time(self):
        with self.assertRaises(rules.AvailabilityRuleError):
            self.call_register(starts_at='tanggal besok')

    def test_accept_iso_local_time(self):
        managers=self.happy_patches()
        for manager in managers: manager.start()
        try:
            self.assertEqual(self.call_register(starts_at='2026-11-25T07:00',
                                                ends_at='2026-11-25T12:00').record_id, 91)
        finally:
            for manager in reversed(managers): manager.stop()

    def test_reject_reverse_period(self):
        with self.assertRaises(rules.AvailabilityRuleError):
            self.call_register(ends_at=START)

    def test_reject_more_than_31_days(self):
        with self.assertRaises(rules.AvailabilityRuleError):
            self.call_register(ends_at=START+timedelta(days=32))

    def test_reject_already_started(self):
        managers=self.happy_patches()
        for manager in managers: manager.start()
        try:
            with self.assertRaises(rules.AvailabilityRuleError):
                self.call_register(starts_at=NOW)
            repo.create.assert_not_called()
        finally:
            for manager in reversed(managers): manager.stop()

    def test_reject_inactive_staff(self):
        managers=self.happy_patches()
        for manager in managers: manager.start()
        try:
            repo.lock_staff.return_value = {'id':5, 'role':'POLI', 'is_active':False}
            with self.assertRaises(rules.AvailabilityRuleError): self.call_register()
            repo.create.assert_not_called()
        finally:
            for manager in reversed(managers): manager.stop()

    def test_reject_admin_as_unavailable_staff(self):
        managers=self.happy_patches()
        for manager in managers: manager.start()
        try:
            repo.lock_staff.return_value = {'id':5, 'role':'ADMIN', 'is_active':True}
            with self.assertRaises(rules.AvailabilityRuleError): self.call_register()
        finally:
            for manager in reversed(managers): manager.stop()

    def test_reject_overlap_before_insert(self):
        managers=self.happy_patches()
        for manager in managers: manager.start()
        try:
            repo.active_in_period.return_value = [{'id':1}]
            with self.assertRaises(rules.AvailabilityRuleError): self.call_register()
            repo.create.assert_not_called()
        finally:
            for manager in reversed(managers): manager.stop()

    def test_concurrent_pg_overlap_raises_safe_error(self):
        managers=self.happy_patches()
        for manager in managers: manager.start()
        try:
            error=FakePsycopgError('exclusion violation')
            error.sqlstate='23P01'
            repo.create.side_effect=error
            with self.assertRaisesRegex(rules.AvailabilityRuleError, 'bertabrakan'):
                self.call_register()
            store.admin_repo.log_action.assert_not_called()
        finally:
            for manager in reversed(managers): manager.stop()

    def test_other_postgres_error_propagates(self):
        managers=self.happy_patches()
        for manager in managers: manager.start()
        try:
            error=FakePsycopgError('database unavailable')
            error.sqlstate='08006'
            repo.create.side_effect=error
            with self.assertRaises(FakePsycopgError):
                self.call_register()
        finally:
            for manager in reversed(managers): manager.stop()

    def test_pg_exclusion_constraint_covers_concurrent_overlap(self):
        sql=(ROOT/'sql/migrations/20261124_staff_unavailability_02b.sql').read_text()
        self.assertIn('EXCLUDE USING gist',sql)
        self.assertIn('staff_user_id WITH =',sql)
        self.assertIn("tsrange(starts_at, ends_at, '[)') WITH &&",sql)
        self.assertIn('WHERE (revoked_at IS NULL)',sql)

    def test_migration_has_no_destructive_commands_or_auto_extension(self):
        sql=(ROOT/'sql/migrations/20261124_staff_unavailability_02b.sql').read_text().upper()
        self.assertNotIn('DROP TABLE ',sql)
        self.assertNotIn('TRUNCATE ',sql)
        self.assertNotIn('DELETE FROM ',sql)
        self.assertNotIn('CREATE EXTENSION ',sql)
        self.assertIn('BEGIN;',sql)
        self.assertIn('COMMIT;',sql)

    def test_preview_readonly_and_needs_replacement(self):
        conn = FakeConn()
        tasks = [{'assignment_id':88,'staff_user_id':5,'work_date':START.date(),
                  'start_time':time(7), 'end_time':time(12), 'status':'TERJADWAL'}]
        exceptions = [{'id':2,'staff_user_id':5,'starts_at':START,'ends_at':END,
                       'recorded_by':100,'recorded_at':NOW}]
        with patch.object(store,'open_connection',return_value=conn), \
             patch.object(repo,'active_in_period',return_value=exceptions), \
             patch.object(repo,'published_assignments',return_value=tasks), \
             patch.object(repo,'create') as create:
            result=store.preview(Session(),START.date(),START.date())
            self.assertEqual(result.assignments_needing_review,(88,))
            self.assertEqual(len(result.active_exceptions),1)
            create.assert_not_called()
            self.assertIn('READ ONLY', conn.executed[0][0])

    def test_preview_rejects_invalid_range(self):
        with self.assertRaises(rules.AvailabilityRuleError):
            store.preview(Session(), START.date(), START.date()-timedelta(days=1))

    def test_preview_only_admin(self):
        class Staff: role='DOKTER'; user_id=4
        with self.assertRaises(AccessDenied):
            store.preview(Staff(), START.date(), START.date())

    def test_revoke_future_record(self):
        row={'id':12, 'starts_at':START,'ends_at':END,'revoked_at':None,'staff_user_id':5}
        with patch.object(store,'open_connection',return_value=FakeConn()), \
             patch.object(repo,'lock_record',return_value=row), \
             patch.object(repo,'now_wib',return_value=NOW), \
             patch.object(repo,'revoke',return_value=12) as revoke, \
             patch.object(store.admin_repo,'log_action') as log:
            self.assertEqual(store.revoke_unavailability(Session(), 12),12)
            revoke.assert_called_once()
            log.assert_called_once()

    def test_revoke_past_record_refused(self):
        row={'id':12, 'starts_at':NOW,'ends_at':END,'revoked_at':None,'staff_user_id':5}
        with patch.object(store,'open_connection',return_value=FakeConn()), \
             patch.object(repo,'lock_record',return_value=row), \
             patch.object(repo,'now_wib',return_value=NOW), \
             patch.object(repo,'revoke') as revoke:
            with self.assertRaises(rules.AvailabilityRuleError):
                store.revoke_unavailability(Session(),12)
            revoke.assert_not_called()

    def test_revoke_twice_refused(self):
        row={'id':12, 'starts_at':START,'ends_at':END,'revoked_at':NOW,'staff_user_id':5}
        with patch.object(store,'open_connection',return_value=FakeConn()), \
             patch.object(repo,'lock_record',return_value=row), \
             patch.object(repo,'revoke') as revoke:
            with self.assertRaises(rules.AvailabilityRuleError):
                store.revoke_unavailability(Session(),12)
            revoke.assert_not_called()

    def test_sql_parameterized_lookup(self):
        conn = FakeConn()
        repo.active_in_period(conn,START,END,5)
        sql, params=conn.executed[-1]
        self.assertIn('staff_user_id=%s',sql)
        self.assertEqual(params,(END,START,5))
        self.assertNotIn(str(START),sql)

    def test_sql_parameterized_assignment_filter(self):
        conn=FakeConn()
        repo.published_assignments(conn,START.date(),START.date(),5)
        sql,params=conn.executed[-1]
        self.assertIn('da.user_id=%s',sql)
        self.assertEqual(params,(START.date(),START.date(),5))

    def test_no_mandatory_medical_reason(self):
        sql=(ROOT/'sql/migrations/20261124_staff_unavailability_02b.sql').read_text()
        self.assertNotIn('diagnosis',sql.lower())
        self.assertNotIn('medical_reason',sql.lower())


if __name__ == '__main__': unittest.main()
