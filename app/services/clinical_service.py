"""Poli and Doctor workflow. Each action owns one transaction, no writes on refresh."""
from datetime import timedelta
from decimal import Decimal
from .queue_order import after_five, QueueOrderError
from ..config import load_settings
from ..db import open_connection
from ..repositories import clinical_repo as repo
from ..repositories.scheduling_inputs_repo import begin_read_only
from ..utils.permissions import AccessDenied
from . import voice_call_service as voice


class ClinicalError(ValueError):
    pass


def _role(session, role=None):
    if session.role not in ('POLI','DOKTER') or (role is not None and session.role!=role):
        raise AccessDenied('Role tidak diizinkan untuk tindakan ini.')
    return session.role


def _account(conn,session):
    if repo.account(conn,session.user_id)!=(_role(session),True):
        raise AccessDenied('Akun atau role berubah. Login ulang.')


def _id(value):
    if type(value) is not int or value<=0:raise ClinicalError('Identitas tidak valid.')
    return value


def window_state(d):
    if not d['is_active'] or d['daily_status']=='DITUTUP' or not d['location_active'] or not d['qualified'] or not d['available'] or not d.get('operational_clear',True):
        return 'BLOCKED'
    if d['now']<d['starts_at']-timedelta(minutes=15):return 'EARLY'
    if d['now']<d['starts_at']:return 'PREP'
    if d['now']<d['ends_at']:return 'OPEN'
    if d.get('pending',0)>0 and d['attendance_id'] is not None and d['checked_out_at'] is None:return 'SOFT'
    return 'ENDED'


def select_doctor(rows):
    ready=[r for r in rows if r['allowed'] and r['availability']=='SIAP' and not r['claimed'] and not r['examining']]
    return min(ready,key=lambda r:(r['ready_since'],r['attendance_id'])) if ready else None


def select_patient(rows,recent,now):
    """Select only waiting entries; suspended entries require explicit reactivation."""
    candidates=[r for r in rows if r['visit_status']=='MENUNGGU_POLI' and r['call_cycles']<3 and r['status']=='MENUNGGU']
    if not candidates:return None
    prefer='REGULER' if tuple(recent[:2])==('PRIORITAS','PRIORITAS') else 'PRIORITAS'
    return min(candidates,key=lambda r:(r['category']!=prefer,r['queue_order'],r['queue_id']))


def waiting_orders(rows,row):
    """Same clinic/date/shift (repository scope), same category, active waiting only."""
    return sorted(Decimal(str(r['queue_order'])) for r in rows
                  if r['queue_id']!=row['queue_id'] and r['category']==row['category']
                  and r['status']=='MENUNGGU' and r['visit_status']=='MENUNGGU_POLI' and r['call_cycles']<3)

def _duty(conn,session,ident,*,locked=False):
    _account(conn,session)
    d=repo.duty(conn,session.user_id,session.role,_id(ident),locked=locked)
    if d is None:raise ClinicalError('Penugasan tidak ditemukan.')
    return d


def _active(d,*,prepare=False):
    allowed=('OPEN','PREP','SOFT') if prepare else ('OPEN','SOFT')
    if window_state(d) not in allowed or d['attendance_id'] is None or d['checked_out_at'] is not None or d['checked_in_at']>d['now']:
        raise ClinicalError('Kehadiran atau jam penugasan tidak memenuhi syarat.')


def _normalize(conn,d):
    if d['raw']=='ISTIRAHAT' and d['availability'] in ('AKTIF','SIAP'):
        repo.set_availability(conn,d['attendance_id'],d['availability'])
        d=dict(d,raw=d['availability'])
    return d


def _poli(conn,session,ident):
    d=_duty(conn,session,ident,locked=True);_active(d)
    if d['availability']!='AKTIF':raise ClinicalError('Petugas Poli belum aktif atau sedang istirahat.')
    d=_normalize(conn,d)
    if repo.queue_control(conn,d['clinic_id']) is None:raise ClinicalError('Pengendali antrean tidak tersedia.')
    return d


def _patient(conn,d,qid,cycle,expected_status):
    rows=repo.patients(conn,d,locked=True,queue_id=_id(qid))
    if len(rows)!=1 or rows[0]['status']!=expected_status or rows[0]['call_cycles']!=cycle:
        raise ClinicalError('Konteks pasien berubah. Pilih ulang dari dashboard.')
    return rows[0]


def _doctor_for_room(conn,d,room):
    rows=[r for r in repo.ready_doctors(conn,d,locked=True) if r['room_id']==room]
    if len(rows)!=1:raise ClinicalError('Dokter tujuan tidak tersedia. Hubungi Admin.')
    return rows[0]


def list_duties(session):
    _role(session)
    with open_connection(load_settings()) as conn:
        begin_read_only(conn);_account(conn,session)
        return repo.duties(conn,session.user_id,session.role)


def overview(session,ident):
    _role(session)
    with open_connection(load_settings()) as conn:
        begin_read_only(conn);d=_duty(conn,session,ident)
        patients=repo.patients(conn,d)
        doctors=repo.ready_doctors(conn,d) if session.role=='POLI' else []
        speaker=voice.speaker_snapshot(conn) if session.role=='POLI' else None
        for p in patients:
            if p['status']=='DIPANGGIL' and speaker is not None:p['voice']=voice.call_snapshot(conn,p,speaker)
        result=dict(duty=d,patients=patients,doctors=doctors,speaker=speaker,state=window_state(d))
        if session.role=='POLI':
            result['recent_categories']=repo.recent_categories(conn,d)
        else:
            from ..repositories import exam_record_repo
            result['doctor_metrics']=exam_record_repo.dashboard_metrics(conn,d,patients)
        return result


def check_in(session,ident):
    _role(session)
    with open_connection(load_settings()) as conn:
        repo.lock(conn);d=_duty(conn,session,ident,locked=True)
        if d['attendance_id'] is not None:
            if d['checked_out_at'] is not None:raise ClinicalError('Kehadiran telah ditutup.')
            return False
        if window_state(d) not in ('PREP','OPEN'):raise ClinicalError('Check-in dibuka H-15 menit sebelum shift.')
        aid=repo.insert_checkin(conn,ident,session.role)
        repo.audit(conn,session.user_id,session.role+'_CHECK_IN','attendances',aid,'Check-in sesuai penugasan')
        return True


def ready(session,ident):
    _role(session,'DOKTER')
    with open_connection(load_settings()) as conn:
        repo.lock(conn);d=_duty(conn,session,ident,locked=True);_active(d,prepare=True)
        if d['availability']=='ISTIRAHAT':raise ClinicalError('Istirahat belum berakhir.')
        if repo.patients(conn,d,locked=True):raise ClinicalError('Selesaikan pasien aktif dahulu.')
        if d['raw']=='SIAP':return False
        repo.set_availability(conn,d['attendance_id'],'SIAP')
        repo.audit(conn,session.user_id,'DOKTER_READY','attendances',d['attendance_id'],'Dokter menyatakan siap')
        return True


def _start_rest(conn,session,d):
    _active(d)
    if window_state(d)!='OPEN':raise ClinicalError('Istirahat hanya selama shift resmi.')
    if d['availability']=='ISTIRAHAT':raise ClinicalError('Istirahat masih berlangsung.')
    if d['availability']!=('SIAP' if session.role=='DOKTER' else 'AKTIF'):raise ClinicalError('Petugas belum siap.')
    if d['rest_used']:raise ClinicalError('Jatah istirahat 15 menit pada penugasan ini sudah digunakan.')
    if d['now']+timedelta(minutes=15)>d['ends_at']:raise ClinicalError('Waktu shift tersisa kurang dari 15 menit.')
    if session.role=='DOKTER' and repo.patients(conn,d,locked=True):raise ClinicalError('Selesaikan pasien aktif dahulu.')
    # Poli is a shared pool. For safety do not rest with an unanswered call.
    if session.role=='POLI' and any(r['status']=='DIPANGGIL' for r in repo.patients(conn,d,locked=True)):
        raise ClinicalError('Selesaikan konfirmasi panggilan sebelum istirahat.')
    if d['raw']=='ISTIRAHAT':d=_normalize(conn,d)
    repo.set_availability(conn,d['attendance_id'],'ISTIRAHAT')
    repo.event(conn,d['attendance_id'],'REST')
    repo.audit(conn,session.user_id,session.role+'_REST','attendances',d['attendance_id'],'Istirahat 15 menit')


def rest(session,ident):
    _role(session)
    with open_connection(load_settings()) as conn:
        repo.lock(conn);d=_duty(conn,session,ident,locked=True)
        _start_rest(conn,session,d)


def call_next(session,ident):
    _role(session,'POLI')
    with open_connection(load_settings()) as conn:
        repo.lock(conn);d=_poli(conn,session,ident)
        doctor=select_doctor(repo.ready_doctors(conn,d,locked=True))
        if doctor is None:raise ClinicalError('Belum ada Dokter SIAP yang tidak memiliki pasien aktif.')
        row=select_patient(repo.patients(conn,d,locked=True),repo.recent_categories(conn,d),d['now'])
        if row is None:raise ClinicalError('Belum ada pasien yang dapat dipanggil.')
        fresh=_duty(conn,session,ident,locked=True);_active(fresh)
        if fresh['availability']!='AKTIF':raise ClinicalError('Kesiapan petugas berubah.')
        if doctor['raw']=='ISTIRAHAT':repo.set_availability(conn,doctor['attendance_id'],'SIAP')
        # Claim & call event (with existing TTS trigger) in the same transaction.
        eid=repo.create_call(conn,row,doctor,d)
        repo.audit(conn,session.user_id,'POLI_CALL','call_events',eid,'Alokasi dokter otomatis; panggil nomor yang sama')
        return dict(number=row['daily_number'],room_name=doctor['room_name'],queue_id=row['queue_id'],cycle=row['call_cycles']+1)


def confirm_arrival(session,ident,qid,cycle,identity):
    _role(session,'POLI')
    with open_connection(load_settings()) as conn:
        repo.lock(conn);d=_poli(conn,session,ident)
        row=_patient(conn,d,qid,cycle,'DIPANGGIL')
        if identity!=(row['simulated_nik'],row['full_name']):raise ClinicalError('Identitas berubah. Periksa ulang.')
        doc=_doctor_for_room(conn,d,row['room_id'])
        if not doc['allowed'] or doc['availability']!='SIAP' or not doc['claimed'] or doc['examining']:
            raise ClinicalError('Dokter tujuan tidak lagi siap. Jangan serahkan pasien sebelum ditangani Admin.')
        repo.arrive(conn,qid)
        repo.audit(conn,session.user_id,'POLI_ARRIVED','queue_entries',qid,'Identitas fiktif diverifikasi; serah terima')
        return row['daily_number']


def _check_poli_call(conn,session,row,cycle,call_id,manual):
    if call_id is None or row['call_id']!=call_id or not 1<=cycle<=3:
        raise ClinicalError('Panggilan tidak valid atau berubah.')
    attempt=row['attempt_number']
    if type(attempt) is not int or not 1<=attempt<=3:
        raise ClinicalError('Percobaan panggilan tidak valid.')
    try:voice.check_before_absence(conn,row,call_id if manual else None,session.user_id,repo.audit,call_id)
    except voice.VoiceActionError as exc:raise ClinicalError(str(exc)) from exc
    return attempt


def recall_current(session,ident,qid,cycle,call_id,*,manual=False):
    _role(session,'POLI')
    with open_connection(load_settings()) as conn:
        repo.lock(conn);d=_poli(conn,session,ident)
        row=_patient(conn,d,qid,cycle,'DIPANGGIL')
        if row['attempt_number']>=3:raise ClinicalError('Maksimal dua panggilan ulang per siklus.')
        attempt=_check_poli_call(conn,session,row,cycle,call_id,manual)
        doc=_doctor_for_room(conn,d,row['room_id'])
        if not doc['allowed'] or doc['availability']!='SIAP' or not doc['claimed'] or doc['examining']:
            raise ClinicalError('Dokter tujuan tidak lagi siap. Hubungi Admin.')
        eid=repo.recall(conn,row,d,attempt+1)
        repo.audit(conn,session.user_id,'POLI_RECALL','call_events',eid,f'Panggilan ulang ke-{attempt}')
        return dict(number=row['daily_number'],attempt=attempt+1)


def mark_absent(session,ident,qid,cycle,call_id,*,manual=False):
    _role(session,'POLI')
    with open_connection(load_settings()) as conn:
        repo.lock(conn);d=_poli(conn,session,ident)
        row=_patient(conn,d,qid,cycle,'DIPANGGIL')
        if row['attempt_number']!=3:raise ClinicalError('Lakukan dua panggilan ulang sebelum menandai terlewat.')
        _check_poli_call(conn,session,row,cycle,call_id,manual)
        doc=_doctor_for_room(conn,d,row['room_id'])
        order=None
        if cycle==1:
            try:order=after_five(waiting_orders(repo.patients(conn,d,locked=True),row))
            except QueueOrderError as exc:raise ClinicalError(str(exc)) from exc
            status='MENUNGGU';message='Nomor dipindahkan setelah maksimal lima antrean sejenis.'
        elif cycle==2:
            status='DITANGGUHKAN';message='Nomor ditangguhkan; dapat diaktifkan kembali.'
        else:
            status='TIDAK_HADIR';message='Tidak hadir final; tiket ditutup.'
        repo.miss(conn,row,status,order)
        if doc['raw']=='SIAP':repo.event(conn,doc['attendance_id'],'AVAILABLE')
        repo.audit(conn,session.user_id,'POLI_ABSENT','queue_entries',qid,message)
        return message


def reactivate(session,ident,qid,cycle):
    _role(session,'POLI')
    with open_connection(load_settings()) as conn:
        repo.lock(conn);d=_poli(conn,session,ident)
        row=_patient(conn,d,qid,cycle,'DITANGGUHKAN')
        # Includes pre-patch suspended cycle 1; do not alter existing rows on installation.
        if not 1<=cycle<3 or row['visit_status']!='MENUNGGU_POLI' or row['room_id'] is not None:
            raise ClinicalError('Nomor tidak dapat diaktifkan kembali.')
        orders=waiting_orders(repo.patients(conn,d,locked=True),row)
        order=(orders[-1] if orders else Decimal(0))+Decimal(1024)
        repo.reactivate(conn,qid,order)
        repo.audit(conn,session.user_id,'POLI_REACTIVATE','queue_entries',qid,'Nomor lama diaktifkan di akhir antrean sejenis')
        return row['daily_number']

def accept(session,ident,qid,cycle):
    _role(session,'DOKTER')
    with open_connection(load_settings()) as conn:
        repo.lock(conn);d=_duty(conn,session,ident,locked=True);_active(d)
        if d['availability']!='SIAP':raise ClinicalError('Dokter belum siap.')
        row=_patient(conn,d,qid,cycle,'DILAYANI')
        if row['visit_status']!='DIPANGGIL_POLI' or row['examination_id'] is not None or row['accepted']:
            raise ClinicalError('Pasien sudah diterima atau status berubah.')
        d=_normalize(conn,d)
        repo.event(conn,d['attendance_id'],'ACCEPT',qid)
        repo.audit(conn,session.user_id,'DOKTER_ACCEPT','queue_entries',qid,'Pasien diterima dari Poli')


def start_exam(session,ident,qid,cycle):
    _role(session,'DOKTER')
    with open_connection(load_settings()) as conn:
        repo.lock(conn);d=_duty(conn,session,ident,locked=True);_active(d)
        if d['availability']!='SIAP':raise ClinicalError('Dokter belum siap.')
        row=_patient(conn,d,qid,cycle,'DILAYANI')
        if not row['accepted'] or row['visit_status']!='DIPANGGIL_POLI' or row['examination_id'] is not None:raise ClinicalError('Terima pasien dahulu atau pemeriksaan telah dimulai.')
        d=_normalize(conn,d)
        eid=repo.start_exam(conn,d,row)
        repo.audit(conn,session.user_id,'DOKTER_START','examinations',eid,'Pemeriksaan simulasi dimulai')
        return eid


def finish_exam(session,ident,qid,cycle,*,take_rest=False,record_version=None):
    _role(session,'DOKTER')
    with open_connection(load_settings()) as conn:
        repo.lock(conn);d=_duty(conn,session,ident,locked=True)
        # Finish an accepted ongoing examination even if the shift just ended;
        # no new exam is started outside the official window.
        if d['attendance_id'] is None or d['checked_out_at'] is not None:raise ClinicalError('Kehadiran tidak aktif.')
        row=_patient(conn,d,qid,cycle,'DILAYANI')
        if row['visit_status']!='SEDANG_DIPERIKSA' or row['examiner_id']!=d['attendance_id'] or row['examination_id'] is None:raise ClinicalError('Bukan pemeriksaan aktif Dokter ini.')
        from .exam_service import finalize_record
        finalize_record(conn,row['examination_id'],record_version)
        eid=repo.finish_exam(conn,d,row)
        if take_rest:_start_rest(conn,session,d)
        elif window_state(d) in ('OPEN','SOFT'):
            if d['raw']!='SIAP':repo.set_availability(conn,d['attendance_id'],'SIAP')
            else:repo.event(conn,d['attendance_id'],'AVAILABLE')
        else:
            if d['raw']!='BELUM_SIAP':repo.set_availability(conn,d['attendance_id'],'BELUM_SIAP')
        repo.audit(conn,session.user_id,'DOKTER_FINISH','examinations',eid,'Pemeriksaan selesai, tiket ditutup')
        return row['daily_number']


def check_out(session,ident):
    """Manual final checkout; automated soft closing is a separate batch."""
    _role(session)
    with open_connection(load_settings()) as conn:
        repo.lock(conn);d=_duty(conn,session,ident,locked=True)
        if d['attendance_id'] is None or d['checked_out_at'] is not None:raise ClinicalError('Kehadiran tidak aktif.')
        if session.role=='POLI':
            if repo.queue_control(conn,d['clinic_id']) is None:raise ClinicalError('Pengendali antrean tidak tersedia.')
            if repo.ongoing_poli(conn,d):
                raise ClinicalError('Masih ada panggilan Poli aktif.')
        elif repo.patients(conn,d,locked=True):raise ClinicalError('Masih ada pasien aktif pada ruang dokter.')
        # Never abandon accepted work by checking out early when the only active
        # staff member remains. General soft closing policy will follow separately.
        if session.role=='DOKTER' and window_state(d) in ('OPEN','PREP','SOFT'):raise ClinicalError('Check-out Dokter normal dilakukan setelah shift berakhir.')
        repo.checkout(conn,d['attendance_id'])
        repo.audit(conn,session.user_id,session.role+'_CHECK_OUT','attendances',d['attendance_id'],'Check-out manual')
        return True


def public_screen(session,ident):
    """Public view exposes only the number, room and call time."""
    _role(session,'POLI')
    with open_connection(load_settings()) as conn:
        begin_read_only(conn);d=_duty(conn,session,ident)
        return [dict(ticket_number=r['ticket_number'],room_name=r['room_name'],called_at=r['called_at']) for r in repo.public_calls(conn,d)]
