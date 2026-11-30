"""Run pure definitions on the patched snapshot; no app import, DB or CLI."""
import ast
import runpy
import sys
import types
import unittest
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Iterable, Mapping
from unittest.mock import Mock


def definitions(path, names, namespace):
    tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
    nodes = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in names]
    if {n.name for n in nodes} != set(names):
        raise RuntimeError(f'Definitions missing: {path}')
    mod = types.ModuleType('_pub24_' + path.stem)
    sys.modules[mod.__name__] = mod
    mod.__dict__.update(namespace)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec'), mod.__dict__)
    return mod


def run(root):
    s = root / 'app/services'; r = root / 'app/repositories'
    ns = dict(date=date, datetime=datetime, time=time, timedelta=timedelta, dataclass=dataclass,
              defaultdict=defaultdict, Iterable=Iterable, Mapping=Mapping)
    rules = runpy.run_path(str(s / 'scheduling_rules.py'))
    ns.update({k: rules[k] for k in ('WIB','ShiftWindow','SchedulingRuleError','validate_normal_shift',
                                     'validate_normal_change','validate_shift_gap','week_bounds')})
    W=ns['ShiftWindow']; WIB=ns['WIB']
    inp=definitions(s/'scheduling_inputs_service.py', {'DemandSlot','WeekInputs','_role_available','_load_week_snapshot'}, ns)
    gen=definitions(s/'scheduling_generator_service.py', {'ExistingDuty','SlotPreview','SchedulePreview','_key','_duty_from_row','_seconds','_matching','build_schedule_preview','read_neighbor_context','_preview_on_connection'}, dict(ns,DemandSlot=inp.DemandSlot,WeekInputs=inp.WeekInputs))
    repo=definitions(r/'scheduling_generator_repo.py', {'stored_windows'}, {})
    # Isolate routine conflict checking from allocation strategy. It still uses the real build_preview and rules.
    @dataclass(frozen=True)
    class RoutineShift:
        weekday:int; shift_id:int; name:str; start:time; end:time
    class Allocator:
        def __init__(self, shift, *args): self.shift=shift
        def seed(self): pass
        def expand(self): pass
        def result(self): return routine.ShiftProposal(self.shift,(routine.FacilityProposal('LOKET',1,'L',1),))
    routine=definitions(s/'routine_allocation_service.py', {'AllocationError','FacilityProposal','ShiftProposal','DayProposal','build_preview'}, dict(ns,RoutineShift=RoutineShift,_ShiftAllocator=Allocator))
    D=date(2027,1,4); E=D+timedelta(days=6); now=datetime(2027,1,1,12,tzinfo=WIB)
    def legacy(window, *, existing=(), stored=()):
        slot=inp.DemandSlot(window.work_date,'LOKET',1,1,1,'MINGGUAN',1,'S','L',window,(),(9,))
        week=inp.WeekInputs(D,E,(slot,),1,0,0)
        return gen.build_schedule_preview(week,now=now,existing=existing,stored_windows=stored).slots[0]
    def duty(window): return gen.ExistingDuty(12,10,2,'LOKET',1,window)
    def allocation(window, *, existing=(), stored=()):
        row=RoutineShift(window.work_date.isoweekday(),1,'S',window.start_time,window.end_time)
        routine.build_routine=lambda *a: (row,)
        return routine.build_preview((window.work_date,),now=now,versions=((D,(row,)),),masters=[],locations=[],room_clinics={},staff=[],periods=[],eligibility={},protected={},existing=existing,stored_windows=stored)[0]
    class Checks(unittest.TestCase):
        def test_legacy_previous_two_days(self):
            old=W(D-timedelta(days=2),time(23,59),time(23,58))
            self.assertEqual(legacy(W(D,time(0),time(5)),existing=(duty(old),)).state,'TERBLOKIR')
        def test_legacy_next_two_days(self):
            old=W(E+timedelta(days=2),time(0),time(5))
            self.assertEqual(legacy(W(E,time(23,59),time(23,58)),stored=((2,old),)).state,'TERBLOKIR')
        def test_legacy_29_30(self):
            w=W(D,time(0),time(5))
            for minute,state in [(31,'TERBLOKIR'),(30,'USULAN')]:
                old=W(D-timedelta(days=1),time(20),time(23,minute))
                self.assertEqual(legacy(w,stored=((2,old),)).state,state)
        def test_legacy_snapshot_without_duty(self):
            old=W(D-timedelta(days=1),time(22),time(6))
            self.assertEqual(legacy(W(D,time(5),time(8)),stored=((2,old),)).state,'TERBLOKIR')
        def test_legacy_deduplicate_identical_window(self):
            w=W(D,time(8),time(12))
            self.assertEqual(legacy(w,stored=((1,w),(1,w))).state,'USULAN')
        def test_routine_previous_two_days(self):
            old=W(D-timedelta(days=2),time(23,59),time(23,58))
            self.assertEqual(allocation(W(D,time(0),time(4)),existing=(duty(old),)).state,'PERLU DIPERIKSA')
        def test_routine_snapshot_29_30(self):
            w=W(D,time(22),time(6))
            for minute,state in [(29,'PERLU DIPERIKSA'),(30,'ADA USULAN')]:
                old=W(D+timedelta(days=1),time(6,minute),time(10))
                self.assertEqual(allocation(w,stored=((2,old),)).state,state)
        def test_routine_preserve_stored_day(self):
            w=W(D,time(8),time(12))
            self.assertEqual(allocation(w,stored=((1,w),)).state,'DIPERTAHANKAN')
        def test_leave_after_midnight(self):
            w=W(E,time(22),time(6)); staff=[dict(id=9,role='LOKET'),dict(id=10,role='LOKET')]
            periods=[dict(staff_user_id=9,starts_at=datetime.combine(E+timedelta(days=1),time(1)),ends_at=datetime.combine(E+timedelta(days=1),time(2)))]
            self.assertEqual(inp._role_available(staff,periods,'LOKET',w),(10,))
        def test_neighbor_reads(self):
            gen.repo=Mock(); gen.repo.existing_assignments.return_value=[]
            gen.repo.stored_windows.return_value=[dict(shift_id=2,work_date=D,start_time=time(22),end_time=time(6))]
            duties,windows=gen.read_neighbor_context('conn',D,E)
            gen.repo.existing_assignments.assert_called_once_with('conn',D-timedelta(days=2),E+timedelta(days=2))
            gen.repo.stored_windows.assert_called_once_with('conn',D-timedelta(days=2),E+timedelta(days=2))
            self.assertEqual(duties,()); self.assertEqual(windows,((2,W(D,time(22),time(6))),))
        def test_snapshot_query_parameterized(self):
            repo._rows=Mock(return_value=[]); repo.stored_windows('conn',D,E)
            _,sql,params=repo._rows.call_args.args
            self.assertIn("status='TERBUKA'",sql); self.assertIn('BETWEEN %s AND %s',sql); self.assertEqual(params,(D,E))
        def test_publish_reuses_context(self):
            pub=definitions(s/'scheduling_publication_service.py', {'_publish_on_connection'}, dict(ns,require_role=Mock(),_require_publishable=Mock(),PublicationError=ValueError))
            pub.repo=Mock(); pub._load_week_snapshot=Mock(return_value=types.SimpleNamespace(begin=D,end=E)); pub.read_neighbor_context=Mock(return_value=(('duty',),('window',))); pub._doctor_mapping=Mock(return_value={}); pub.generator_repo=Mock(); expected=types.SimpleNamespace(begin=D,end=E); pub.build_schedule_preview=Mock(return_value=expected); pub._write_validated_preview=Mock(return_value='ok')
            self.assertEqual(pub._publish_on_connection('conn','admin',expected),'ok'); pub.repo.lock_publication.assert_called_once_with('conn'); pub.read_neighbor_context.assert_called_once_with('conn',D,E); self.assertEqual(pub.build_schedule_preview.call_args.kwargs['stored_windows'],('window',)); pub.build_schedule_preview.return_value=object()
            with self.assertRaises(ValueError): pub._publish_on_connection('conn','admin',expected)
            self.assertEqual(pub._write_validated_preview.call_count,1)
        def test_routine_reuses_preparation(self):
            tree=ast.parse((s/'routine_publish_service.py').read_text(encoding='utf-8'))
            funcs={n.name:n for n in tree.body if isinstance(n,ast.FunctionDef)}
            def names(fn): return [n.func.id if isinstance(n.func,ast.Name) else n.func.attr if isinstance(n.func,ast.Attribute) else '' for n in ast.walk(funcs[fn]) if isinstance(n,ast.Call)]
            self.assertIn('read_neighbor_context',names('_prepare')); self.assertIn('_prepare',names('preview')); self.assertIn('_prepare',names('publish')); self.assertIn('lock_publish',names('publish'))
        def test_leave_read_boundary(self):
            inp.require_role=Mock(); inp.repo=Mock(); inp.repo.account_status.return_value=('ADMIN',True); inp.build_week_inputs=Mock(return_value='ok')
            self.assertEqual(inp._load_week_snapshot('conn',types.SimpleNamespace(user_id=1),D),'ok')
            inp.repo.unavailability.assert_called_once_with('conn',datetime.combine(D,time.min),datetime.combine(E+timedelta(days=2),time.min))
    return unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Checks)).wasSuccessful()

if __name__=='__main__':
    sys.exit(0 if run(Path(sys.argv[1])) else 1)
