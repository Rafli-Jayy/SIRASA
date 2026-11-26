"""Doctor-only examination draft and history. Never trust UI ownership or revision."""
from . import clinical_service as s
from .exam_fields import validate_step,validate_final,RecordError
from ..repositories import exam_record_repo as records


def context(conn,session,ident,qid,cycle,*,locked=False):
    s._role(session,'DOKTER')
    d=s._duty(conn,session,ident,locked=locked)
    if d['attendance_id'] is None or d['checked_out_at'] is not None:raise s.ClinicalError('Kehadiran tidak aktif.')
    row=s._patient(conn,d,qid,cycle,'DILAYANI') if locked else next((p for p in s.repo.patients(conn,d,queue_id=s._id(qid)) if p['queue_id']==qid and p['call_cycles']==cycle and p['status']=='DILAYANI'),None)
    if not row or not row['accepted']:raise s.ClinicalError('Pasien belum diterima atau konteks berubah.')
    if row['examination_id'] is not None:
        if row['examiner_id']!=d['attendance_id'] or row['visit_status']!='SEDANG_DIPERIKSA':raise s.ClinicalError('Bukan pemeriksaan aktif Dokter ini.')
    elif row['visit_status']!='DIPANGGIL_POLI':raise s.ClinicalError('Konteks pasien berubah.')
    return d,row


def load(session,ident,qid,cycle,*,history=False):
    s._role(session,'DOKTER')
    with s.open_connection(s.load_settings()) as conn:
        s.begin_read_only(conn);d,row=context(conn,session,ident,qid,cycle)
        eid=row['examination_id'];record=records.load(conn,eid) if eid is not None else None
        if eid is not None and (record is None or record['finalized_at'] is not None):raise RecordError('Draft pemeriksaan tidak tersedia. Hubungi Admin.')
        return dict(duty=d,patient=row,record=record,history=records.patient_history(conn,row['visit_id']) if history else [])


def save(session,ident,qid,cycle,eid,version,step,values,*,complete=True,resume=None):
    s._role(session,'DOKTER')
    s._id(eid)
    if type(version) is not int or version<0 or type(complete) is not bool:raise RecordError('Versi draft tidak valid.')
    cleaned=validate_step(step,values,complete=complete)
    if resume is None:resume=step+1 if complete else step
    if type(resume) is not int or not 1<=resume<=6:raise RecordError('Posisi draft tidak valid.')
    with s.open_connection(s.load_settings()) as conn:
        s.repo.lock(conn);d,row=context(conn,session,ident,qid,cycle,locked=True)
        if row['examination_id']!=eid:raise RecordError('Pemeriksaan berubah. Muat ulang.')
        record=records.load(conn,eid,locked=True)
        if record is None or record['finalized_at'] is not None or record['revision']!=version:raise RecordError('Draft telah berubah di sesi lain. Muat ulang sebelum mengedit.')
        if step>1 and record['saved_mask'] & ((1<<(step-1))-1)!=(1<<(step-1))-1:raise RecordError('Simpan tahap sebelumnya terlebih dahulu.')
        mask=(record['saved_mask'] & ~(1<<(step-1))) | ((1<<(step-1)) if complete else 0)
        if resume>1 and mask & ((1<<(resume-1))-1)!=(1<<(resume-1))-1:raise RecordError('Simpan tahap sebelumnya sebelum melanjutkan.')
        revision=records.save(conn,eid,version,step,cleaned,complete,resume)
        s.repo.audit(conn,session.user_id,'DOKTER_DRAFT','examinations',eid,'Simpan draft tahap '+str(step))
        return revision


def finalize_record(conn,eid,version):
    """Called inside the existing finish_exam transaction before closing the exam."""
    if type(version) is not int or version<0:raise RecordError('Review dan simpan hasil pemeriksaan terlebih dahulu.')
    record=records.load(conn,eid,locked=True)
    if record is None or record['finalized_at'] is not None or record['revision']!=version:raise RecordError('Draft berubah. Review ulang sebelum finalisasi.')
    validate_final(record)
    records.finalize(conn,eid,version)


def own_history(session):
    s._role(session,'DOKTER')
    with s.open_connection(s.load_settings()) as conn:
        s.begin_read_only(conn);s._account(conn,session)
        return records.own_history(conn,session.user_id)
