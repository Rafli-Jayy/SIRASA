"""Recovery only with proof of old unaccepted handover, explicit Admin and atomic writes."""
from contextlib import nullcontext
from unittest.mock import Mock, AsyncMock
import asyncio
import pytest
from app.services import rollover_service as s
from app.utils.permissions import AccessDenied
from app.repositories import rollover_repo as r
from app.ui.admin_rollover import RolloverController, plan_page
from test_rollover_023c import DAY, ADMIN, LOKET, poli, env


def candidate(**changes):
    return poli(**(dict(poli_status='DILAYANI', claimed_room_id=1, room_name='Ruang 1',
                doctor_accepted=False, doctor_accept_logged=False, has_transfer=False,
                recovery_context_ok=True) | changes))


@pytest.mark.parametrize('key,value', [
    ('doctor_accepted',True),('doctor_accept_logged',True),('has_exam',True),('active_exam',True),
    ('has_transfer',True),('active_transfer',True),('service_matches',False),('visit_matches',False),
    ('recovery_context_ok',False),('recovery_context_ok',None),('claimed_room_id',None),
    ('visit_id',None),('poli_id',None),('service_id',None),('loket_id',None),
    ('final_status','SELESAI'),('poli_status','DIPANGGIL'),('visit_status','SEDANG_DIPERIKSA'),
    ('loket_status','DILAYANI'),('service_result','SEDANG_PROSES')])
def test_guard_each_condition(key,value):
    assert not s.recovery_candidate(candidate(**{key:value}))


@pytest.mark.parametrize('field',['doctor_accepted','doctor_accept_logged','has_transfer','recovery_context_ok'])
def test_missing_evidence_fails_closed(field):
    row=candidate();del row[field]
    assert not s.recovery_candidate(row)


def test_candidate_is_not_bulk_safe():
    row=candidate();plan=s.Plan(DAY,(row,),())
    assert plan.recoverable==(row,) and not plan.safe and row in plan.protected
    assert 'recovery' in dict(plan_page(plan).choices)
    assert 'close' not in dict(plan_page(plan).choices)


@pytest.mark.parametrize('state',['MENUNGGU','DIPROSES'])
def test_audio_blocks_recovery(state):
    plan=s.Plan(DAY,(candidate(),),((1,state),))
    assert not plan.recoverable and 'recovery' not in dict(plan_page(plan).choices)


@pytest.fixture
def recovery_env(env,monkeypatch):
    conn, rows=env; rows[:]=[candidate()]
    monkeypatch.setattr(r,'audio',lambda *_:())
    monkeypatch.setattr(r,'lock_recovery',Mock())
    return conn,rows


def test_confirmed_one_ticket(recovery_env):
    conn,rows=recovery_env
    plan=s.preview(ADMIN,DAY)
    assert s.recover(ADMIN,plan,1,'Pelayanan sudah dihentikan')==1
    r.lock_recovery.assert_called_once_with(conn)
    r.close_item.assert_called_once_with(conn,rows[0])
    r.skip_audio.assert_not_called()
    assert s.admin_repo.log_action.call_args.args[2]=='DAILY_ROLLOVER_RECOVERY'
    assert 'Pelayanan sudah dihentikan' in s.admin_repo.log_action.call_args.args[-1]


def test_non_admin_denied(recovery_env):
    with pytest.raises(AccessDenied):
        s.recover(LOKET,s.Plan(DAY,(),()),1,'Pelayanan sudah dihentikan')
    r.lock_recovery.assert_not_called();r.close_item.assert_not_called()


@pytest.mark.parametrize('reason',['','singkat','alasan\nberbaris','x'*201,None])
def test_reason_guard(recovery_env,reason):
    with pytest.raises(s.AdminValidationError): s.recover(ADMIN,s.preview(ADMIN,DAY),1,reason)
    r.close_item.assert_not_called();r.lock_recovery.assert_not_called()


def test_changed_accept_after_preview(recovery_env):
    _,rows=recovery_env;plan=s.preview(ADMIN,DAY)
    rows[0]=candidate(doctor_accepted=True)
    with pytest.raises(s.AdminValidationError,match='berubah'): s.recover(ADMIN,plan,1,'Pelayanan sudah dihentikan')
    r.close_item.assert_not_called()


def test_shift_rechecked(recovery_env):
    plan=s.preview(ADMIN,DAY);s.shift_guard.protected_dates.return_value={DAY}
    with pytest.raises(s.AdminValidationError): s.recover(ADMIN,plan,1,'Pelayanan sudah dihentikan')
    r.close_item.assert_not_called()


def test_cannot_recover_wrong_number(recovery_env):
    with pytest.raises(s.AdminValidationError):s.recover(ADMIN,s.preview(ADMIN,DAY),2,'Pelayanan sudah dihentikan')
    r.close_item.assert_not_called()


def test_bulk_does_not_recover(recovery_env):
    assert s.close(ADMIN,s.preview(ADMIN,DAY))==(0,0)
    r.close_item.assert_not_called()


def test_additional_locks_and_sql():
    cur=Mock(); conn=Mock();conn.cursor.return_value=nullcontext(cur)
    r.lock_recovery(conn)
    assert 'EXCLUSIVE MODE NOWAIT' in cur.execute.call_args.args[0]
    for table in ['staff_readiness_history','activity_logs','clinic_sessions','rooms','ticket_capacity_reservations']:
        assert 'sirasa.'+table in cur.execute.call_args.args[0]
    assert "event_kind='ACCEPT'" in r._DETAIL and "action='DOKTER_ACCEPT'" in r._DETAIL


@pytest.mark.parametrize('confirmation',[None,'back','yes'])
def test_ui_confirmation(confirmation):
    parent=Mock();parent.view.menu=AsyncMock(side_effect=[1,confirmation])
    parent.view.form=AsyncMock(return_value={'reason':'Pelayanan sudah dihentikan'})
    parent.call=AsyncMock();parent.message=AsyncMock()
    plan=s.Plan(DAY,(candidate(),),())
    asyncio.run(RolloverController(parent).recover(plan))
    if confirmation=='yes':parent.call.assert_awaited_once_with('rollover_recover',plan,1,'Pelayanan sudah dihentikan')
    else:parent.call.assert_not_awaited()
