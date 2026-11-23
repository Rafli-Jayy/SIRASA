"""Unit tests tanpa DB. Jalankan dari root hasil ekstrak patch: python -m unittest discover -s tests -v"""
from __future__ import annotations
import importlib
import sys
import types
import unittest
from datetime import date, time, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

# Dependency minimal untuk mengimpor algoritme tanpa password, psycopg, atau DB.
for package in ('app','app.services','app.repositories','app.utils'):
    module=types.ModuleType(package)
    module.__path__=[str(ROOT.joinpath(*package.split('.')))]
    sys.modules[package]=module

def stub(name, **members):
    mod=types.ModuleType(name)
    vars(mod).update(members)
    sys.modules[name]=mod
    return mod

class AdminValidationError(ValueError): pass

def bounds(today,first,last):
    if first<today or last<first or (last-first).days>=31:
        raise AdminValidationError('Rentang salah')
    return first,last

stub('app.config',load_settings=lambda:None)
stub('app.db',open_connection=lambda x:None)
stub('app.utils.permissions',require_role=lambda s,r:None)
stub('app.services.admin_service',AdminValidationError=AdminValidationError,
     _authorize=lambda c,s:None,_date=lambda v,n:date.fromisoformat(v) if isinstance(v,str) else v)
stub('app.services.schedule_service',bounds=bounds)
stub('app.repositories.admin_repo')
stub('app.repositories.schedule_repo')
mod=importlib.import_module('app.services.auto_schedule_service')

FIRST=date(2026,11,23)  # Senin


def fixture(users=2,shifts=1,locations=1,days=3,role='LOKET', **opts):
    people=[{'id':n+1,'full_name':f'Petugas {n+1}','role':role,'is_active':True} for n in range(users)]
    times=[(time(7,0),time(11,0)),(time(12,0),time(16,0))]
    shifts_data=[{'id':n+1,'name':f'Shift {n+1}', 'is_active':True,
                 'start_time':times[n][0], 'end_time':times[n][1]} for n in range(shifts)]
    facilities=[{'id':n+1,'name':f'Lokasi {n+1}','is_active':True,
                 'clinic_id':20+n} for n in range(locations)]
    params=mod.validate(role,FIRST,FIRST+timedelta(days=days-1),**opts)
    snap={'users':people,'shifts':shifts_data,'locations':facilities,
          'daily':[],'weekly':[],'sessions':[],'today':FIRST}
    return params,snap


def old_task(day=FIRST,user_id=1,shift_id=1,location_id=1,status='TERJADWAL',weekly_id=None):
    return {'work_date':day,'user_id':user_id,'shift_id':shift_id,'duty_type':'LOKET',
            'counter_id':location_id,'clinic_id':None,'room_id':None,
            'start_time':time(7,0),'end_time':time(11,0),
            'status':status,'weekly_schedule_id':weekly_id}


class SchedulerTests(unittest.TestCase):
    def test_valid_complete_deterministic(self):
        p,s=fixture(days=3)
        a,b=mod.propose(p,s),mod.propose(p,s)
        self.assertEqual(a,b)
        self.assertTrue(a.safe_to_save)
        self.assertEqual(len(a.new),3)
        self.assertEqual([x.user_id for x in a.new],[1,2,1])

    def test_weekdays_parameter(self):
        p,s=fixture(days=7,weekdays='2,4')
        plan=mod.propose(p,s)
        self.assertEqual([x.day.isoweekday() for x in plan.new],[2,4])
        self.assertEqual(plan.total_slots,2)

    def test_existing_assignment_preserved(self):
        p,s=fixture(days=2)
        s['daily'].append(old_task())
        plan=mod.propose(p,s)
        self.assertEqual(plan.covered,1)
        self.assertEqual(len(plan.new),1)
        self.assertEqual(plan.new[0].day,FIRST+timedelta(days=1))

    def test_cancelled_slot_not_resurrected(self):
        p,s=fixture(days=1)
        s['daily'].append(old_task(status='DIBATALKAN'))
        plan=mod.propose(p,s)
        self.assertFalse(plan.safe_to_save)
        self.assertEqual(len(plan.new),0)
        self.assertIn('pembatalan',plan.missing[0])

    def test_weekly_pattern_reserves_slot(self):
        p,s=fixture(days=1)
        s['weekly'].append(dict(old_task(),weekday=1,valid_from=FIRST,valid_until=None,id=5))
        plan=mod.propose(p,s)
        self.assertEqual(plan.covered,1)
        self.assertEqual(len(plan.new),0)

    def test_cancelled_weekly_not_revived(self):
        p,s=fixture(days=1)
        s['weekly'].append(dict(old_task(),weekday=1,valid_from=FIRST,valid_until=None,id=5))
        s['daily'].append(old_task(status='DIBATALKAN',weekly_id=5))
        plan=mod.propose(p,s)
        self.assertEqual(plan.covered,0)
        self.assertEqual(len(plan.missing),1)

    def test_weekly_conflict_prevents_save(self):
        p,s=fixture(days=1,locations=2)
        # Two weekly patterns assign same petugas to 2 counters in same time.
        s['weekly']=[dict(old_task(location_id=x),weekday=1,valid_from=FIRST,
                          valid_until=None,id=x) for x in (1,2)]
        plan=mod.propose(p,s)
        self.assertTrue(plan.issues)
        self.assertFalse(plan.safe_to_save)

    def test_shortage_blocks_atomic_save(self):
        p,s=fixture(users=1,days=7,weekdays='1,2,3,4,5,6,7',max_days=5,rest_hours=0)
        plan=mod.propose(p,s)
        self.assertEqual(len(plan.new),5)
        self.assertEqual(len(plan.missing),2)
        self.assertFalse(plan.safe_to_save)

    def test_role_filter(self):
        p,s=fixture(users=1,days=1)
        s['users'][0]['role']='POLI'
        plan=mod.propose(p,s)
        self.assertFalse(plan.safe_to_save)
        self.assertTrue(plan.issues)

    def test_specific_shift_and_location(self):
        p,s=fixture(shifts=2,locations=2,days=1,rest_hours=0,
                    shift_id=2,location_id=2)
        plan=mod.propose(p,s)
        self.assertEqual(len(plan.new),1)
        self.assertEqual(plan.new[0].shift_id,2)
        self.assertEqual(plan.new[0].location_id,2)

    def test_double_shift_blocked_by_rest(self):
        p,s=fixture(shifts=2,days=1,users=1,rest_hours=12)
        plan=mod.propose(p,s)
        self.assertEqual(len(plan.new),1)
        self.assertEqual(len(plan.missing),1)

    def test_doctor_sessions(self):
        p,s=fixture(role='DOKTER',days=1)
        plan=mod.propose(p,s)
        self.assertTrue(plan.safe_to_save)
        self.assertEqual(plan.sessions,((FIRST,20,1),))

    def test_invalid_inputs(self):
        with self.assertRaises(AdminValidationError):
            mod.validate('LOKET',FIRST,FIRST,needed=2)
        with self.assertRaises(AdminValidationError):
            mod.validate('LOKET',FIRST,FIRST,weekdays='8')

    def test_stale_preview_aborts_before_insert(self):
        p,s=fixture(days=1)
        preview=mod.propose(p,s)
        changed={**s,'daily':[old_task()]}
        class Connection:
            def __enter__(self):return self
            def __exit__(self,*a):return False
        session=types.SimpleNamespace(user_id=9,role='ADMIN')
        saved=[]
        with patch.object(mod,'open_connection',return_value=Connection()),\
             patch.object(mod.repo,'lock_for_generate',lambda c:None),\
             patch.object(mod.repo,'snapshot',return_value=changed),\
             patch.object(mod.repo,'save_assignment',side_effect=lambda *x:saved.append(x)),\
             patch.object(mod,'validate',side_effect=lambda *args,**kw:p):
            with self.assertRaises(AdminValidationError):
                mod.generate(session,preview)
        self.assertEqual(saved,[])


if __name__=='__main__':
    unittest.main()
