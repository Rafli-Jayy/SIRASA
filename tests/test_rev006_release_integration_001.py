"""Full module imports + focused compatibility checks. No real DB."""
from datetime import date, time, datetime, timedelta
from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest
from app.services import admin_service as admin, schema_contract as contract
from app.services.scheduling_rules import WIB, END_OF_DAY, ShiftWindow
from app.repositories import admin_repo
from app.services import shift_change_service as change
from test_shift_change_004b1 import data, shift, DAY
from app.ui import admin_preview


def test_legacy_api_uses_explicit_end_marker(monkeypatch):
    call=Mock(return_value=42)
    monkeypatch.setattr(admin,'_create_master',call)
    session=object()
    assert admin.create_shift(session,'Malam','18:30','24:00')==42
    call.assert_called_once_with(session,'shift','shifts',('Malam',time(18,30),END_OF_DAY))

@pytest.mark.parametrize('start,end',[('23:00','01:00'),('23:00','00:00'),('24:00','24:00'),('00:00','24:00')])
def test_legacy_api_rejects_invalid_before_write(monkeypatch,start,end):
    call=Mock();monkeypatch.setattr(admin,'_create_master',call)
    with pytest.raises(admin.AdminValidationError):admin.create_shift(object(),'Malam',start,end)
    call.assert_not_called()


def test_legacy_repo_parameterized(monkeypatch):
    call=Mock(return_value=42);monkeypatch.setattr(admin_repo,'_one_id',call)
    assert admin_repo.create_master('mock','shift',('Malam',time(18,30),END_OF_DAY))==42
    conn,sql,args=call.call_args.args
    assert conn=='mock' and '%s::time' in sql and args==('Malam','18:30:00','24:00:00')


def test_preview_end_marker():
    svc=admin_preview.PreviewService()
    svc.rows['shifts'][0]['end_time']='24:00'
    svc.create_daily_assignment(None,2,DAY,1,'LOKET',1)
    row=svc._schedule_rows('daily')[0]
    assert row['end_time']==END_OF_DAY
    assert ShiftWindow(DAY,row['start_time'],row['end_time']).ends_at==datetime.combine(DAY+timedelta(days=1),time.min,WIB)


def test_edit_neighbor_gap():
    neighbor=NS(day=DAY+timedelta(days=1),daily_id=88,start=time(0,29),end=time(6),status='TERBUKA',active=(),label='Besok')
    assert not change.evaluate(**data(end=END_OF_DAY,shifts=[shift(),neighbor])).valid
    neighbor.start=time(0,30)
    assert change.evaluate(**data(end=END_OF_DAY,shifts=[shift(),neighbor])).valid


def test_schema_contract_requires_rev006_objects():
    assert len(contract.EXPECTED_TABLES)==40
    assert {'daily_shifts','routine_service_policy_shifts','scheduling_periods'}<=contract.EXPECTED_TABLES
    assert {'effective_shift_window_004b3','schedule_week_gap_rev006','guard_daily_shift_01g2a','require_loket_ticket_024h'}<=contract.EXPECTED_FUNCTIONS
    assert 'require_loket_ticket_024h' in contract.EXPECTED_TRIGGERS
