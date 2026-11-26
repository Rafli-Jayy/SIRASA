"""Read immutable holiday detail and write only inside a locked service transaction."""
from .scheduling_inputs_repo import _rows
from ..db import PsycopgError


def context(conn, day):
    rows = _rows(conn, '''SELECT h.id,h.service_date,h.reason,h.created_at,h.declaration_deadline,
       r.snapshot,r.supported FROM sirasa.operational_holidays h
       JOIN sirasa.operational_holiday_replan_details r ON r.holiday_id=h.id
       WHERE h.service_date=%s AND h.cancelled_at IS NULL''', (day,))
    if len(rows) != 1:
        raise ValueError('Detail hari libur aktif tidak ditemukan atau ganda.')
    return rows[0]


def validate(conn, holiday_id, *, final=False):
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT sirasa.validate_holiday_replan_rev006(%s,%s)', (holiday_id, final))
    except PsycopgError as exc:
        if getattr(exc,'sqlstate',None)=='23514':
            raise ValueError(exc.diag.message_primary or 'Replan ditolak.') from exc
        raise


def candidates(conn, holiday_id):
    return _rows(conn, '''SELECT override_id,user_id,full_name,load_seconds,facility_name
        FROM sirasa.holiday_replan_candidates_rev006(%s) ORDER BY override_id,user_id''', (holiday_id,))


def reopen(conn, day, daily_id):
    with conn.cursor() as cur:
        cur.execute('''UPDATE sirasa.daily_shifts SET status='TERBUKA'
            WHERE id=%s AND work_date=%s AND status='DITUTUP' RETURNING id''', (daily_id,day))
        if cur.fetchone() != (daily_id,):
            raise ValueError('Shift berubah. Periksa ulang.')


def restore_need(conn, day, override_id, needed, note, holiday_reason):
    with conn.cursor() as cur:
        cur.execute('''UPDATE sirasa.operational_day_overrides SET needed=%s,change_note=%s
            WHERE id=%s AND service_date=%s AND needed=0 AND change_note=%s RETURNING id''',
            (needed,note,override_id,day,holiday_reason))
        if cur.fetchone() != (override_id,):
            raise ValueError('Kebutuhan berubah. Periksa ulang.')


def complete(conn, holiday_id):
    validate(conn, holiday_id, final=True)
    # The deferred database guard also runs on actual commit.
