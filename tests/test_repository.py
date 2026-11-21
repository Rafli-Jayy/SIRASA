"""Query repository menggunakan katalog PostgreSQL secara read-only."""

from app.repositories.system_repo import inspect_database


class FakeCursor:
    def __init__(self):
        self.statements = []
        self.last_sql = ""

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql, params=None):
        self.statements.append((sql, params))
        self.last_sql = sql

    def fetchone(self):
        if "current_database()" in self.last_sql:
            return ("sirasa_db",)
        if "EXISTS" in self.last_sql:
            return (True,)
        raise AssertionError(self.last_sql)

    def fetchall(self):
        sql = self.last_sql
        if "information_schema.tables" in sql:
            return [("users",), ("clinics",)]
        if "relkind = 'v'" in sql:
            return [("v_queue_monitor",)]
        if "pg_catalog.pg_proc" in sql:
            return [("issue_ticket",)]
        if "pg_catalog.pg_trigger" in sql:
            return [("ticket_to_loket",)]
        raise AssertionError(sql)


class FakeConnection:
    def __init__(self):
        self.fake_cursor = FakeCursor()

    def cursor(self):
        return self.fake_cursor


def test_inventory_berasal_dari_query_read_only():
    conn = FakeConnection()
    inventory = inspect_database(conn, "sirasa")
    assert inventory.database == "sirasa_db"
    assert inventory.schema_exists
    assert inventory.tables == frozenset({"users", "clinics"})
    assert inventory.views == frozenset({"v_queue_monitor"})
    assert inventory.functions == frozenset({"issue_ticket"})
    assert inventory.triggers == frozenset({"ticket_to_loket"})
    assert len(conn.fake_cursor.statements) == 6
    for sql, params in conn.fake_cursor.statements:
        assert sql.strip().upper().startswith("SELECT")
        assert all(keyword not in sql.upper() for keyword in ("INSERT ", "UPDATE ", "DELETE ", "DROP "))
        if "%s" in sql:
            assert params == ("sirasa",)
