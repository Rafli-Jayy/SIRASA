"""Read-only supplemental snapshot for ROUTINE-003; no persistence."""
from .scheduling_inputs_repo import _rows


def rooms(conn):
    return _rows(conn, '''SELECT r.id, r.clinic_id FROM sirasa.rooms r
        JOIN sirasa.clinics c ON c.id=r.clinic_id
        WHERE r.is_active AND c.is_active ORDER BY r.id''')


def staff_names(conn):
    return {r['id']: r['full_name'] for r in _rows(conn, '''SELECT id,full_name
        FROM sirasa.users WHERE is_active AND role IN ('LOKET','POLI','DOKTER')''')}


def protected_dates(conn, begin, end):
    """Any old assignment (including history), daily shift, session or override.

    Conservative transition: never infer that a previously managed day is empty.
    Published periods are protected in full, including days without shifts.
    """
    rows = _rows(conn, '''SELECT work_date AS day, 'Penugasan lama' AS reason
        FROM sirasa.duty_assignments WHERE work_date BETWEEN %s AND %s
        UNION SELECT work_date, 'Shift harian sudah tercatat'
        FROM sirasa.daily_shifts WHERE work_date BETWEEN %s AND %s
        UNION SELECT service_date, 'Pengecualian fasilitas sudah tercatat'
        FROM sirasa.operational_day_overrides WHERE service_date BETWEEN %s AND %s
        UNION SELECT service_date, 'Sesi Poli sudah tercatat'
        FROM sirasa.clinic_sessions WHERE service_date BETWEEN %s AND %s
        UNION SELECT days.day::date, 'Periode sudah terbit'
        FROM sirasa.scheduling_periods p
        CROSS JOIN LATERAL generate_series(p.week_start::timestamp,p.week_end::timestamp,interval '1 day') AS days(day)
        WHERE p.status='PUBLISHED' AND days.day::date BETWEEN %s AND %s
        UNION SELECT service_date, 'Hari libur resmi'
        FROM sirasa.operational_holidays WHERE service_date BETWEEN %s AND %s AND cancelled_at IS NULL
        ORDER BY 1,2''', (begin,end)*6)
    result = {}
    for r in rows:
        result.setdefault(r['day'], []).append(r['reason'])
    return {day:tuple(reasons) for day,reasons in result.items()}
