from datetime import timedelta,time
from types import SimpleNamespace
from contextlib import contextmanager
import asyncio
import pytest
from app.services import schedule_calendar_service as cal
from app.utils.permissions import AccessDenied
from test_routine_publish_004 import ui004,DAY,NOW,ADMIN
from test_routine_allocation_003 import fixture


def assignment(day=DAY,shift=4,status='TERJADWAL',role='DOKTER'):
    return dict(id=1,work_date=day,shift_id=shift,status=status,duty_type=role,full_name='Petugas fiktif',name='Sore',start_time=time(17,30),end_time=time(21),location='Ruang 1')


def daily(index=None,status='TERBUKA'):
    return dict(id=8,work_date=DAY,shift_id=4,shift_index=index,status=status,name='Sore',start_time=time(17,30),end_time=time(21),period_status='DRAFT')


def report(d=DAY,rows=None,assign=None,protected=()):
    b,e=cal.week_bounds(d)
    return cal.build_calendar(NOW,b,e,rows if rows is not None else [daily()],assign if assign is not None else [assignment()],protected)


def test_snapshot_groups_and_history():
    r=report(assign=[assignment(),assignment(status='DIBATALKAN'),assignment(DAY+timedelta(days=1),1)])
    s=r.on(DAY)[0];assert s.index is None and s.label=='Sore' and s.counts==(0,0,1)
    assert len(s.assignments)==2 and s.deadline.hour==14 and s.deadline.minute==30
    assert r.on(DAY+timedelta(days=1))[0].daily_id is None
    assert len(r.days)==7


def test_index_not_recomputed():
    r=report(rows=[daily(3),dict(daily(1),id=9,shift_id=1,name='Pagi',start_time=time(7),end_time=time(12))])
    assert [s.index for s in r.on(DAY)]==[1,3]


def test_closed_not_operational(ui004):
    r=report(rows=[daily(3,'DITUTUP')]);assert ui004.ScheduleCalendarController.day_status(r,DAY)=='Shift ditutup'


def test_read_only_and_auth(monkeypatch):
    calls=[]
    @contextmanager
    def connect():yield object()
    monkeypatch.setattr(cal.management,'_connect',connect)
    monkeypatch.setattr(cal.inputs,'begin_read_only',lambda c:calls.append('read-only'))
    monkeypatch.setattr(cal.management,'_authorized',lambda c,s:calls.append('authorized'))
    monkeypatch.setattr(cal.generator,'database_now',lambda c:NOW)
    monkeypatch.setattr(cal.repo,'read',lambda c,b,e:([],[]))
    monkeypatch.setattr(cal.allocation,'protected_dates',lambda c,b,e:{})
    assert len(cal.read_week(ADMIN,DAY).days)==7
    assert calls==['read-only','authorized']


def test_direct_calendar_and_detail(ui004,monkeypatch):
    pages=[];actions=iter([DAY,('shift',4),'staff','back','back','back','back'])
    class View:
        async def menu(self,p):
            pages.append(p);key=next(actions);assert key in dict(p.choices);return key
    class Parent:
        view=View()
        async def call(self,fn,*args,**kwargs):assert fn is cal.read_week;return report()
    asyncio.run(ui004.ScheduleCalendarController(Parent()).choose(DAY))
    assert pages[0].title=='JADWAL PELAYANAN' and len(pages[0].choices)==11
    assert pages[1].title=='JADWAL HARIAN'
    assert 'Petugas fiktif' in pages[3].cards[0][1][0]
    assert 'create' not in dict(pages[1].choices)


def test_empty_date_direct_create(ui004,monkeypatch):
    pages=[];actions=iter(['create','back']);created=[]
    class View:
        async def menu(self,p):pages.append(p);key=next(actions);assert key in dict(p.choices);return key
    class Parent:
        view=View()
        async def call(self,fn,*args,**kwargs):return report(rows=[],assign=[])
    async def work(self,request,**kwargs):created.append((request.days,kwargs,self.return_to_day))
    monkeypatch.setattr(ui004.ScheduleFlowController,'work',work)
    asyncio.run(ui004.ScheduleCalendarController(Parent()).day(DAY))
    assert created==[((DAY,),{'special':True},True)]
