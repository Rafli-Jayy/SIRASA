"""Poli/Dokter: query dan mutasi terparameterisasi; transaksi milik service."""
from .scheduling_inputs_repo import _rows
from . import poli_repo as poli
from . import loket_repo as loket


def one(conn, sql, params=()):
    rows = _rows(conn, sql, params)
    return rows[0] if rows else None


def write(conn, sql, params=()):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        row = cur.fetchone()
        if row is None:
            raise ValueError('Data berubah. Segarkan halaman.')
        return row[0]


def lock(conn):
    with conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='3s'")
    loket.capacity_lock(conn)


def account(conn, uid):
    return poli.account_status(conn, uid)


_DUTIES = '''SELECT d.id AS assignment_id,d.work_date,d.shift_id,d.duty_type AS role,d.room_id,
 coalesce(d.clinic_id,r.clinic_id) AS clinic_id,c.name AS clinic_name,r.name AS room_name,
 w.name AS shift_name,w.starts_at,w.ends_at,w.is_active,w.daily_status,
 a.id AS attendance_id,a.checked_out_at,a.checked_in_at,a.availability AS raw,
 sirasa.clinical_availability_rev006(a.id,a.availability,d.duty_type,statement_timestamp()) AS availability,
 EXISTS(SELECT 1 FROM sirasa.staff_readiness_history h WHERE h.attendance_id=a.id AND h.event_kind='REST') AS rest_used,
 (SELECT h.rest_until FROM sirasa.staff_readiness_history h WHERE h.attendance_id=a.id AND h.event_kind IN ('STATE','REST') ORDER BY h.event_no DESC LIMIT 1) AS rest_until,
 statement_timestamp() AS now,
 sirasa.operational_clear_rev006(d.id,statement_timestamp()) AS operational_clear,
 sirasa.operational_pending_rev006(a.id) AS pending,
 (SELECT seconds_left FROM sirasa.operational_status_rev006(a.id)) AS checkout_seconds,
 NOT EXISTS(SELECT 1 FROM sirasa.staff_unavailability x WHERE x.staff_user_id=d.user_id AND x.revoked_at IS NULL
    AND x.starts_at <= (statement_timestamp() AT TIME ZONE 'Asia/Jakarta') AND x.ends_at > (statement_timestamp() AT TIME ZONE 'Asia/Jakarta')) AS available,
 (d.duty_type='POLI' OR EXISTS(SELECT 1 FROM sirasa.doctor_clinic_eligibility e WHERE e.doctor_user_id=d.user_id AND e.clinic_id=c.id AND e.is_active)) AS qualified,
 c.is_active AND (d.duty_type='POLI' OR coalesce(r.is_active,false)) AS location_active
 FROM sirasa.duty_assignments d JOIN sirasa.users u ON u.id=d.user_id AND u.is_active AND u.role=d.duty_type
 LEFT JOIN sirasa.rooms r ON r.id=d.room_id JOIN sirasa.clinics c ON c.id=coalesce(d.clinic_id,r.clinic_id)
 CROSS JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date,d.shift_id) w
 LEFT JOIN sirasa.attendances a ON a.assignment_id=d.id
 WHERE d.user_id=%s AND d.duty_type=%s AND d.status='TERJADWAL'
 AND (d.work_date=(statement_timestamp() AT TIME ZONE 'Asia/Jakarta')::date
 OR (statement_timestamp()>=w.starts_at-interval '15 minutes' AND statement_timestamp()<w.starts_at)
 OR (a.id IS NOT NULL AND a.checked_out_at IS NULL))'''


def duties(conn, uid, role):
    return _rows(conn, _DUTIES+' ORDER BY d.work_date,w.starts_at,d.id', (uid,role))


def duty(conn, uid, role, assignment_id, *, locked=False):
    sql = _DUTIES+' AND d.id=%s'+(' FOR UPDATE OF d' if locked else '')
    row=one(conn,sql,(uid,role,assignment_id))
    if row and locked:
        # Re-read after locks; never trust a stale clock or attendance snapshot.
        if row['attendance_id'] is not None:
            with conn.cursor() as cur:
                cur.execute('SELECT id FROM sirasa.attendances WHERE id=%s FOR UPDATE',(row['attendance_id'],))
                if cur.fetchone() is None: raise ValueError('Kehadiran berubah.')
        row=one(conn,_DUTIES+' AND d.id=%s',(uid,role,assignment_id))
    return row


def insert_checkin(conn, assignment, role):
    return write(conn,'''INSERT INTO sirasa.attendances(assignment_id,availability,checked_in_at)
      VALUES (%s,%s,clock_timestamp()) RETURNING id''',(assignment,'BELUM_SIAP' if role=='DOKTER' else 'AKTIF'))


def set_availability(conn, aid, status):
    return write(conn,'''UPDATE sirasa.attendances SET availability=%s WHERE id=%s AND checked_out_at IS NULL RETURNING id''',(status,aid))


def event(conn, aid, kind, queue_id=None):
    with conn.cursor() as cur:
        cur.execute('SELECT sirasa.record_readiness_rev006(%s,%s,%s)',(aid,kind,queue_id))


def audit(conn,uid,action,entity,ident,reason):
    poli.log_action(conn,uid,action,entity,ident,reason)
    # Existing POLI notification wakes all workspace listeners, including Dokter.


def ready_doctors(conn, d, *, locked=False):
    sql='''SELECT a.id AS attendance_id,r.id AS room_id,r.name AS room_name,u.full_name AS doctor_name,a.checked_out_at,
      a.availability AS raw,
      sirasa.clinical_availability_rev006(a.id,a.availability,d.duty_type,statement_timestamp()) AS availability,
      sirasa.clinical_ready_since_rev006(a.id,a.availability,a.checked_in_at,statement_timestamp()) AS ready_since,
      EXISTS(SELECT 1 FROM sirasa.queue_entries q WHERE q.stage='POLI' AND q.claimed_room_id=r.id AND q.status IN ('DIPANGGIL','DILAYANI')) AS claimed,
      EXISTS(SELECT 1 FROM sirasa.examinations e WHERE e.room_id=r.id AND e.ended_at IS NULL) AS examining,
      (a.id IS NOT NULL AND a.checked_out_at IS NULL AND w.is_active AND w.daily_status IS DISTINCT FROM 'DITUTUP' AND w.starts_at<=statement_timestamp() AND (statement_timestamp()<w.ends_at OR sirasa.operational_pending_rev006(a.id)>0)
       AND sirasa.operational_clear_rev006(d.id,statement_timestamp())
       AND a.checked_in_at<=statement_timestamp() AND NOT EXISTS(SELECT 1 FROM sirasa.staff_unavailability x WHERE x.staff_user_id=d.user_id AND x.revoked_at IS NULL AND x.starts_at <= (statement_timestamp() AT TIME ZONE 'Asia/Jakarta') AND x.ends_at > (statement_timestamp() AT TIME ZONE 'Asia/Jakarta'))) AS allowed
      FROM sirasa.duty_assignments d JOIN sirasa.rooms r ON r.id=d.room_id AND r.is_active
      JOIN sirasa.users u ON u.id=d.user_id AND u.role='DOKTER' AND u.is_active
      {attendance_join} sirasa.attendances a ON a.assignment_id=d.id
      JOIN sirasa.doctor_clinic_eligibility e ON e.doctor_user_id=d.user_id AND e.clinic_id=r.clinic_id AND e.is_active
      CROSS JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date,d.shift_id) w
      WHERE d.duty_type='DOKTER' AND d.status='TERJADWAL' AND d.work_date=%s AND d.shift_id=%s AND r.clinic_id=%s
      {attendance_filter} ORDER BY ready_since NULLS LAST,a.id NULLS LAST,r.id'''
    sql=sql.format(attendance_join='JOIN' if locked else 'LEFT JOIN',attendance_filter='AND a.checked_out_at IS NULL' if locked else '')
    return _rows(conn,sql+(' FOR UPDATE OF d,a' if locked else ''),(d['work_date'],d['shift_id'],d['clinic_id']))


def queue_control(conn, clinic):
    return poli.queue_control_for_update(conn,clinic)


_PATIENTS='''SELECT q.id AS queue_id,q.ticket_id,q.status,q.call_cycles,q.queue_order,q.claimed_room_id AS room_id,
 t.daily_number,t.category,v.id AS visit_id,v.status AS visit_status,p.full_name,p.simulated_nik,
 r.name AS room_name,ce.called_at,ce.id AS call_id,
 EXISTS(SELECT 1 FROM sirasa.staff_readiness_history h WHERE h.event_kind='ACCEPT' AND h.queue_entry_id=q.id AND h.attendance_id=%s) AS accepted,
 e.id AS examination_id,e.doctor_attendance_id AS examiner_id,e.started_at
 FROM sirasa.queue_entries q JOIN sirasa.tickets t ON t.id=q.ticket_id AND t.final_status='AKTIF'
 JOIN sirasa.visits v ON v.ticket_id=t.id AND v.ended_at IS NULL JOIN sirasa.clinic_sessions s ON s.id=v.clinic_session_id
 JOIN sirasa.patients p ON p.id=v.patient_id LEFT JOIN sirasa.rooms r ON r.id=q.claimed_room_id
 LEFT JOIN LATERAL (SELECT id,called_at FROM sirasa.call_events WHERE queue_entry_id=q.id ORDER BY cycle_number DESC,attempt_number DESC LIMIT 1) ce ON true
 LEFT JOIN sirasa.examinations e ON e.visit_id=v.id AND e.ended_at IS NULL
 WHERE q.stage='POLI' AND s.service_date=%s AND s.shift_id=%s AND s.clinic_id=%s AND q.status IN ('MENUNGGU','DITANGGUHKAN','DIPANGGIL','DILAYANI')'''


def patients(conn,d,*,locked=False,queue_id=None):
    sql=_PATIENTS;params=[d['attendance_id'],d['work_date'],d['shift_id'],d['clinic_id']]
    if d['role']=='DOKTER':sql+=' AND q.claimed_room_id=%s';params.append(d['room_id'])
    if queue_id is not None:sql+=' AND q.id=%s';params.append(queue_id)
    sql+=' ORDER BY q.queue_order,q.id'
    if locked:sql+=' FOR UPDATE OF q,v,t'
    return _rows(conn,sql,tuple(params))


def recent_categories(conn,d):
    return [r['category'] for r in _rows(conn,'''SELECT t.category FROM sirasa.call_events c JOIN sirasa.queue_entries q ON q.id=c.queue_entry_id AND q.stage='POLI'
      JOIN sirasa.tickets t ON t.id=q.ticket_id JOIN sirasa.visits v ON v.ticket_id=t.id JOIN sirasa.clinic_sessions s ON s.id=v.clinic_session_id
      WHERE c.attempt_number=1 AND s.service_date=%s AND s.shift_id=%s AND s.clinic_id=%s ORDER BY c.called_at DESC,c.id DESC LIMIT 2''',(d['work_date'],d['shift_id'],d['clinic_id']))]


def create_call(conn,row,doctor,d):
    if row['status']=='DITANGGUHKAN':
        write(conn,"UPDATE sirasa.queue_entries SET status='MENUNGGU' WHERE id=%s AND status='DITANGGUHKAN' RETURNING id",(row['queue_id'],))
    return poli.create_call(conn,row,doctor['room_id'],d['attendance_id'])


def arrive(conn,qid):
    poli.mark_arrived(conn,qid)


def miss(conn,row,final):
    poli.update_missed(conn,row,'TIDAK_HADIR' if final else 'DITANGGUHKAN',None)


def start_exam(conn,d,row):
    ident=write(conn,'''INSERT INTO sirasa.examinations(visit_id,room_id,doctor_attendance_id,started_at)
       VALUES (%s,%s,%s,clock_timestamp()) RETURNING id''',(row['visit_id'],d['room_id'],d['attendance_id']))
    write(conn,"UPDATE sirasa.visits SET status='SEDANG_DIPERIKSA' WHERE id=%s AND status='DIPANGGIL_POLI' RETURNING id",(row['visit_id'],))
    return ident


def finish_exam(conn,d,row):
    ident=write(conn,"UPDATE sirasa.examinations SET outcome='SELESAI',ended_at=clock_timestamp() WHERE id=%s AND doctor_attendance_id=%s AND ended_at IS NULL RETURNING id",(row['examination_id'],d['attendance_id']))
    write(conn,"UPDATE sirasa.queue_entries SET status='SELESAI',closed_at=clock_timestamp(),claimed_room_id=NULL WHERE id=%s AND status='DILAYANI' RETURNING id",(row['queue_id'],))
    write(conn,"UPDATE sirasa.visits SET status='SELESAI',ended_at=clock_timestamp() WHERE id=%s AND status='SEDANG_DIPERIKSA' RETURNING id",(row['visit_id'],))
    write(conn,"UPDATE sirasa.tickets SET final_status='SELESAI',closed_at=clock_timestamp() WHERE id=%s AND final_status='AKTIF' RETURNING id",(row['ticket_id'],))
    return ident


def checkout(conn,aid):
    return write(conn,'UPDATE sirasa.attendances SET checked_out_at=clock_timestamp() WHERE id=%s AND checked_out_at IS NULL RETURNING id',(aid,))


def ongoing_poli(conn,d):
    from .checkout_repo import ongoing_poli as check
    return check(conn,d,d['attendance_id'])


def public_calls(conn,d):
    return poli.public_calls(conn,d['clinic_id'],d['shift_id'],d['work_date'])
