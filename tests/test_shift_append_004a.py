"""004A: mocked repository transactions and UI, actual allocator and validations."""
from datetime import datetime,time,timedelta
from types import SimpleNamespace
import asyncio
import pytest
from app.services import shift_append_service as a
from app.services import routine_publish_service as f
from app.services.scheduling_rules import WIB
from app.utils.permissions import AccessDenied
from test_routine_publish_004 import db,ui004,DAY,ADMIN
from test_routine_allocation_003 import master
from test_schedule_calendar_003 import report,assignment,daily


def existing_row(uid=3,shift=4,role='LOKET'):
    return dict(id=90,user_id=uid,work_date=DAY,shift_id=shift,duty_type=role,
                counter_id=1 if role=='LOKET' else None,clinic_id=1 if role=='POLI' else None,
                room_id=1 if role=='DOKTER' else None,station_id=None,
                start_time=time(17,30) if shift==4 else time(7),end_time=time(21) if shift==4 else time(12))


@pytest.fixture
def scenario(db,monkeypatch):
    data,state,calls=db
    state.update(period=dict(id=30,status='DRAFT',published_from=None),daily=[daily()],
                 assignments=[assignment(role='LOKET')],existing=[existing_row()],dependencies=[dict(shift_id=4,source='Penugasan')])
    monkeypatch.setattr(a.repo,'period',lambda *x:state['period'])
    monkeypatch.setattr(a.calendar_repo,'read',lambda *x:(state['daily'],state['assignments']))
    monkeypatch.setattr(a.repo,'dependencies',lambda *x:state['dependencies'])
    monkeypatch.setattr(a.gen,'existing_assignments',lambda *x:state['existing'])
    state['neighbor_windows']=[]
    def stored(c,b,e):
        return [dict(r) for r in [*state['daily'],*state['neighbor_windows']]
                if r['status']=='TERBUKA' and b<=r['work_date']<=e]
    monkeypatch.setattr(a.gen,'stored_windows',stored)
    # This fixture represents the still-unmigrated DB: mismatched snapshots fail closed.
    monkeypatch.setattr(a.compat.edit_repo,'database_ready',lambda c:False)
    def insert(c,p,d,s,index,actor):calls.append(('append',p,d,s.shift_id,index,actor));return 444
    monkeypatch.setattr(a.repo,'insert_daily',insert)
    return data,state,calls


def candidate(sid):return next(c for c in a.options(ADMIN,DAY).candidates if c.shift.shift_id==sid)
def preview(sid=1):return a.preview(ADMIN,DAY,sid)


def test_options_read_only(scenario):
    _,_,calls=scenario
    assert candidate(1).reason=='' and 'Sudah tercatat' in candidate(4).reason
    assert not any(c[0]=='append' for c in calls)


def test_gap_30_minutes(scenario):
    data,_,_=scenario
    assert candidate(2).reason==''
    data['masters'][1]=master(2,'Siang',time(12,30),time(17,1))
    assert '30 menit' in candidate(2).reason


def test_overlap(scenario):
    data,_,_=scenario
    data['masters'][1]=master(2,'Siang',time(16),time(18))
    assert 'tumpang tindih' in candidate(2).reason


def test_exact_h3_and_expired(scenario):
    _,s,_=scenario
    s['now']=datetime.combine(DAY,time(4),WIB)
    assert candidate(1).reason==''
    s['now']+=timedelta(seconds=1)
    assert '3 jam' in candidate(1).reason


def test_non_admin(scenario):
    with pytest.raises(AccessDenied):a.options(SimpleNamespace(role='LOKET'),DAY)


def test_used_staff_not_reassigned(scenario):
    p=preview();assert a.saveable(p)
    assert 3 not in {fac.user_id for _,fac in f.proposed(p.proposal)}


def test_no_remaining_loket(scenario):
    _,s,_=scenario;s['existing'].append(existing_row(4))
    assert not a.saveable(preview())


def test_qualified_only(scenario):
    data,_,_=scenario
    data['eligibility']={}
    assert not a.saveable(preview())


def test_unknown_dependency(scenario):
    _,s,_=scenario;s['dependencies'].append(dict(shift_id=1,source='Sesi Poli'))
    assert 'perlu pemeriksaan' in candidate(1).reason


def test_legacy_without_metadata(scenario):
    _,s,_=scenario;s['daily']=[]
    with pytest.raises(a.AppendError,match='belum lengkap'):preview()


def test_no_reopen_closed_day(scenario):
    _,s,_=scenario;s['daily']=[daily(status='DITUTUP')];s['assignments']=[]
    with pytest.raises(a.AppendError,match='Tidak ada shift terbuka'):preview()


def test_snapshot_master_mismatch(scenario):
    _,s,_=scenario;s['daily'][0]['end_time']=time(21,30)
    with pytest.raises(a.AppendError,match='Jam harian berbeda'):preview()


def test_append_keeps_draft_unindexed(scenario):
    _,s,calls=scenario;p=preview();calls.clear()
    result=a.save(ADMIN,p,confirmed=True)
    assert result.daily_ids==(444,) and result.dates==(DAY,)
    assert ('append',30,DAY,1,None,1) in calls
    assert s['daily']==[daily()]
    assert calls[:2]==[('begin',),('lock',)] and calls[-2:]==[('notify',),('commit',)]
    assert all(c[1]['shift_id']==1 for c in calls if c[0]=='assignment')


def test_append_published_index_after_max_even_closed(scenario):
    data,s,calls=scenario
    # Closed index 7 stays reserved. New Pagi is chronologically earlier than Sore.
    s['period']=dict(id=30,status='PUBLISHED',published_from=DAY)
    s['daily']=[dict(daily(2),period_status='PUBLISHED'),dict(daily(7,'DITUTUP'),id=9,shift_id=2,name='Siang',start_time=time(12,30),end_time=time(17),period_status='PUBLISHED')]
    p=preview();assert p.options.index==8
    a.save(ADMIN,p,confirmed=True)
    assert ('append',30,DAY,1,8,1) in calls
    assert [r['shift_index'] for r in s['daily']]==[2,7]


def test_published_outside_coverage(scenario):
    _,s,_=scenario;s['period']=dict(id=30,status='PUBLISHED',published_from=DAY+timedelta(days=1))
    with pytest.raises(a.AppendError,match='cakupan'):preview()


def test_unindexed_published_rejected(scenario):
    _,s,_=scenario;s['period']=dict(id=30,status='PUBLISHED',published_from=DAY)
    with pytest.raises(a.AppendError,match='indeks|Indeks'):preview()


def test_no_confirmation(scenario):
    _,_,calls=scenario;p=preview();calls.clear()
    with pytest.raises(a.AppendError):a.save(ADMIN,p)
    assert not calls


def test_stale_preview(scenario):
    _,s,calls=scenario;p=preview();calls.clear();s['existing'].append(existing_row(4))
    with pytest.raises(a.AppendError,match='berubah'):a.save(ADMIN,p,confirmed=True)
    assert calls[-1]==('rollback',) and not any(c[0]=='append' for c in calls)


def test_writer_failure_rollback(scenario):
    _,s,calls=scenario;p=preview();s['fail']=True;calls.clear()
    with pytest.raises(RuntimeError):a.save(ADMIN,p,confirmed=True)
    assert calls[-1]==('rollback',) and ('notify',) not in calls


def test_other_master_pattern_not_modified(scenario):
    _,s,calls=scenario
    from test_routine_publish_004 import legacy
    s['weekly']=[legacy(sid=4),legacy(sid=1)]
    p=preview();assert a.saveable(p) and all(k[1]==1 for k in p.legacy)
    a.save(ADMIN,p,confirmed=True)
    assert not any(c[0]=='need' and c[2:5]==(1,'LOKET',1) for c in calls)


def test_ui_append_cancel_and_save(ui004,scenario):
    _,_,calls=scenario
    pages=[];actions=iter([('add',1),'save','confirm'])
    class View:
        async def menu(self,p):pages.append(p);key=next(actions);assert key in dict(p.choices);return key
    class Parent:
        view=View()
        async def call(self,fn,*args,**kwargs):return fn(ADMIN,*args,**kwargs)
    result=asyncio.run(ui004.ScheduleCalendarController(Parent()).append(DAY))
    assert result.daily_ids==(444,)
    assert [p.title for p in pages]==['TAMBAH SHIFT PELAYANAN','PERIKSA JADWAL PELAYANAN','KONFIRMASI JADWAL PELAYANAN']
    calls.clear();actions=iter([('add',1),'save','back','back','back'])
    assert asyncio.run(ui004.ScheduleCalendarController(Parent()).append(DAY)) is None
    assert not any(c[0]=='append' for c in calls)


def test_ui_day_returns_after_append(ui004,monkeypatch):
    from app.services import schedule_calendar_service as cal
    pages=[];actions=iter(['append','back'])
    class View:
        async def menu(self,p):pages.append(p);key=next(actions);assert key in dict(p.choices);return key
    class Parent:
        view=View()
        async def call(self,fn,*args,**kw):assert fn is cal.read_week;return report()
    async def append(self,day):return f.Result((7,),(8,),(day,))
    monkeypatch.setattr(ui004.ScheduleCalendarController,'append',append)
    asyncio.run(ui004.ScheduleCalendarController(Parent()).day(DAY))
    assert pages[-1].cards[0][0]=='JADWAL BERHASIL DISIMPAN'



def test_rev006_append_neighbor_boundary(scenario):
    data,state,_=scenario
    state['neighbor_windows']=[dict(work_date=DAY-timedelta(days=1),shift_id=9,
        start_time=time(18),end_time='24:00',status='TERBUKA')]
    data['masters'][0]=master(1,'Dini hari',time(0,29),time(6))
    assert '30 menit' in candidate(1).reason
    data['masters'][0]=master(1,'Dini hari',time(0,30),time(6))
    assert candidate(1).reason==''
