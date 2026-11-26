"""Kontrak AUTO-006, diadaptasi ke controller WORKSPACE-009."""
from workspace_fakes import ACTIVE, View, service, current, info, choices
from app.ui import menu_loket as ui


def test_panggil_hadir_langsung_form(monkeypatch):
    state = service(monkeypatch)
    v = View(['next','start','back'], [None])
    v.run('calls', ACTIVE)
    assert state['calls'] == state['begun'] == 1
    assert state['completed'] == 0
    assert v.form_pages[0][0] == 'Pendaftaran Pasien'
    assert choices(v.pages[1]) == ['start','absent','back']
    assert state['current']['status'] == 'DILAYANI'


def test_belum_hadir_ulang_lalu_hadir(monkeypatch):
    state = service(monkeypatch)
    v = View(['next','absent','recall','start','back'], [None])
    v.run('calls', ACTIVE)
    assert state['calls'] == state['recalls'] == state['begun'] == 1
    assert v.form_pages[0][0] == 'Pendaftaran Pasien'


def test_belum_hadir_tunggu_tidak_ubah_nomor(monkeypatch):
    state = service(monkeypatch)
    v = View(['next','absent','back'])
    v.run('calls', ACTIVE)
    assert state['calls'] == 1 and state['begun'] == 0
    assert state['current']['status'] == 'DIPANGGIL'


def test_panggilan_aktif_lama_bisa_hadir(monkeypatch):
    state = service(monkeypatch, start=current(number=8))
    View(['start','back'], [None]).run('calls', ACTIVE)
    assert state['calls'] == 0 and state['begun'] == 1


def test_pendaftaran_aktif_tidak_panggil_nomor_lain():
    page = ui.queue_page(info(current=current('DILAYANI'), waiting_reguler=3))
    assert choices(page) == ['register','cancel','back']



def test_capacity_ticket_destination_before_confirm(monkeypatch):
    state=service(monkeypatch)
    v=View(['REGULER',3,'yes','back'])
    v.run('tickets',ACTIVE)
    assert state['issued']==1
    assert v.pages[1].title=='Pilih Poli Tujuan'


def test_capacity_registration_is_locked(monkeypatch):
    state=service(monkeypatch)
    v=View(['next','start','yes','back','back'], [(['123456','Pasien Demo'],None)])
    v.run('calls',ACTIVE)
    assert state['completed']==1
    assert 'clinics' not in v.form_pages[0][3]
