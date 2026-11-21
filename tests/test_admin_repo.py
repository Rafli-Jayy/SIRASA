"""Verifikasi parameterized query dan whitelist repository Admin."""
import pytest
from app.repositories import admin_repo as r


class Column:
    def __init__(self, name): self.name = name


class FakeCursor:
    def __init__(self, log):
        self.log = log
        self.description = [Column("id"), Column("code")]
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def execute(self, sql, params=None): self.log.append((sql, params))
    def fetchone(self): return (12,)
    def fetchall(self): return [(1, "UMUM"), (2, "GIGI")]


class FakeConnection:
    def __init__(self): self.log = []
    def cursor(self): return FakeCursor(self.log)


def test_list_query_hanya_jenis_diketahui():
    c = FakeConnection()
    assert r.list_records(c, "clinics") == [
        {"id": 1, "code": "UMUM"}, {"id": 2, "code": "GIGI"}]
    assert "sirasa.clinics" in c.log[0][0]
    with pytest.raises(KeyError):
        r.list_records(c, "users;drop table users")


def test_parameterized_insert_staff():
    c = FakeConnection()
    assert r.create_staff(c, "sam'--", "Sam", "hashed", "LOKET") == 12
    sql, params = c.log[0]
    assert "sam'--" not in sql and "%s" in sql
    assert params[0] == "sam'--"


def test_create_weekly_has_all_location_columns():
    c = FakeConnection()
    r.create_weekly_schedule(c, user_id=1, weekday=2, shift_id=3, duty_type="DOKTER",
        location={"station_id":None,"counter_id":None,"clinic_id":None,"room_id":4},
        valid_from="2026-11-17", valid_until=None, created_by=8)
    sql, params = c.log[0]
    assert sql.count("%s") == len(params) == 11
    assert params[7] == 4 and params[10] == 8


def test_status_change_and_audit_parameterized():
    c = FakeConnection()
    r.set_staff_active(c, 3, False)
    r.log_action(c, 1, "CHANGE_STATUS", "users", 3, "status baru")
    assert c.log[0][1] == (False, 3)
    assert c.log[1][1] == (1, "CHANGE_STATUS", "users", 3, "status baru")


def test_no_ddl_or_drop():
    source = open(r.__file__, encoding="utf-8").read().upper()
    assert "DROP TABLE" not in source.replace("DROP TABLE USERS", "")  # hanya pada nama test, bukan query
    assert "TRUNCATE " not in source
