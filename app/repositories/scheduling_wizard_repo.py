"""Wizard 001: use existing configuration lock order; protect new metadata too."""
from .scheduling_management_repo import lock_configuration
from .scheduling_inputs_repo import _rows, _shift_rows


def lock_wizard(conn):
    lock_configuration(conn)
    with conn.cursor() as cur:
        cur.execute('LOCK TABLE sirasa.doctor_clinic_eligibility, sirasa.scheduling_periods, sirasa.daily_shifts IN SHARE MODE')


def metadata(conn, begin, day):
    periods = _rows(conn, '''SELECT id, status FROM sirasa.scheduling_periods
        WHERE week_start=%s ORDER BY id''', (begin,))
    daily = _shift_rows(conn, '''SELECT id, period_id, shift_id, shift_index, start_time, end_time::text AS end_time, status
        FROM sirasa.daily_shifts WHERE work_date=%s ORDER BY id''', (day,))
    return periods, daily
