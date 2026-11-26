"""Unit Loket: alur bisnis dan rollback diuji tanpa PostgreSQL asli."""
from __future__ import annotations

from datetime import date, time, datetime, timedelta, timezone
from decimal import Decimal
import pytest
from app.core.permissions import AccessDenied
from app.core.session import UserSession
from app.services import loket_service as s

STAFF = UserSession(9, "fajar_pradana", "Fajar Pradana", "LOKET")
ADMIN = UserSession(1, "admin1", "Admin", "ADMIN")


SERVICE_DAY = date(2026, 11, 21)

def duty(**changes):
    data = dict(assignment_id=5, counter_id=3, counter_code="L01", counter_name="Loket 1",
                shift_name="Pagi", start_time=time(8), end_time=time(12),
                in_shift=True, attendance_id=77, checked_out_at=None,
                availability="AKTIF", counter_active=True, shift_active=True,
                user_role="LOKET", user_active=True, work_date=SERVICE_DAY,
                observed_at=datetime.combine(SERVICE_DAY,time(9),timezone(timedelta(hours=7))))
    data.update(changes)
    return data


class Conn:
    entered = False
    exit_args = None
    def __enter__(self):
        self.entered = True
        return self
    def __exit__(self, *args):
        self.exit_args = args
        return False


@pytest.fixture
def env(monkeypatch):
    conn = Conn()
    logs = []
    monkeypatch.setattr(s.voice.tts_repo, 'latest_call_voice', lambda *_: dict(call_id=55,tts_id=56,state='DIPUTAR'))
    monkeypatch.setattr(s, "load_settings", lambda: object())
    monkeypatch.setattr(s, "open_connection", lambda _: conn)
    monkeypatch.setattr(s.repo, "account_status", lambda *a: ("LOKET", True))
    monkeypatch.setattr(s.repo, "lock_duty", lambda *a: duty())
    monkeypatch.setattr(s.repo, "list_duties", lambda *a: [duty()])
    monkeypatch.setattr(s.repo, "lock_attendance", lambda *a: ("AKTIF", None))
    monkeypatch.setattr(s.repo, "insert_checkin", lambda *a: 81)
    monkeypatch.setattr(s.repo, "capacity_lock", lambda *a: None)
    monkeypatch.setattr(s.repo, "issue_ticket", lambda c,cat,aid,cid,clinic:
                        {"id": 10, "daily_number": 1, "category": cat, "clinic_name": "Poli Umum",
                         "service_date": SERVICE_DAY})
    monkeypatch.setattr(s.repo, "log_action", lambda *a: logs.append(a))
    monkeypatch.setattr(s.repo, "queue_control_for_update", lambda *a: (1, 0))
    monkeypatch.setattr(s.repo, "current_entry", lambda *a, **k: None)
    monkeypatch.setattr(s.repo, "next_waiting", lambda c,q,cat,service_date: None)
    monkeypatch.setattr(s.repo, "advance_call", lambda *a: 11)
    return conn, logs


def test_role_bukan_loket_ditolak_sebelum_koneksi(env):
    with pytest.raises(AccessDenied):
        s.issue_ticket(ADMIN, 5, "REGULER", 11)
    assert not env[0].entered


def test_akun_nonaktif_ditolak(env, monkeypatch):
    monkeypatch.setattr(s.repo, "account_status", lambda *a: ("LOKET", False))
    with pytest.raises(AccessDenied):
        s.list_duties(STAFF)


def test_penugasan_loket_bukan_kios(env):
    assert s.list_duties(STAFF)[0].counter_name == "Loket 1"


def test_tiket_diterbitkan_lewat_loket_dan_audit(env):
    ticket = s.issue_ticket(STAFF, 5, "PRIORITAS", 11)
    assert ticket.display_number == "001"
    assert ticket.counter_name == "Loket 1"
    assert env[1][0][2:5] == ("LOKET_ISSUE_TICKET", "tickets", 10)
    assert env[0].exit_args == (None, None, None)


@pytest.mark.parametrize("category", ["VIP", "", "reguler", None])
def test_kategori_tidak_valid_sebelum_koneksi(env, category):
    with pytest.raises(s.LoketValidationError):
        s.issue_ticket(STAFF, 5, category, 11)
    assert not env[0].entered


@pytest.mark.parametrize("change", [{"in_shift": False}, {"counter_active": False},
                                    {"shift_active": False}, {"attendance_id": None},
                                    {"checked_out_at": "sudah"}])
def test_tidak_boleh_penerbitan_di_luar_tugas(env, monkeypatch, change):
    monkeypatch.setattr(s.repo, "lock_duty", lambda *a: duty(**change))
    with pytest.raises(s.LoketValidationError):
        s.issue_ticket(STAFF, 5, "REGULER", 11)


def test_checkin_sesuai_tugas(env, monkeypatch):
    monkeypatch.setattr(s.repo, "lock_duty", lambda *a: duty(attendance_id=None))
    assert s.check_in(STAFF, 5) is True
    assert env[1][0][2] == "LOKET_CHECK_IN"


def test_sudah_checkin_tidak_duplikasi(env):
    assert s.check_in(STAFF, 5) is False
    assert env[1] == []


def test_2p_1r_urutan_panggilan(env, monkeypatch):
    seen = []
    monkeypatch.setattr(s.repo, "queue_control_for_update", lambda *a: (1, 0))
    monkeypatch.setattr(s.repo, "next_waiting", lambda c,q,cat,service_date:
                        {"queue_id": 15, "ticket_id": 7, "daily_number": 3,
                         "category": cat, "call_cycles": 0} if cat=="PRIORITAS" else None)
    monkeypatch.setattr(s.repo, "advance_call", lambda c,row,counter,attendance,q,streak:
                        seen.append((row["category"],streak)) or 50)
    assert s.call_next(STAFF, 5)["category"] == "PRIORITAS"
    assert seen == [("PRIORITAS",1)]


def test_2p_1r_reguler_setelah_dua_prioritas(env, monkeypatch):
    seen = []
    monkeypatch.setattr(s.repo, "queue_control_for_update", lambda *a: (1, 2))
    monkeypatch.setattr(s.repo, "next_waiting", lambda c,q,cat,service_date:
                        {"queue_id": 15, "ticket_id": 7, "daily_number": 3,
                         "category": cat, "call_cycles": 0})
    monkeypatch.setattr(s.repo, "advance_call", lambda c,row,counter,attendance,q,streak:
                        seen.append((row["category"],streak)) or 50)
    assert s.call_next(STAFF, 5)["category"] == "REGULER"
    assert seen == [("REGULER", 0)]


def test_jika_prioritas_kosong_reguler_bisa_dipanggil(env, monkeypatch):
    monkeypatch.setattr(s.repo, "next_waiting", lambda c,q,cat,service_date:
                        None if cat=="PRIORITAS" else {"queue_id": 5, "ticket_id": 7,
                        "daily_number": 4,"category": "REGULER","call_cycles": 0})
    assert s.call_next(STAFF, 5)["number"] == 4


def test_kedua_kategori_kosong_ditolak(env):
    with pytest.raises(s.LoketValidationError,match="Belum ada"):
        s.call_next(STAFF, 5)


def test_nomor_di_loket_masih_aktif_blok_panggilan_lain(env, monkeypatch):
    monkeypatch.setattr(s.repo, "current_entry", lambda *a, **k: {"status":"DIPANGGIL"})
    with pytest.raises(s.LoketValidationError,match="Selesaikan"):
        s.call_next(STAFF, 5)


def test_recall_tidak_menambah_jatah_prioritas(env, monkeypatch):
    monkeypatch.setattr(s.repo, "current_entry", lambda *a, **k:
                        {"queue_id": 8,"daily_number": 3,"status":"DIPANGGIL","call_cycles":1})
    monkeypatch.setattr(s.repo, "last_attempt", lambda *a: 1)
    events = []
    monkeypatch.setattr(s.repo, "add_recall", lambda *a: events.append(a) or 99)
    assert s.recall_current(STAFF, 5)["attempt"] == 2
    assert len(events)==1


def test_recall_maksimal_dua_kali(env, monkeypatch):
    monkeypatch.setattr(s.repo, "current_entry", lambda *a, **k:
                        {"queue_id": 8,"status":"DIPANGGIL","call_cycles":1})
    monkeypatch.setattr(s.repo, "last_attempt", lambda *a: 3)
    with pytest.raises(s.LoketValidationError,match="Maksimal"):
        s.recall_current(STAFF, 5)


@pytest.mark.parametrize("pos,expected", [([], Decimal(1024)),
  ([Decimal(1024)], Decimal(2048)),
  ([Decimal(i*1024) for i in range(1,6)], Decimal(6144)),
  ([Decimal(i*1024) for i in range(1,7)], Decimal(5632))])
def test_antrean_geser_lima(pos, expected):
    assert s._after_five(pos)==expected


def test_tidak_hadir_siklus_1_geser_lima(env, monkeypatch):
    monkeypatch.setattr(s.repo, "current_entry", lambda *a, **k: {
        "queue_id": 8,"ticket_id": 9,"daily_number": 3, "category":"PRIORITAS",
        "status":"DIPANGGIL","call_cycles": 1})
    monkeypatch.setattr(s.repo, "last_attempt", lambda *a: 3)
    monkeypatch.setattr(s.repo, "waiting_positions", lambda *a, **k: [Decimal(1024)])
    changes = []
    monkeypatch.setattr(s.repo, "set_entry_state", lambda *a: changes.append(a))
    assert "lima" in s.mark_missed(STAFF, 5)
    assert changes[0][2] == "MENUNGGU"
    assert changes[0][3] == Decimal(2048)


def test_tidak_hadir_siklus_2_ditangguhkan(env, monkeypatch):
    monkeypatch.setattr(s.repo, "current_entry", lambda *a, **k: {
        "queue_id": 8,"ticket_id": 9,"daily_number": 3, "category":"PRIORITAS",
        "status":"DIPANGGIL","call_cycles": 2})
    monkeypatch.setattr(s.repo, "last_attempt", lambda *a: 3)
    changes=[]
    monkeypatch.setattr(s.repo, "set_entry_state", lambda *a: changes.append(a))
    assert "ditangguhkan" in s.mark_missed(STAFF,5)
    assert changes[0][2]=="DITANGGUHKAN"


def test_tidak_hadir_siklus_3_tutup_tiket(env, monkeypatch):
    monkeypatch.setattr(s.repo, "current_entry", lambda *a, **k: {
        "queue_id": 8,"ticket_id": 9,"daily_number": 3, "category":"PRIORITAS",
        "status":"DIPANGGIL","call_cycles": 3})
    monkeypatch.setattr(s.repo, "last_attempt", lambda *a: 3)
    monkeypatch.setattr(s.repo, "set_entry_state", lambda *a: None)
    tickets=[]
    monkeypatch.setattr(s.repo, "mark_no_show_ticket", lambda c,t: tickets.append(t))
    assert "Tidak Hadir" in s.mark_missed(STAFF,5)
    assert tickets==[9]


def test_pendaftaran_memerlukan_status_dipanggil(env, monkeypatch):
    monkeypatch.setattr(s.repo, "current_entry", lambda *a, **k: {"status":"DILAYANI"})
    with pytest.raises(s.LoketValidationError):
        s.begin_registration(STAFF, 5)


def test_pendaftaran_mulai_status_dipanggil(env, monkeypatch):
    monkeypatch.setattr(s.repo, "current_entry", lambda *a, **k:
                        {"queue_id":8,"ticket_id":9,"daily_number":3,"status":"DIPANGGIL"})
    monkeypatch.setattr(s.repo, "start_service", lambda *a: 30)
    assert s.begin_registration(STAFF, 5)==3


@pytest.mark.parametrize("nik,name", [("123", "Dina"),("1234567", "Dina"),
 ("abc123", "Dina"),("123456", "")])
def test_pendaftaran_validasi_demo_identitas_sebelum_koneksi(env, nik, name):
    with pytest.raises(s.LoketValidationError):
        s.complete_registration(STAFF, 5, nik, name, 1)
    assert not env[0].entered


def test_pendaftaran_sukses_pindah_ke_poli(env, monkeypatch):
    monkeypatch.setattr(s.repo, "current_entry", lambda *a, **k:
                        {"queue_id":8,"ticket_id":9,"daily_number":3,"status":"DILAYANI","service_date":SERVICE_DAY})
    monkeypatch.setattr(s.repo, "service_for_update", lambda *a: (30,"SEDANG_PROSES"))
    monkeypatch.setattr(s.repo, "reserved_destination", lambda *a: dict(clinic_id=11,name="Poli Umum",session_id=55))
    monkeypatch.setattr(s.repo, "current_doctor_shift", lambda *a: pytest.fail("Tidak boleh memilih shift ulang"))
    monkeypatch.setattr(s.repo, "upsert_patient", lambda *a: 22)
    monkeypatch.setattr(s.repo, "get_or_create_clinic_session", lambda *a: pytest.fail("Sesi sudah direservasi"))
    visits=[]
    monkeypatch.setattr(s.repo, "enter_clinic", lambda *a: visits.append(a) or 60)
    assert s.complete_registration(STAFF, 5, "123456", "Pasien Demo", 11) == 3
    assert len(visits)==1 and visits[0][1:]==(30,9,22,11,55)


def test_pendaftaran_tanpa_reservasi_ditolak(env, monkeypatch):
    monkeypatch.setattr(s.repo, "current_entry", lambda *a, **k:
                        {"queue_id":8,"ticket_id":9,"status":"DILAYANI","service_date":SERVICE_DAY})
    monkeypatch.setattr(s.repo, "service_for_update", lambda *a: (30,"SEDANG_PROSES"))
    monkeypatch.setattr(s.repo, "reserved_destination", lambda *a: None)
    with pytest.raises(s.LoketValidationError,match="Reservasi"):
        s.complete_registration(STAFF, 5, "123456", "Demo", 11)


def test_audit_gagal_proses_rollback(env, monkeypatch):
    def fail(*a):
        raise RuntimeError("Audit gagal")
    monkeypatch.setattr(s.repo,"log_action",fail)
    with pytest.raises(RuntimeError,match="Audit gagal"):
        s.issue_ticket(STAFF, 5, "REGULER", 11)
    assert env[0].exit_args[0] is RuntimeError


def test_klaim_tanggal_lama_blok_dengan_pesan_khusus(env,monkeypatch):
    monkeypatch.setattr(s.repo,'current_entry',lambda *a,**k:dict(status='DIPANGGIL',outside_today=True,service_date=date(2026,11,20)))
    with pytest.raises(s.LoketValidationError,match='2026-11-20.*Penutupan Harian'):
        s.call_next(STAFF,5)
    assert not env[1]



def test_rev006_missing_duty_date_still_rejected(env,monkeypatch):
    monkeypatch.setattr(s.repo,'lock_duty',lambda *a:duty(work_date=None))
    with pytest.raises(s.LoketValidationError,match='Tanggal penugasan'):
        s.issue_ticket(STAFF, 5, 'REGULER', 11)
    assert not env[1]


def test_rev006_wrong_ticket_date_rolls_back(env,monkeypatch):
    monkeypatch.setattr(s.repo,'issue_ticket',lambda *a:dict(id=10,daily_number=1,category='REGULER',service_date=SERVICE_DAY+timedelta(days=1)))
    with pytest.raises(s.LoketValidationError,match='Tanggal tiket berbeda'):
        s.issue_ticket(STAFF, 5, 'REGULER', 11)
    assert not env[1] and env[0].exit_args[0] is s.LoketValidationError


def test_rev006_service_date_forwarded_to_queue(env,monkeypatch):
    seen=[]
    def waiting(conn,q,category,service_date):
        seen.append(service_date)
        return None
    monkeypatch.setattr(s.repo,'next_waiting',waiting)
    with pytest.raises(s.LoketValidationError,match='Belum ada'):
        s.call_next(STAFF,5)
    assert seen==[SERVICE_DAY,SERVICE_DAY]



def test_capacity_destination_mismatch_before_patient_write(env,monkeypatch):
    monkeypatch.setattr(s.repo,'current_entry',lambda *a,**k:dict(queue_id=8,ticket_id=9,status='DILAYANI',service_date=SERVICE_DAY))
    monkeypatch.setattr(s.repo,'service_for_update',lambda *a:(30,'SEDANG_PROSES'))
    monkeypatch.setattr(s.repo,'reserved_destination',lambda *a:dict(clinic_id=11,name='Poli Umum',session_id=55))
    monkeypatch.setattr(s.repo,'upsert_patient',lambda *a:pytest.fail('Wrong destination mutated patient'))
    with pytest.raises(s.LoketValidationError,match='dikunci'):
        s.complete_registration(STAFF,5,'123456','Pasien Demo',12)
    assert not env[1]


def test_capacity_issue_requires_destination(env):
    with pytest.raises(s.LoketValidationError,match='Poli'):
        s.issue_ticket(STAFF,5,'REGULER',None)
    assert not env[0].entered


def test_capacity_lock_precedes_duty_lock(env,monkeypatch):
    seen=[]
    monkeypatch.setattr(s.repo,'capacity_lock',lambda *a:seen.append('capacity'))
    monkeypatch.setattr(s.repo,'lock_duty',lambda *a:seen.append('duty') or duty())
    monkeypatch.setattr(s.repo,'issue_ticket',lambda c,cat,aid,cid,clinic:seen.append(('issue',clinic)) or dict(id=10,daily_number=1,category=cat,service_date=SERVICE_DAY,clinic_name='Poli Umum'))
    result=s.issue_ticket(STAFF,5,'REGULER',11)
    assert seen==['capacity','duty',('issue',11)] and result.clinic_name=='Poli Umum'
