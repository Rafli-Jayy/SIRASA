"""Extract pure definitions from candidate snapshot, no CLI or database import."""
import ast
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
import runpy
import sys
import types
import unittest
from typing import Iterable
from unittest.mock import Mock


def load(path, names, ns):
    tree=ast.parse(path.read_bytes(), filename=str(path))
    nodes=[n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.ClassDef)) and n.name in names]
    if {n.name for n in nodes} != set(names):
        raise RuntimeError(f'Definisi tidak lengkap: {path}')
    mod=types.ModuleType('_snapshot24_'+path.stem)
    sys.modules[mod.__name__]=mod
    mod.__dict__.update(ns)
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(path),'exec'),mod.__dict__)
    return mod


def run(root):
    s=root/'app/services'
    rules=runpy.run_path(str(s/'scheduling_rules.py'))
    W,WIB=rules['ShiftWindow'],rules['WIB']
    class AvailabilityError(ValueError): pass
    class AccessDenied(ValueError): pass
    day=date(2026,12,6)  # Sunday -> Monday
    master=W(day,time(14),time(21))
    night=W(day,time(22),time(5))
    ns=dict(dataclass=dataclass,date=date,datetime=datetime,time=time,timedelta=timedelta,Iterable=Iterable,
            leave=types.SimpleNamespace(AvailabilityError=AvailabilityError),AccessDenied=AccessDenied,
            require_role=Mock(),_LOCATION_FIELDS={'LOKET':'counter_id','POLI':'clinic_id','DOKTER':'room_id'},
            **{k:rules[k] for k in ('ShiftWindow','WIB','SchedulingRuleError','validate_normal_shift','validate_normal_change','validate_shift_gap','week_bounds')})
    week=load(s/'scheduling_inputs_service.py',{'SchedulingInputError','DemandSlot','WeekInputs','_key','_validate_count','_unique_map','_role_available','build_week_inputs','_load_week_snapshot'},ns)
    single=load(s/'staff_replacement_service.py',{'_replacement_windows','_validate_neighbor_windows','_validate_emergency_window','_plan_assignment'},ns)
    row=dict(id=7,service_date=day,duty_type='LOKET',shift_id=1,counter_id=2,clinic_id=None,room_id=None,needed=1)
    staff=[dict(id=5,role='LOKET'),dict(id=6,role='LOKET'),dict(id=7,role='POLI')]
    masters=[dict(id=1,name='Sore',start_time=master.start_time,end_time=master.end_time,is_active=True)]
    locations=[dict(id=2,name='Loket 2',duty_type='LOKET',is_active=True)]
    periods=[dict(staff_user_id=5,starts_at=datetime.combine(day+timedelta(days=1),time(1)),ends_at=datetime.combine(day+timedelta(days=1),time(2))),dict(staff_user_id=6,starts_at=datetime.combine(day,time(15)),ends_at=datetime.combine(day,time(16)))]
    def snapshot(windows=None, **kw):
        kwargs=dict(weekly=(),overrides=[row],shifts=masters,locations=locations,staff=staff,periods=periods)
        kwargs.update(kw)
        return week.build_week_inputs(day,window_overrides=windows,**kwargs).slots[0]
    duty=types.SimpleNamespace(shift_id=1,window=night)
    old={'daily_status':'TERBUKA'}
    class Checks(unittest.TestCase):
        def test_default_unchanged(self):
            item=snapshot(); self.assertEqual(item.window,master); self.assertEqual(item.role_available_ids,(5,))
        def test_edited_window_recalculates_leave(self):
            item=snapshot({(day,1):night});self.assertEqual(item.window,night);self.assertEqual(item.role_available_ids,(6,));self.assertEqual(item.blockers,())
        def test_inactive_master_stays_blocked(self):
            item=snapshot({(day,1):night},shifts=[dict(masters[0],is_active=False)]);self.assertTrue(item.blockers);self.assertEqual(item.role_available_ids,())
        def test_inactive_location_stays_blocked(self):
            item=snapshot({(day,1):night},locations=[dict(locations[0],is_active=False)]);self.assertTrue(item.blockers);self.assertEqual(item.role_available_ids,())
        def test_zero_need_not_reopened(self):
            item=snapshot({(day,1):night},overrides=[dict(row,needed=0)]);self.assertEqual(item.needed,0);self.assertEqual(item.role_available_ids,())
        def test_wrong_snapshot_date_rejected(self):
            with self.assertRaises(week.SchedulingInputError): snapshot({(day-timedelta(days=1),1):night})
        def test_target_snapshot(self):
            self.assertEqual(single._replacement_windows(duty,old,((1,night),)),{(day,1):night})
        def test_missing_or_mismatched_snapshot(self):
            for values in ((),((1,master),)):
                with self.assertRaises(AvailabilityError):single._replacement_windows(duty,old,values)
        def test_duplicate_snapshot_rejected(self):
            with self.assertRaises(AvailabilityError):single._replacement_windows(duty,old,((1,night),(1,night)))
        def test_legacy_and_closed(self):
            self.assertEqual(single._replacement_windows(duty,{'daily_status':None},()),{})
            for status,values in ((None,((1,night),)),('DITUTUP',())):
                with self.assertRaises(AvailabilityError):single._replacement_windows(duty,{'daily_status':status},values)
        def test_same_day_other_snapshot(self):
            morning=W(day,time(8),time(12));tomorrow=W(day+timedelta(days=1),time(7),time(13))
            self.assertEqual(single._replacement_windows(duty,old,((1,night),(2,morning),(3,tomorrow))),{(day,1):night,(day,2):morning})
        def test_load_authorized_actual_window(self):
            repo=Mock();repo.account_status.return_value=('ADMIN',True);repo.weekly_demands.return_value=[];repo.day_overrides.return_value=[row];repo.shifts.return_value=masters;repo.locations.return_value=locations;repo.active_staff.return_value=staff;repo.unavailability.return_value=periods
            week.repo=repo
            result=week._load_week_snapshot(None,types.SimpleNamespace(user_id=1),day,window_overrides={(day,1):night})
            self.assertEqual(result.slots[0].role_available_ids,(6,));self.assertEqual(repo.unavailability.call_args.args[-1],datetime.combine(day+timedelta(days=2),time.min))
            repo.account_status.return_value=('LOKET',True)
            with self.assertRaises(AccessDenied): week._load_week_snapshot(None,types.SimpleNamespace(user_id=1),day,window_overrides={(day,1):night})
        def test_plan_uses_snapshot_before_load(self):
            # Exercise the actual orchestration through candidate selection, not only pure helpers.
            actual=dict(id=11,user_id=5,status='TERJADWAL',duty_type='LOKET',shift_active=True,daily_status='TERBUKA',has_attendance=False,has_session=False)
            d=types.SimpleNamespace(shift_id=1,window=night,assignment_id=11,user_id=5,duty_type='LOKET',location_id=2,key=(day,'LOKET',1,2))
            single.repo=types.SimpleNamespace(duty=lambda *_:actual,open_attendance_staff=lambda *_:set(),override_detail=lambda *_:{'needed':1,'change_note':None})
            single.gen=types.SimpleNamespace(database_now=lambda *_:datetime.combine(day-timedelta(days=1),time(8),WIB))
            single._duty_from_row=lambda _:d;single._key=lambda slot:(slot.day,slot.duty_type,slot.shift_id,slot.location_id)
            single.read_neighbor_context=Mock(return_value=((d,),((1,night),)))
            def read(*args,window_overrides):
                return week.WeekInputs(*rules['week_bounds'](day),(snapshot(window_overrides),),0,1,2)
            single._load_week_snapshot=Mock(side_effect=read)
            single.availability_repo=types.SimpleNamespace(staff=lambda *_:[dict(x,is_active=True,full_name=str(x['id'])) for x in staff])
            single.Candidate=lambda *a:types.SimpleNamespace(user_id=a[0],name=a[1],planned_minutes=a[2])
            single.ReplacementPlan=lambda *a: a
            plan,_=single._plan_assignment(None,None,types.SimpleNamespace(staff_id=5),11)
            self.assertEqual(tuple(c.user_id for c in plan[3]),(6,));self.assertEqual(plan[2].window,night)
            single._load_week_snapshot.assert_called_once_with(None,None,day,window_overrides={(day,1):night})
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Checks))
    if not result.wasSuccessful(): raise SystemExit(1)

if __name__=='__main__':run(Path(sys.argv[1]))
