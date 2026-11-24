"""Unit test murni AUTO-SCHEDULE-002; tidak membuka PostgreSQL.

Jalankan dari root source SIRASA yang sudah menerima patch:
    python -m unittest discover -s tests -p 'test_schedule_manage_002.py' -v
"""
from __future__ import annotations

import unittest
from datetime import date, time, timedelta
from unittest.mock import patch

from app.services import schedule_manage_service as svc

DAY = date(2026, 11, 24)


def sample(*, role='LOKET'):
    key = {'LOKET':'counter_id','POLI':'clinic_id','DOKTER':'room_id'}[role]
    old = dict(id=10, work_date=DAY, user_id=1, shift_id=1, duty_type=role,
               counter_id=None, clinic_id=None, room_id=None,
               status='TERJADWAL', weekly_schedule_id=None,
               replaces_assignment_id=None, has_attendance=False,
               has_replacement=False, doctor_session_has_visits=False,
               staff='Petugas 1', shift='Pagi', location='Lokasi A',
               start_time=time(7), end_time=time(12), account_active=True,
               account_role=role, shift_active=True, location_active=True)
    old[key] = 1
    users = [dict(id=n, full_name=f'Petugas {n}',role=role,is_active=True)
             for n in (1,2,3)]
    shifts = [dict(id=1,name='Pagi',start_time=time(7),end_time=time(12),is_active=True),
              dict(id=2,name='Siang',start_time=time(13),end_time=time(17),is_active=True)]
    locations = [dict(id=n,name=f'Lokasi {n}',is_active=True) for n in (1,2)]
    return dict(today=DAY,target=old,users=users,shifts=shifts,locations=locations,
                daily=[],weekly=[])


def duty(user_id=2, shift_id=1, loc_id=2, day=DAY):
    return dict(id=200+user_id, user_id=user_id, shift_id=shift_id,
                work_date=day, duty_type='LOKET', counter_id=loc_id,
                status='TERJADWAL', start_time=time(7) if shift_id==1 else time(13),
                end_time=time(12) if shift_id==1 else time(17),
                weekly_schedule_id=None)


class ChangesTests(unittest.TestCase):
    def test_auto_pick_alternative(self):
        plan = svc.propose(sample(),'GANTI_PETUGAS',0,'Tukar tugas')
        self.assertTrue(plan.safe_to_save)
        self.assertEqual(plan.user_id,2)
        self.assertEqual(plan.source_id,10)
        self.assertEqual(plan.action,'GANTI_PETUGAS')

    def test_explicit_staff_and_unchanged_staff(self):
        plan=svc.propose(sample(),'GANTI_PETUGAS',3,'Izin berhalangan')
        self.assertEqual(plan.user_id,3)
        self.assertTrue(plan.safe_to_save)
        bad=svc.propose(sample(),'GANTI_PETUGAS',1,'Izin berhalangan')
        self.assertFalse(bad.safe_to_save)

    def test_cannot_modify_attended_assignment(self):
        data=sample()
        data['target']['has_attendance']=True
        for action,choice in [('GANTI_PETUGAS',0),('UBAH_SHIFT',2),
                              ('PINDAH_LOKASI',2),('BATALKAN',0)]:
            plan=svc.propose(data,action,choice,'Perubahan jadwal')
            self.assertFalse(plan.safe_to_save)
            self.assertTrue(any('kehadiran' in x for x in plan.issues))

    def test_cancel_without_attendance(self):
        plan=svc.propose(sample(),'BATALKAN',0,'Petugas libur')
        self.assertTrue(plan.safe_to_save)
        self.assertIsNone(plan.user_id)

    def test_cannot_change_past_or_cancel_replaced(self):
        data=sample()
        data['today']=DAY+timedelta(days=1)
        self.assertFalse(svc.propose(data,'BATALKAN',reason='Sudah lewat').safe_to_save)
        data['today']=DAY
        data['target']['status']='DIGANTIKAN'
        self.assertFalse(svc.propose(data,'BATALKAN',reason='Sudah diganti').safe_to_save)

    def test_detect_person_and_location_conflict(self):
        data=sample()
        data['daily']=[duty(user_id=2,loc_id=2)]
        self.assertFalse(svc.propose(data,'GANTI_PETUGAS',2,'Ganti').safe_to_save)
        self.assertFalse(svc.propose(data,'PINDAH_LOKASI',2,'Pindah loket').safe_to_save)

    def test_shift_change_and_rest_rule(self):
        data=sample()
        data['daily']=[duty(user_id=1,shift_id=1,loc_id=2,day=DAY)]
        self.assertFalse(svc.propose(data,'UBAH_SHIFT',2,'Ganti shift').safe_to_save)
        data['daily']=[]
        self.assertTrue(svc.propose(data,'UBAH_SHIFT',2,'Ganti shift').safe_to_save)

    def test_staff_role_and_master_active(self):
        data=sample()
        data['users'][1]['is_active']=False
        self.assertFalse(svc.propose(data,'GANTI_PETUGAS',2,'Ganti').safe_to_save)
        data['users'][1]['is_active']=True
        data['users'][1]['role']='POLI'
        self.assertFalse(svc.propose(data,'GANTI_PETUGAS',2,'Ganti').safe_to_save)

    def test_doctor_session_safeguards(self):
        data=sample(role='DOKTER')
        self.assertFalse(svc.propose(data,'UBAH_SHIFT',2,'Ganti shift').safe_to_save)
        self.assertFalse(svc.propose(data,'PINDAH_LOKASI',2,'Pindah ruang').safe_to_save)
        data['target']['doctor_session_has_visits']=True
        self.assertFalse(svc.propose(data,'BATALKAN',0,'Dokter izin').safe_to_save)
        self.assertTrue(svc.propose(data,'GANTI_PETUGAS',0,'Dokter izin').safe_to_save)

    def test_invalid_reason(self):
        with self.assertRaises(svc.AdminValidationError):
            svc.propose(sample(),'BATALKAN',0,'')
        with self.assertRaises(svc.AdminValidationError):
            svc.propose(sample(),'BATALKAN',0,'x'*201)

    def test_stale_preview_aborts_write(self):
        data=sample()
        preview=svc.propose(data,'GANTI_PETUGAS',0,'Tukar tugas')
        changed=sample()
        changed['target']['has_attendance']=True
        class Connection:
            def __enter__(self): return self
            def __exit__(self,*args): return False
        fake=type('FakeRepo',(),{
            'lock_for_change':lambda self,conn:None,
            'snapshot':lambda self,conn,key,lock=False:changed,
            'apply_cancel':lambda *args,**kw: self.fail('Tidak boleh update'),
            'apply_replace':lambda *args,**kw: self.fail('Tidak boleh insert'),
        })()
        session=type('Session',(),{'user_id':7,'role':'ADMIN'})()
        with patch.object(svc,'repo',fake),patch.object(svc,'open_connection',lambda settings:Connection()),\
             patch.object(svc,'_authorize',lambda c,s:None):
            with self.assertRaises(svc.AdminValidationError):
                svc.apply(session,preview)


if __name__=='__main__':
    unittest.main()
