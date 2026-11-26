"""Parameterized record queries; transaction and role gates belong to services."""
from .clinical_repo import one, write
from .scheduling_inputs_repo import _rows
from ..services.exam_fields import STEPS, RecordError


def load(conn,eid,*,locked=False):
    return one(conn,'SELECT * FROM sirasa.examination_records WHERE examination_id=%s'+(' FOR UPDATE' if locked else ''),(eid,))


def save(conn,eid,version,step,values,complete,resume):
    columns=tuple(k for k,_,_ in STEPS[step-1][1])
    if set(values)!=set(columns):raise RecordError('Field tidak sesuai tahap.')
    # Only static identifiers from STEPS; all user values are parameters.
    assignments=', '.join(k+'=%s' for k in columns)
    bit=1<<(step-1)
    return write(conn,'UPDATE sirasa.examination_records SET '+assignments+''',
      saved_mask=(saved_mask & ~%s) | %s, resume_step=%s,
      revision=revision+1, updated_at=clock_timestamp()
      WHERE examination_id=%s AND revision=%s AND finalized_at IS NULL RETURNING revision''',
      (*[values[k] for k in columns],bit,bit if complete else 0,resume,eid,version))


def finalize(conn,eid,version):
    return write(conn,'''UPDATE sirasa.examination_records SET finalized_at=clock_timestamp(),
      updated_at=clock_timestamp(),revision=revision+1,resume_step=6
      WHERE examination_id=%s AND revision=%s AND finalized_at IS NULL RETURNING examination_id''',(eid,version))


_HISTORY='''SELECT e.id AS examination_id,e.started_at,e.ended_at,u.full_name AS doctor_name,
 p.full_name AS patient_name,t.daily_number,r.*
 FROM sirasa.examinations e JOIN sirasa.visits v ON v.id=e.visit_id
 JOIN sirasa.patients p ON p.id=v.patient_id JOIN sirasa.tickets t ON t.id=v.ticket_id
 JOIN sirasa.attendances a ON a.id=e.doctor_attendance_id JOIN sirasa.duty_assignments d ON d.id=a.assignment_id
 JOIN sirasa.users u ON u.id=d.user_id
 LEFT JOIN sirasa.examination_records r ON r.examination_id=e.id
 WHERE e.ended_at IS NOT NULL AND (r.finalized_at IS NOT NULL OR r.examination_id IS NULL)'''
# Avoid duplicate examination_id key from r.* for legacy rows.
_HISTORY=_HISTORY.replace('e.id AS examination_id','e.id AS history_id')


def patient_history(conn,visit_id):
    return _rows(conn,_HISTORY+' AND v.patient_id=(SELECT patient_id FROM sirasa.visits WHERE id=%s) ORDER BY e.ended_at DESC,e.id DESC LIMIT 20',(visit_id,))


def own_history(conn,uid):
    return _rows(conn,_HISTORY+' AND d.user_id=%s ORDER BY e.ended_at DESC,e.id DESC LIMIT 20',(uid,))


def dashboard_metrics(conn,d,patients):
    """Read-only statistics per validated doctor attendance; no patient notes exposed."""
    if d['role']!='DOKTER':raise ValueError('Statistik hanya untuk penugasan Dokter.')
    aid=d['attendance_id']
    if aid is None:return dict(completed=None,average_seconds=None,progress=None)
    stats=one(conn,"""SELECT count(*) AS completed,
      avg(extract(epoch FROM (ended_at-started_at))) AS average_seconds
      FROM sirasa.examinations WHERE doctor_attendance_id=%s
      AND ended_at IS NOT NULL AND outcome='SELESAI'""",(aid,))
    result=dict(completed=stats['completed'],average_seconds=stats['average_seconds'],progress=None)
    if len(patients)==1:
        p=patients[0]
        if p.get('examination_id') is not None and p.get('examiner_id')==aid:
            result['progress']=one(conn,"""SELECT r.resume_step,r.saved_mask
              FROM sirasa.examination_records r JOIN sirasa.examinations e ON e.id=r.examination_id
              WHERE e.id=%s AND e.doctor_attendance_id=%s AND e.ended_at IS NULL
              AND r.finalized_at IS NULL""",(p['examination_id'],aid))
    return result
