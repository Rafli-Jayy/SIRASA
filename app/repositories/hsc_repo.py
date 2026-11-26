"""HSC repository. All writes run in one service-owned transaction."""
import json


def snapshot(conn, day):
    return conn.execute('SELECT sirasa.hsc_snapshot_rev006(%s)', (day,)).fetchone()[0]


def now(conn):
    return conn.execute('SELECT clock_timestamp()').fetchone()[0]


def account(conn, user_id, *, lock=False):
    return conn.execute('SELECT role,is_active,password_hash FROM sirasa.users WHERE id=%s'+(' FOR UPDATE' if lock else ''), (user_id,)).fetchone()


def lock(conn):
    conn.execute("SET LOCAL lock_timeout='3s'")
    conn.execute('SELECT sirasa.capacity_lock_rev006()')
    # NOWAIT rather than deadlock with a client that acquired a row lock first.
    conn.execute('''LOCK TABLE sirasa.shifts,sirasa.users,sirasa.counters,sirasa.clinics,sirasa.rooms,
      sirasa.doctor_clinic_eligibility,sirasa.staff_unavailability,sirasa.scheduling_periods,
      sirasa.daily_shifts,sirasa.duty_assignments,sirasa.operational_day_overrides,
      sirasa.operational_weekly_demands,sirasa.operational_holidays,sirasa.attendances,
      sirasa.clinic_sessions,sirasa.tickets,sirasa.ticket_capacity_reservations,sirasa.visits,
      sirasa.queue_entries,sirasa.queue_controls,sirasa.call_events,sirasa.tts_events,
      sirasa.counter_services,sirasa.examinations,sirasa.operational_checkout_countdowns
      IN SHARE ROW EXCLUSIVE MODE NOWAIT''')


def begin(conn, actor, action, day, target, reason, before):
    conn.execute('''INSERT INTO sirasa.hsc_action_log(actor_user_id,action,service_date,target_id,reason,before_data)
      VALUES(%s,%s,%s,%s,%s,%s::jsonb)''',(actor,action,day,target,reason,before))


def finish(conn, day):
    # Force deferred holiday guards while the exact transaction scope is active.
    conn.execute('SET CONSTRAINTS sirasa.check_holiday_completion_rev006, sirasa.check_holiday_replan_completion_rev006 IMMEDIATE')
    after=json.dumps(snapshot(conn,day),sort_keys=True,separators=(',',':'))
    row=conn.execute('''UPDATE sirasa.hsc_action_log SET after_data=%s::jsonb,completed_at=clock_timestamp()
       WHERE transaction_id=pg_current_xact_id()::text AND completed_at IS NULL RETURNING transaction_id::text''',(after,)).fetchone()
    if not row:raise ValueError('Audit HSC tidak lengkap.')
    conn.execute('SET CONSTRAINTS sirasa.check_hsc_complete_rev006 IMMEDIATE')
    conn.execute("SELECT pg_notify('sirasa_ui_v1','ADMIN')")
    return row[0]


def shift(conn, day, target, start, end):
    row=conn.execute('''UPDATE sirasa.daily_shifts SET start_time=%s::time,end_time=%s::time
      WHERE id=%s AND work_date=%s AND status='TERBUKA' RETURNING id''',(start,end,target,day)).fetchone()
    if row!=(target,):raise ValueError('Shift berubah atau tidak ditemukan.')


def reset(conn, day, full, actor):
    conn.execute('SELECT sirasa.hsc_reset_rev006(%s,%s,%s)',(day,full,actor))


def history(conn):
    return conn.execute('''SELECT transaction_id::text,service_date,action,actor_user_id,target_id,reason,completed_at
       FROM sirasa.hsc_action_log WHERE completed_at IS NOT NULL ORDER BY completed_at DESC LIMIT 20''').fetchall()
