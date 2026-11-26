"""Offline tests for the production formatter and repository query shape."""
from types import SimpleNamespace
import pytest
from app.services.voice_service import announcement_for
from app.repositories import tts_repo


@pytest.mark.parametrize('attempt,prefix,tail', [
    (1,'','Silakan'),
    (2,'Panggilan ulang pertama. ','Silakan'),
    (3,'Panggilan ulang kedua. ','Mohon segera'),
])
def test_poli_name_all_attempts(attempt,prefix,tail):
    event=dict(stage='POLI', daily_number=1, room_name='Ruang Umum 2',
               full_name='  Budi   Santoso ', attempt_number=attempt)
    assert announcement_for(event)==f'{prefix}Nomor antrean, nol nol satu, atas nama Budi Santoso. {tail} menuju Ruang Umum dua.'


def test_loket_name_never_spoken():
    assert announcement_for(dict(stage='LOKET',daily_number=1,counter_name='Loket 1',
                                 full_name='Budi Santoso'))=='Nomor antrean, nol nol satu. Silakan menuju Loket satu.'


@pytest.mark.parametrize('name',[None,'','   ','123456','Budi 123456','<tag>','A'*121,object()])
def test_bad_name_number_only(name):
    assert announcement_for(dict(stage='POLI',daily_number=1,room_name='Ruang Umum 2',full_name=name))=='Nomor antrean, nol nol satu. Silakan menuju Ruang Umum dua.'


def test_unicode_name():
    assert "atas nama José O’Neil" in announcement_for(dict(stage='POLI',daily_number=1,room_name='Ruang Umum 2',full_name='Jose\u0301 O’Neil'))


class Cursor:
    description=[SimpleNamespace(name=n) for n in ('tts_event_id','daily_number','stage','full_name','relevant')]
    def __enter__(self):return self
    def __exit__(self,*_):pass
    def execute(self,sql,params=()):self.sql=sql;self.params=params
    def fetchone(self):return (9,1,'POLI','Budi Santoso',True)


def test_repository_claim_projection():
    cur=Cursor()
    result=tts_repo.oldest_pending(SimpleNamespace(cursor=lambda:cur))
    assert result['full_name']=='Budi Santoso'
    assert "qe.stage='POLI' AND v.ticket_id=t.id AND v.ended_at IS NULL" in cur.sql
    assert 'LEFT JOIN sirasa.patients p ON p.id=v.patient_id' in cur.sql
    assert 'p.full_name AS full_name' in cur.sql
    assert 'FOR UPDATE OF te SKIP LOCKED' in cur.sql
    assert 'simulated_nik' not in cur.sql
