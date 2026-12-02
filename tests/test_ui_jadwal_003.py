"""Contract of the current schedule entry point (01D2 + FLOW-004).

The removed ScheduleHubController and its historical installer are not runtime
APIs. Tests exercise current routing, saved calendar, and history guards.
"""
import asyncio
from copy import deepcopy
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from app.ui.admin_scheduling_01d2 import SchedulingController
from app.ui.admin_controller import AdminController
from app.ui.admin_preview import PreviewService
from test_admin_workspace_019 import SESSION, View
from test_schedule_calendar_003 import report, DAY, cal, assignment
from test_routine_publish_004 import ui004


def test_schedule_entry_and_back_without_writes():
    service = PreviewService()
    before = deepcopy(service.rows)
    view = View(['back'])
    asyncio.run(SchedulingController(AdminController(SESSION, view, service)).choose())
    assert [k for k,_ in view.pages[0].choices] == ['wizard','monitor','availability','settings','back']
    assert service.rows == before


@pytest.mark.parametrize('action,module,cls', [
    ('wizard','admin_schedule_flow_004','ScheduleFlowController'),
    ('monitor','admin_schedule_flow_004','ScheduleCalendarController'),
    ('availability','admin_staff_availability_01f1','StaffAvailabilityController'),
])
def test_route_current_controller(monkeypatch, action, module, cls):
    from importlib import import_module
    target = getattr(import_module('app.ui.'+module), cls)
    choose = AsyncMock()
    monkeypatch.setattr(target, 'choose', choose)
    view = View([action,'back'])
    service = PreviewService()
    before = deepcopy(service.rows)
    asyncio.run(SchedulingController(AdminController(SESSION, view, service)).choose())
    choose.assert_awaited_once()
    assert service.rows == before


def test_settings_keeps_current_and_legacy_routes():
    view = View(['settings','legacy','back','back','back'])
    asyncio.run(SchedulingController(AdminController(SESSION, view, PreviewService())).choose())
    assert [k for k,_ in view.pages[1].choices] == ['routine','shifts','legacy','back']
    assert [k for k,_ in view.pages[2].choices] == ['patterns','preview','manual','back']


class CalendarParent:
    def __init__(self, data, actions, forms=()):
        self.data = data
        self.view = View(actions, forms)
        self.calls = []

    async def call(self, fn, *args, **kwargs):
        assert fn is cal.read_week  # no write permitted in these scenarios
        self.calls.append(args)
        return self.data


def test_calendar_saved_rows_and_history(ui004):
    data = report(assign=[assignment(), assignment(status='DIBATALKAN')])
    p = CalendarParent(data, [DAY, ('shift',4), 'staff','back','back','back','back'])
    asyncio.run(ui004.ScheduleCalendarController(p).choose(DAY))
    assert p.view.pages[0].title == 'JADWAL PELAYANAN'
    assert p.view.pages[1].title == 'JADWAL HARIAN'
    assert 'Petugas fiktif' in str(p.view.pages[3].cards)
    assert data.on(DAY)[0].counts == (0,0,1)
    assert len(data.on(DAY)[0].assignments) == 2


def test_calendar_empty_state(ui004):
    p = CalendarParent(report(rows=[], assign=[]), ['back'])
    asyncio.run(ui004.ScheduleCalendarController(p).day(DAY))
    assert 'create' in dict(p.view.pages[0].choices)
    assert not p.view.pages[0].table_rows


def test_calendar_invalid_date_stays_in_week(ui004):
    # Fake Page/Field fixture has the same controller contract but no real terminal.
    p = CalendarParent(report(), ['date','back','back'], [{'day':'salah'}])
    asyncio.run(ui004.ScheduleCalendarController(p).choose(DAY))
    assert p.view.pages[1].title == 'TANGGAL TIDAK VALID'
    assert p.view.pages[2].title == 'JADWAL PELAYANAN'
    assert p.calls == [(DAY,), (p.data.begin,)]
