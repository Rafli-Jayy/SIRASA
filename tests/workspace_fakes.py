"""Test doubles khusus controller; tidak pernah membuka DB."""
import asyncio
from dataclasses import replace
from datetime import time, date
from app.session import UserSession
from app.services.loket_service import Duty, Ticket
from app.ui import menu_loket as ui

SESSION = UserSession(7, 'Jaya', 'Rafli Wijaya', 'LOKET')
ACTIVE = Duty(4, 2, 'LK01', 'Loket 1', 'Pagi', time(8), time(12), True, 9, False, 'AKTIF', True, True)
UNATTENDED = replace(ACTIVE, attendance_id=None, availability=None)


def current(status='DIPANGGIL', attempt=1, number=1, cycle=1):
    return dict(queue_id=number, daily_number=number, category='REGULER', status=status,
                call_cycles=cycle, **({'attempt': attempt} if status == 'DIPANGGIL' else {}))


def info(**changes):
    return dict(dict(current=None, waiting_reguler=0, waiting_prioritas=0, suspended=0,
                     total_issued=0, last_number=0, can_work=True), **changes)


def choices(page):
    return [c.value for c in page.choices]


class View:
    def __init__(self, actions=(), forms=()):
        self.actions = iter(actions)
        self.forms = iter(forms)
        self.pages = []
        self.form_pages = []
        self.location = ''
        self.shift = ''

    async def menu(self, page, load=None):
        self.pages.append(page)
        action = next(self.actions)
        assert action is None or action in choices(page), (page.title, action, choices(page))
        return action, page.data

    async def form(self, title, lines, fields, **kwargs):
        self.form_pages.append((title, lines, fields, kwargs))
        return next(self.forms)

    def controller(self):
        return ui.LoketController(SESSION, self)

    def run(self, method='run', *args):
        return asyncio.run(getattr(self.controller(), method)(*args))


def service(monkeypatch, *, start=None, waiting=2):
    state = dict(current=start, waiting=waiting, calls=0, recalls=0, begun=0, completed=0, issued=0, suspended=0, missed=0)
    def read(*_):
        return info(current=dict(state['current']) if state['current'] else None, waiting_reguler=state['waiting'],
                    total_issued=state['issued'], last_number=state['issued'], suspended=state['suspended'])
    def call(*_):
        assert not state['current'] and state['waiting'] > 0
        state['calls'] += 1
        state['waiting'] -= 1
        state['current'] = current(number=state['calls'])
    def recall(*_):
        assert state['current']['status'] == 'DIPANGGIL'
        state['recalls'] += 1
        state['current']['attempt'] += 1
    def begin(*_):
        assert state['current']['status'] == 'DIPANGGIL'
        state['begun'] += 1
        state['current']['status'] = 'DILAYANI'
        state['current'].pop('attempt', None)
        return state['current']['daily_number']
    def complete(*_):
        assert state['current']['status'] == 'DILAYANI'
        state['completed'] += 1
        number = state['current']['daily_number']
        state['current'] = None
        return number
    def miss(*_):
        assert state['current']['attempt'] == 3
        state['missed'] += 1
        state['current'] = None
        return 'Nomor dimundurkan.'
    def issue(_s, _a, cat, clinic):
        state['issued'] += 1
        return Ticket(state['issued'], date(2026,11,20), cat, 'Loket 1', 'Poli Umum')
    for fn, impl in [('queue_status', read), ('call_next', call), ('recall_current', recall),
                     ('begin_registration', begin), ('complete_registration', complete),
                     ('mark_missed', miss), ('issue_ticket', issue),
                     ('registration_destination', lambda *_: (3,'Poli Umum')),
                     ('list_capacity_destinations', lambda *_: [dict(id=3,name='Poli Umum',loket_free=7,poli_free=5,doctor_free=2,free_slots=2,reason='Tersedia')]), ('list_clinics', lambda *_: [(3,'Poli Umum'),(4,'Poli Gigi')])]:
        monkeypatch.setattr(ui.loket, fn, impl)
    return state


def dashboard_reads(monkeypatch):
    # This fixture represents a login with no older unclosed shift.
    monkeypatch.setattr(ui.checkout,'pending',lambda *_:[])
    def duty(session, assignment_id):
        return next(d for d in ui.loket.list_duties(session) if d.assignment_id == assignment_id)
    monkeypatch.setattr(ui.loket, 'dashboard_status', lambda sess, ident: info(duty=duty(sess, ident), upcoming=[]))
    monkeypatch.setattr(ui.loket, 'duty_details', lambda sess, ident: (duty(sess, ident), dict(success=0,active=0,failed=0)))
