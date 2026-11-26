"""Snapshot kontekstual ADMIN tanpa dependensi mesin penjadwalan.

Monitoring/check-in hanya membaca catatan penugasan yang sudah ada. Tidak
membuat atau memodifikasi penugasan, shift, ataupun sesi layanan.
"""
from ..config import load_settings
from ..db import open_connection
from ..utils.permissions import require_role
from ..repositories import admin_repo, admin_monitor_repo as monitor, admin_dashboard_repo as repo
from ..repositories.loket_repo import readonly_snapshot
from . import admin_service as admin
from .admin_monitor_service import summarize_attendance, operational_day

# Setelah penjadwalan dicabut, tidak ada lagi halaman weekly/daily/schedules.
MASTER = ('users', 'counters', 'clinics', 'rooms', 'shifts')
KINDS = (*MASTER, 'facilities', 'monitor', 'history')


def snapshot(session, kind):
    require_role(session, 'ADMIN')
    if kind not in KINDS:
        raise admin.AdminValidationError('Dashboard tidak dikenal.')
    with open_connection(load_settings()) as conn:
        readonly_snapshot(conn)
        admin._authorize(conn, session)
        now = monitor.clock(conn)
        day = operational_day(conn, now) if kind == 'monitor' else now.date()
        data = dict(day=day, now=now)
        if kind in MASTER:
            data['rows'] = admin_repo.list_records(conn, kind)
        elif kind == 'facilities':
            data['groups'] = {
                k: admin_repo.list_records(conn, k)
                for k in ('counters', 'clinics', 'rooms')
            }
        elif kind == 'monitor':
            data['totals'] = monitor.totals(conn, day)
            data['attendance'] = summarize_attendance(monitor.attendance(conn, day), now)
            data['queue'] = repo.queue_counts(conn, day)
            data['old_claims'] = repo.old_claims(conn, day)
        elif kind == 'history':
            data['counts'] = {
                k: repo.history_counts(conn, k, day) for k in monitor.HISTORY
            }
            data['recent'] = {
                k: monitor.history(conn, k, day)[:1]
                for k in ('service', 'calls', 'tts', 'activity')
            }
        return data


def history(session, kind, day=None):
    require_role(session, 'ADMIN')
    if kind not in monitor.HISTORY:
        raise admin.AdminValidationError('Jenis riwayat tidak dikenal.')
    with open_connection(load_settings()) as conn:
        readonly_snapshot(conn)
        admin._authorize(conn, session)
        day = monitor.clock(conn).date() if day is None else admin._date(day, 'Tanggal riwayat')
        rows = monitor.history(conn, kind, day)
        return dict(
            day=day,
            rows=rows[:100],
            truncated=len(rows) > 100,
            counts=repo.history_counts(conn, kind, day),
        )
