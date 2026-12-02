"""Daily time edit: verify deployment, lock and update one stored row only."""
from pathlib import Path
from .shift_closure_repo import lock
from ..services.scheduling_rules import shift_clock_sql

# Minimum source checks, not proof that every running client was upgraded.
READERS = {'loket_repo': 2, 'poli_repo': 1, 'checkout_repo': 1,
           'admin_monitor_repo': 3, 'admin_repo': 1, 'staff_replacement_repo': 1,
           'staff_emergency_impact_repo': 1, 'schedule_calendar_repo': 1,
           'scheduling_generator_repo': 1, 'staff_availability_repo': 1}


def source_ready():
    for name, count in READERS.items():
        path = Path(__file__).with_name(name + '.py')
        if not path.is_file() or path.read_text(encoding='utf-8').count('JOIN LATERAL sirasa.effective_shift_window_004b3(') < count:
            return False
    return True


def database_ready(conn):
    """REV006: verify the active four-argument issuance chain, not the retired stub.

    Catalog checks remain a fail-closed compatibility heuristic, not proof
    that other clients or database transactions have been tested.
    """
    with conn.cursor() as cur:
        cur.execute("""SELECT to_regprocedure('sirasa.effective_shift_window_004b3(date,bigint)') IS NOT NULL
            AND COALESCE(obj_description(to_regprocedure('sirasa.guard_daily_shift_01g2a()'), 'pg_proc'), '') = 'SIRASA daily time edit 001'
            AND EXISTS (SELECT 1 FROM pg_proc WHERE oid=to_regprocedure('sirasa.available_clinic_slots(bigint)')
                AND position('sirasa.capacity_quote_rev006(' IN prosrc)>0)
            AND EXISTS (SELECT 1 FROM pg_proc WHERE oid=to_regprocedure('sirasa.issue_counter_ticket(character varying,bigint,bigint,bigint)')
                AND position('sirasa.capacity_loket_context_rev006(' IN prosrc)>0
                AND position('sirasa.capacity_quote_rev006(' IN prosrc)>0)
            AND EXISTS (SELECT 1 FROM pg_proc WHERE oid=to_regprocedure('sirasa.capacity_loket_context_rev006(bigint,bigint)')
                AND position('sirasa.effective_shift_window_004b3(' IN prosrc)>0)
            AND EXISTS (SELECT 1 FROM pg_proc WHERE oid=to_regprocedure('sirasa.capacity_quote_rev006(date,bigint,bigint,bigint,timestamp with time zone)')
                AND position('sirasa.effective_shift_window_004b3(' IN prosrc)>0)""")
        return bool(cur.fetchone()[0])


def date_has_tickets(conn, day):
    with conn.cursor() as cur:
        cur.execute('SELECT EXISTS (SELECT 1 FROM sirasa.tickets WHERE service_date=%s)', (day,))
        return bool(cur.fetchone()[0])


def update_time(conn, impact):
    with conn.cursor() as cur:
        cur.execute('''UPDATE sirasa.daily_shifts SET start_time=%s::time,end_time=%s::time
            WHERE id=%s AND work_date=%s AND shift_id=%s AND status='TERBUKA'
            AND start_time=%s::time AND end_time=%s::time AND shift_index IS NOT DISTINCT FROM %s
            RETURNING id''', (shift_clock_sql(impact.new.start_time), shift_clock_sql(impact.new.end_time, end=True), impact.daily_id,
            impact.day, impact.shift_id, shift_clock_sql(impact.old.start_time), shift_clock_sql(impact.old.end_time, end=True), impact.index))
        if cur.fetchone() is None:
            raise ValueError('Jam atau identitas shift berubah. Periksa ulang.')
