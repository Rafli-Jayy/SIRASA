"""Unit tests with simulated data; no connection to user PostgreSQL."""
import asyncio
from datetime import timedelta
from types import SimpleNamespace
import pytest
from test_staff_replacement_01f2a import db, ui, ADMIN, START, END, DAY
from app.services import staff_emergency_impact_service as service
from app.services.scheduling_rules import WIB
from app.utils.permissions import AccessDenied

ACTUAL_OBLIGATIONS = service.repo.obligations


@pytest.fixture
def impact_db(db, monkeypatch):
    db['now'] = START.replace(tzinfo=WIB) + timedelta(minutes=30)
    db['rows'] = [dict(id=68,work_date=DAY,shift_id=1,duty_type='DOKTER',status='TERJADWAL',
                       full_name='Dokter 10',staff_active=True,shift_name='Pagi',
                       start_time=START.time(),end_time=END.time(),location='Ruang Gigi',
                       counter_id=None,clinic_id=2,room_id=3,attendance_id=None,
                       checked_in_at=None,checked_out_at=None,availability=None)]
    db['counts'] = dict(counter_active=0,exam_active=0,own_calls=0,facility_claims=0,clinic_visits=0,sessions=0)
    reads=[]
    monkeypatch.setattr(service.repo,'duties',lambda conn,now:(reads.append(('duties',now)),db['rows'])[1])
    monkeypatch.setattr(service.repo,'obligations',lambda conn,row:(reads.append(('obligations',row['id'])),db['counts'])[1])
    monkeypatch.setattr(service.inputs,'begin_read_only',lambda conn:reads.append(('read_only',)))
    db['reads']=reads
    return db


def inspect():
    return service.inspect(ADMIN,68)


def test_options(impact_db):
    assert service.options(ADMIN)==((68,'#68 · Dokter 10 · 2026-12-07 · DOKTER'),)
    assert impact_db['reads'][0]==('read_only',)
    assert impact_db['reads'][1][1].tzinfo is None
    assert not impact_db['writes']


def test_read_only_inspect(impact_db):
    p=inspect();assert p.phase=='SHIFT BERLANGSUNG'
    assert p.attendance_status=='BELUM CHECK-IN'
    assert p.decision=='PERLU REVIEW MANUAL'
    assert p.observed_at==impact_db['now']
    assert impact_db['reads'][0]==('read_only',)
    assert not impact_db['writes']


@pytest.mark.parametrize('minutes,phase',[(-1,'SEBELUM SHIFT'),(0,'SHIFT BERLANGSUNG'),(299,'SHIFT BERLANGSUNG'),(300,'SHIFT BERAKHIR'),(301,'SHIFT BERAKHIR')])
def test_phase(impact_db,minutes,phase):
    impact_db['now']=START.replace(tzinfo=WIB)+timedelta(minutes=minutes)
    assert inspect().phase==phase


@pytest.mark.parametrize('field',['counter_active','exam_active','own_calls'])
def test_active_work(impact_db,field):
    impact_db['counts'][field]=1
    assert inspect().decision=='TUGAS PASIEN AKTIF'
    assert not impact_db['writes']


@pytest.mark.parametrize('field',['facility_claims','clinic_visits'])
def test_shared_work(impact_db,field):
    impact_db['counts'][field]=2
    assert inspect().decision=='BEBAN FASILITAS BELUM SELESAI'


def test_open_attendance(impact_db):
    impact_db['rows'][0].update(attendance_id=8,checked_in_at=impact_db['now'],availability='SIAP')
    p=inspect();assert p.attendance_status=='CHECK-IN TERBUKA'
    assert p.decision=='KEHADIRAN MASIH TERBUKA'
    assert p.availability=='SIAP'


def test_closed_attendance(impact_db):
    impact_db['rows'][0].update(attendance_id=8,checked_in_at=impact_db['now'],checked_out_at=impact_db['now'])
    p=inspect();assert p.attendance_status=='SUDAH CHECK-OUT'
    assert p.decision=='PERLU REVIEW MANUAL'


def test_session(impact_db):
    impact_db['counts']['sessions']=1
    assert inspect().decision=='SESI POLI SUDAH TERBENTUK'


def test_priority(impact_db):
    impact_db['counts'].update(exam_active=1,clinic_visits=3,sessions=1)
    impact_db['rows'][0].update(attendance_id=8,checked_in_at=impact_db['now'])
    assert inspect().decision=='TUGAS PASIEN AKTIF'


def test_previous_day_open(impact_db):
    impact_db['rows'][0].update(work_date=DAY-timedelta(days=1),attendance_id=8,checked_in_at=impact_db['now']-timedelta(days=1))
    p=inspect();assert p.phase=='SHIFT BERAKHIR' and p.attendance_status=='CHECK-IN TERBUKA'


def test_inactive_staff_and_assignment_visible(impact_db):
    impact_db['rows'][0].update(staff_active=False,status='DIGANTIKAN',attendance_id=8)
    p=inspect();assert not p.staff_active and p.assignment_status=='DIGANTIKAN'
    assert p.decision=='KEHADIRAN MASIH TERBUKA'


def test_empty(impact_db):
    impact_db['rows']=[]
    assert service.options(ADMIN)==()
    with pytest.raises(service.leave.AvailabilityError,match='tidak lagi tersedia'):inspect()


@pytest.mark.parametrize('value',[0,-1,True,'68',None])
def test_invalid_id(impact_db,value):
    with pytest.raises(service.leave.AvailabilityError):service.inspect(ADMIN,value)
    assert not impact_db['reads']


@pytest.mark.parametrize('method,args',[(service.options,()),(service.inspect,(68,))])
def test_nonadmin(impact_db,method,args):
    with pytest.raises(AccessDenied):method(SimpleNamespace(user_id=10,role='DOKTER'),*args)
    assert not impact_db['reads']


def test_inactive_admin(impact_db):
    impact_db['status']=('ADMIN',False)
    with pytest.raises(AccessDenied):inspect()
    assert not impact_db['writes']


def test_ui_empty(impact_db,ui):
    impact_db['rows']=[]
    class View:
        async def menu(self,page):
            assert page.choices==[ui.BACK]
            assert 'TIDAK ADA PENUGASAN'==page.cards[0][0]
            return 'back'
    c=ui.StaffAvailabilityController(SimpleNamespace(session=ADMIN,view=View()))
    asyncio.run(c.inspect_emergency())
    assert not impact_db['writes']


def test_ui_refresh_and_no_mutation(impact_db,ui):
    class View:
        def __init__(self):self.calls=0
        async def form(self,*a):return {'assignment':68}
        async def menu(self,page):
            self.calls+=1
            assert page.title=='DAMPAK DARURAT SAAT SHIFT'
            assert {k for k,v in page.choices}=={'back','refresh'}
            if self.calls==1:
                assert page.cards[-1][1][0]=='PERLU REVIEW MANUAL'
                impact_db['counts']['exam_active']=1
                return 'refresh'
            assert page.cards[-1][1][0]=='TUGAS PASIEN AKTIF'
            return 'back'
    v=View();c=ui.StaffAvailabilityController(SimpleNamespace(session=ADMIN,view=v))
    asyncio.run(c.inspect_emergency())
    assert v.calls==2 and not impact_db['writes']


def test_ui_cancel(impact_db,ui):
    class View:
        async def form(self,*a):return None
        async def menu(self,*a):raise AssertionError('cancelled')
    c=ui.StaffAvailabilityController(SimpleNamespace(session=ADMIN,view=View()))
    asyncio.run(c.inspect_emergency())
    assert not impact_db['writes']


def test_repo_duties_sql_parameterized(monkeypatch):
    from app.repositories import staff_emergency_impact_repo as repo
    def rows(conn,sql,params):
        assert 'SELECT' in sql and 'UPDATE' not in sql and 'INSERT' not in sql
        assert 'a.checked_out_at IS NULL' in sql and 'd.work_date <= %s' in sql
        assert 'sh.end_time::text AS end_time' in sql
        assert params==(DAY,DAY,START.time());return []
    from app.repositories import scheduling_inputs_repo as inputs_repo
    monkeypatch.setattr(inputs_repo,'_rows',rows)
    assert repo.duties(object(),START)==[]


def test_repo_obligations_sql_parameterized(impact_db,monkeypatch):
    from app.repositories import staff_emergency_impact_repo as repo
    r=impact_db['rows'][0];r['attendance_id']=8
    def rows(conn,sql,params):
        assert sql.count('%s')==len(params)==11
        assert 'q.claimed_room_id' in sql and 'v.ended_at IS NULL' in sql
        assert params==(8,8,8,None,3,2,1,DAY,2,1,DAY)
        return [impact_db['counts']]
    # Restore the actual function, mocked by fixture.
    monkeypatch.setattr(repo,'_rows',rows)
    assert ACTUAL_OBLIGATIONS(object(),r)==impact_db['counts']
