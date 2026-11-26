from copy import deepcopy
from datetime import time
from types import SimpleNamespace
import pytest
from test_master_shift_004b4 import db, ADMIN, SHIFT, ui
from app.services import master_shift_service as m
from app.services.scheduling_management_service import ManagementError
from app.services.scheduling_rules import SchedulingRuleError
from app.utils.permissions import AccessDenied

@pytest.fixture
def version_db(db, monkeypatch):
    db['usage']=2
    db['versions']=[]
    def insert(c,n,s,e):
        db['versions'].append((n,s,e));return 99
    monkeypatch.setattr(m.management.repo,'insert_shift',insert)
    return db

def create(**kw):
    args=dict(session=ADMIN,expected=deepcopy(SHIFT),name='Siang v2',start=time(12,30),end=time(16,30),confirmed=True)
    args.update(kw)
    return m.create_version(**args)

def test_create_preserves_old(version_db):
    assert create()==99
    assert version_db['shift']==SHIFT and version_db['usage']==2 and version_db['writes']==0
    assert version_db['versions']==[('Siang v2',time(12,30),time(16,30))]
    assert version_db['audit'][0][4]==99 and '#2' in version_db['audit'][0][5]
    assert version_db['notify']==1

@pytest.mark.parametrize('kwargs', [dict(confirmed=False),dict(name='siang'),dict(name='PAGI'),dict(name=''),dict(name='x\ny'),dict(name='A'*41),dict(expected={**SHIFT,'name':'stale'})])
def test_invalid(version_db,kwargs):
    with pytest.raises(ManagementError):create(**kwargs)
    assert version_db['versions']==[] and version_db['shift']==SHIFT

def test_unused(version_db):
    version_db['usage']=0
    with pytest.raises(ManagementError):create()
    assert not version_db['versions']

def test_inactive_master(version_db):
    version_db['shift']['is_active']=False
    with pytest.raises(ManagementError):create(expected=deepcopy(version_db['shift']))
    assert not version_db['versions']

def test_permission(version_db):
    with pytest.raises(AccessDenied):create(session=SimpleNamespace(role='POLI',user_id=3))
    assert not version_db['versions']

def test_inactive_admin(version_db):
    version_db['active_admin']=False
    with pytest.raises(AccessDenied):create()
    assert not version_db['versions']

def test_limits(version_db):
    with pytest.raises(SchedulingRuleError):create(start=time(22),end=time(6))
    assert not version_db['versions']

def test_rollback(version_db,monkeypatch):
    def fail(*a):raise RuntimeError('audit failure')
    monkeypatch.setattr(m.management.repo,'audit',fail)
    with pytest.raises(RuntimeError):create()
    assert not version_db['versions'] and version_db['shift']==SHIFT

@pytest.mark.asyncio
async def test_ui_version_confirmation(ui):
    calls=[]
    class View:
        async def form(self,title,fields):
            assert title=='EDIT MASTER · VERSI BARU'
            return dict(name='Siang v2',start='12:30',end='16:30')
    async def confirm(title,lines):
        assert any('Pola mingguan lama tetap' in line for line in lines)
        return True
    async def call(fn,*args,**kw):calls.append((fn,args,kw))
    c=ui.MasterShiftController(SimpleNamespace(view=View(),confirm=confirm,call=call))
    assert 'Versi baru dibuat' in await c.form(SHIFT,version=True)
    assert calls[0][0] is m.create_version and calls[0][2]['confirmed'] is True
