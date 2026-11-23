"""Regresi V2-B: rincian per-loket hanya berdasarkan data SQL, tanpa mutasi."""

from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.ui.admin_monitor import (
    loket_page, loket_detail_page, loket_duration_since,
)
from app.repositories import admin_monitor_detail_repo as repo
from app.services import admin_monitor_detail_service as service

DAY = date(2026, 11, 22)
NOW = datetime(2026, 11, 22, 15, 0, 0)


def counter(number=8, status='DIPANGGIL', *, service_date=DAY):
    return dict(id=1, code='L01', name='Loket 1', is_active=True,
                status=status, daily_number=number,
                category='REGULER' if number is not None else None,
                service_date=service_date if number is not None else None,
                voice_state='DIPUTAR', last_call_type='AWAL',
                last_called_at=NOW-timedelta(seconds=75),
                registration_started_at=NOW-timedelta(seconds=132))


def data(c=None, events=None):
    return dict(counter=c or counter(), now=NOW, day=DAY, events=events or [])


def loket_data():
    c = counter()
    return dict(day=DAY, counters=[c,dict(c,id=2,name='Loket 2',daily_number=None,status=None,service_date=None)],
                groups=[dict(category='REGULER',status='MENUNGGU',count=4)],
                upcoming=[],blocked=False,attendance=[])


def text(page):
    return '\n'.join(str(line) for _,lines in page.cards for line in lines)


def test_monitor_keeps_existing_summary_and_page_order():
    p = loket_page(loket_data(), 0)
    assert p.metrics == {'REGULER':4,'PRIORITAS':0,'Ditangguhkan':0}
    assert p.cards[1][0] == 'PERKIRAAN ANTREAN SELANJUTNYA'
    assert [a for a,_ in p.choices] == [('loket_detail',1),('loket_detail',2),'back']
    assert p.card_kinds[2] == 'status'


def test_monitor_pagination_remains_first_and_choice_is_scoped():
    snap=loket_data();snap['counters'].append(dict(counter(9),id=3,name='Loket 3'))
    p=loket_page(snap,0)
    assert p.choices[0][0] == ('page',1)
    assert ('loket_detail',3) not in [k for k,_ in p.choices]
    assert ('loket_detail',1) in [k for k,_ in p.choices]


def test_called_time_is_based_on_db_and_voice_not_playing_claim():
    p=loket_detail_page(data())
    txt=text(p)
    assert '008' in txt and 'DIPANGGIL' in txt
    assert '00:01:15' in txt
    assert 'Audio selesai' in txt
    assert 'Form sedang diisi' not in txt
    assert p.choices[-1][0] == 'back'
    assert len(p.cards)==3


def test_registration_duration_does_not_claim_typing():
    p=loket_detail_page(data(counter(status='DILAYANI')))
    txt=text(p)
    assert 'Pendaftaran dimulai' in txt and '00:02:12' in txt
    assert 'tidak membuktikan formulir sedang diketik' in txt
    assert 'Panggilan terakhir:' not in txt


def test_old_claim_is_flagged_and_not_timed():
    p=loket_detail_page(data(counter(service_date=DAY-timedelta(days=1))))
    txt=text(p)
    assert 'KLAIM TANGGAL LAMA' in txt
    assert 'Durasi tahap tidak dihitung' in txt
    assert '00:01:15' not in txt


def test_no_current_and_no_events_are_explicit():
    p=loket_detail_page(data(counter(number=None,status=None)))
    txt=text(p)
    assert 'Belum ada nomor aktif' in txt
    assert 'Belum ada panggilan atau pendaftaran' in txt


def test_latest_db_events_are_bounded_and_no_patient_identity():
    ev=dict(event_type='PANGGILAN',at=NOW, daily_number=8,category='REGULER',detail='ULANG')
    p=loket_detail_page(data(events=[ev]))
    assert 'PANGGILAN · ULANG' in text(p)
    assert 'tidak merekam klik atau ketikan' in text(p)


def test_elapsed_clamps_future_and_handles_missing():
    assert loket_duration_since(NOW,None)=='—'
    assert loket_duration_since(NOW,NOW+timedelta(seconds=1))=='—'
    assert loket_duration_since(NOW,NOW-timedelta(hours=1,seconds=2))=='01:00:02'


def test_repository_uses_parameterized_readonly_selects(monkeypatch):
    executed=[]
    def fake_fetch(connection, sql, params=()):
        executed.append((sql,params))
        assert sql.lstrip().upper().startswith('SELECT')
        return [counter()] if len(executed)==1 else []
    monkeypatch.setattr(repo,'fetch',fake_fetch)
    assert repo.counter_snapshot(object(),1)['id']==1
    assert repo.recent_events(object(),1,DAY)==[]
    assert executed[0][1]==(1,)
    assert executed[1][1]==(1,DAY,1,DAY,1,DAY)
    assert 'LIMIT 5' in executed[1][0]
    assert 'sirasa.call_events' in executed[1][0]
    assert 'sirasa.counter_services' in executed[1][0]
    assert 'sirasa.activity_logs' not in executed[1][0]


def test_service_rejects_invalid_counter_before_db(monkeypatch):
    session=SimpleNamespace(role='ADMIN')
    monkeypatch.setattr(service,'open_connection',lambda *_:pytest.fail('should not open DB'))
    for invalid in (0,-1,'1',True):
        with pytest.raises(ValueError):service.snapshot(session,invalid)


def test_service_requires_admin_before_db(monkeypatch):
    session=SimpleNamespace(role='LOKET')
    monkeypatch.setattr(service,'open_connection',lambda *_:pytest.fail('should not open DB'))
    with pytest.raises(Exception):service.snapshot(session,1)


def test_service_is_readonly_authorized_and_bounded(monkeypatch):
    events=[]
    class FakeConn:
        def __enter__(self):return self
        def __exit__(self,*_):return False
    class FakeAdmin:
        @staticmethod
        def _authorize(conn,session):events.append('authorize')
        AdminValidationError=ValueError
    monkeypatch.setattr(service,'admin',FakeAdmin)
    monkeypatch.setattr(service,'load_settings',lambda:object())
    monkeypatch.setattr(service,'open_connection',lambda *_:FakeConn())
    monkeypatch.setattr(service,'readonly_snapshot',lambda c:events.append('readonly'))
    monkeypatch.setattr(service.monitor_repo,'clock',lambda c:NOW)
    monkeypatch.setattr(service.detail_repo,'counter_snapshot',lambda c,k:counter())
    monkeypatch.setattr(service.detail_repo,'recent_events',lambda c,k,day:[])
    result=service.snapshot(SimpleNamespace(role='ADMIN'),1)
    assert result['day']==DAY and result['counter']['id']==1
    assert events==['readonly','authorize']


def test_submenu_opens_detail_and_returns_without_mutating(monkeypatch):
    import asyncio
    from app.ui.admin_monitor import MonitoringController
    from app.services import admin_monitor_detail_service as detail_service

    received=[]
    class View:
        async def menu(self,page,load=None):
            received.append((page.title, bool(load)))
            if len(received)==1:
                return 'refresh'
            return 'back'
    ctrl=SimpleNamespace(session=SimpleNamespace(role='ADMIN'),view=View())
    monkeypatch.setattr(detail_service,'snapshot',lambda session,counter_id:data())
    asyncio.run(MonitoringController(ctrl).loket_detail(1))
    assert received==[('RINCIAN AKTIVITAS LOKET 1',True)]*2


def test_monitor_service_missing_counter_explains_error(monkeypatch):
    class FakeConn:
        def __enter__(self):return self
        def __exit__(self,*_):return False
    monkeypatch.setattr(service,'load_settings',lambda:object())
    monkeypatch.setattr(service,'open_connection',lambda *_:FakeConn())
    monkeypatch.setattr(service,'readonly_snapshot',lambda c:None)
    monkeypatch.setattr(service.admin,'_authorize',lambda *args:None)
    monkeypatch.setattr(service.monitor_repo,'clock',lambda c:NOW)
    monkeypatch.setattr(service.detail_repo,'counter_snapshot',lambda c,k:None)
    with pytest.raises(service.admin.AdminValidationError, match='Loket tidak ditemukan'):
        service.snapshot(SimpleNamespace(role='ADMIN'),99)


@pytest.mark.integration
def test_optional_real_database_detail_is_readonly():
    """Hanya berjalan atas pilihan pengembang; tidak membuat data uji."""
    import os
    if os.getenv('SIRASA_RUN_PG_TESTS') != '1':
        pytest.skip('Uji PostgreSQL dinonaktifkan (perlu SIRASA_RUN_PG_TESTS=1)')
    from app.config import load_settings
    from app.db import open_connection
    from app.session import UserSession
    with open_connection(load_settings()) as connection:
        with connection.cursor() as cursor:
            cursor.execute("""SELECT id,username,full_name,role
                              FROM sirasa.users
                              WHERE role='ADMIN' AND is_active
                              ORDER BY id LIMIT 1""")
            admin_row=cursor.fetchone()
            cursor.execute("SELECT id FROM sirasa.counters ORDER BY id LIMIT 1")
            counter_row=cursor.fetchone()
    if not admin_row or not counter_row:
        pytest.skip('Perlu akun Admin aktif dan minimal satu loket yang sudah ada')
    result=service.snapshot(UserSession(*admin_row),counter_row[0])
    assert result['counter']['id']==counter_row[0]
    assert len(result['events'])<=5
