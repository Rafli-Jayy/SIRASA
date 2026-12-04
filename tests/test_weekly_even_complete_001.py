import os
from collections import Counter
from datetime import date, datetime, time, timedelta
import pytest

from app.services import routine_allocation_service as alloc
from app.services import routine_publish_service as pub
from app.services.routine_schedule_service import RoutineShift
from app.services.scheduling_rules import WIB

NOW = datetime(2026, 12, 4, 15, 0, tzinfo=WIB)


def _masters():
    return (
        dict(id=1, name='Pagi', start_time=time(7, 0), end_time=time(12, 0), is_active=True),
        dict(id=2, name='Siang', start_time=time(12, 30), end_time=time(17, 0), is_active=True),
    )


def _locations():
    return (
        dict(id=1, name='Loket 1', duty_type='LOKET', is_active=True),
        dict(id=2, name='Poli Umum', duty_type='POLI', is_active=True),
        dict(id=3, name='Ruang Dokter 1', duty_type='DOKTER', is_active=True),
    )


def _staff():
    # 3 staff per role -> across 7 days (1 shift/day = 7 assignments/role),
    # load must balance evenly as 2, 2, 3 shifts per person (selisih maksimal 1).
    rows = []
    uid = 1
    for role in ('LOKET', 'POLI', 'DOKTER'):
        for _ in range(3):
            rows.append(dict(id=uid, role=role))
            uid += 1
    return tuple(rows)


def test_next_week_schedule_is_complete_and_evenly_distributed():
    days = alloc.target_dates(NOW.date(), 'next')
    assert len(days) == 7

    masters = _masters()
    routine_rows = tuple(
        RoutineShift(wd, 1, 'Pagi', time(7, 0), time(12, 0))
        for wd in range(1, 8)
    )
    versions = ((days[0], routine_rows),)
    staff = _staff()
    doctor_ids = tuple(s['id'] for s in staff if s['role'] == 'DOKTER')

    plans = alloc.build_preview(
        days,
        now=NOW,
        versions=versions,
        masters=masters,
        locations=_locations(),
        room_clinics={3: 2},
        staff=staff,
        periods=(),
        eligibility={3: doctor_ids},
        protected={},
        existing=(),
    )

    assert len(plans) == 7
    role_counts = {role: Counter({s['id']: 0 for s in staff if s['role'] == role}) for role in ('LOKET', 'POLI', 'DOKTER')}

    for day_plan in plans:
        assert day_plan.state == 'ADA USULAN'
        used_today = set()
        for sp in day_plan.shifts:
            active_facs = [f for f in sp.facilities if f.user_id is not None]
            assert pub.has_complete_chain(active_facs), f'Shift {sp.shift.name} pada {day_plan.day} tidak lengkap'
            for f in active_facs:
                assert f.user_id not in used_today, '1 petugas tidak boleh 2 shift di hari yang sama'
                used_today.add(f.user_id)
                role_counts[f.role][f.user_id] += 1

    for role, counts in role_counts.items():
        vals = list(counts.values())
        assert min(vals) >= 2 and max(vals) - min(vals) <= 1, f'Pembagian {role} tidak merata: {counts}'


@pytest.mark.integration
def test_integration_next_week_schedule_complete_against_postgres():
    if os.getenv('SIRASA_RUN_PG_TESTS') != '1':
        pytest.skip('Set SIRASA_RUN_PG_TESTS=1 untuk menguji PostgreSQL lokal')
    from app.config import load_settings
    from app.db import open_connection
    from app.session import UserSession

    with open_connection(load_settings()) as conn:
        row = conn.execute(
            "SELECT id, username, full_name, role FROM sirasa.users WHERE role='ADMIN' AND is_active ORDER BY id LIMIT 1"
        ).fetchone()
        assert row, 'Memerlukan akun ADMIN aktif di PostgreSQL.'
        admin = UserSession(*row)

    days = pub.dates(admin, 'next')
    assert len(days) == 7
    plan = pub.preview(admin, pub.Request(days))

    for day_plan in plan.days:
        if day_plan.state != 'ADA USULAN':
            continue
        for sp in day_plan.shifts:
            active_facs = [f for f in sp.facilities if f.user_id is not None]
            if active_facs:
                assert pub.has_complete_chain(active_facs), (
                    f'{day_plan.day} {sp.shift.name} belum lengkap: {active_facs}'
                )
