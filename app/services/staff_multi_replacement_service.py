"""01F2B: one normal leave, multiple distinct-day assignments, one transaction.

Uses the same eligibility, closure and audit rules as 01F2A. No extra shifts,
partial closure of multi-staff slots, or patient-service mutations.
"""
from collections import defaultdict
from dataclasses import dataclass

from . import staff_replacement_service as single
from .scheduling_rules import week_bounds, validate_normal_change, validate_shift_gap

leave = single.leave


@dataclass(frozen=True)
class MultiPlan:
    leave: leave.LeavePreview
    assignments: tuple[single.ReplacementPlan, ...]


@dataclass(frozen=True)
class Resolution:
    assignment_id: int
    replacement_id: int | None = None
    close: bool = False


@dataclass(frozen=True)
class MultiResult:
    period_id: int
    assignments: tuple[single.ReplacementResult, ...]


def _plan(conn, session, staff_id, start, end):
    p = leave._preview(conn, staff_id, start, end)
    if p.overlaps:
        raise leave.AvailabilityError('Izin aktif bertumpang tindih.')
    if len(p.affected) < 2 or len(set(p.affected)) != len(p.affected):
        raise leave.AvailabilityError('Preview multi memerlukan minimal dua penugasan berbeda.')
    entries = [single._plan_assignment(conn, session, p, aid) for aid in p.affected]
    entries.sort(key=lambda entry: (entry[0].slot.day, entry[0].slot.window.start_time, entry[0].assignment_id))
    plans = tuple(plan for plan, _ in entries)
    if len({plan.slot.day for plan in plans}) != len(plans):
        raise leave.AvailabilityError('Beberapa penugasan pada satu tanggal ditahan; perlu aturan shift tambahan.')
    return MultiPlan(p, plans), {plan.assignment_id: old for plan, old in entries}


def preview(session, staff_id, start, end):
    single.require_role(session, 'ADMIN')
    with leave._connect() as conn:
        single.inputs.begin_read_only(conn)
        leave._authorize(conn, session)
        return _plan(conn, session, staff_id, start, end)[0]


def ranked_candidates(plan, assignment, selected=()):
    """Effective weekly workload including earlier confirmed-in-preview choices.

    Not a global fairness optimum. All dates are distinct, so prior choices
    cannot cause a same-day conflict. No automatic extra shift approval.
    """
    added = defaultdict(int)
    by_id = {item.assignment_id: item for item in plan.assignments}
    week = week_bounds(assignment.slot.day)[0]
    for choice in selected:
        item = by_id[choice.assignment_id]
        if not choice.close and week_bounds(item.slot.day)[0] == week:
            added[choice.replacement_id] += int(item.slot.window.duration.total_seconds()) // 60
    return tuple(sorted((single.Candidate(c.user_id, c.name, c.planned_minutes + added[c.user_id])
                         for c in assignment.candidates), key=lambda c: (c.planned_minutes, c.user_id)))


def _validate_actions(plan, actions):
    if not isinstance(actions, (tuple, list)) or any(not isinstance(a, Resolution) or type(a.assignment_id) is not int for a in actions):
        raise leave.AvailabilityError('Daftar tindakan tidak valid.')
    by_id = {a.assignment_id: a for a in actions}
    if len(by_id) != len(actions) or set(by_id) != {p.assignment_id for p in plan.assignments}:
        raise leave.AvailabilityError('Setiap penugasan wajib memiliki tepat satu tindakan.')
    selected = defaultdict(list)
    for p in plan.assignments:
        action = by_id[p.assignment_id]
        single._validate_resolution(p, replacement_id=action.replacement_id, close=action.close)
        if not action.close:
            for prior in selected[action.replacement_id]:
                validate_shift_gap(prior, p.slot.window)
            selected[action.replacement_id].append(p.slot.window)
    return by_id


def apply(session, plan, reason, actions, *, confirmed=False):
    single.require_role(session, 'ADMIN')
    if confirmed is not True or not isinstance(plan, MultiPlan):
        raise leave.AvailabilityError('Preview dan konfirmasi Admin wajib.')
    reason = leave._reason(reason)
    actions = tuple(actions) if isinstance(actions, (list, tuple)) else actions
    _validate_actions(plan, actions)
    with leave._connect() as conn:
        single.repo.lock_changes(conn)
        leave._authorize(conn, session)
        current, old_rows = _plan(conn, session, plan.leave.staff_id, plan.leave.start, plan.leave.end)
        if current != plan:
            raise leave.AvailabilityError('Data berubah sejak preview; periksa ulang seluruh izin.')
        by_id = _validate_actions(current, actions)
        actor = session.user_id
        resolved = []
        for p in current.assignments:
            a = by_id[p.assignment_id]
            replacement_id, override_id = single._write_resolution(
                conn, p, old_rows[p.assignment_id], actor, reason,
                replacement_id=a.replacement_id, close=a.close)
            resolved.append((p.assignment_id, replacement_id, override_id))
        pid = single.availability_repo.insert_period(conn, current.leave.staff_id,
                                                      current.leave.start, current.leave.end, actor)
        single.availability_repo.audit(conn, actor, 'CREATE', pid, reason, None,
            {'staff_user_id': current.leave.staff_id, 'starts_at': current.leave.start,
             'ends_at': current.leave.end, 'resolutions': [
                 {'old_assignment_id': aid, 'replacement_id': rid, 'override_id': oid}
                 for aid, rid, oid in resolved]})
        now = single.gen.database_now(conn)
        leave._validate(current.leave.staff_id, current.leave.start, current.leave.end, now)
        for p in current.assignments:
            validate_normal_change(now, old=p.slot.window, new=p.slot.window)
        single.pub.notify_admin(conn)
        return MultiResult(pid, tuple(single.ReplacementResult(pid, *r) for r in resolved))
