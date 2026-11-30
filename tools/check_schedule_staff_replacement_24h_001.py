"""Isolated definitions only; no imports from app, CLI, or database."""
import ast
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from collections import defaultdict
from pathlib import Path
import runpy
import sys
import types
import unittest
from unittest.mock import Mock


def definitions(path, names, namespace):
    tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
    nodes = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in names]
    if {n.name for n in nodes} != set(names):
        raise RuntimeError(f'Definitions missing: {path}')
    mod = types.ModuleType('_replacement24_' + path.stem)
    sys.modules[mod.__name__] = mod
    mod.__dict__.update(namespace)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec'), mod.__dict__)
    return mod


def run(root):
    s = root / 'app/services'; r = root / 'app/repositories'
    rules = runpy.run_path(str(s / 'scheduling_rules.py'))
    W, WIB, RuleError = (rules[k] for k in ('ShiftWindow','WIB','SchedulingRuleError'))
    class AvailabilityError(ValueError): pass
    leave = types.SimpleNamespace(AvailabilityError=AvailabilityError)
    ns = dict(dataclass=dataclass, datetime=datetime, defaultdict=defaultdict, leave=leave,
              **{k: rules[k] for k in ('ShiftWindow','WIB','validate_shift_gap','validate_normal_shift')})
    single = definitions(s/'staff_replacement_service.py', {'_validate_neighbor_windows','_validate_emergency_window','_plan_assignment'}, ns)
    multi = definitions(s/'staff_multi_replacement_service.py', {'Resolution','_validate_actions'}, dict(ns,single=types.SimpleNamespace(_validate_resolution=Mock())))
    impact = definitions(s/'staff_emergency_impact_service.py', {'Impact','_build'}, ns)
    rows = Mock(return_value=[])
    repo = definitions(r/'staff_emergency_impact_repo.py', {'duties'}, {'_rows': rows})
    day = date(2026,12,6)
    night = W(day,time(22),time(6))
    def duty(window, sid=1): return types.SimpleNamespace(shift_id=sid,window=window)
    def plan(window, aid): return types.SimpleNamespace(assignment_id=aid, slot=types.SimpleNamespace(window=window))
    def instant(d, t): return datetime.combine(d,t,WIB)
    def impact_row():
        return dict(id=1,full_name='Fiktif',duty_type='LOKET',location='Loket 1',shift_name='Malam',
                    work_date=day,start_time=time(22),end_time=time(6),status='TERJADWAL',staff_active=True,
                    attendance_id=None,checked_out_at=None,availability=None)
    counts = dict.fromkeys(('counter_active','exam_active','own_calls','facility_claims','clinic_visits','sessions'),0)
    class Checks(unittest.TestCase):
        def test_next_gap_29(self):
            with self.assertRaises(RuleError): single._validate_neighbor_windows(duty(night),(),((2,W(day+timedelta(days=1),time(6,29),time(9))),))
        def test_next_gap_30(self):
            single._validate_neighbor_windows(duty(night),(),((2,W(day+timedelta(days=1),time(6,30),time(9))),))
        def test_previous_two_day_gap(self):
            prior=W(day-timedelta(days=2),time(23,59),time(23,58))
            with self.assertRaises(RuleError): single._validate_neighbor_windows(duty(W(day,time(0),time(5))),(duty(prior,2),),())
        def test_duplicate_same_window(self):
            single._validate_neighbor_windows(duty(night),(duty(night),),((1,night),))
        def test_same_id_inconsistent(self):
            with self.assertRaises(AvailabilityError): single._validate_neighbor_windows(duty(night),(),((1,W(day,time(21),time(6))),))
        def test_emergency_before_start(self):
            single._validate_emergency_window(instant(day,time(21)),night)
            with self.assertRaises(AvailabilityError): single._validate_emergency_window(instant(day+timedelta(days=1),time(2)),night)
        def test_impact_after_midnight(self):
            item=impact._build(impact_row(),counts,instant(day+timedelta(days=1),time(2)))
            self.assertEqual(item.phase,'SHIFT BERLANGSUNG'); self.assertEqual(item.ends_at,instant(day+timedelta(days=1),time(6)))
        def test_impact_end_boundary(self):
            self.assertEqual(impact._build(impact_row(),counts,instant(day+timedelta(days=1),time(6))).phase,'SHIFT BERAKHIR')
        def test_query_previous_day_parameterized(self):
            now=instant(day+timedelta(days=1),time(2)).replace(tzinfo=None)
            repo.duties(object(),now)
            _,sql,params=rows.call_args.args
            self.assertEqual(sql.count('%s'),len(params)); self.assertEqual(params[-2:],(now,now))
            self.assertIn('sh.ends_at',sql); self.assertIn('sh.starts_at',sql)
        def test_multi_conflict(self):
            p=types.SimpleNamespace(assignments=(plan(night,1),plan(W(day+timedelta(days=1),time(6,29),time(9)),2)))
            with self.assertRaises(RuleError): multi._validate_actions(p,(multi.Resolution(1,42),multi.Resolution(2,42)))
        def test_multi_gap_30(self):
            p=types.SimpleNamespace(assignments=(plan(night,1),plan(W(day+timedelta(days=1),time(6,30),time(9)),2)))
            self.assertEqual(set(multi._validate_actions(p,(multi.Resolution(1,42),multi.Resolution(2,42)))),{1,2})
        def test_closed_shift_blocked(self):
            for active,status in ((False,'TERBUKA'),(True,'DITUTUP')):
                single.repo=types.SimpleNamespace(duty=lambda *_: dict(id=1,user_id=5,status='TERJADWAL',duty_type='LOKET',shift_active=active,daily_status=status))
                with self.assertRaisesRegex(AvailabilityError,'Shift tidak aktif atau sudah ditutup'):
                    single._plan_assignment(None,None,types.SimpleNamespace(staff_id=5),1)
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Checks))
    if not result.wasSuccessful(): raise SystemExit(1)

if __name__=='__main__': run(Path(sys.argv[1]))
