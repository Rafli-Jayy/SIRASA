"""Deterministic diff from a hash-pinned snapshot; no app/DB writes."""
from pathlib import Path
from hashlib import sha256
from difflib import unified_diff


def one(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f'Expected one exact match: {old[:100]!r}')
    return text.replace(old, new, 1)


def transform(path, text):
    p = Path(path).name
    if p == 'admin_scheduling_01d2.py':
        text = one(text, 'from ..services import scheduling_publication_service as publication',
                   'from ..services import scheduling_publication_service as publication\nfrom ..services.routine_schedule_service import available_masters\nfrom ..services.scheduling_rules import format_shift_clock')
        text = one(text, "    return [(s['id'],_shift_label(s)) for s in data['shifts'] if s['is_active']\n            and time(7)<=s['start_time']<s['end_time']<=time(21,30)]", "    return [(s['id'],_shift_label(s)) for s in available_masters(data['shifts'])]")
        return one(text, "{s['end_time']:%H:%M}", "{format_shift_clock(s['end_time'], end=True)}")
    if p == 'scheduling_wizard_repo.py':
        text = one(text, 'from .scheduling_inputs_repo import _rows', 'from .scheduling_inputs_repo import _rows, _shift_rows')
        return one(text, "daily = _rows(conn, '''SELECT id, period_id, shift_id, shift_index, start_time, end_time, status", "daily = _shift_rows(conn, '''SELECT id, period_id, shift_id, shift_index, start_time, end_time::text AS end_time, status")
    if p == 'scheduling_wizard_service.py':
        text = one(text, 'build_schedule_preview, _duty_from_row, _doctor_mapping', 'build_schedule_preview, read_neighbor_context, _doctor_mapping')
        text = one(text, '    duties = tuple(_duty_from_row(r) for r in gen.existing_assignments(conn,begin,end))', '    duties, windows = read_neighbor_context(conn, begin, end)')
        return one(text, 'plan = build_schedule_preview(inputs,now=now,existing=duties,doctor_room_eligibility=mapping)', 'plan = build_schedule_preview(inputs,now=now,existing=duties,stored_windows=windows,doctor_room_eligibility=mapping)')
    if p == 'scheduling_monitor_service.py':
        text = one(text, '''def build_monitor(snapshot: WeekInputs, now: datetime, existing=(), doctor_mapping=None) -> WeekMonitor:
    existing = tuple(e for e in existing if snapshot.begin <= e.window.work_date <= snapshot.end)
    plan = generator.build_schedule_preview(snapshot, now=now, existing=existing,
                                            doctor_room_eligibility=doctor_mapping)''', '''def build_monitor(snapshot: WeekInputs, now: datetime, existing=(), doctor_mapping=None, *, stored_windows=()) -> WeekMonitor:
    # Neighbors affect validation, not the displayed assignment counts.
    existing = tuple(existing)
    plan = generator.build_schedule_preview(snapshot, now=now, existing=existing,
                                            stored_windows=stored_windows,
                                            doctor_room_eligibility=doctor_mapping)''')
        text = one(text, 'outside = tuple(sorted((e for e in existing if e.key not in keys),', 'outside = tuple(sorted((e for e in existing if snapshot.begin <= e.window.work_date <= snapshot.end and e.key not in keys),')
        return one(text, '''    existing = tuple(generator._duty_from_row(r) for r in repo.existing_assignments(conn, snapshot.begin, snapshot.end))
    return build_monitor(snapshot, now, existing, generator._doctor_mapping(conn, snapshot))''', '''    existing, windows = generator.read_neighbor_context(conn, snapshot.begin, snapshot.end)
    return build_monitor(snapshot, now, existing, generator._doctor_mapping(conn, snapshot), stored_windows=windows)''')
    if p == 'daily_shift_reconciliation_repo.py':
        text = one(text, 'from .scheduling_inputs_repo import _rows, begin_read_only, account_status', 'from .scheduling_inputs_repo import _rows, _shift_rows, begin_read_only, account_status\nfrom ..services.scheduling_rules import shift_clock_sql')
        text = one(text, "masters=_rows(conn, '''SELECT DISTINCT s.id,s.name,s.start_time,s.end_time,s.is_active", "masters=_shift_rows(conn, '''SELECT DISTINCT s.id,s.name,s.start_time,s.end_time::text AS end_time,s.is_active")
        text = one(text, "daily=_rows(conn, '''SELECT id,period_id,shift_id,work_date,shift_index,start_time,end_time,status", "daily=_shift_rows(conn, '''SELECT id,period_id,shift_id,work_date,shift_index,start_time,end_time::text AS end_time,status")
        text = one(text, '(period_id,shift_id,work_date,start_time,end_time,created_by)\n            VALUES (%s,%s,%s,%s,%s,%s)', '(period_id,shift_id,work_date,start_time,end_time,created_by)\n            VALUES (%s,%s,%s,%s::time,%s::time,%s)')
        return one(text, '(period_id,row.shift_id,row.day,row.start,row.end,actor)', '(period_id,row.shift_id,row.day,shift_clock_sql(row.start),shift_clock_sql(row.end, end=True),actor)')
    if p == 'daily_shift_reconciliation_service.py':
        text = one(text, 'from .scheduling_rules import ShiftWindow, SchedulingRuleError, week_bounds', 'from .scheduling_rules import ShiftWindow, ShiftEnd, SchedulingRuleError, week_bounds, validate_shift_gap\nfrom .scheduling_generator_service import read_neighbor_context')
        text = one(text, '    end: time\n', '    end: ShiftEnd\n')
        text = one(text, 'def build_week(day, data, today):', 'def build_week(day, data, today, *, neighbors=()):')
        text = one(text, '''    try:
        rank_open_shifts(identity)
    except SchedulingRuleError as exc:
        blockers.append(str(exc))''', '''    try:
        rank_open_shifts(identity)
        # The selected week's internal gaps are checked above. Only use
        # outside dates here, including open snapshots with no staff yet.
        for shift in identity:
            for neighbor in neighbors:
                if not begin <= neighbor.work_date <= end:
                    validate_shift_gap(shift.window, neighbor)
    except SchedulingRuleError as exc:
        blockers.append(str(exc))''')
        return one(text, '    return ReconciliationPlan(tuple(build_week(w,repo.snapshot(conn,*week_bounds(w)),today) for w in weeks))', '''    drafts = []
    for w in weeks:
        begin, end = week_bounds(w)
        duties, stored = read_neighbor_context(conn, begin, end)
        neighbors = tuple(d.window for d in duties) + tuple(window for _, window in stored)
        drafts.append(build_week(w, repo.snapshot(conn, begin, end), today, neighbors=neighbors))
    return ReconciliationPlan(tuple(drafts))''')
    if p == 'rollover_shift_guard_repo.py':
        # A legacy invalid clock is a blocker, not a shift that continues tomorrow.
        return one(text, ''' WHERE work_date + end_time +
       CASE WHEN end_time <= start_time THEN INTERVAL '1 day'
            ELSE INTERVAL '0 days' END
       > (statement_timestamp() AT TIME ZONE 'Asia/Jakarta')''', ''' WHERE end_time <= start_time
    OR (start_time = TIME '00:00' AND end_time = TIME '24:00')
    OR work_date + end_time > (statement_timestamp() AT TIME ZONE 'Asia/Jakarta')''')
    raise ValueError(f'Unsupported path: {path}')


def build(root, expected):
    chunks = []
    for path, digest in expected.items():
        raw = (root/path).read_bytes()
        if sha256(raw).hexdigest() != digest:
            raise ValueError(f'Hash mismatch: {path}')
        old = raw.decode('utf-8')
        new = transform(path, old)
        if old == new: raise ValueError(f'No change: {path}')
        compile(new, path, 'exec')
        chunks.append(f'diff --git a/{path} b/{path}\n' + ''.join(unified_diff(old.splitlines(True), new.splitlines(True), fromfile=f'a/{path}', tofile=f'b/{path}')))
    return ''.join(chunks).encode('utf-8')
