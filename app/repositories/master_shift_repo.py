"""Master editing, without modifying any referenced template."""
from .scheduling_inputs_repo import _rows, _shift_rows
from ..services.scheduling_rules import shift_clock_sql

REFERENCES = (
    ('weekly_schedules', 'Jadwal mingguan lama'),
    ('duty_assignments', 'Penugasan petugas'),
    ('clinic_sessions', 'Sesi Poli'),
    ('operational_weekly_demands', 'Kebutuhan mingguan'),
    ('operational_day_overrides', 'Kebutuhan harian'),
    ('daily_shifts', 'Shift harian'),
    ('routine_service_policy_shifts', 'Pengaturan mingguan'),
)


def usage(conn, shift_id):
    # Fail closed for schema changes. Every expected reference must exist,
    # and any additional direct FK requires audit before allowing writes.
    rows = _rows(conn, '''SELECT ns.nspname AS schema_name, c.relname AS table_name,
           a.attname AS column_name, b.attname AS target_column,
           cardinality(f.conkey) AS key_size
        FROM pg_catalog.pg_constraint f
        JOIN pg_catalog.pg_class c ON c.oid=f.conrelid
        JOIN pg_catalog.pg_namespace ns ON ns.oid=c.relnamespace
        JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid AND a.attnum=f.conkey[1]
        JOIN pg_catalog.pg_attribute b ON b.attrelid=f.confrelid AND b.attnum=f.confkey[1]
        WHERE f.contype='f' AND f.confrelid='sirasa.shifts'::regclass''')
    expected = {('sirasa', table, 'shift_id', 'id', 1) for table, _ in REFERENCES}
    actual = {(r['schema_name'], r['table_name'], r['column_name'], r['target_column'], r['key_size']) for r in rows}
    if actual != expected:
        raise ValueError('Struktur penggunaan master shift berbeda. Periksa schema sebelum mengubah master.')
    # Table identifiers are fixed in code; values are always parameterized.
    with conn.cursor() as cur:
        result = []
        for table, label in REFERENCES:
            cur.execute(f'SELECT count(*) FROM sirasa.{table} WHERE shift_id=%s', (shift_id,))
            result.append((label, int(cur.fetchone()[0])))
        return tuple(result)


def lock_shift(conn, shift_id):
    rows = _shift_rows(conn, '''SELECT id,name,start_time,end_time::text AS end_time,is_active
        FROM sirasa.shifts WHERE id=%s FOR UPDATE''', (shift_id,))
    return rows[0] if rows else None


def update(conn, shift_id, name, start, end, active):
    with conn.cursor() as cur:
        cur.execute('''UPDATE sirasa.shifts SET name=%s,start_time=%s::time,end_time=%s::time,is_active=%s
            WHERE id=%s RETURNING id''', (name,shift_clock_sql(start),shift_clock_sql(end,end=True),active,shift_id))
        if cur.fetchone() is None:
            raise ValueError('Master shift tidak ditemukan.')
