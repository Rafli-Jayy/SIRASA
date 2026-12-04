import os
import pytest
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
from app.services import hsc_priority_service as p
from app.services.schedule_calendar_service import build_calendar
from app.services.scheduling_rules import WIB

DAY = date(2026, 12, 8)
NOW = datetime(2026, 12, 8, 6, 0, tzinfo=WIB)


def _daily(sid=1, did=10, status='TERBUKA'):
    return dict(
        id=did,
        work_date=DAY,
        shift_id=sid,
        shift_index=1,
        status=status,
        name='Pagi',
        start_time=time(7, 0),
        end_time=time(12, 0),
        period_status='DRAFT',
    )


def _assign(aid, role, uid=10, sid=1, status='TERJADWAL'):
    return dict(
        id=aid,
        work_date=DAY,
        shift_id=sid,
        status=status,
        duty_type=role,
        user_id=uid,
        full_name=f'Staff {uid}',
        name='Pagi',
        start_time=time(7, 0),
        end_time=time(12, 0),
        location='Loc',
    )


def test_collect_issues_detects_incomplete_empty_and_conflict():
    cal = build_calendar(
        NOW,
        DAY,
        DAY + timedelta(days=6),
        [_daily(sid=1, did=10), _daily(sid=2, did=11), _daily(sid=3, did=12, status='DITUTUP')],
        [
            _assign(1, 'LOKET', uid=1, sid=1),
            _assign(2, 'DOKTER', uid=2, sid=1),
        ],
        frozenset(),
    )
    periods = [dict(staff_user_id=1, starts_at=datetime(2026, 12, 8, 8, 0), ends_at=datetime(2026, 12, 8, 10, 0))]
    issues = p._collect_issues(DAY, cal, frozenset(), periods)
    kinds = [i.kind for i in issues]
    assert 'INCOMPLETE_SHIFT' in kinds
    assert 'LEAVE_CONFLICT' in kinds
    assert 'EMPTY_SHIFT' in kinds
    inc = next(i for i in issues if i.kind == 'INCOMPLETE_SHIFT')
    assert inc.missing_roles == ('POLI',)
    assert 'kurang Poli' in inc.summary


def test_clear_day_plan_lines():
    plan = p.ClearDayPlan(DAY, 'Susun ulang jadwal mingguan', 2, 5, 4)
    lines = plan.lines()
    assert any('Belum terjadwal' in line for line in lines)
    assert any('2 shift harian' in line for line in lines)


@pytest.mark.integration
def test_integration_hsc_priority_and_clear_day_postgres():
    if os.getenv('SIRASA_RUN_PG_TESTS') != '1':
        pytest.skip('Set SIRASA_RUN_PG_TESTS=1 untuk menguji PostgreSQL lokal')
    from app.config import load_settings
    from app.db import open_connection
    from app.services import hsc_service as hsc
    from app.session import UserSession

    with open_connection(load_settings()) as conn:
        row = conn.execute(
            "SELECT id, username, full_name, role FROM sirasa.users WHERE role='ADMIN' AND is_active ORDER BY id LIMIT 1"
        ).fetchone()
        assert row, 'Memerlukan minimal 1 akun ADMIN aktif di PostgreSQL.'
        admin = UserSession(*row)

    # 1. Uji read-only langsung ke PostgreSQL
    today = datetime.now(WIB).date()
    summary = hsc.day_summary(admin, today)
    assert summary['day'] == today
    assert isinstance(summary['shifts'], list)
    issues = p.scan_issues(admin)
    assert isinstance(issues, tuple)
    hist = hsc.history(admin)
    assert isinstance(hist, list)

    # 2. Uji SQL constraint & urutan DELETE (rollback otomatis, tidak mengubah DB asli)
    test_day = date(2099, 12, 31)
    with open_connection(load_settings()) as conn:
        try:
            snap = hsc.repo.snapshot(conn, test_day)
            assert 'shifts' in snap and 'duties' in snap
            conn.execute(
                "UPDATE sirasa.duty_assignments SET replaces_assignment_id=NULL WHERE work_date=%s AND replaces_assignment_id IS NOT NULL",
                (test_day,),
            )
            conn.execute("DELETE FROM sirasa.duty_assignments WHERE work_date=%s", (test_day,))
            conn.execute("DELETE FROM sirasa.daily_shifts WHERE work_date=%s AND shift_index IS NULL", (test_day,))
            conn.execute("UPDATE sirasa.daily_shifts SET status='DITUTUP' WHERE work_date=%s AND shift_index IS NOT NULL", (test_day,))
            conn.execute("DELETE FROM sirasa.operational_day_overrides WHERE service_date=%s", (test_day,))
        finally:
            conn.rollback()
