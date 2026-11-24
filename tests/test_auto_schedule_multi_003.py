"""Uji algoritme AUTO-SCHEDULE-003 TANPA PostgreSQL.

Jalankan: python -m unittest discover -s tests -p 'test_auto_schedule_multi_003.py' -v
"""
from __future__ import annotations

import importlib
import sys
import types
import unittest
from datetime import date, time, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

for package in ('app', 'app.services', 'app.repositories', 'app.utils'):
    module = types.ModuleType(package)
    module.__path__ = [str(ROOT.joinpath(*package.split('.')))]
    sys.modules[package] = module


def stub(name, **members):
    module = types.ModuleType(name)
    vars(module).update(members)
    sys.modules[name] = module
    return module


class AdminValidationError(ValueError):
    pass


def bounds(today, first, last):
    if first < today or last < first or (last - first).days >= 31:
        raise AdminValidationError('Rentang tanggal tidak valid')
    return first, last


stub('app.config', load_settings=lambda: None)
stub('app.db', open_connection=lambda settings: None)
stub('app.utils.permissions', require_role=lambda s, r: None)
stub('app.services.admin_service', AdminValidationError=AdminValidationError,
     _authorize=lambda conn, session: None,
     _date=lambda v, label: date.fromisoformat(v) if isinstance(v, str) else v)
stub('app.services.schedule_service', bounds=bounds)
stub('app.repositories.admin_repo')
stub('app.repositories.schedule_repo')
# Stub library repo only, not multi repo: tests exercise real new module code.
stub('app.repositories.auto_schedule_repo', _rooms=lambda conn: [])
single = importlib.import_module('app.services.auto_schedule_service')
mod = importlib.import_module('app.services.auto_schedule_multi_service')

MON = date(2026, 11, 23)


def fixture(days=1, staff_per_role=4, counter_count=1, clinic_count=1,
            shift_count=1, daily=None, weekly=None, sessions=None,
            poli_needed=1, rest_hours=12, max_days=5, weekdays='1,2,3,4,5,6,7',
            shift_id=0):
    users = []
    for index, role in enumerate(mod.ROLES):
        for n in range(staff_per_role):
            user_id = 100 * (index+1) + n
            users.append(dict(id=user_id, full_name=f'{role} {n}', role=role, is_active=True))
    intervals = [
        (time(7), time(12)), (time(12), time(17)),
        (time(0), time(23, 59)), (time(18), time(22)),
    ]
    shifts = [dict(id=n+1, name=f'Shift {n+1}', is_active=True,
                   start_time=intervals[n][0], end_time=intervals[n][1])
              for n in range(shift_count)]
    counters = [dict(id=10+n, name=f'Loket {n+1}', is_active=True)
                for n in range(counter_count)]
    clinics = [dict(id=20+n, name=f'Poli {n+1}', is_active=True)
               for n in range(clinic_count)]
    rooms = [dict(id=30+n, name=f'Ruang {n+1}', is_active=True,
                  clinic_id=clinic['id']) for n, clinic in enumerate(clinics)]
    p = mod.validate(MON, MON+timedelta(days=days-1), shift_id=shift_id,
                     poli_needed=poli_needed, rest_hours=rest_hours,
                     max_days=max_days, weekdays=weekdays, today=MON)
    s = dict(today=MON, users=users, shifts=shifts, counters=counters,
             clinics=clinics, rooms=rooms, daily=list(daily or []),
             weekly=list(weekly or []), sessions=list(sessions or []))
    return p,s


def assigned(role, shift_id=1, day=MON, clinic_id=20,
             status='TERJADWAL', user_id=None, room_id=30, counter_id=10):
    staff_num = {'LOKET':100, 'POLI':200, 'DOKTER':300}[role] if user_id is None else user_id
    return dict(id=5, user_id=staff_num, role=role, staff=f'{role} staff',
                duty_type=role, work_date=day, shift_id=shift_id,
                shift=f'Shift {shift_id}', start_time=time(7), end_time=time(12),
                counter_id=counter_id if role=='LOKET' else None,
                clinic_id=clinic_id if role=='POLI' else None,
                room_id=room_id if role=='DOKTER' else None,
                target_clinic=clinic_id if role in ('POLI','DOKTER') else None,
                location='Lokasi', account_active=True, shift_active=True,
                location_active=True, status=status, weekly_schedule_id=None)


class MultiSchedulerTests(unittest.TestCase):
    def test_all_three_roles_one_transaction_plan(self):
        p,s=fixture()
        plan=mod.propose(p,s)
        self.assertTrue(plan.safe_to_save)
        self.assertEqual(plan.total,3)
        self.assertEqual(plan.covered,3)
        self.assertEqual(len(plan.new),3)
        self.assertEqual([n.role for n in plan.new],list(mod.ROLES))
        self.assertEqual(plan.sessions,((MON,20,1),))
        self.assertEqual(len(plan.display_rows),3)
        self.assertEqual({r[-1] for r in plan.display_rows},{'USULAN BARU'})

    def test_deterministic_and_readonly_snapshot(self):
        p,s=fixture(days=2)
        before=repr(s)
        a,b=mod.propose(p,s),mod.propose(p,s)
        self.assertEqual(a,b)
        self.assertEqual(before,repr(s))
        self.assertEqual(a.total,6)
        self.assertEqual(a.covered,6)

    def test_auto_shift_selection_skips_overlapping_full_day(self):
        p,s=fixture(shift_count=3,staff_per_role=4,rest_hours=0)
        plan=mod.propose(p,s)
        self.assertEqual(plan.total,6)
        self.assertEqual(plan.covered,6)
        self.assertEqual({x.shift_id for x in plan.new},{1,2})
        self.assertIn('Shift 1',plan.demand[-3])
        self.assertNotIn('Shift 3',plan.demand[-3])

    def test_explicit_full_day_shift_is_respected(self):
        p,s=fixture(shift_count=3,shift_id=3,rest_hours=0)
        plan=mod.propose(p,s)
        self.assertEqual(plan.total,3)
        self.assertEqual({x.shift_id for x in plan.new},{3})

    def test_scoping_limits_clinics_and_counters(self):
        p,s=fixture(counter_count=2,clinic_count=2,rest_hours=0)
        p=mod.validate(MON,MON,counter_id=11,clinic_id=21,rest_hours=0)
        plan=mod.propose(p,s)
        self.assertEqual(plan.total,3)
        self.assertEqual({x.location_id for x in plan.new},{11,21,31})

    def test_poli_needed_more_staff(self):
        p,s=fixture(poli_needed=3,staff_per_role=4,rest_hours=0)
        plan=mod.propose(p,s)
        self.assertEqual(plan.total,5)
        self.assertEqual(plan.covered,5)
        self.assertEqual([r for r,_,_,_ in plan.by_role],list(mod.ROLES))
        self.assertEqual(sum(a.role=='POLI' for a in plan.new),3)

    def test_active_existing_counts_without_duplication(self):
        p,s=fixture(daily=[assigned(role) for role in mod.ROLES])
        s['sessions']=[dict(service_date=MON, clinic_id=20,shift_id=1)]
        plan=mod.propose(p,s)
        self.assertTrue(plan.complete)
        self.assertFalse(plan.safe_to_save)
        self.assertEqual(plan.covered,3)
        self.assertEqual(plan.new,())
        self.assertEqual(len(plan.display_rows),3)
        self.assertEqual({r[-1] for r in plan.display_rows},{'SUDAH ADA'})

    def test_existing_doctor_creates_missing_clinic_session(self):
        p,s=fixture(daily=[assigned(role) for role in mod.ROLES])
        plan=mod.propose(p,s)
        self.assertTrue(plan.safe_to_save)
        self.assertEqual(plan.new,())
        self.assertEqual(plan.sessions,((MON,20,1),))

    def test_weekly_pattern_is_not_treated_as_saved_daily(self):
        p,s=fixture()
        for role in mod.ROLES:
            row=assigned(role)
            row.update(id=len(s['weekly'])+1, weekday=MON.isoweekday(),
                       valid_from=MON, valid_until=None)
            s['weekly'].append(row)
        plan=mod.propose(p,s)
        self.assertEqual(plan.covered,0)
        self.assertEqual(plan.total,3)
        self.assertFalse(plan.safe_to_save)
        self.assertTrue(all('belum menjadi penugasan harian' in x for x in plan.missing))

    def test_cancelled_slot_not_recreated(self):
        p,s=fixture(daily=[assigned('LOKET',status='DIBATALKAN')])
        plan=mod.propose(p,s)
        self.assertFalse(plan.safe_to_save)
        self.assertEqual(plan.covered,2)
        self.assertTrue(any('riwayat dibatalkan' in x for x in plan.missing))

    def test_not_enough_staff_blocks_all_save(self):
        p,s=fixture(days=7,staff_per_role=1,max_days=5,rest_hours=0)
        plan=mod.propose(p,s)
        self.assertFalse(plan.safe_to_save)
        self.assertTrue(plan.missing)
        self.assertLess(plan.covered,plan.total)

    def test_no_active_room_blocks(self):
        p,s=fixture()
        s['rooms'][0]['is_active']=False
        plan=mod.propose(p,s)
        self.assertFalse(plan.safe_to_save)
        self.assertTrue(any('ruang Dokter' in x for x in plan.issues))

    def test_inactive_account_blocks(self):
        p,s=fixture()
        for user in s['users']:
            if user['role']=='DOKTER':user['is_active']=False
        plan=mod.propose(p,s)
        self.assertTrue(plan.issues)
        self.assertFalse(plan.safe_to_save)

    def test_invalid_scheduling_parameters(self):
        with self.assertRaises(AdminValidationError):
            mod.validate(MON,MON,poli_needed=4)
        with self.assertRaises(AdminValidationError):
            mod.validate(MON,MON,weekdays='0')
        with self.assertRaises(AdminValidationError):
            mod.validate(MON-timedelta(days=1),MON,today=MON)

    def test_legacy_bad_assignment_rejected(self):
        p,s=fixture(daily=[assigned('LOKET')])
        s['daily'][0]['account_active']=False
        plan=mod.propose(p,s)
        self.assertFalse(plan.safe_to_save)
        self.assertTrue(any('tidak valid' in x for x in plan.issues))

    def test_stale_preview_never_saves(self):
        p,s=fixture()
        plan=mod.propose(p,s)
        changed={**s, 'daily':[assigned('LOKET')]}
        self.assertTrue(plan.safe_to_save)
        saved=[]
        class Conn:
            def __enter__(self):return self
            def __exit__(self, *args):return False
        session=types.SimpleNamespace(user_id=9,role='ADMIN')
        with patch.object(mod,'open_connection',return_value=Conn()), \
             patch.object(mod.repo,'snapshot',return_value=changed), \
             patch.object(mod.repo,'lock_for_generate',lambda c:None), \
             patch.object(mod.repo,'save_assignment',side_effect=lambda *x:saved.append(x)), \
             patch.object(mod,'validate',return_value=p):
            with self.assertRaises(AdminValidationError):
                mod.generate(session,plan)
        self.assertEqual(saved,[])

    def test_generate_one_atomic_save_for_all_roles(self):
        p,s=fixture()
        plan=mod.propose(p,s)
        events=[]
        class Conn:
            def __enter__(self):events.append('BEGIN');return self
            def __exit__(self, typ, exc, tb):
                events.append('ROLLBACK' if typ else 'COMMIT');return False
        session=types.SimpleNamespace(user_id=9,role='ADMIN')
        with patch.object(mod,'open_connection',return_value=Conn()), \
             patch.object(mod.repo,'snapshot',return_value=s), \
             patch.object(mod.repo,'lock_for_generate',side_effect=lambda c:events.append('LOCK')), \
             patch.object(mod.repo,'save_assignment',side_effect=lambda c,x,a:events.append(x.role)), \
             patch.object(mod.repo,'save_session',side_effect=lambda c,x,a:events.append('SESSION') or True), \
             patch.object(mod,'validate',return_value=p):
            result=mod.generate(session,plan)
        self.assertEqual(result.assignments,3)
        self.assertEqual(result.sessions,1)
        self.assertEqual(events,['BEGIN','LOCK','LOKET','POLI','DOKTER','SESSION','COMMIT'])

    def test_insert_exception_does_not_finish_transaction(self):
        p,s=fixture()
        plan=mod.propose(p,s)
        events=[]
        class Conn:
            def __enter__(self):return self
            def __exit__(self, typ, exc, tb):
                events.append('ROLLBACK' if typ else 'COMMIT');return False
        session=types.SimpleNamespace(user_id=9,role='ADMIN')
        with patch.object(mod,'open_connection',return_value=Conn()), \
             patch.object(mod.repo,'snapshot',return_value=s), \
             patch.object(mod.repo,'lock_for_generate',lambda c:None), \
             patch.object(mod.repo,'save_assignment',side_effect=RuntimeError('simulasi DB')), \
             patch.object(mod,'validate',return_value=p):
            with self.assertRaisesRegex(RuntimeError,'simulasi DB'):
                mod.generate(session,plan)
        self.assertEqual(events,['ROLLBACK'])


if __name__=='__main__':
    unittest.main()

# UI smoke tests using only the existing interfaces: Page/menu/form/options.
import asyncio
from unittest.mock import AsyncMock

ui_pkg=types.ModuleType('app.ui')
ui_pkg.__path__=[str(ROOT/'app'/'ui')]
sys.modules['app.ui']=ui_pkg
stub('app.ui.admin_workspace',
     Page=lambda title, **kw: types.SimpleNamespace(title=title, **kw),
     Field=lambda key,label,default='',options=None: types.SimpleNamespace(
         key=key,label=label,default=default,options=options))
stub('app.ui.admin_schedule',
     BACK=('back','Kembali'), BREAD='Admin / Jadwal & Penugasan',
     ScheduleController=lambda parent: types.SimpleNamespace(paginated=AsyncMock()),
     today_wib=lambda: MON)
ui_mod=importlib.import_module('app.ui.admin_auto_schedule_multi')
ui_adapter=importlib.import_module('app.ui.admin_auto_schedule')


class MultiUiSmokeTests(unittest.IsolatedAsyncioTestCase):
    async def test_main_entry_offers_integrated_instead_of_role_picker(self):
        titles=[]
        actions=iter(('start','back'))
        async def menu(page):
            titles.append(page.title)
            return next(actions)
        parent=types.SimpleNamespace(
            session=types.SimpleNamespace(role='ADMIN',user_id=1),
            view=types.SimpleNamespace(menu=menu,form=AsyncMock(return_value=None)),
            options=AsyncMock(return_value=[(None,'Pilih...'),(1,'Item')]),
        )
        screen=ui_mod.MultiAutoScheduleController(parent)
        await screen.run()
        self.assertEqual(titles[0],'PENJADWALAN OTOMATIS TERPADU')
        self.assertNotIn('PILIH JENIS PENUGASAN',titles)
        parent.view.form.assert_awaited_once()
        self.assertEqual(parent.view.form.call_args.args[0],
                         'JADWAL TERPADU · MODE CEPAT')

    async def test_existing_auto_schedule_entry_routes_to_multi(self):
        parent=types.SimpleNamespace()
        with patch.object(ui_mod.MultiAutoScheduleController,'run',new_callable=AsyncMock) as call:
            await ui_adapter.AutoScheduleController(parent).run()
            call.assert_awaited_once()
