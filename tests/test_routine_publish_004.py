from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
import pytest
from app.services import routine_publish_service as f
from app.services import routine_allocation_service as a
from app.utils.permissions import AccessDenied
from app.services.scheduling_rules import WIB
from test_routine_allocation_003 import fixture,DAY,NOW,ADMIN


@pytest.fixture
def db(monkeypatch):
    data=fixture();calls=[];state={'protected':{},'weekly':[], 'metadata':[], 'versions':[], 'now':NOW,'fail':False}
    @contextmanager
    def connect():
        calls.append(('begin',))
        try:yield object()
        except Exception:
            calls.append(('rollback',));raise
        else:calls.append(('commit',))
    monkeypatch.setattr(f.management,'_connect',connect)
    monkeypatch.setattr(f.management,'_authorized',lambda c,s:None)
    monkeypatch.setattr(f.inputs,'begin_read_only',lambda c:calls.append(('read_only',)))
    monkeypatch.setattr(f.repo,'lock_publish',lambda c:calls.append(('lock',)))
    monkeypatch.setattr(f.gen,'database_now',lambda c:state['now'])
    monkeypatch.setattr(f.policies,'versions',lambda c:state['versions'])
    monkeypatch.setattr(f.policies,'selections',lambda c,i:[dict(weekday=1,shift_id=1,name='Pagi',start_time=time(7),end_time=time(12))])
    monkeypatch.setattr(f.inputs,'weekly_demands',lambda *x:state['weekly'])
    monkeypatch.setattr(f.inputs,'shifts',lambda c:data['masters'])
    monkeypatch.setattr(f.inputs,'locations',lambda c:data['locations'])
    monkeypatch.setattr(f.inputs,'active_staff',lambda c:data['staff'])
    monkeypatch.setattr(f.inputs,'unavailability',lambda *x:data['periods'])
    monkeypatch.setattr(f.allocation_repo,'rooms',lambda c:[dict(id=k,clinic_id=v) for k,v in data['room_clinics'].items()])
    monkeypatch.setattr(f.allocation_repo,'protected_dates',lambda *x:dict(state['protected']))
    monkeypatch.setattr(f.gen,'doctor_room_eligibility',lambda c:data['eligibility'])
    monkeypatch.setattr(f.gen,'existing_assignments',lambda *x:[])
    state['stored']=[]
    monkeypatch.setattr(f.gen,'stored_windows',lambda c,b,e:[dict(r) for r in state['stored'] if b<=r['work_date']<=e])
    monkeypatch.setattr(f.allocation_repo,'staff_names',lambda c:{r['id']:str(r['id']) for r in data['staff']})
    monkeypatch.setattr(f.repo,'periods',lambda *x:state['metadata'])
    def insert_period(c,b,e,actor):calls.append(('period',b,e,actor));return 100+len(calls)
    def insert_daily(c,p,d,s,actor):calls.append(('daily',p,d,s,actor));return 200+len(calls)
    def insert_need(c,d,s,r,l,actor):calls.append(('need',d,s,r,l,actor));return 300+len(calls)
    def insert_assignment(c,**kw):
        calls.append(('assignment',kw))
        if state['fail']:raise RuntimeError('simulated DB failure')
        return 400+len(calls)
    monkeypatch.setattr(f.repo,'insert_period',insert_period)
    monkeypatch.setattr(f.repo,'insert_daily',insert_daily)
    monkeypatch.setattr(f.repo,'insert_need',insert_need)
    monkeypatch.setattr(f.writer,'insert_assignment',insert_assignment)
    monkeypatch.setattr(f.cfg,'audit',lambda *x:calls.append(('audit',*x[2:])))
    monkeypatch.setattr(f.writer,'notify_admin',lambda c:calls.append(('notify',)))
    return data,state,calls


def request(*days):return f.Request(days,tuple((d,(1,)) for d in days))
def preview(*days):return f.preview(ADMIN,request(*days))
def legacy(day=DAY,needed=1,role='LOKET',sid=1,loc=1):
    field={'LOKET':'counter_id','POLI':'clinic_id','DOKTER':'room_id'}[role]
    return dict(id=55,weekday=day.isoweekday(),duty_type=role,shift_id=sid,needed=needed,valid_from=day,valid_until=day,**{field:loc})


def test_preview_read_only(db):
    _,_,calls=db;p=preview(DAY);assert len(f.proposed(p.days[0]))==7
    assert calls==[('begin',),('read_only',),('commit',)]


def test_missing_config(db):
    p=f.preview(ADMIN,f.Request((DAY,)));assert p.days[0].state=='BELUM DIATUR'


def test_temporary_does_not_leak(db):
    other=DAY+timedelta(days=7)
    p=f.preview(ADMIN,f.Request((DAY,other),((DAY,(1,)),)))
    assert [d.state for d in p.days]==['ADA USULAN','BELUM DIATUR']


def test_routine_fallback(db):
    _,s,_=db;s['versions']=[dict(id=1,effective_from=DAY)]
    p=f.preview(ADMIN,f.Request((DAY,DAY+timedelta(days=1))))
    assert [d.state for d in p.days]==['ADA USULAN','TIDAK ADA SHIFT RUTIN']


def test_explicit_empty_day(db):
    p=f.preview(ADMIN,f.Request((DAY,),((DAY,()),)));assert not f.saveable(p)


def test_atomic_calls(db):
    _,_,calls=db;p=preview(DAY);calls.clear();res=f.publish(ADMIN,p,confirmed=True)
    assert len(res.assignment_ids)==7 and len(res.daily_ids)==1
    assert calls[:2]==[('begin',),('lock',)] and calls[-2:]==[('notify',),('commit',)]
    assert sum(c[0]=='need' for c in calls)==7
    assert sum(c[0]=='period' for c in calls)==1


def test_keep_legacy(db):
    _,s,calls=db;s['weekly']=[legacy()];p=preview(DAY);res=f.publish(ADMIN,p,confirmed=True)
    assert len(res.assignment_ids)==7 and sum(c[0]=='need' for c in calls)==6
    assert not any(c[0]=='need' and c[3:5]==('LOKET',1) for c in calls)


@pytest.mark.parametrize('row',[legacy(needed=2,role='POLI'),legacy(loc=99),legacy(sid=4)])
def test_legacy_conflicts_block_day(db,row):
    _,s,_=db;s['weekly']=[row];p=preview(DAY)
    assert p.days[0].state=='PERLU DIKELOLA' and not f.saveable(p)


def test_protected_day_skipped_other_saved(db):
    _,s,calls=db;s['protected']={DAY:('Penugasan lama',)};other=DAY+timedelta(days=1)
    p=preview(DAY,other);res=f.publish(ADMIN,p,confirmed=True)
    assert res.dates==(other,) and all(c[1]['day']==other for c in calls if c[0]=='assignment')


def test_published_week_protected(db):
    _,s,_=db;s['metadata']=[dict(id=22,week_start=DAY,status='PUBLISHED')]
    assert preview(DAY).days[0].state=='DIPERTAHANKAN'


def test_reuse_draft_period(db):
    _,s,calls=db;s['metadata']=[dict(id=22,week_start=DAY,status='DRAFT')]
    f.publish(ADMIN,preview(DAY),confirmed=True)
    assert not any(c[0]=='period' for c in calls) and any(c[:2]==('daily',22) for c in calls)


def test_two_weeks(db):
    _,_,calls=db;f.publish(ADMIN,preview(DAY,DAY+timedelta(days=7)),confirmed=True)
    assert sum(c[0]=='period' for c in calls)==2


def test_no_confirm(db):
    _,_,calls=db;p=preview(DAY);calls.clear()
    with pytest.raises(f.FlowError):f.publish(ADMIN,p)
    assert not calls


def test_non_admin(db):
    with pytest.raises(AccessDenied):f.preview(SimpleNamespace(role='POLI'),request(DAY))


def test_stale_preview(db):
    _,s,calls=db;p=preview(DAY);s['protected'][DAY]=('Jadwal dibuat terminal lain',)
    with pytest.raises(f.FlowError):f.publish(ADMIN,p,confirmed=True)
    assert calls[-1]==('rollback',) and not any(c[0]=='assignment' for c in calls)


def test_rollback_on_writer_failure(db):
    _,s,calls=db;p=preview(DAY);s['fail']=True
    with pytest.raises(RuntimeError):f.publish(ADMIN,p,confirmed=True)
    assert calls[-1]==('rollback',) and ('notify',) not in calls


def test_h3_expired(db):
    _,s,_=db;s['now']=datetime.combine(DAY,time(4,1),tzinfo=WIB)
    assert not f.saveable(preview(DAY))


def test_policy_not_overwritten(db):
    _,s,calls=db;s['versions']=[dict(id=1,effective_from=DAY)]
    p=f.preview(ADMIN,f.Request((DAY,),((DAY,(4,)),)))
    assert p.days[0].shifts[0].shift.shift_id==4
    f.publish(ADMIN,p,confirmed=True)
    assert len(s['versions'])==1


@pytest.mark.parametrize('req',[f.Request(()),f.Request((DAY,DAY)),f.Request((DAY,DAY+timedelta(days=14))),f.Request((DAY,),((DAY,(1,1)),)),f.Request((DAY,),((DAY+timedelta(days=1),(1,)),))])
def test_invalid_request(req):
    with pytest.raises(f.FlowError):f.normalize(req)


def test_multiple_shifts_unique_staff(db):
    p=f.preview(ADMIN,f.Request((DAY,),((DAY,(1,4)),)))
    people=[v.user_id for _,v in f.proposed(p.days[0])]
    assert len(p.days[0].shifts)==2 and len(people)==len(set(people))

@pytest.fixture
def ui004(monkeypatch):
    import importlib,sys
    from types import ModuleType
    ws=ModuleType('app.ui.admin_workspace')
    ws.Page=lambda title,**kw:SimpleNamespace(title=title,**kw)
    ws.Field=lambda *args:args
    monkeypatch.setitem(sys.modules,'app.ui.admin_workspace',ws)
    modules=['app.ui.admin_schedule_flow_004','app.ui.admin_routine_policy_002b','app.ui.admin_routine_allocation_003']
    for name in modules:monkeypatch.delitem(sys.modules,name,raising=False)
    yield importlib.import_module(modules[0])
    for name in modules:sys.modules.pop(name,None)


def test_ui_missing_config_inline_then_cancel(ui004,db):
    import asyncio
    actions=iter([1,'done','back']);pages=[];calls=[]
    class View:
        async def menu(self,p):pages.append(p);return next(actions)
    class Parent:
        view=View()
        async def call(self,fn,*args,**kwargs):
            calls.append(fn);return fn(ADMIN,*args,**kwargs)
    controller=ui004.ScheduleFlowController(Parent())
    asyncio.run(controller.work(f.Request((DAY,DAY+timedelta(days=1)))))
    assert pages[0].title=='TENTUKAN HARI & JAM PELAYANAN'
    assert '2 dari 2 tanggal dipilih.' in pages[0].cards[0][1]
    assert pages[-1].title=='PERIKSA JADWAL PELAYANAN'
    assert '2 hari' in pages[-1].cards[0][1][1]
    assert f.publish not in calls


def test_ui_save_confirmed_and_show_saved(ui004,db,monkeypatch):
    import asyncio
    from app.services import schedule_calendar_service as monitor
    actions=iter(['save','confirm','back']);pages=[];calls=[]
    monkeypatch.setattr(monitor,'read_week',lambda *a:monitor.build_calendar(NOW,DAY,DAY+timedelta(days=6),(),(),{}))
    class View:
        async def menu(self,p):pages.append(p);return next(actions)
    class Parent:
        view=View()
        async def call(self,fn,*args,**kwargs):
            calls.append(fn);return fn(ADMIN,*args,**kwargs)
    asyncio.run(ui004.ScheduleFlowController(Parent()).show(preview(DAY)))
    assert calls==[f.publish,monitor.read_week]
    assert [p.title for p in pages]==['PERIKSA JADWAL PELAYANAN','KONFIRMASI JADWAL PELAYANAN','JADWAL PELAYANAN']
    assert pages[-1].cards[0][0]=='JADWAL BERHASIL DISIMPAN'


def test_ui_declined_confirmation_no_write(ui004,db):
    import asyncio
    actions=iter(['save','back','back']);calls=[]
    class View:
        async def menu(self,p):return next(actions)
    class Parent:
        view=View()
        async def call(self,fn,*args,**kw):calls.append(fn)
    asyncio.run(ui004.ScheduleFlowController(Parent()).show(preview(DAY)))
    assert not calls


def test_ui_no_save_when_protected(ui004,db):
    import asyncio
    _,s,_=db;s['protected']={DAY:('Penugasan lama',)};pages=[]
    class View:
        async def menu(self,p):pages.append(p);return 'back'
    asyncio.run(ui004.ScheduleFlowController(SimpleNamespace(view=View())).show(preview(DAY)))
    assert not any(k=='save' for k,_ in pages[0].choices)



def test_rev006_open_snapshot_without_staff_protects_date(db):
    _,state,calls=db
    state['stored']=[dict(work_date=DAY,shift_id=1,start_time=time(7),end_time=time(12))]
    plan=preview(DAY)
    assert not f.saveable(plan)
    assert not any(c[0] in ('period','daily','assignment') for c in calls)
