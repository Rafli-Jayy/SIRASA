"""Read-only list for workspace ADMIN, without modifying 02B storage API."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from ..config import load_settings
from ..db import open_connection
from ..repositories import admin_repo, staff_availability_repo_02b as repo
from ..utils.permissions import require_role
from .admin_service import _authorize, _date
from .staff_availability_rules_02a import AvailabilityRuleError
from .staff_availability_store_02b import _affected, _record_to_unavailable


@dataclass(frozen=True)
class AvailabilityList:
    first: date
    last: date
    rows: tuple[dict, ...]
    assignment_ids_needing_review: tuple[int, ...]


def list_active(session, first, last):
    """Satu snapshot read-only untuk daftar catatan dan penugasan terdampak."""
    require_role(session, 'ADMIN')
    first, last = _date(first, 'Tanggal awal'), _date(last, 'Tanggal akhir')
    if type(first) is not date or type(last) is not date or last < first:
        raise AvailabilityRuleError('Rentang tanggal tidak valid.')
    if (last - first).days >= 31:
        raise AvailabilityRuleError('Rentang daftar maksimal 31 hari.')
    try:
        end = datetime.combine(last + timedelta(days=1), time.min)
    except OverflowError as exc:
        raise AvailabilityRuleError('Tanggal akhir di luar jangkauan.') from exc
    start = datetime.combine(first, time.min)
    with open_connection(load_settings()) as connection:
        with connection.cursor() as cur:
            cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        _authorize(connection, session)
        records = repo.active_in_period(connection, start, end)
        names = {row['id']: row for row in admin_repo.list_records(connection, 'users')}
        exceptions = tuple(_record_to_unavailable(row) for row in records)
        impacted = _affected(connection, exceptions, first, last)
        rows = tuple({**r,
                      'staff_name': names.get(r['staff_user_id'], {}).get('full_name', 'Petugas'),
                      'role': names.get(r['staff_user_id'], {}).get('role', '—')}
                     for r in records)
        return AvailabilityList(first, last, rows, impacted)
