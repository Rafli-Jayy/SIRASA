"""01G1: monitor rencana harian dan cakupan periode, tanpa perubahan DB.

Tidak ada identitas/index shift harian atau periode terbit persisten pada
schema saat ini. Status di sini diturunkan dari kebutuhan dan penugasan aktif.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from ..repositories import scheduling_inputs_repo as inputs
from ..repositories import scheduling_generator_repo as repo
from ..utils.permissions import require_role
from . import scheduling_management_service as management
from . import scheduling_generator_service as generator
from .scheduling_inputs_service import _load_week_snapshot, WeekInputs
from .scheduling_rules import WIB, next_period_reminder_due, week_bounds


@dataclass(frozen=True)
class WeekMonitor:
    observed_at: datetime
    plan: generator.SchedulePreview
    outside: tuple[generator.ExistingDuty, ...]

    @property
    def coverage(self) -> str:
        if self.outside:
            return 'PERLU REVIEW'
        if not self.plan.slots:
            return 'TIDAK ADA KEBUTUHAN'
        if all(p.state == 'TUTUP' for p in self.plan.slots):
            return 'SEMUA SLOT TUTUP'
        if all(p.state in ('TERPENUHI_EXISTING', 'TUTUP') for p in self.plan.slots):
            return 'TERISI SESUAI VALIDASI'
        return 'BELUM LENGKAP / PERLU REVIEW'

    @property
    def counts(self) -> tuple[int, int, int, int]:
        """Needed, assigned in positive slots, closed slots, outside assignments.

        Counts are not attendance, capacity, or proof of publication.
        Excess assignments are not capped; inspect each slot for conflicts.
        """
        return (sum(p.slot.needed for p in self.plan.slots),
                sum(len(p.existing_ids) for p in self.plan.slots if p.slot.needed > 0),
                sum(p.state == 'TUTUP' for p in self.plan.slots), len(self.outside))

    def slots_on(self, day: date) -> tuple[generator.SlotPreview, ...]:
        # Master time order, not a fixed published index or operational rank.
        return tuple(sorted((p for p in self.plan.slots if p.slot.day == day),
                            key=lambda p: (p.slot.window is None,
                                p.slot.window.starts_at if p.slot.window else self.observed_at,
                                p.slot.shift_id, p.slot.duty_type, p.slot.location_id)))


@dataclass(frozen=True)
class PeriodMonitor:
    current: WeekMonitor
    following: WeekMonitor

    @property
    def reminder_due(self) -> bool:
        return next_period_reminder_due(self.current.observed_at, self.current.plan.end,
            next_period_ready=self.following.coverage == 'TERISI SESUAI VALIDASI')


def build_monitor(snapshot: WeekInputs, now: datetime, existing=(), doctor_mapping=None, *, stored_windows=()) -> WeekMonitor:
    # Neighbors affect validation, not the displayed assignment counts.
    existing = tuple(existing)
    plan = generator.build_schedule_preview(snapshot, now=now, existing=existing,
                                            stored_windows=stored_windows,
                                            doctor_room_eligibility=doctor_mapping)
    keys = {(s.day, s.duty_type, s.shift_id, s.location_id) for s in snapshot.slots}
    outside = tuple(sorted((e for e in existing if snapshot.begin <= e.window.work_date <= snapshot.end and e.key not in keys),
                           key=lambda e: (e.window.starts_at, e.assignment_id)))
    return WeekMonitor(now.astimezone(WIB), plan, outside)


def _load(conn, session, day, now):
    snapshot = _load_week_snapshot(conn, session, day)
    existing, windows = generator.read_neighbor_context(conn, snapshot.begin, snapshot.end)
    return build_monitor(snapshot, now, existing, generator._doctor_mapping(conn, snapshot), stored_windows=windows)


def read_week(session, day: date | None = None) -> WeekMonitor:
    require_role(session, 'ADMIN')
    if day is not None:
        week_bounds(day)
    with management._connect() as conn:
        inputs.begin_read_only(conn)
        management._authorized(conn, session)
        now = repo.database_now(conn).astimezone(WIB)
        return _load(conn, session, day if day is not None else now.date(), now)


def read_periods(session) -> PeriodMonitor:
    require_role(session, 'ADMIN')
    with management._connect() as conn:
        inputs.begin_read_only(conn)
        management._authorized(conn, session)
        now = repo.database_now(conn).astimezone(WIB)
        return PeriodMonitor(_load(conn, session, now.date(), now),
                             _load(conn, session, now.date()+timedelta(days=7), now))
