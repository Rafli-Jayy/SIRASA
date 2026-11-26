"""Offline HSC input validation, authorization and transactional orchestration."""
from datetime import date,datetime,timezone,timedelta
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from app.services import hsc_service as s

DAY=date(2026,11,26)
ADMIN=SimpleNamespace(role='ADMIN',user_id=5)
STAFF=SimpleNamespace(role='LOKET',user_id=7)
NOW=datetime(2026,11,26,5,tzinfo=s.WIB)


def data(**kwargs):
    x=dict(shifts=[],duties=[],overrides=[],holidays=[],sessions=[],attendance=[],countdowns=[],queue_controls=[],tickets=[],tts=[],blocked=False)
    return dict(x,**kwargs)


@pytest.fixture
def env(monkeypatch):
    conn=Mock();cm=Mock();cm.__enter__=Mock(return_value=conn);cm.__exit__=Mock(return_value=False)
    monkeypatch.setattr(s,'open_connection',lambda _:cm);monkeypatch.setattr(s,'load_settings',lambda:None)
    monkeypatch.setattr(s.repo,'account',lambda *a,**k:('ADMIN',True,'fixture-hash'))
    monkeypatch.setattr(s,'verify_password',lambda pw,h:pw=='fixture-password')
    monkeypatch.setattr(s.repo,'now',lambda _:NOW)
    monkeypatch.setattr(s.repo,'snapshot',lambda *_:data())
    for n in ('lock','begin','finish','reset','shift'):monkeypatch.setattr(s.repo,n,Mock(return_value='fixture-tx'))
    return conn,cm


def test_hsc_role_denied_before_connection(env):
    with pytest.raises(s.AccessDenied):s.preview(STAFF,'SOFT_RESET',DAY,0,'Test reset')
    assert not env[1].__enter__.called


def test_preview_readonly(env):
    p=s.preview(ADMIN,'SOFT_RESET',DAY,0,'Test reset')
    env[0].execute.assert_called_once_with('SET TRANSACTION READ ONLY')
    assert p.action=='SOFT_RESET' and not s.repo.begin.called


def test_password_required(env):
    p=s.preview(ADMIN,'SOFT_RESET',DAY,0,'Test reset')
    with pytest.raises(s.AccessDenied):s.execute(ADMIN,p,'wrong',confirmed=True)
    assert not s.repo.begin.called and not s.repo.reset.called


def test_confirm_required(env):
    p=s.preview(ADMIN,'SOFT_RESET',DAY,0,'Test reset')
    with pytest.raises(ValueError):s.execute(ADMIN,p,'fixture-password')
    assert not s.repo.begin.called


def test_stale_preview_rejected(env,monkeypatch):
    p=s.preview(ADMIN,'SOFT_RESET',DAY,0,'Test reset')
    monkeypatch.setattr(s.repo,'snapshot',lambda *_:data(countdowns=[{'attendance_id':1}]))
    with pytest.raises(ValueError,match='berubah'):s.execute(ADMIN,p,'fixture-password',confirmed=True)
    assert not s.repo.begin.called


@pytest.mark.parametrize('action,full',[('SOFT_RESET',False),('FULL_RESET',True)])
def test_atomic_reset(env,action,full):
    p=s.preview(ADMIN,action,DAY,0,'Test reset')
    assert s.execute(ADMIN,p,'fixture-password',confirmed=True)=='fixture-tx'
    s.repo.reset.assert_called_once_with(env[0],DAY,full,ADMIN.user_id)
    s.repo.finish.assert_called_once_with(env[0],DAY)
    assert 'fixture-password' not in str(s.repo.begin.call_args)
    assert env[1].__exit__.call_args.args[0] is None


def test_failed_writer_rolls_back(env):
    p=s.preview(ADMIN,'FULL_RESET',DAY,0,'Test reset')
    s.repo.reset.side_effect=RuntimeError('fixture failure')
    with pytest.raises(RuntimeError):s.execute(ADMIN,p,'fixture-password',confirmed=True)
    assert env[1].__exit__.call_args.args[0] is RuntimeError and not s.repo.finish.called


def test_pending_block(env,monkeypatch):
    monkeypatch.setattr(s.repo,'snapshot',lambda *_:data(blocked=True))
    with pytest.raises(ValueError,match='kewajiban'):s.preview(ADMIN,'SOFT_RESET',DAY,0,'Test reset')


@pytest.mark.parametrize('start,end',[('24:00','24:00'),('23:00','01:00'),('00:00','24:00'),('07:01','07:00')])
def test_bad_time(start,end):
    with pytest.raises(ValueError):s._validate('FORCE_SHIFT',DAY,1,'Test edit',start,end)


def test_shift_2400_and_scoped_write(env,monkeypatch):
    d=data(shifts=[dict(id=10,shift_id=3,status='TERBUKA',start_time='07:00:00',end_time='12:00:00')],duties=[dict(shift_id=3,status='TERJADWAL')])
    monkeypatch.setattr(s.repo,'snapshot',lambda *_:d)
    p=s.preview(ADMIN,'FORCE_SHIFT',DAY,10,'Test edit','07:00','24:00')
    s.execute(ADMIN,p,'fixture-password',confirmed=True)
    s.repo.shift.assert_called_once_with(env[0],DAY,10,'07:00','24:00')


def test_no_force_after_start(env,monkeypatch):
    d=data(shifts=[dict(id=10,shift_id=3,status='TERBUKA',start_time='05:00:00',end_time='12:00:00')],duties=[dict(shift_id=3,status='TERJADWAL')])
    monkeypatch.setattr(s.repo,'snapshot',lambda *_:d)
    with pytest.raises(ValueError,match='dimulai'):s.preview(ADMIN,'FORCE_SHIFT',DAY,10,'Test edit','06:00','13:00')
