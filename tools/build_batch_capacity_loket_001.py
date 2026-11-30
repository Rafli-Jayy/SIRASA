"""Exact anchors against candidate 24, not active working tree."""
from difflib import unified_diff
import re


def one(s,a,b):
    if s.count(a)!=1: raise ValueError('Anchor drift: '+a[:150])
    return s.replace(a,b)


def between(s,start,end,new):
    if s.count(start)!=1 or s.count(end)!=1: raise ValueError('Block anchor drift: '+start)
    a=s.index(start); b=s.index(end,a)
    return s[:a]+new+'\n\n'+s[b:]

REPO='''def capacity_lock(connection):
    with connection.cursor() as cur:
        cur.execute("SELECT sirasa.capacity_lock_rev006()")


def capacity_choices(connection, attendance_id):
    """Read-only quote; final check is inside the serialized SQL issuer."""
    with connection.cursor() as cur:
        cur.execute("""SELECT c.id,c.name,q.loket_free,q.poli_free,q.doctor_free,q.free_slots,q.reason
          FROM sirasa.attendances a JOIN sirasa.duty_assignments d ON d.id=a.assignment_id
          CROSS JOIN sirasa.clinics c
          CROSS JOIN LATERAL sirasa.capacity_quote_rev006(d.work_date,d.shift_id,c.id) q
          WHERE a.id=%s AND c.is_active ORDER BY c.name,c.id""", (attendance_id,))
        return _records(cur)


def issue_ticket(connection, category: str, attendance_id: int, counter_id: int, clinic_id: int):
    """Call the issuer exactly once; destination and reservation are atomic."""
    with connection.cursor() as cur:
        cur.execute("SELECT t.id,t.service_date,t.daily_number,t.category, "
                    "(SELECT name FROM sirasa.clinics WHERE id=%s) AS clinic_name "
                    "FROM sirasa.issue_counter_ticket(%s,%s,%s,%s) t",
                    (clinic_id, category, attendance_id, counter_id, clinic_id))
        record = _one(cur)
        if record is None:
            raise RuntimeError("Penerbitan tiket tidak menghasilkan data.")
        return record


def reserved_destination(connection, ticket_id: int, service_date):
    """An immutable ticket reservation pins clinic AND session; never re-select a doctor shift."""
    with connection.cursor() as cur:
        cur.execute("""SELECT s.clinic_id,c.name,s.id AS session_id
          FROM sirasa.ticket_capacity_reservations r JOIN sirasa.tickets t ON t.id=r.ticket_id
          JOIN sirasa.clinic_sessions s ON s.id=r.clinic_session_id JOIN sirasa.clinics c ON c.id=s.clinic_id
          WHERE t.id=%s AND t.service_date=%s AND s.service_date=t.service_date AND t.final_status='AKTIF'""",
          (ticket_id,service_date))
        return _one(cur)'''

SERVICES='''def list_capacity_destinations(session: UserSession, assignment_id: int):
    """Preview remaining shared quota; never writes or promises a slot."""
    _require_loket(session)
    assignment_id = _pastikan_id_positif(assignment_id, "Penugasan")
    with open_connection(load_settings()) as conn:
        repo.readonly_snapshot(conn)
        duty = _periksa_penugasan_loket(conn, session, assignment_id, lock=False)
        if not duty.can_work:
            raise LoketValidationError("Petugas belum siap menerbitkan tiket.")
        return repo.capacity_choices(conn, duty.attendance_id)


def registration_destination(session: UserSession, assignment_id: int):
    """Read-only locked destination of the currently registered ticket."""
    _require_loket(session)
    with open_connection(load_settings()) as conn:
        repo.readonly_snapshot(conn)
        duty = _periksa_penugasan_loket(conn, session, _pastikan_id_positif(assignment_id, "Penugasan"), lock=False)
        if not duty.can_work:
            raise LoketValidationError("Petugas belum siap mendaftar.")
        entry = repo.current_entry(conn, duty.counter_id, duty.work_date)
        if entry is None or entry['status'] != 'DILAYANI':
            raise LoketValidationError("Tidak ada pendaftaran yang sedang diproses.")
        destination = repo.reserved_destination(conn, int(entry['ticket_id']), entry['service_date'])
        if destination is None:
            raise LoketValidationError("Reservasi tiket tidak ditemukan. Hubungi Admin; tiket tidak dibatalkan otomatis.")
        return int(destination['clinic_id']), destination['name']
'''

REGISTER='''def _daftarkan_pasien_ke_poli(
    conn, entry: dict, counter_service_id: int,
    simulated_nik: str, full_name: str, clinic_id: int,
) -> int:
    """Honor accepted reservation even if new-ticket capacity has fallen to zero."""
    reserved = repo.reserved_destination(conn, int(entry['ticket_id']), entry['service_date'])
    if reserved is None:
        raise LoketValidationError("Reservasi tiket tidak ditemukan. Hubungi Admin.")
    if int(reserved['clinic_id']) != clinic_id:
        raise LoketValidationError("Poli tujuan sudah dikunci oleh reservasi tiket.")
    try:
        patient_id = repo.upsert_patient(conn, simulated_nik, full_name)
    except ValueError as exc:
        raise LoketValidationError(str(exc)) from exc
    return repo.enter_clinic(conn, counter_service_id, int(entry['ticket_id']),
                             patient_id, clinic_id, int(reserved['session_id']))'''

UI_TICKET='''            try:
                destinations = await self.read(loket.list_capacity_destinations, duty.assignment_id)
                available = {r['id']: r for r in destinations if r['free_slots'] > 0}
                details = [line(f"{r['name']}: {r['free_slots']} slot" + (f" — {r['reason']}" if not r['free_slots'] else ''),
                                'muted' if not r['free_slots'] else 'success') for r in destinations]
                if not available:
                    notice, failed = 'Tidak ada kapasitas tiket baru. ' + ('; '.join(dict.fromkeys(r['reason'] for r in destinations)) or 'Poli belum tersedia.'), True
                    continue
                chosen, _ = await self.view.menu(Page('Pilih Poli Tujuan', details + [line('Kapasitas diperiksa ulang saat konfirmasi.', 'muted')],
                    [Choice(f"{r['name']} · {r['free_slots']} slot", r['id']) for r in available.values()] + [BACK]))
                if chosen not in available:
                    continue
                target = available[chosen]
                if not await self.confirm('Konfirmasi Penerbitan', monitor(info, tickets=True) + [line('Poli tujuan: ' + target['name'])],
                                          f'Terbitkan satu tiket {action.title()}?'):
                    continue
                ticket = await self.read(loket.issue_ticket, duty.assignment_id, action, chosen)'''

UI_REG='''        values, notice = ['', ''], ''
        try:
            selected, target_name = await self.read(loket.registration_destination, duty.assignment_id)
        except AccessDenied:
            raise
        except ERRORS as exc:
            return '', message(exc), True
        names = {selected: target_name}
        while True:
            result = await self.view.form('Pendaftaran Pasien', patient_lines(c) + stage_lines(2) + [line('Gunakan identitas fiktif enam digit, bukan NIK asli.', 'muted'),
                line('Poli tujuan: ' + target_name + ' (terkunci)', 'title')],
                [('ID pasien (6 digit)', values[0]), ('Nama lengkap pasien', values[1])], notice=notice)
            if result is None:
                return '', 'Pengisian ditutup. Pendaftaran masih aktif.', False
            values, _ = result
            if len(values[0]) != 6 or not values[0].isascii() or not values[0].isdigit() or not 2 <= len(values[1].strip()) <= 120:
                notice = 'Isi ID tepat 6 digit dan nama 2–120 karakter.'
                continue
'''


def transform(path,s):
    if path=='app/repositories/loket_repo.py':
        return between(s,'def issue_ticket(connection,','def log_action(connection,',REPO)
    if path=='app/services/loket_service.py':
        s=one(s,'    category: str\n    counter_name: str\n','    category: str\n    counter_name: str\n    clinic_name: str = ""\n')
        s=one(s,'def issue_ticket(session: UserSession, assignment_id: int, category: str) -> Ticket:', 'def issue_ticket(session: UserSession, assignment_id: int, category: str, clinic_id: int) -> Ticket:')
        s=one(s,'    """Terbitkan satu tiket harian untuk kategori Reguler/Prioritas."""','    """Terbitkan tiket harian dengan reservasi tujuan atomik."""')
        s=one(s,'    with open_connection(load_settings()) as conn:\n        duty = _pastikan_loket_siap(conn, session, assignment_id)\n        result = repo.issue_ticket(conn, category, duty.attendance_id, duty.counter_id)',
                '    clinic_id = _pastikan_id_positif(clinic_id, "Poli")\n    with open_connection(load_settings()) as conn:\n        repo.capacity_lock(conn)\n        duty = _pastikan_loket_siap(conn, session, assignment_id)\n        result = repo.issue_ticket(conn, category, duty.attendance_id, duty.counter_id, clinic_id)')
        s=one(s,'f"Tiket {category} dari {duty.counter_code}"','f"Tiket {category} dari {duty.counter_code}; Poli {clinic_id}"')
        s=one(s,'result["category"], duty.counter_name)','result["category"], duty.counter_name, result["clinic_name"])')
        s=one(s,'def list_clinics(session: UserSession, assignment_id: int):',SERVICES+'\n\ndef list_clinics(session: UserSession, assignment_id: int):')
        s=between(s,'def _daftarkan_pasien_ke_poli(','def complete_registration(',REGISTER)
        s=one(s,'    with open_connection(load_settings()) as conn:\n        duty = _pastikan_loket_siap(conn, session, assignment_id)\n        entry, counter_service_id = _periksa_pendaftaran_berjalan(conn, duty)',
                '    with open_connection(load_settings()) as conn:\n        repo.capacity_lock(conn)\n        duty = _pastikan_loket_siap(conn, session, assignment_id)\n        entry, counter_service_id = _periksa_pendaftaran_berjalan(conn, duty)')
        return s
    if path=='app/ui/menu_loket.py':
        a='''            if not await self.confirm('Konfirmasi Penerbitan', monitor(info, tickets=True),
                                      f'Terbitkan satu tiket {action.title()}?'):
                continue
            try:
                ticket = await self.read(loket.issue_ticket, duty.assignment_id, action)'''
        s=one(s,a,UI_TICKET)
        s=one(s,"line(f'{ticket.counter_name} · {date_label(ticket.service_date)}'),", "line(f'{ticket.counter_name} · {date_label(ticket.service_date)}'),\n                   line('Poli tujuan: ' + ticket.clinic_name),")
        s=between(s,"        values, selected, notice = ['', ''], None, ''","            lines = patient_lines(c) + stage_lines(2)",UI_REG.rstrip())
        s=one(s,"line('Kapasitas akan divalidasi oleh sistem.', 'muted')", "line('Kapasitas sudah direservasi saat penerbitan tiket.', 'muted')")
        return s
    if path=='app/services/schema_contract.py':
        s=one(s,'    "operational_holidays", "operational_holiday_replan_details",','    "operational_holidays", "operational_holiday_replan_details", "ticket_capacity_reservations",')
        s=one(s,'    "guard_holiday_replan_completion_rev006",','    "guard_holiday_replan_completion_rev006",\n    "capacity_lock_rev006", "capacity_units_rev006", "capacity_quote_rev006",\n    "capacity_loket_context_rev006", "guard_capacity_reservation_rev006",\n    "require_capacity_reservation_rev006", "guard_reserved_identity_rev006",')
        return one(s,'    "check_holiday_replan_completion_rev006",','    "check_holiday_replan_completion_rev006",\n    "check_capacity_reservation_rev006", "require_capacity_reservation_rev006",\n    "guard_reserved_ticket_rev006", "guard_reserved_session_rev006", "guard_reserved_visit_rev006",')
    if path=='tests/test_rev006_release_integration_001.py':
        return one(s,'assert len(contract.EXPECTED_TABLES)==35','assert len(contract.EXPECTED_TABLES)==36')
    if path=='tests/test_loket_service.py':
        # Keep prior role/date/audit checks; update only call contract and registration fixture.
        s,n=re.subn(r's\.issue_ticket\((ADMIN|STAFF),\s*5,\s*("[A-Z]+"|\'[A-Z]+\'|category)\)',r's.issue_ticket(\1, 5, \2, 11)',s)
        if n!=7: raise ValueError(f'Loket issue test call count drift {n}')
        s=one(s,'    monkeypatch.setattr(s.repo, "issue_ticket", lambda c,cat,aid,cid:', '    monkeypatch.setattr(s.repo, "capacity_lock", lambda *a: None)\n    monkeypatch.setattr(s.repo, "issue_ticket", lambda c,cat,aid,cid,clinic:')
        s=one(s,'"id": 10, "daily_number": 1, "category": cat,','"id": 10, "daily_number": 1, "category": cat, "clinic_name": "Poli Umum",')
        s=one(s,'    monkeypatch.setattr(s.repo, "current_doctor_shift", lambda *a: (1,"Pagi"))', '    monkeypatch.setattr(s.repo, "reserved_destination", lambda *a: dict(clinic_id=11,name="Poli Umum",session_id=55))\n    monkeypatch.setattr(s.repo, "current_doctor_shift", lambda *a: pytest.fail("Tidak boleh memilih shift ulang"))')
        s=one(s,'    monkeypatch.setattr(s.repo, "get_or_create_clinic_session", lambda *a: 55)', '    monkeypatch.setattr(s.repo, "get_or_create_clinic_session", lambda *a: pytest.fail("Sesi sudah direservasi"))')
        s=one(s,'def test_pendaftaran_tanpa_dokter_ditolak(env, monkeypatch):','def test_pendaftaran_tanpa_reservasi_ditolak(env, monkeypatch):')
        s=one(s,'    monkeypatch.setattr(s.repo, "current_doctor_shift", lambda *a: None)\n    with pytest.raises(s.LoketValidationError,match="Dokter"):', '    monkeypatch.setattr(s.repo, "reserved_destination", lambda *a: None)\n    with pytest.raises(s.LoketValidationError,match="Reservasi"):')
        return s+'''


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
'''
    if path=='app/ui/loket_workspace.py':
        return one(s,"        self.footer = 'Tab / Shift+Tab Pindah | Panah Pilih Poli | Enter Pilih | Esc Batal pengisian'", "        self.footer = ('Tab / Shift+Tab Pindah | Panah Pilih Poli | Enter Pilih | Esc Batal pengisian' if clinics else 'Tab / Shift+Tab Pindah | Enter Pilih | Esc Batal pengisian')")
    if path=='tests/test_loket_repo.py':
        s=one(s,'time(8), time(12), "LOKET",','time(8), "12:00:00", "LOKET",')
        s=one(s,'    c = FakeConnection([(99, date(2026,11,16), 1, "REGULER")])\n    result = r.issue_ticket(c, "REGULER", 77, 4)', '    c = FakeConnection([(99, date(2026,11,16), 1, "REGULER", "Poli Umum")])\n    c.cur.description=[type("Col", (), {"name": x}) for x in ("id","service_date","daily_number","category","clinic_name")]\n    result = r.issue_ticket(c, "REGULER", 77, 4, 3)')
        s=one(s,'assert "sirasa.issue_counter_ticket(%s,%s,%s)" in sql','assert "sirasa.issue_counter_ticket(%s,%s,%s,%s)" in sql and result["clinic_name"]=="Poli Umum"')
        s=one(s,'assert args == ("REGULER",77,4)','assert args == (3,"REGULER",77,4,3)')
        s=one(s,'r.next_waiting(c, 1, "PRIORITAS")','r.next_waiting(c, 1, "PRIORITAS", date(2026,11,16))')
        s=one(s,'assert args == (1,"PRIORITAS")','assert args == (1,"PRIORITAS",date(2026,11,16))')
        return one(s,'r.queue_control_for_update(c)==(1,0)','r.queue_control_for_update(c,date(2026,11,16))==(1,0)')
    if path=='tests/workspace_fakes.py':
        s=one(s,'def issue(_s, _a, cat):','def issue(_s, _a, cat, clinic):')
        s=one(s,"cat, 'Loket 1')","cat, 'Loket 1', 'Poli Umum')")
        s=one(s,"('mark_missed', miss), ('issue_ticket', issue), ('list_clinics',", "('mark_missed', miss), ('issue_ticket', issue),\n                     ('registration_destination', lambda *_: (3,'Poli Umum')),\n                     ('list_capacity_destinations', lambda *_: [dict(id=3,name='Poli Umum',free_slots=2,reason='Tersedia')]), ('list_clinics',")
        return s
    if path=='tests/test_loket_auto_flow_006.py':
        return s+'''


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
'''
    raise ValueError(path)


PATHS=('app/repositories/loket_repo.py','app/services/loket_service.py','app/ui/menu_loket.py','app/ui/loket_workspace.py','app/services/schema_contract.py','tests/test_rev006_release_integration_001.py','tests/test_loket_service.py','tests/test_loket_repo.py','tests/workspace_fakes.py','tests/test_loket_auto_flow_006.py')


def build(target):
    parts=[]
    for path in PATHS:
        a=(target/path).read_bytes().decode('utf-8');b=transform(path,a);compile(b,path,'exec')
        if a==b:raise ValueError('No diff '+path)
        parts.append(f'diff --git a/{path} b/{path}\n'+''.join(unified_diff(a.splitlines(True),b.splitlines(True),fromfile='a/'+path,tofile='b/'+path)))
    return ''.join(parts).encode('utf-8')
