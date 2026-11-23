"""Rincian Loket untuk Admin; layanan baca-saja tanpa perubahan status/DB."""

from . import admin_service as admin
from ..config import load_settings
from ..db import open_connection
from ..repositories import admin_monitor_detail_repo as detail_repo
from ..repositories import admin_monitor_repo as monitor_repo
from ..repositories.loket_repo import readonly_snapshot
from ..utils.permissions import require_role


def snapshot(session, counter_id: int) -> dict:
    require_role(session, 'ADMIN')
    if type(counter_id) is not int or counter_id <= 0:
        raise admin.AdminValidationError('Identitas Loket tidak valid.')
    with open_connection(load_settings()) as connection:
        readonly_snapshot(connection)
        admin._authorize(connection, session)
        now = monitor_repo.clock(connection)
        counter = detail_repo.counter_snapshot(connection, counter_id)
        if counter is None:
            raise admin.AdminValidationError('Loket tidak ditemukan.')
        events = detail_repo.recent_events(connection, counter_id, now.date())
        return dict(now=now, day=now.date(), counter=counter, events=events)
