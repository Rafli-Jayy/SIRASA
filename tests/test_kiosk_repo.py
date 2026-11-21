"""Repository Kios: query parametrik dan fungsi ticket dipanggil sekali."""
from datetime import date, time

from app.repositories import kiosk_repo


class FakeDescription:
    def __init__(self, name): self.name = name


class FakeCursor:
    def __init__(self):
        self.queries = []
        self.description = [FakeDescription(name) for name in (
            "assignment_id", "station_id", "station_code", "station_name", "shift_name",
            "start_time", "end_time", "user_role", "user_active", "station_active",
            "shift_active", "in_shift", "attendance_id", "checked_out_at", "availability",
        )]
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def execute(self, sql, params): self.queries.append((sql, params))
    def fetchall(self):
        return [(5, 3, "K01", "Kios Utama", "Pagi", time(8), time(12), "LOKET",
                 True, True, True, True, None, None, None)]
    def fetchone(self): return (9, date(2026, 11, 16), 2, "REGULER")


class FakeConn:
    def __init__(self): self.cur = FakeCursor()
    def cursor(self): return self.cur


def test_list_tugas_filter_user_dan_hari_wib():
    conn = FakeConn()
    records = kiosk_repo.list_duties(conn, 19)
    assert records[0]["station_name"] == "Kios Utama"
    sql, params = conn.cur.queries[0]
    assert "sirasa.duty_assignments" in sql
    assert "Asia/Jakarta" in sql
    assert "PENERBIT_TIKET" in sql
    assert params == (19,)


def test_lock_tugas_tidak_bisa_buka_penugasan_orang_lain():
    conn = FakeConn()
    result = kiosk_repo.lock_duty(conn, 19, 5)
    assert result["assignment_id"] == 5
    sql, params = conn.cur.queries[0]
    assert "FOR UPDATE OF da" in sql
    assert params == (19, 5)


def test_issue_ticket_menggunakan_from_func_bukan_record_ekspansi():
    conn = FakeConn()
    record = kiosk_repo.issue_ticket(conn, "REGULER", 77, 3)
    assert record["daily_number"] == 2
    sql, params = conn.cur.queries[0]
    assert "FROM sirasa.issue_ticket(%s, %s, %s)" in sql
    assert "(sirasa.issue_ticket" not in sql
    assert sql.count("issue_ticket(") == 1
    assert params == ("REGULER", 77, 3)


def test_checkin_dan_audit_pakai_parameter():
    conn = FakeConn()
    assert kiosk_repo.insert_checkin(conn, 5) == 9
    kiosk_repo.log_kiosk_action(conn, 19, "KIOS_CHECK_IN", "attendances", 9, "check-in")
    assert conn.cur.queries[0][1] == (5,)
    assert conn.cur.queries[1][1] == (19, "KIOS_CHECK_IN", "attendances", 9, "check-in")


def test_role_berdasarkan_user_db():
    conn = FakeConn()
    kiosk_repo.get_account_status(conn, 19)
    sql, params = conn.cur.queries[0]
    assert "sirasa.users" in sql and "WHERE id=%s" in sql
    assert params == (19,)
