"""Reference arithmetic and static invariants; not a PostgreSQL execution test."""
from pathlib import Path
import math
import pytest
SQL=(Path(__file__).resolve().parents[1]/'sql/migrations/20261126_hybrid_capacity_002.sql').read_text(encoding='utf-8')

def units(minutes,rest,buffer,work,unit):
    return math.floor(max(0,minutes-rest-buffer-work)/unit)

@pytest.mark.parametrize('minutes,rest,buffer,work,unit,want',[
    (300,15,5,0,5,56),(180,15,5,0,5,32),(180,0,5,0,5,35),
    (180,7,5,0,5,33),(180,15,5,3,5,31),(180,15,0,0,3,55),
    (180,15,0,0,2,82),(10,15,5,0,5,0),
])
def test_reference(minutes,rest,buffer,work,unit,want):
    assert units(minutes,rest,buffer,work,unit)==want

def test_guard_contract():
    assert "n>=w.ends_at-interval '10 minutes'" in SQL
    assert 'operational_clear_rev006(d.id,n)' in SQL
    assert 'p_exclude' in SQL and 'ticket_capacity_reservations' in SQL
    assert "a.checked_out_at IS NULL" in SQL and "a.checked_in_at<=n" in SQL
    assert 'operational_holidays' in SQL and 'staff_unavailability' in SQL
    assert 'free_slots:=least(loket_free,poli_free,doctor_free)' in SQL
    assert 'CREATE OR REPLACE FUNCTION sirasa.capacity_quote_rev006' in SQL
    assert 'UPDATE sirasa.clinic_sessions' not in SQL

def test_active_exam_not_double_counted():
    assert 'remain_min-(max(rest_left) FILTER(WHERE actual))-(sum(exam_work) FILTER(WHERE actual))' in SQL
    assert 'd_pending-active_exam_credit' in SQL
    assert units(180,15,5,3,5)-max(0,2-1)==30
