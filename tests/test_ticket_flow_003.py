"""Static migration invariants + real Loket controller with fake service; no DB."""
from pathlib import Path
import pytest

SQL=(Path(__file__).resolve().parents[1]/'sql/migrations/20261126_ticket_flow_003.sql').read_text(encoding='utf-8')
WARNING='Estimasi penuh; tiket masih dapat diterbitkan'


def test_rolling_not_lifetime_quota():
    assert 'loket_free:=greatest(0,la-l_pending)' in SQL
    assert 'poli_free:=greatest(0,pa-p_pending)' in SQL
    assert 'doctor_free:=greatest(0,da-greatest(0,d_pending-active_exam_credit))' in SQL
    assert 'l_used' not in SQL and 'p_used' not in SQL and 'd_used' not in SQL
    assert 'visit_id IS NOT NULL AND ended_at IS NULL' in SQL


def test_zero_is_not_unavailable():
    assert "IF l_active=0 THEN reason:='Loket belum aktif'" in SQL
    assert "ELSIF p_active=0 THEN reason:='Petugas Poli belum aktif'" in SQL
    assert "ELSIF d_active=0 THEN reason:='Dokter belum siap atau belum aktif'" in SQL
    assert "ELSE reason:='"+WARNING+"'" in SQL
    assert SQL.count("q.reason IS DISTINCT FROM 'Tersedia' AND q.reason IS DISTINCT FROM '"+WARNING+"'")==2
    assert 'IF q.free_slots<1' not in SQL


def test_preserves_atomic_reservation_and_cutoff():
    assert SQL.count('PERFORM sirasa.capacity_lock_rev006();')==2
    assert SQL.count('FROM sirasa.capacity_loket_context_rev006(')==2
    assert 'INSERT INTO sirasa.ticket_capacity_reservations(ticket_id,clinic_session_id)' in SQL
    assert 'INSERT INTO sirasa.daily_ticket_sequences(service_date,last_number)' in SQL
    assert "n>=w.ends_at-interval '10 minutes'" in SQL
    assert 'Identitas reservasi tidak boleh diubah atau dihapus' in SQL
    assert 'Masih ada tiket tanpa reservasi atau dari shift sebelumnya' in SQL
    assert 'UPDATE sirasa.clinic_sessions' not in SQL


def row(reason,slots,ident=3):
    return dict(id=ident,name='Poli Umum' if ident==3 else 'Poli Gigi',loket_free=4,poli_free=3,doctor_free=slots,free_slots=slots,reason=reason)


def fake_quote(monkeypatch,rows):
    from workspace_fakes import service
    from app.ui import menu_loket as ui
    state=service(monkeypatch)
    monkeypatch.setattr(ui.loket,'list_capacity_destinations',lambda *_:rows)
    return state


@pytest.mark.parametrize('answer,issued',[('yes',1),('no',0)])
def test_full_estimate_can_confirm_or_cancel(monkeypatch,answer,issued):
    from workspace_fakes import ACTIVE,View,choices
    state=fake_quote(monkeypatch,[row(WARNING,0),row('Petugas Poli belum aktif',0,4)])
    v=View(['REGULER',3,answer,'back']);v.run('tickets',ACTIVE)
    assert state['issued']==issued
    assert choices(v.pages[1])==[3,'back']
    assert 'ANTREAN PADAT' in repr(v.pages[1].lines)
    assert 'tetap menerima pendaftaran' in repr(v.pages[1].lines)
    assert 'TIDAK BEROPERASI' in repr(v.pages[1].lines)
    assert 'PERINGATAN: antrean padat' in repr(v.pages[2].lines)
    assert 'slot' not in repr(v.pages[1].lines).lower()
    assert 'slot' not in repr(v.pages[1].choices).lower()
    assert 'slot' not in repr(v.pages[2].lines).lower()


@pytest.mark.parametrize('reason',['Petugas Poli belum aktif','Dokter belum siap atau belum aktif','Di luar shift atau cutoff H-10 menit','Hari libur'])
def test_hard_block_remains(monkeypatch,reason):
    from workspace_fakes import ACTIVE,View
    state=fake_quote(monkeypatch,[row(reason,0)])
    v=View(['REGULER','back']);v.run('tickets',ACTIVE)
    assert state['issued']==0
    assert all(p.title!='Pilih Poli Tujuan' for p in v.pages)


def test_available_status_without_slot_and_warning(monkeypatch):
    from workspace_fakes import ACTIVE,View,choices
    state=fake_quote(monkeypatch,[row('Tersedia',2)])
    v=View(['REGULER',3,'yes','back']);v.run('tickets',ACTIVE)
    assert state['issued']==1
    assert choices(v.pages[1])==[3,'back']
    assert 'Poli Umum — TERSEDIA' in repr(v.pages[1].lines)
    assert 'slot' not in repr(v.pages[1].lines).lower()
    assert 'slot' not in repr(v.pages[1].choices).lower()
    assert 'PERINGATAN: antrean padat' not in repr(v.pages[2].lines)
