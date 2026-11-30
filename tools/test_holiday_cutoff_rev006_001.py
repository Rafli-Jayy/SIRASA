from dataclasses import replace
from datetime import datetime,time,timedelta
import pytest
from test_holiday_001 import h,single,DAY,NOW,ADMIN,S1,S2,PLAN,tx
from app.services.scheduling_rules import WIB
from app.services import schema_contract as schema


def test_preclosed_non_index_one_does_not_advance_cutoff():
    closed=replace(S2,shift_id=5,daily_id=101,index=3,start=time(5),end=time(6),status='DITUTUP')
    assert h.deadline(DAY,NOW,(S1,S2,closed))==PLAN.deadline


def test_holiday_record_precedes_closure_and_failure_rolls_back(tx,monkeypatch):
    def close(c,u,p):
        tx.append(('close',p.shift.daily_id))
        if p.shift.daily_id==100:raise RuntimeError('second closure failed')
    monkeypatch.setattr(single,'write_plan',close)
    with pytest.raises(RuntimeError,match='second closure'):h.save(ADMIN,PLAN,confirmed=True)
    assert tx==['begin','lock','holiday',('close',99),('close',100),'rollback']


def test_holiday_completion_gate_in_schema():
    assert 'guard_holiday_completion_rev006' in schema.EXPECTED_FUNCTIONS
    assert 'check_holiday_completion_rev006' in schema.EXPECTED_TRIGGERS
