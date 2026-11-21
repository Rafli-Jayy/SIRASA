"""Uji query parametrik secara terisolasi, tanpa server PostgreSQL."""
from __future__ import annotations

from app.repositories import user_repo


class FakeCursor:
    def __init__(self, answer):
        self.answer = answer
        self.queries = []
    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass
    def execute(self, statement, params):
        self.queries.append((statement, params))
    def fetchone(self):
        return self.answer


class FakeConnection:
    def __init__(self, answer):
        self.cur = FakeCursor(answer)
    def cursor(self):
        return self.cur


def test_find_by_username_parameterized():
    injection = "' OR TRUE --"
    conn = FakeConnection((4,"admin01","Admin", "ADMIN", True,"hash"))
    user = user_repo.find_by_username(conn, injection)
    assert user.id == 4
    sql, params = conn.cur.queries[0]
    assert "lower(%s)" in sql
    assert injection not in sql
    assert params == (injection,)


def test_find_by_username_tidak_ada():
    assert user_repo.find_by_username(FakeConnection(None), "none") is None


def test_bootstrap_query_terparameterisasi():
    conn = FakeConnection((23,))
    user_id = user_repo.create_initial_admin(conn, "admin01", "Admin", "hashed")
    assert user_id == 23
    sql, params = conn.cur.queries[0]
    assert "RETURNING id" in sql and "%s" in sql
    assert "hashed" not in sql
    assert params == ("admin01", "hashed", "Admin")


def test_cek_admin_termemuat_nonaktif():
    conn = FakeConnection((True,))
    assert user_repo.admin_exists(conn)
    sql, params = conn.cur.queries[0]
    assert "is_active" not in sql
    assert params == ("ADMIN",)


def test_lock_antar_terminal():
    conn = FakeConnection(None)
    user_repo.lock_admin_bootstrap(conn)
    sql, params = conn.cur.queries[0]
    assert "pg_advisory_xact_lock" in sql
    assert params == (20261114, 2002)
