"""Permit a changed stored window only with the time-edit deployment gate.

No schema changes. This checks the local client and DB, not other clients.
"""
from ..repositories import shift_time_edit_repo as edit_repo
from .scheduling_rules import parse_shift_clock


def matches_master(shift, master):
    return master is not None and (shift.start, shift.end) == (
        master['start_time'], master['end_time'])


def verified_snapshot(conn, shift, master):
    if master is None or shift.daily_id is None:
        return False
    if not edit_repo.source_ready() or not edit_repo.database_ready(conn):
        return False
    with conn.cursor() as cur:
        cur.execute('''SELECT daily_shift_id, start_time, end_time::text AS end_time, daily_status, is_active
            FROM sirasa.effective_shift_window_004b3(%s,%s)''', (shift.day, shift.shift_id))
        rows = cur.fetchall()
    if len(rows) != 1:
        return False
    daily_id, start, end_text, status, active = rows[0]
    return (daily_id, start, parse_shift_clock(end_text, end=True), status, active) == (
        shift.daily_id, shift.start, shift.end, shift.status, True)
