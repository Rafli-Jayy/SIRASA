"""Kontrak SQL Loket: pilih penugasan sesuai role, query aman, panggil fungsi sekali."""
from __future__ import annotations

from datetime import date, time
from app.repositories import loket_repo as r


class FakeCursor:
    def __init__(self, rows):
        self.rows = rows
        self.queries = []
        self.description = [type("Col", (), {"name": x}) for x in (
            "assignment_id", "counter_id", "counter_code", "counter_name", "shift_id",
            "shift_name", "start_time", "end_time", "user_role", "user_active",
            "counter_active", "shift_active", "in_shift", "attendance_id",
            "checked_out_at", "availability")]
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def execute(self, sql, args=None): self.queries.append((sql,args))
    def fetchone(self): return self.rows[0] if self.rows else None
    def fetchall(self): return self.rows


class FakeConnection:
    def __init__(self, rows):
        self.cur = FakeCursor(rows)
    def cursor(self): return self.cur


def test_list_duties_hanya_loket():
    row = (5, 4, "L01", "Loket 1", 1, "Pagi", time(8), "12:00:00", "LOKET",
           True, True, True, True, None, None, None)
    c = FakeConnection([row])
    result = r.list_duties(c, 42)
    assert result[0]["counter_name"] == "Loket 1"
    sql,args = c.cur.queries[0]
    assert "da.duty_type='LOKET'" in sql
    assert "JOIN sirasa.counters" in sql
    assert "JOIN sirasa.ticket_stations" not in sql
    assert args==(42,)


def test_penerbitan_nomor_hanya_sekali():
    c = FakeConnection([(99, date(2026,11,16), 1, "REGULER", "Poli Umum")])
    c.cur.description=[type("Col", (), {"name": x}) for x in ("id","service_date","daily_number","category","clinic_name")]
    result = r.issue_ticket(c, "REGULER", 77, 4, 3)
    assert result["daily_number"]==1
    assert len(c.cur.queries)==1
    sql,args = c.cur.queries[0]
    assert "sirasa.issue_counter_ticket(%s,%s,%s,%s)" in sql and result["clinic_name"]=="Poli Umum"
    assert args == (3,"REGULER",77,4,3)


def test_checkin_parameterized():
    c=FakeConnection([(55,)])
    assert r.insert_checkin(c, 6)==55
    assert c.cur.queries[0][1] == (6,)


def test_antrean_ambil_kategori_dari_parameter():
    c=FakeConnection([])
    assert r.next_waiting(c, 1, "PRIORITAS", date(2026,11,16)) is None
    sql,args = c.cur.queries[0]
    assert "FOR UPDATE OF qe" in sql
    assert args == (1,"PRIORITAS",date(2026,11,16))


def test_kontrol_antrean_memakai_for_update():
    c=FakeConnection([(1,0)])
    assert r.queue_control_for_update(c,date(2026,11,16))==(1,0)
    assert "FOR UPDATE" in c.cur.queries[0][0]
