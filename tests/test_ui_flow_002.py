"""Acceptance slices for UI-FLOW-002A; fake terminal and transactional mocks."""
import asyncio
from datetime import timedelta
from types import SimpleNamespace
import pytest
from test_routine_publish_004 import db, ui004, f, request, preview, DAY, ADMIN
from app.services import routine_policy_service as policy


def controller(ui004, actions):
    pages=[];calls=[];actions=iter(actions)
    class View:
        async def menu(self,page):
            pages.append(page)
            key=next(actions)
            assert key in dict(page.choices), (key,page.title)
            return key
        async def form(self,*args,**kwargs):
            return {'effective':str(DAY+timedelta(days=7))}
    class Parent:
        view=View()
        async def call(self,fn,*args,**kwargs):
            calls.append(fn);return fn(ADMIN,*args,**kwargs)
    return ui004.ScheduleFlowController(Parent()),pages,calls


def test_existing_policy_direct_preview(ui004,db):
    _,state,_=db;state['versions']=[dict(id=1,effective_from=DAY)]
    c,pages,calls=controller(ui004,['back'])
    asyncio.run(c.work(f.Request((DAY,))))
    assert [p.title for p in pages]==['PERIKSA JADWAL PELAYANAN']
    assert f.publish not in calls


def test_adjust_days_only_on_request(ui004,db):
    other=DAY+timedelta(days=1)
    c,pages,calls=controller(ui004,[1,'days',other,'done','done'])
    r=asyncio.run(c.configure(f.Request((DAY,other)),(DAY,other)))
    assert dict(r.temporary)=={DAY:(1,),other:()}
    assert f.publish not in calls


def test_batch_no_extra_date_review(ui004,db):
    days=tuple(DAY+timedelta(days=i) for i in range(7))
    c,pages,calls=controller(ui004,[1,'done'])
    r=asyncio.run(c.configure(f.Request(days),days))
    assert dict(r.temporary)=={d:(1,) for d in days}
    assert set(p.title for p in pages)=={'TENTUKAN HARI & JAM PELAYANAN'}


def test_edit_preserves_different_daily_choices(ui004,db):
    other=DAY+timedelta(days=1)
    r=f.Request((DAY,other),((DAY,(1,)),(other,(4,))))
    c,pages,calls=controller(ui004,['done'])
    assert asyncio.run(c.configure(r,r.days))==r


def test_optional_weekly_cancel_no_mutation(ui004,db,monkeypatch):
    from app.ui import admin_weekly_grid
    async def grid(*args,**kwargs):
        return DAY+timedelta(days=7), {i:{1} for i in range(1,6)}
    monkeypatch.setattr(admin_weekly_grid,'weekly_grid',grid)
    c,pages,calls=controller(ui004,[1,'weekly','done','back'])
    asyncio.run(c.work(f.Request((DAY,))))
    assert policy.preview in calls and policy.save not in calls and f.publish not in calls
    assert pages[-1].title=='PERIKSA JADWAL PELAYANAN'


def test_optional_weekly_same_transaction(db,monkeypatch):
    _,_,calls=db
    chosen=policy.preview(ADMIN,DAY+timedelta(days=7),{1:[1]})
    p=f.preview(ADMIN,f.Request((DAY,),((DAY,(1,)),),chosen))
    monkeypatch.setattr(policy,'insert_prepared',lambda c,s,p:calls.append(('policy',p)))
    calls.clear();f.publish(ADMIN,p,confirmed=True)
    assert calls[-3:]==[('policy',chosen),('notify',),('commit',)]
    assert sum(c[0]=='begin' for c in calls)==1


def test_optional_weekly_rolls_back_on_failure(db,monkeypatch):
    _,_,calls=db
    chosen=policy.preview(ADMIN,DAY+timedelta(days=7),{1:[1]})
    p=f.preview(ADMIN,f.Request((DAY,),((DAY,(1,)),),chosen))
    def fail(*args):raise RuntimeError('simulated policy failure')
    monkeypatch.setattr(policy,'insert_prepared',fail)
    calls.clear()
    with pytest.raises(RuntimeError):f.publish(ADMIN,p,confirmed=True)
    assert calls[-1]==('rollback',) and ('notify',) not in calls


def test_stale_policy_blocks_assignment(db,monkeypatch):
    _,state,calls=db
    chosen=policy.preview(ADMIN,DAY+timedelta(days=7),{1:[1]})
    p=f.preview(ADMIN,f.Request((DAY,),((DAY,(1,)),),chosen))
    state['versions']=[dict(id=2,effective_from=chosen.effective_from)]
    calls.clear()
    with pytest.raises(ValueError):f.publish(ADMIN,p,confirmed=True)
    assert calls[-1]==('rollback',) and not any(c[0]=='assignment' for c in calls)
