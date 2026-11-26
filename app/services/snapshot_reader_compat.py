"""Permit a changed stored window only with the time-edit deployment gate.

No schema changes. This checks the local client and DB, not other clients.
"""
from ..repositories import shift_time_edit_repo as edit_repo


def matches_master(shift, master):
    return master is not None and (shift.start, shift.end) == (
        master['start_time'], master['end_time'])


def verified_snapshot(conn, shift, master):
    if master is None or shift.daily_id is None:
        return False
    if not edit_repo.source_ready() or not edit_repo.database_ready(conn):
        return False
    with conn.cursor() as cur:
        cur.execute('''SELECT daily_shift_id, start_time, end_time, daily_status, is_active
            FROM sirasa.effective_shift_window_004b3(%s,%s)''', (shift.day, shift.shift_id))
        rows = cur.fetchall()
    return rows == [(shift.daily_id, shift.start, shift.end, shift.status, True)]
