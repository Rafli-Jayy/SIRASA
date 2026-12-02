"""Current contract: add a separate master; referenced master stays immutable.
Historical create_version API is not part of the active controller.
"""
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
    db['usage'] = 2
    db['versions'] = []
    def insert(c, n, s, e):
        db['versions'].append((n, s, e))
        return 99
    monkeypatch.setattr(m.management.repo, 'insert_shift', insert)
    return db


def create(**kw):
    args = dict(session=ADMIN, name='Siang v2', start=time(12,30), end=time(16,30), confirmed=True)
    args.update(kw)
    return m.management.create_shift(**args)


def test_create_preserves_old(version_db):
    assert create() == 99
    assert version_db['shift'] == SHIFT and version_db['usage'] == 2 and version_db['writes'] == 0
    assert version_db['versions'] == [('Siang v2', time(12,30), time(16,30))]
    assert version_db['audit'][0][2:5] == ('CREATE', 'shifts', 99)
    assert version_db['notify'] == 1


@pytest.mark.parametrize('kwargs', [dict(confirmed=False), dict(name='siang'), dict(name='PAGI'), dict(name=''), dict(name='x\ny'), dict(name='A'*41), dict(name='   ')])
def test_invalid(version_db, kwargs):
    with pytest.raises(ManagementError): create(**kwargs)
    assert version_db['versions'] == [] and version_db['shift'] == SHIFT
    assert not version_db['audit'] and version_db['notify'] == 0


def test_unused(version_db):
    version_db['usage'] = 0
    assert create() == 99
    assert version_db['shift'] == SHIFT and version_db['writes'] == 0


def test_inactive_master(version_db):
    version_db['shift']['is_active'] = False
    before = deepcopy(version_db['shift'])
    assert create() == 99
    assert version_db['shift'] == before and version_db['writes'] == 0


def test_permission(version_db):
    with pytest.raises(AccessDenied): create(session=SimpleNamespace(role='POLI',user_id=3))
    assert not version_db['versions']


def test_inactive_admin(version_db):
    version_db['active_admin'] = False
    with pytest.raises(AccessDenied): create()
    assert not version_db['versions']


def test_limits(version_db):
    with pytest.raises(SchedulingRuleError): create(start=time(22),end=time(6))
    assert not version_db['versions']


def test_rollback(version_db, monkeypatch):
    def fail(*a): raise RuntimeError('audit failure')
    monkeypatch.setattr(m.management.repo,'audit',fail)
    with pytest.raises(RuntimeError): create()
    assert not version_db['versions'] and version_db['shift'] == SHIFT
    assert version_db['notify'] == 0


@pytest.mark.asyncio
async def test_ui_add_confirmation(ui):
    calls = []
    class View:
        async def form(self,title,fields):
            assert title == 'TAMBAH SHIFT'
            return dict(name='Siang v2',start='12:30',end='16:30')
    async def confirm(title,lines):
        assert any('Tidak mengubah jadwal' in line for line in lines)
        return True
    async def call(fn,*args,**kw): calls.append((fn,args,kw))
    c = ui.MasterShiftController(SimpleNamespace(view=View(),confirm=confirm,call=call))
    assert 'berhasil dibuat' in await c.form(None)
    assert calls == [(m.management.create_shift,('Siang v2',time(12,30),time(16,30)),{'confirmed':True})]


@pytest.mark.parametrize('deactivate',[False,True])
def test_referenced_master_cannot_be_rewritten(version_db,deactivate):
    with pytest.raises(ManagementError,match='sudah digunakan'):
        m.change(ADMIN,deepcopy(SHIFT),SHIFT['name'],SHIFT['start_time'],SHIFT['end_time'],deactivate=deactivate,confirmed=True)
    assert version_db['shift'] == SHIFT and version_db['writes'] == 0
    assert not version_db['versions'] and not version_db['audit'] and version_db['notify'] == 0
