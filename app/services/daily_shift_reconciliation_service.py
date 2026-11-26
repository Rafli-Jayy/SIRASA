"""01G2C: conservative reconciliation of selected legacy weeks into draft metadata.
Never changes assignments, shift masters, facility overrides or service sessions.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import date, time
from typing import Iterable
from ..repositories import daily_shift_reconciliation_repo as repo
from ..utils.permissions import require_role, AccessDenied
from .daily_shift_identity import DailyShift, rank_open_shifts
from .scheduling_rules import ShiftWindow, ShiftEnd, SchedulingRuleError, week_bounds, validate_shift_gap
from .scheduling_generator_service import read_neighbor_context


class ReconciliationError(ValueError):
    pass


@dataclass(frozen=True)
class ShiftDraft:
    day: date
    shift_id: int
    name: str
    start: time
    end: ShiftEnd
    active_ids: tuple[int, ...]
    history_ids: tuple[int, ...]
    existing_id: int | None


@dataclass(frozen=True)
class WeekDraft:
    begin: date
    end: date
    period_id: int | None
    rows: tuple[ShiftDraft, ...]
    blockers: tuple[str, ...]
    # All selected input fields, including historical IDs and overrides, are
    # frozen to detect stale preview even when the resulting rows look equal.
    fingerprint: tuple


@dataclass(frozen=True)
class ReconciliationPlan:
    weeks: tuple[WeekDraft, ...]

    @property
    def blockers(self):
        return tuple(f'{w.begin}: {b}' for w in self.weeks for b in w.blockers)

    @property
    def new_periods(self):
        return sum(w.period_id is None and bool(w.rows) for w in self.weeks)

    @property
    def new_shifts(self):
        return sum(r.existing_id is None for w in self.weeks for r in w.rows)


@dataclass(frozen=True)
class ReconciliationResult:
    period_ids: tuple[int, ...]
    daily_ids: tuple[int, ...]


def normalize_weeks(days: Iterable[date]):
    weeks = tuple(sorted({week_bounds(d)[0] for d in days}))
    if not 1 <= len(weeks) <= 8:
        raise ReconciliationError('Pilih 1–8 minggu eksplisit.')
    return weeks


def build_week(day, data, today, *, neighbors=()):
    begin, end = week_bounds(day)
    blockers = []
    fingerprint = tuple((k, tuple(tuple(sorted(r.items())) for r in sorted(v, key=lambda r:r['id'])))
                        for k,v in sorted(data.items()))
    periods = data['periods']
    period_id = periods[0]['id'] if len(periods)==1 else None
    if len(periods)>1 or any(p['status']!='DRAFT' or p['week_start']!=begin or p['week_end']!=end
                            or p['published_from'] is not None for p in periods):
        blockers.append('Periode bukan DRAFT yang konsisten; tidak dapat direkonsiliasi.')
    masters = {m['id']:m for m in data['masters']}
    groups = {}
    for a in data['assignments']:
        groups.setdefault((a['work_date'],a['shift_id']),[]).append(a)
        if a['duty_type'] not in ('LOKET','POLI','DOKTER'):
            blockers.append(f"Penugasan #{a['id']} memakai role lama/tidak didukung.")
        if a['status'] not in ('TERJADWAL','DIGANTIKAN','DIBATALKAN'):
            blockers.append(f"Status penugasan #{a['id']} tidak dikenali.")
    daily = {(r['work_date'],r['shift_id']):r for r in data['daily']}
    if len(daily)!=len(data['daily']):
        blockers.append('Identitas shift harian ganda.')
    for k,r in daily.items():
        if k not in groups or r['period_id']!=period_id:
            blockers.append(f"Shift harian #{r['id']} di luar kelompok rekonsiliasi; review manual.")
    for label in ('overrides','sessions'):
        for row in data[label]:
            if (row['work_date'],row['shift_id']) not in groups:
                blockers.append(f"{label} #{row['id']} tidak mempunyai kelompok penugasan; review manual.")
    rows, identity = [], []
    for (d,sid), assignments in sorted(groups.items()):
        label = f'{d} / master #{sid}'
        if not begin<=d<=end:
            blockers.append(f'{label}: tanggal di luar minggu.')
            continue
        master = masters.get(sid)
        active = tuple(sorted(a['id'] for a in assignments if a['status']=='TERJADWAL'))
        history = tuple(sorted(a['id'] for a in assignments if a['status']!='TERJADWAL'))
        old = daily.get((d,sid))
        if not active:
            blockers.append(f'{label}: hanya riwayat, status seluruh shift tidak dapat disimpulkan.')
        if d<today and old is None:
            blockers.append(f'{label}: jadwal lampau tanpa snapshot jam historis; review manual.')
        if not master or not master['is_active']:
            blockers.append(f'{label}: master hilang/nonaktif.')
            continue
        start,end_time=master['start_time'],master['end_time']
        if old and (old['status']!='TERBUKA' or old['shift_index'] is not None or
                    (old['start_time'],old['end_time'])!=(start,end_time)):
            blockers.append(f'{label}: snapshot lama berbeda/berindeks; tidak ditimpa.')
        try:
            # Identity IDs here are purely synthetic for gap validation.
            identity.append(DailyShift(len(identity)+1,1,sid,ShiftWindow(d,start,end_time)))
        except SchedulingRuleError as exc:
            blockers.append(f'{label}: {exc}')
            continue
        rows.append(ShiftDraft(d,sid,master['name'],start,end_time,active,history,old['id'] if old else None))
    try:
        rank_open_shifts(identity)
        # The selected week's internal gaps are checked above. Only use
        # outside dates here, including open snapshots with no staff yet.
        for shift in identity:
            for neighbor in neighbors:
                if not begin <= neighbor.work_date <= end:
                    validate_shift_gap(shift.window, neighbor)
    except SchedulingRuleError as exc:
        blockers.append(str(exc))
    return WeekDraft(begin,end,period_id,tuple(rows),tuple(blockers),fingerprint)


def _load(conn, session, weeks):
    require_role(session,'ADMIN')
    today=repo.check_database(conn)
    if repo.account_status(conn,session.user_id)!=('ADMIN',True):
        raise AccessDenied('Sesi Admin tidak aktif atau role berubah.')
    drafts = []
    for w in weeks:
        begin, end = week_bounds(w)
        duties, stored = read_neighbor_context(conn, begin, end)
        neighbors = tuple(d.window for d in duties) + tuple(window for _, window in stored)
        drafts.append(build_week(w, repo.snapshot(conn, begin, end), today, neighbors=neighbors))
    return ReconciliationPlan(tuple(drafts))


def _preview_on_connection(conn,session,weeks):
    require_role(session,'ADMIN')
    repo.begin_read_only(conn)
    return _load(conn,session,normalize_weeks(weeks))


def preview(session, weeks):
    require_role(session,'ADMIN')
    from ..config import load_settings
    from ..db import open_connection
    with open_connection(load_settings()) as conn:
        return _preview_on_connection(conn,session,weeks)


def _apply_on_connection(conn,session,expected):
    require_role(session,'ADMIN')
    if expected.blockers:
        raise ReconciliationError('Preview terblokir; tidak ada data ditulis.')
    repo.lock_reconciliation(conn)
    actual=_load(conn,session,normalize_weeks(w.begin for w in expected.weeks))
    if actual!=expected:
        raise ReconciliationError('Data berubah sejak preview. Periksa dan konfirmasi ulang.')
    if actual.blockers:
        raise ReconciliationError('Rekonsiliasi tidak dapat dilanjutkan.')
    periods, daily=[],[]
    for w in actual.weeks:
        if not w.rows:
            continue
        pid=w.period_id
        if pid is None:
            pid=repo.insert_period(conn,w.begin,w.end,session.user_id)
            repo.audit(conn,session.user_id,'scheduling_periods',pid)
            periods.append(pid)
        for r in w.rows:
            if r.existing_id is None:
                did=repo.insert_daily(conn,pid,r,session.user_id)
                repo.audit(conn,session.user_id,'daily_shifts',did)
                daily.append(did)
    if periods or daily:
        repo.notify_admin(conn)
    return ReconciliationResult(tuple(periods),tuple(daily))


def apply(session,expected,*,confirmed=False):
    require_role(session,'ADMIN')
    if confirmed is not True or not isinstance(expected,ReconciliationPlan):
        raise ReconciliationError('Preview dan persetujuan Admin wajib tersedia.')
    if expected.blockers:
        raise ReconciliationError('Preview terblokir; tidak ada data ditulis.')
    from ..config import load_settings
    from ..db import open_connection
    with open_connection(load_settings()) as conn:
        result=_apply_on_connection(conn,session,expected)
    return result
