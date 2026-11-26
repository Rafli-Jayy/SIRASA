"""Prevent date-level rollover while a shift anchored on that date can continue.

Requires daily_shifts (01G2A). Missing schema is a hard error, not permission
 to close a date. No mutations are performed here.
"""

# Use the same database-local clock as the current rollover implementation.
# Snapshot rows are authoritative, including closed rows (no fallback for them).
# Legacy assignments with no snapshot use the master interval conservatively.
_PROTECTED = """
WITH windows AS (
    SELECT ds.work_date, ds.start_time, ds.end_time
      FROM sirasa.daily_shifts ds
     WHERE ds.status='TERBUKA' AND ds.work_date = ANY(%s::date[])
    UNION ALL
    SELECT da.work_date, sh.start_time, sh.end_time
      FROM sirasa.duty_assignments da
      JOIN sirasa.shifts sh ON sh.id=da.shift_id
      LEFT JOIN sirasa.daily_shifts ds
        ON ds.work_date=da.work_date AND ds.shift_id=da.shift_id
     WHERE da.status='TERJADWAL' AND ds.id IS NULL
       AND da.work_date = ANY(%s::date[])
)
SELECT DISTINCT work_date FROM windows
 WHERE work_date + end_time +
       CASE WHEN end_time <= start_time THEN INTERVAL '1 day'
            ELSE INTERVAL '0 days' END
       > (statement_timestamp() AT TIME ZONE 'Asia/Jakarta')
 ORDER BY work_date
"""


def protected_dates(conn, days):
    days = list(dict.fromkeys(days))
    if not days:
        return set()
    with conn.cursor() as cur:
        cur.execute(_PROTECTED, (days, days))
        return {row[0] for row in cur.fetchall()}


def lock_schedule(conn):
    """Block concurrent schedule changes for the duration of a rollover write.

    NOWAIT preserves the existing fail-closed behavior on concurrent writes.
    SHARE conflicts with row-exclusive DML but allows ordinary readers.
    """
    with conn.cursor() as cur:
        cur.execute("""LOCK TABLE sirasa.shifts, sirasa.daily_shifts,
            sirasa.duty_assignments IN SHARE MODE NOWAIT""")
