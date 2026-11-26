"""ROUTINE-002B — parameterized SQL; transaction ownership belongs to service."""
from .scheduling_inputs_repo import _rows, _shift_rows
from ..services.scheduling_rules import shift_clock_sql
from .scheduling_management_repo import lock_configuration


def lock_policies(conn):
    # Existing scheduling lock order first; serialize version creation afterwards.
    lock_configuration(conn)
    with conn.cursor() as cur:
        cur.execute('LOCK TABLE sirasa.routine_service_policies, sirasa.routine_service_policy_shifts IN SHARE ROW EXCLUSIVE MODE')


def versions(conn):
    return _rows(conn, '''SELECT id, effective_from, created_by, created_at, sealed_at
        FROM sirasa.routine_service_policies WHERE sealed_at IS NOT NULL
        ORDER BY effective_from DESC, id DESC''')


def selections(conn, policy_id):
    return _shift_rows(conn, '''SELECT r.weekday, r.shift_id, m.name,
        r.start_time, r.end_time::text AS end_time FROM sirasa.routine_service_policy_shifts r
        JOIN sirasa.shifts m ON m.id=r.shift_id WHERE r.policy_id=%s
        ORDER BY r.weekday, r.start_time, r.end_time, r.shift_id''', (policy_id,))


def insert_version(conn, effective_from, actor):
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO sirasa.routine_service_policies (effective_from, created_by)
            VALUES (%s,%s) RETURNING id''', (effective_from, actor))
        return int(cur.fetchone()[0])


def insert_selection(conn, policy_id, row):
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO sirasa.routine_service_policy_shifts
            (policy_id, weekday, shift_id, start_time, end_time) VALUES (%s,%s,%s,%s::time,%s::time)''',
            (policy_id, row.weekday, row.shift_id, shift_clock_sql(row.start), shift_clock_sql(row.end, end=True)))


def seal(conn, policy_id):
    with conn.cursor() as cur:
        cur.execute('''UPDATE sirasa.routine_service_policies SET sealed_at=clock_timestamp()
            WHERE id=%s AND sealed_at IS NULL RETURNING id''', (policy_id,))
        if cur.fetchone() is None:
            raise ValueError('Versi berubah; pengaturan tidak disimpan.')
