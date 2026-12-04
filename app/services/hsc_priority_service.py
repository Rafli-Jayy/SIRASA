"""Priority issue scanner & atomic fixer for Kendali khusus (HSC)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from ..config import load_settings
from ..db import open_connection
from ..repositories import holiday_repo
from ..repositories import routine_allocation_repo as alloc_repo
from ..repositories import schedule_calendar_repo as cal_repo
from ..repositories import scheduling_generator_repo as gen_repo
from ..repositories import scheduling_inputs_repo as inputs_repo
from ..repositories import scheduling_management_repo as mgmt_repo
from ..repositories import scheduling_publication_repo as pub_repo
from ..utils.permissions import require_role
from . import hsc_service as hsc
from .schedule_calendar_service import build_calendar
from .scheduling_rules import ShiftWindow, format_shift_clock


@dataclass(frozen=True)
class PriorityIssue:
    kind: str  # 'INCOMPLETE_SHIFT' | 'EMPTY_SHIFT' | 'LEAVE_CONFLICT'
    day: date
    shift_id: int
    daily_id: int | None
    shift_name: str
    start_time: time
    end_time: object
    counts: tuple[int, int, int]
    missing_roles: tuple[str, ...]
    summary: str
    conflict_assignment_id: int | None = None
    conflict_staff_name: str = ''
    conflict_role: str = ''


@dataclass(frozen=True)
class ProposedAssignment:
    role: str
    location_id: int
    location_name: str
    user_id: int
    staff_name: str


@dataclass(frozen=True)
class PriorityFixPlan:
    issue: PriorityIssue
    fix_mode: str  # 'AUTO_FILL' | 'CLOSE_SHIFT' | 'CANCEL_CONFLICT'
    reason: str
    proposed: tuple[ProposedAssignment, ...] = ()
    cancel_count: int = 0

    def lines(self) -> list[str]:
        i = self.issue
        header = f"{i.day:%d/%m/%Y} · {i.shift_name} ({i.start_time:%H:%M}–{format_shift_clock(i.end_time, end=True)} WIB)"
        lines = [header, f"Masalah: {i.summary}", f"Alasan: {self.reason}"]
        if self.fix_mode == 'AUTO_FILL':
            for p in self.proposed:
                lines.append(f"+ {p.role}: {p.staff_name} ({p.location_name})")
        elif self.fix_mode == 'CLOSE_SHIFT':
            lines.append(f"Shift akan ditutup dan {self.cancel_count} penugasan aktif dibatalkan.")
        elif self.fix_mode == 'CANCEL_CONFLICT':
            lines.append(f"Penugasan {i.conflict_staff_name} ({i.conflict_role}) akan dibatalkan.")
            for p in self.proposed:
                lines.append(f"+ Pengganti {p.role}: {p.staff_name} ({p.location_name})")
        lines.append("Riwayat tetap tersimpan dan perubahan dicatat ke audit.")
        return lines


def _collect_issues(today: date, week_cal, holidays, periods) -> tuple[PriorityIssue, ...]:
    issues: list[PriorityIssue] = []
    holiday_set = set(holidays)
    for shift in week_cal.shifts:
        if shift.day < today or shift.day in holiday_set or shift.status == 'DITUTUP':
            continue
        counts = shift.counts
        active = shift.active
        if not active:
            if shift.daily_id is not None and shift.status == 'TERBUKA':
                issues.append(PriorityIssue(
                    kind='EMPTY_SHIFT',
                    day=shift.day,
                    shift_id=shift.shift_id,
                    daily_id=shift.daily_id,
                    shift_name=shift.name,
                    start_time=shift.start,
                    end_time=shift.end,
                    counts=counts,
                    missing_roles=('LOKET', 'POLI', 'DOKTER'),
                    summary='Shift terbuka tanpa petugas (0/0/0)',
                ))
            continue

        missing = tuple(
            role for role, count in zip(('LOKET', 'POLI', 'DOKTER'), counts) if count == 0
        )
        if missing:
            l, p, d = counts
            missing_text = ', '.join(r.title() for r in missing)
            issues.append(PriorityIssue(
                kind='INCOMPLETE_SHIFT',
                day=shift.day,
                shift_id=shift.shift_id,
                daily_id=shift.daily_id,
                shift_name=shift.name,
                start_time=shift.start,
                end_time=shift.end,
                counts=counts,
                missing_roles=missing,
                summary=f'Belum lengkap (L:{l} P:{p} D:{d}) · kurang {missing_text}',
            ))

        window = ShiftWindow(shift.day, shift.start, shift.end)
        w_start = window.starts_at.replace(tzinfo=None)
        w_end = window.ends_at.replace(tzinfo=None)
        unavail_uids = {
            r['staff_user_id']
            for r in periods
            if r['starts_at'] < w_end and r['ends_at'] > w_start
        }
        for a in active:
            if a.get('user_id') in unavail_uids:
                issues.append(PriorityIssue(
                    kind='LEAVE_CONFLICT',
                    day=shift.day,
                    shift_id=shift.shift_id,
                    daily_id=shift.daily_id,
                    shift_name=shift.name,
                    start_time=shift.start,
                    end_time=shift.end,
                    counts=counts,
                    missing_roles=(),
                    summary=f"Bentrok izin: {a['full_name']} ({a['duty_type']})",
                    conflict_assignment_id=a['id'],
                    conflict_staff_name=a['full_name'],
                    conflict_role=a['duty_type'],
                ))
    return tuple(issues)


def scan_issues(session, *, horizon_days: int = 14) -> tuple[PriorityIssue, ...]:
    require_role(session, 'ADMIN')
    with open_connection(load_settings()) as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        hsc._authorize(conn, session)
        today = hsc.repo.now(conn).astimezone(hsc.WIB).date()
        end = today + timedelta(days=horizon_days)
        daily, assignments = cal_repo.read(conn, today, end)
        holidays = holiday_repo.dates(conn, today, end)
        periods = inputs_repo.unavailability(
            conn,
            datetime.combine(today, time.min),
            datetime.combine(end + timedelta(days=2), time.min),
        )
        cal = build_calendar(datetime.combine(today, time.min, hsc.WIB), today, end, daily, assignments, holidays)
        return _collect_issues(today, cal, holidays, periods)


def _find_autofill_candidates(conn, issue: PriorityIssue, missing_roles: tuple[str, ...]) -> tuple[ProposedAssignment, ...]:
    staff = inputs_repo.active_staff(conn)
    names = alloc_repo.staff_names(conn)
    locations = inputs_repo.locations(conn)
    rooms = {r['id']: r['clinic_id'] for r in alloc_repo.rooms(conn)}
    eligibility = gen_repo.doctor_room_eligibility(conn)
    periods = inputs_repo.unavailability(
        conn,
        datetime.combine(issue.day, time.min),
        datetime.combine(issue.day + timedelta(days=2), time.min),
    )
    window = ShiftWindow(issue.day, issue.start_time, issue.end_time)
    w_start = window.starts_at.replace(tzinfo=None)
    w_end = window.ends_at.replace(tzinfo=None)
    unavail = {
        r['staff_user_id']
        for r in periods
        if r['starts_at'] < w_end and r['ends_at'] > w_start
    }

    day_duties = gen_repo.existing_assignments(conn, issue.day, issue.day)
    used_uids = {d['user_id'] for d in day_duties}
    shift_duties = [d for d in day_duties if d['shift_id'] == issue.shift_id]
    active_clinics = {d['clinic_id'] for d in shift_duties if d['duty_type'] == 'POLI' and d.get('clinic_id')}

    proposed: list[ProposedAssignment] = []
    # Process LOKET and POLI before DOKTER so active_clinics includes newly assigned POLI
    ordered_roles = [r for r in ('LOKET', 'POLI', 'DOKTER') if r in missing_roles]
    for role in ordered_roles:
        locs = sorted(
            (l for l in locations if l['duty_type'] == role and l['is_active']),
            key=lambda l: l['id'],
        )
        pool = sorted(
            (s for s in staff if s['role'] == role and s['id'] not in used_uids and s['id'] not in unavail),
            key=lambda s: s['id'],
        )
        picked: ProposedAssignment | None = None
        if role in ('LOKET', 'POLI'):
            if locs and pool:
                loc = locs[0]
                u = pool[0]
                picked = ProposedAssignment(role, loc['id'], loc['name'], u['id'], names.get(u['id'], f"Petugas #{u['id']}"))
                if role == 'POLI':
                    active_clinics.add(loc['id'])
        else:
            for loc in locs:
                clinic_id = rooms.get(loc['id'])
                if active_clinics and clinic_id not in active_clinics:
                    continue
                eligible_ids = set(eligibility.get(loc['id'], ()))
                cand = next((u for u in pool if u['id'] in eligible_ids), None)
                if cand is not None:
                    picked = ProposedAssignment(role, loc['id'], loc['name'], cand['id'], names.get(cand['id'], f"Petugas #{cand['id']}"))
                    break
        if picked is None:
            raise ValueError(
                f"Tidak ada kandidat {role} yang tersedia/eligible pada {issue.day:%d/%m/%Y} shift {issue.shift_name}. Gunakan opsi Tutup shift."
            )
        used_uids.add(picked.user_id)
        proposed.append(picked)
    return tuple(proposed)


def preview_fix(session, issue: PriorityIssue, fix_mode: str, reason: str) -> PriorityFixPlan:
    require_role(session, 'ADMIN')
    if not isinstance(issue, PriorityIssue):
        raise ValueError('Masalah tidak valid.')
    if not isinstance(reason, str) or not reason.isprintable() or not 3 <= len(reason.strip()) <= 150:
        raise ValueError('Alasan wajib 3–150 karakter.')
    reason = reason.strip()

    with open_connection(load_settings()) as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        hsc._authorize(conn, session)
        if fix_mode == 'AUTO_FILL':
            if issue.kind not in ('INCOMPLETE_SHIFT', 'EMPTY_SHIFT'):
                raise ValueError('Mode lengkapi otomatis hanya untuk shift belum lengkap atau kosong.')
            proposed = _find_autofill_candidates(conn, issue, issue.missing_roles)
            return PriorityFixPlan(issue, fix_mode, reason, proposed=proposed)
        if fix_mode == 'CLOSE_SHIFT':
            if issue.kind not in ('INCOMPLETE_SHIFT', 'EMPTY_SHIFT'):
                raise ValueError('Mode tutup shift hanya untuk shift belum lengkap atau kosong.')
            day_duties = gen_repo.existing_assignments(conn, issue.day, issue.day)
            active_count = sum(1 for d in day_duties if d['shift_id'] == issue.shift_id)
            return PriorityFixPlan(issue, fix_mode, reason, cancel_count=active_count)
        if fix_mode == 'CANCEL_CONFLICT':
            if issue.kind != 'LEAVE_CONFLICT' or issue.conflict_assignment_id is None:
                raise ValueError('Mode ini khusus untuk bentrok izin petugas.')
            proposed: tuple[ProposedAssignment, ...] = ()
            try:
                proposed = _find_autofill_candidates(conn, issue, (issue.conflict_role,))
            except ValueError:
                proposed = ()
            return PriorityFixPlan(issue, fix_mode, reason, proposed=proposed, cancel_count=1)
        raise ValueError('Mode perbaikan tidak dikenal.')


def execute_fix(session, plan: PriorityFixPlan, password: str, *, confirmed: bool = False) -> str:
    require_role(session, 'ADMIN')
    if confirmed is not True or not isinstance(plan, PriorityFixPlan):
        raise ValueError('Konfirmasi perbaikan wajib.')
    issue = plan.issue
    with open_connection(load_settings()) as conn:
        hsc.repo.lock(conn)
        hsc._authorize(conn, session, password, reauth=True)
        if plan.fix_mode == 'AUTO_FILL':
            for p in plan.proposed:
                aid = pub_repo.insert_assignment(
                    conn,
                    user_id=p.user_id,
                    day=issue.day,
                    shift_id=issue.shift_id,
                    role=p.role,
                    location_id=p.location_id,
                    actor_id=session.user_id,
                )
                mgmt_repo.audit(
                    conn,
                    session.user_id,
                    'CREATE',
                    'duty_assignments',
                    aid,
                    f'HSC-PRIORITY AUTO_FILL: {plan.reason}',
                )
        elif plan.fix_mode == 'CLOSE_SHIFT':
            if issue.daily_id is not None:
                conn.execute(
                    "UPDATE sirasa.daily_shifts SET status='DITUTUP' WHERE id=%s AND work_date=%s",
                    (issue.daily_id, issue.day),
                )
                mgmt_repo.audit(
                    conn,
                    session.user_id,
                    'UPDATE',
                    'daily_shifts',
                    issue.daily_id,
                    f'HSC-PRIORITY CLOSE_SHIFT: {plan.reason}',
                )
            conn.execute(
                "UPDATE sirasa.duty_assignments SET status='DIBATALKAN' WHERE work_date=%s AND shift_id=%s AND status='TERJADWAL'",
                (issue.day, issue.shift_id),
            )
        elif plan.fix_mode == 'CANCEL_CONFLICT':
            conn.execute(
                "UPDATE sirasa.duty_assignments SET status='DIBATALKAN' WHERE id=%s AND status='TERJADWAL'",
                (issue.conflict_assignment_id,),
            )
            mgmt_repo.audit(
                conn,
                session.user_id,
                'UPDATE',
                'duty_assignments',
                issue.conflict_assignment_id,
                f'HSC-PRIORITY CANCEL_CONFLICT: {plan.reason}',
            )
            for p in plan.proposed:
                aid = pub_repo.insert_assignment(
                    conn,
                    user_id=p.user_id,
                    day=issue.day,
                    shift_id=issue.shift_id,
                    role=p.role,
                    location_id=p.location_id,
                    actor_id=session.user_id,
                )
                mgmt_repo.audit(
                    conn,
                    session.user_id,
                    'CREATE',
                    'duty_assignments',
                    aid,
                    f'HSC-PRIORITY REPLACEMENT: {plan.reason}',
                )
        pub_repo.notify_admin(conn)
        return f'{plan.fix_mode}-{issue.day:%Y%m%d}-{issue.shift_id}'


@dataclass(frozen=True)
class ClearDayPlan:
    day: date
    reason: str
    shift_count: int
    duty_count: int
    override_count: int

    def lines(self) -> list[str]:
        return [
            f"Tanggal       : {self.day:%d/%m/%Y}",
            f"Alasan        : {self.reason}",
            f"Dihapus       : {self.shift_count} shift harian · {self.duty_count} penugasan · {self.override_count} override kebutuhan",
            "Status tanggal akan kembali menjadi Belum terjadwal.",
            "Hanya berlaku jika belum ada tiket, sesi poli, atau kehadiran.",
        ]


def preview_clear_day(session, day: date, reason: str) -> ClearDayPlan:
    require_role(session, 'ADMIN')
    if type(day) is not date:
        raise ValueError('Tanggal wajib valid.')
    if not isinstance(reason, str) or not reason.isprintable() or not 3 <= len(reason.strip()) <= 150:
        raise ValueError('Alasan wajib 3–150 karakter.')
    reason = reason.strip()
    with open_connection(load_settings()) as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        hsc._authorize(conn, session)
        today = hsc.repo.now(conn).astimezone(hsc.WIB).date()
        if day < today:
            raise ValueError('Tidak dapat mengosongkan jadwal tanggal lampau.')
        b = hsc.repo.snapshot(conn, day)
        if b.get('tickets') or b.get('sessions') or b.get('attendance'):
            raise ValueError('Tanggal sudah memiliki tiket, sesi poli, atau kehadiran; tidak bisa dikosongkan ke Belum terjadwal.')
        pub_row = conn.execute(
            "SELECT 1 FROM sirasa.scheduling_periods WHERE status='PUBLISHED' AND %s BETWEEN week_start AND week_end LIMIT 1",
            (day,),
        ).fetchone()
        if pub_row:
            raise ValueError('Periode minggu ini sudah berstatus PUBLISHED; tidak dapat dikosongkan.')
        shift_count = len(b.get('shifts') or ())
        duty_count = len(b.get('duties') or ())
        override_count = conn.execute(
            "SELECT count(*) FROM sirasa.operational_day_overrides WHERE service_date=%s",
            (day,),
        ).fetchone()[0]
        if shift_count == 0 and duty_count == 0 and override_count == 0:
            raise ValueError('Tanggal ini memang sudah Belum terjadwal.')
        return ClearDayPlan(day, reason, shift_count, duty_count, int(override_count))


def execute_clear_day(session, plan: ClearDayPlan, password: str, *, confirmed: bool = False) -> str:
    require_role(session, 'ADMIN')
    if confirmed is not True or not isinstance(plan, ClearDayPlan):
        raise ValueError('Konfirmasi pengosongan jadwal wajib.')
    day = plan.day
    with open_connection(load_settings()) as conn:
        hsc.repo.lock(conn)
        hsc._authorize(conn, session, password, reauth=True)
        b = hsc.repo.snapshot(conn, day)
        if b.get('tickets') or b.get('sessions') or b.get('attendance'):
            raise ValueError('Operasional sudah berjalan pada tanggal ini; pengosongan dibatalkan.')
        conn.execute(
            "UPDATE sirasa.duty_assignments SET replaces_assignment_id=NULL WHERE work_date=%s AND replaces_assignment_id IS NOT NULL",
            (day,),
        )
        conn.execute("DELETE FROM sirasa.duty_assignments WHERE work_date=%s", (day,))
        conn.execute("DELETE FROM sirasa.daily_shifts WHERE work_date=%s AND shift_index IS NULL", (day,))
        conn.execute("UPDATE sirasa.daily_shifts SET status='DITUTUP' WHERE work_date=%s AND shift_index IS NOT NULL", (day,))
        conn.execute("DELETE FROM sirasa.operational_day_overrides WHERE service_date=%s", (day,))
        mgmt_repo.audit(
            conn,
            session.user_id,
            'DELETE',
            'daily_shifts',
            0,
            f'HSC-CLEAR_DAY {day:%Y-%m-%d}: {plan.reason}',
        )
        pub_repo.notify_admin(conn)
        return f'CLEAR_DAY-{day:%Y%m%d}'
