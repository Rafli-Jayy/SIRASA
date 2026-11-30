"""Isolate actual append definitions; no CLI, SQL, database connection, or writes."""
import ast
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
import runpy
import sys
import types
import unittest
from unittest.mock import Mock, MagicMock


def load(path, names, namespace):
    tree=ast.parse(path.read_bytes(),filename=str(path))
    nodes=[n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.ClassDef)) and n.name in names]
    if {n.name for n in nodes}!=set(names):
        raise RuntimeError('Append definitions incomplete')
    mod=types.ModuleType('_append24_checks')
    sys.modules[mod.__name__]=mod
    mod.__dict__.update(namespace)
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(path),'exec'),mod.__dict__)
    return mod


def run(root):
    s=root/'app/services'
    rules=runpy.run_path(str(s/'scheduling_rules.py'))
    W,WIB=rules['ShiftWindow'],rules['WIB']
    @dataclass(frozen=True)
    class RoutineShift:
        weekday:int;shift_id:int;name:str;start:time;end:time
    @dataclass(frozen=True)
    class DayProposal:
        state:str='ADA USULAN'
        shifts:tuple=()
    m=load(s/'shift_append_service.py',{'AppendError','Candidate','Options','Plan','_options','_prepare','saveable','save'},dict(dataclass=dataclass,date=date,datetime=datetime,time=time,timedelta=timedelta,RoutineShift=RoutineShift,auto=types.SimpleNamespace(DayProposal=DayProposal),require_role=Mock(),**{k:rules[k] for k in ('WIB','ShiftWindow','week_bounds','validate_normal_change','validate_shift_gap')}))
    D=date(2027,1,10) # Sunday
    old=W(D,time(8),time(12));night=W(D,time(22),time(6))
    def master(sid,w):return dict(id=sid,name=f'Shift {sid}',start_time=w.start_time,end_time=w.end_time,is_active=True)
    def duty(sid,w,user):return types.SimpleNamespace(shift_id=sid,window=w,user_id=user)
    def setup(proposed=night,*,duties=(),stored=(),status='TERBUKA',active=(1,)):
        m.management=Mock();m.repo=Mock();m.calendar_repo=Mock();m.calendar=Mock();m.inputs=Mock();m.gen=Mock();m.compat=Mock();m.flow=Mock();m.allocation_repo=Mock();m.publish_repo=Mock()
        m.gen.database_now.return_value=datetime.combine(D-timedelta(days=3),time(8),WIB)
        m.repo.period.return_value={'id':1,'status':'DRAFT'};m.repo.dependencies.return_value=[{'shift_id':1}]
        m.calendar_repo.read.return_value=((),())
        snapshot=types.SimpleNamespace(shift_id=1,daily_id=1,index=None,status=status,active=active,start=old.start_time,end=old.end_time,name='Shift 1')
        m.calendar.build_calendar.return_value.on.return_value=(snapshot,)
        m.inputs.shifts.return_value=[master(1,old),master(2,proposed)]
        m.compat.matches_master.return_value=True;m.compat.verified_snapshot.return_value=False
        m.inputs.active_staff.return_value=[dict(id=i,role='LOKET') for i in (1,2,3)]
        m.inputs.unavailability.return_value=[];m.inputs.locations.return_value=[]
        m.gen.doctor_room_eligibility.return_value={};m.allocation_repo.rooms.return_value=[];m.allocation_repo.staff_names.return_value={}
        m.inputs.weekly_demands.return_value=[]
        m.read_neighbor_context=Mock(return_value=((duty(1,old,1),)+tuple(duties),((1,old),)+tuple(stored)))
        proposal=DayProposal(shifts=(types.SimpleNamespace(shift=RoutineShift(D.isoweekday(),2,'Shift 2',proposed.start_time,proposed.end_time)),))
        m.auto.build_preview=Mock(return_value=(proposal,));m.flow.reconcile_legacy.return_value=((proposal,),());m.flow.proposed.return_value=(1,)
        return proposal
    def candidate():return next(c for c in m._options(None,None,D).candidates if c.shift.shift_id==2)
    class Checks(unittest.TestCase):
        def test_next_gap_29_30(self):
            for minute,blocked in ((29,True),(30,False)):
                setup(stored=((3,W(D+timedelta(days=1),time(6,minute),time(10))),))
                self.assertEqual(bool(candidate().reason),blocked)
        def test_next_day_legacy_overlap(self):
            setup(duties=(duty(3,W(D+timedelta(days=1),time(5),time(9)),2),))
            self.assertTrue(candidate().reason)
        def test_previous_two_day_gap(self):
            setup(W(D,time(0),time(5)),stored=((3,W(D-timedelta(days=2),time(23,59),time(23,58))),))
            self.assertTrue(candidate().reason)
        def test_next_two_day_gap(self):
            setup(W(D,time(23,59),time(23,58)),stored=((3,W(D+timedelta(days=2),time(0),time(6))),))
            self.assertTrue(candidate().reason)
        def test_same_day_conflict(self):
            setup(W(D,time(10),time(13)));self.assertTrue(candidate().reason)
        def test_closed_day_not_reopened(self):
            setup(status='DITUTUP',active=())
            with self.assertRaises(m.AppendError):candidate()
        def test_options_reads_neighbors(self):
            setup();self.assertFalse(candidate().reason);m.read_neighbor_context.assert_called_once_with(None,D,D)
        def test_prepare_exact_leave_and_preserve_neighbors(self):
            other=W(D+timedelta(days=1),time(7),time(12));other_duty=duty(3,other,2)
            setup(duties=(other_duty,),stored=((3,other),))
            m._prepare(None,None,D,2)
            m.inputs.unavailability.assert_called_once_with(None,night.starts_at.replace(tzinfo=None),night.ends_at.replace(tzinfo=None))
            kwargs=m.auto.build_preview.call_args.kwargs
            self.assertEqual(kwargs['stored_windows'],((3,other),));self.assertEqual(kwargs['existing'],(other_duty,))
            self.assertEqual([r['id'] for r in kwargs['staff']],[2,3]);self.assertEqual(m.read_neighbor_context.call_args.args,(None,*rules['week_bounds'](D)))
        def test_prepare_rejects_conflict_before_allocation(self):
            setup(stored=((3,W(D+timedelta(days=1),time(6,29),time(9))),))
            with self.assertRaises(m.AppendError):m._prepare(None,None,D,2)
            m.auto.build_preview.assert_not_called()
        def test_save_revalidates_under_lock(self):
            setup();expected=m._prepare(None,None,D,2);conn=object();ctx=MagicMock();ctx.__enter__.return_value=conn;m.management._connect.return_value=ctx
            original=m._prepare
            def changed(*args):
                m.publish_repo.lock_publish.assert_called_once_with(conn)
                raise m.AppendError('conflict after preview')
            m._prepare=changed
            try:
                with self.assertRaises(m.AppendError):m.save(None,expected,confirmed=True)
                m.repo.insert_daily.assert_not_called()
            finally:m._prepare=original
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Checks))
    return result.wasSuccessful()


if __name__=='__main__':
    raise SystemExit(0 if run(Path(sys.argv[1])) else 1)
