"""Edit stored daily hours; never edit master, staff or facility rows."""
from .scheduling_rules import format_shift_clock
from dataclasses import dataclass
from datetime import date
from ..repositories import shift_time_edit_repo as repo
from ..repositories import holiday_repo
from ..utils.permissions import require_role
from . import shift_change_service as base
from .scheduling_rules import WIB, validate_normal_change


@dataclass(frozen=True)
class Plan:
    impact: base.Impact
    duties: tuple
    blockers: tuple

    @property
    def valid(self):
        return not self.blockers and self.impact.valid


def _prepare(conn, session, day, daily_id, start, end):
    base.management._authorized(conn, session)
    if not repo.source_ready() or not repo.database_ready(conn):
        raise ValueError('Integrasi pembaca jam dan migrasi edit jam belum terverifikasi. Simpan dinonaktifkan.')
    if type(day) is not date or type(daily_id) is not int or daily_id <= 0:
        raise ValueError('Identitas shift tidak valid.')
    if day in holiday_repo.dates(conn, day, day):
        raise ValueError('Tanggal merupakan hari libur aktif. Jam shift tidak dapat diubah.')
    now = base.generator.database_now(conn).astimezone(WIB)
    duties = base.repo.duties(conn, day)
    impact = base.read_impact(conn, now, day, daily_id, start, end, duties=duties)
    blockers = list(impact.blockers)
    if repo.date_has_tickets(conn, day):
        blockers.append('Tanggal sudah memiliki tiket. Perubahan normal ditolak.')
    return Plan(impact, tuple(tuple(sorted(d.items())) for d in duties), tuple(blockers))


def preview(session, day, daily_id, start, end):
    require_role(session, 'ADMIN')
    with base.management._connect() as conn:
        base.inputs.begin_read_only(conn)
        return _prepare(conn, session, day, daily_id, start, end)


def save(session, expected, *, confirmed=False):
    base.management._require_confirmed(session, confirmed)
    if not isinstance(expected, Plan) or not expected.valid:
        raise ValueError('Rancangan perubahan tidak valid.')
    i = expected.impact
    with base.management._connect() as conn:
        repo.lock(conn)
        fresh = _prepare(conn, session, i.day, i.daily_id, i.new.start_time, i.new.end_time)
        if not fresh.valid or fresh != expected:
            raise ValueError('Jadwal atau dampak berubah. Periksa ulang.')
        repo.update_time(conn, fresh.impact)
        base.management.repo.audit(conn, session.user_id, 'UPDATE', 'daily_shifts', i.daily_id,
            f'{i.day}: {i.old.start_time:%H:%M}–{format_shift_clock(i.old.end_time, end=True)} -> {i.new.start_time:%H:%M}–{format_shift_clock(i.new.end_time, end=True)}')
        validate_normal_change(base.generator.database_now(conn), old=i.old, new=i.new)
        base.management.pub.notify_admin(conn)
    return i.daily_id
