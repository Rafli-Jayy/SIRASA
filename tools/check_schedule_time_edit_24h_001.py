"""Isolated checks: execute pure definitions and mock repository calls, never import app."""
import ast
import runpy
import sys
import types
import unittest
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from unittest.mock import Mock


def definitions(path, names, namespace):
    tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
    body = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in names]
    if {n.name for n in body} != set(names):
        raise RuntimeError(f'Definitions missing: {path}')
    mod = types.ModuleType('_timeedit_test_' + path.stem)
    sys.modules[mod.__name__] = mod
    mod.__dict__.update(namespace)
    exec(compile(ast.Module(body=body, type_ignores=[]), str(path), 'exec'), mod.__dict__)
    return mod


def run(root):
    # This file is a pure Python rules module, not an app entry point.
    rules = runpy.run_path(str(root / 'app/services/scheduling_rules.py'))
    ns = dict(date=date, datetime=datetime, time=time, timedelta=timedelta, dataclass=dataclass)
    ns.update({k: rules[k] for k in ('ShiftWindow', 'WIB', 'normal_change_deadline', 'validate_normal_change', 'validate_shift_gap')})
    svc = definitions(root / 'app/services/shift_change_service.py', {'Impact', 'evaluate', 'read_impact'}, ns)
    edit = definitions(root / 'app/services/shift_time_edit_service.py', {'Plan', '_prepare'}, dict(ns, base=svc))
    availability = definitions(root / 'app/repositories/staff_availability_repo.py', {'affected'}, {})
    D = date(2027, 1, 5)
    now = datetime(2027, 1, 4, 12, tzinfo=svc.WIB)
    def window(day, start, end, ident=2, status='TERBUKA', active=()):
        return types.SimpleNamespace(day=day, start=start, end=end, daily_id=ident,
                                     shift_id=ident, index=1, label=str(ident), status=status, active=active)
    target = window(D, time(20), time(23), 1)
    duty = dict(id=1, shift_id=1, user_id=9, duty_type='LOKET', status='TERJADWAL',
                counter_id=3, clinic_id=None, room_id=None, role='LOKET', is_active=True, has_attendance=False)
    loc = [dict(duty_type='LOKET', id=3, is_active=True)]
    masters = [dict(id=1, is_active=True)]
    def evaluate(other=(), start=time(22), end=time(6), **kwargs):
        params = dict(now=now, day=D, daily_id=1, start=start, end=end,
                      shifts=(target, *other), duties=[duty], sessions=[], leave=[], locations=loc,
                      eligibility={}, masters=masters)
        params.update(kwargs)
        return svc.evaluate(**params)

    class Checks(unittest.TestCase):
        def test_overnight(self):
            r = evaluate(); self.assertTrue(r.valid, r.blockers)
            self.assertEqual(r.new.ends_at.date(), D + timedelta(days=1))
        def test_next_overlap(self):
            self.assertFalse(evaluate([window(D+timedelta(days=1), time(5), time(8))]).valid)
        def test_next_gap_29(self):
            self.assertFalse(evaluate([window(D+timedelta(days=1), time(6,29), time(8))]).valid)
        def test_next_gap_30(self):
            self.assertTrue(evaluate([window(D+timedelta(days=1), time(6,30), time(8))]).valid)
        def test_previous_overlap(self):
            self.assertFalse(evaluate([window(D-timedelta(days=1), time(22), time(6))], time(5), time(9)).valid)
        def test_previous_two_day_gap(self):
            self.assertFalse(evaluate([window(D-timedelta(days=2), time(23,59), time(23,58))], time(0), time(4)).valid)
        def test_next_two_day_gap(self):
            self.assertFalse(evaluate([window(D+timedelta(days=2), time(0), time(5))], time(23,59), time(23,58)).valid)
        def test_leave_next_day(self):
            leave=[dict(staff_user_id=9, starts_at=datetime.combine(D+timedelta(days=1),time(1)), ends_at=datetime.combine(D+timedelta(days=1),time(2)))]; self.assertFalse(evaluate(leave=leave).valid)
        def test_attendance(self):
            self.assertFalse(evaluate(duties=[dict(duty,has_attendance=True)]).valid)
        def test_session(self):
            self.assertFalse(evaluate(sessions=[dict(shift_id=1)]).valid)
        def test_cutoff(self):
            self.assertFalse(evaluate(now=datetime.combine(D,time(17,1),svc.WIB)).valid)
        def test_legacy_active(self):
            self.assertFalse(evaluate([window(D+timedelta(days=1),time(6,30),time(8),None,'LEGACY',(duty,))]).valid)
        def test_shared_read_bounds(self):
            svc.calendar_repo=Mock(); svc.calendar_repo.read.return_value=([],[])
            svc.calendar=Mock(); svc.calendar.build_calendar.return_value=types.SimpleNamespace(shifts=(target,))
            svc.repo=Mock(); svc.repo.duties.return_value=[duty]; svc.repo.sessions.return_value=[]
            svc.inputs=Mock(); svc.inputs.unavailability.return_value=[]; svc.inputs.locations.return_value=loc; svc.inputs.shifts.return_value=masters
            svc.generator=Mock(); svc.generator.doctor_room_eligibility.return_value={}; svc.generator.database_now.return_value=now
            self.assertTrue(svc.read_impact('conn',now,D,1,time(22),time(6)).valid)
            svc.calendar_repo.read.assert_called_with('conn',D-timedelta(days=2),D+timedelta(days=2))
            svc.inputs.unavailability.assert_called_with('conn',datetime.combine(D,time.min),datetime.combine(D+timedelta(days=2),time.min))
            svc.management=Mock(); edit.repo=Mock(); edit.repo.source_ready.return_value=True; edit.repo.database_ready.return_value=True; edit.repo.date_has_tickets.return_value=True
            self.assertFalse(edit._prepare('conn','session',D,1,time(22),time(6)).valid)
            edit.repo.database_ready.return_value=False
            with self.assertRaises(ValueError): edit._prepare('conn','session',D,1,time(22),time(6))
        def test_availability_sql_parameterized(self):
            availability._rows=Mock(return_value=[])
            start=datetime.combine(D,time(22)); end=datetime.combine(D+timedelta(days=1),time(6))
            availability.affected('conn',9,start,end)
            _,sql,params=availability._rows.call_args.args
            self.assertIn("s.ends_at AT TIME ZONE 'Asia/Jakarta'",sql)
            self.assertIn("s.starts_at AT TIME ZONE 'Asia/Jakarta'",sql)
            self.assertEqual(params,(9,end,start))
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Checks))
    if not result.wasSuccessful(): raise RuntimeError('Time edit isolated checks failed')
    return result.testsRun

if __name__=='__main__':
    run(Path(sys.argv[1]).resolve())
