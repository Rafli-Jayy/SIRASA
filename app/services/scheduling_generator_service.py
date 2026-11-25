"""SCHED-GENERATOR-01C — preview deterministik, bukan jadwal terbit.

Maksimum matching per hari untuk kebutuhan yang dapat diproses. Satu shift
per petugas per tanggal (tidak ada auto-approval shift ekstra). Preferensi
beban menit di minggu target, bukan histori atau jam hadir. Tidak ada SQL write.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from typing import Mapping, Iterable

from ..repositories import scheduling_generator_repo as repo
from ..utils.permissions import require_role
from .scheduling_inputs_service import DemandSlot, WeekInputs, _read_week_on_connection
from .scheduling_rules import (WIB, ShiftWindow, SchedulingRuleError,
                               validate_normal_change, validate_shift_gap,
                               validate_normal_shift)


@dataclass(frozen=True)
class ExistingDuty:
    assignment_id: int
    user_id: int
    shift_id: int
    duty_type: str
    location_id: int
    window: ShiftWindow

    @property
    def key(self):
        return (self.window.work_date, self.duty_type, self.shift_id, self.location_id)


@dataclass(frozen=True)
class SlotPreview:
    slot: DemandSlot
    existing_ids: tuple[int, ...]
    proposed_ids: tuple[int, ...]
    state: str
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class SchedulePreview:
    begin: date
    end: date
    slots: tuple[SlotPreview, ...]
    notes: tuple[str, ...]


def _key(slot):
    return (slot.day, slot.duty_type, slot.shift_id, slot.location_id)


def _duty_from_row(row):
    field = {'LOKET': 'counter_id', 'POLI': 'clinic_id', 'DOKTER': 'room_id',
             'PENERBIT_TIKET': 'station_id'}[row['duty_type']]
    return ExistingDuty(row['id'], row['user_id'], row['shift_id'], row['duty_type'],
                        row[field], ShiftWindow(row['work_date'], row['start_time'], row['end_time']))


def _seconds(window):
    return int(window.duration.total_seconds())


def _matching(positions, choices, workload):
    """Maximum cardinality via augmenting paths; preference, not global cost optimum.

    Stable candidate order: fewer planned seconds, then ID. Positions are
    sorted by scarcity; augmenting paths can reroute earlier tentative choices.
    """
    owner = {}
    picked = {}
    def assign(position, seen):
        ordered = sorted(choices[position], key=lambda uid: (workload[uid], uid))
        # Prefer free candidates first, avoid needless displacement on ties.
        for uid in ordered:
            if uid not in seen and uid not in owner:
                seen.add(uid)
                owner[uid] = position
                picked[position] = uid
                return True
        for uid in ordered:
            if uid in seen:
                continue
            seen.add(uid)
            previous = owner[uid]
            if assign(previous, seen):
                owner[uid] = position
                picked[position] = uid
                return True
        return False
    for position in sorted(positions, key=lambda p: (len(choices[p]), p)):
        assign(position, set())
    return picked


def build_schedule_preview(inputs: WeekInputs, *, now: datetime,
                           existing: Iterable[ExistingDuty] = (),
                           doctor_room_eligibility: Mapping[int, Iterable[int]] | None = None,
                           holidays: Iterable[date] = ()) -> SchedulePreview:
    """Pure preview. Optional verified room→staff mapping comes from the caller.

    Holiday dates, if supplied, are external scenario inputs only. All existing
    assignments remain untouched; conflicts require manual review. No reserve,
    publication, HSC, or approval of extra shifts in this function.
    """
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise SchedulingRuleError('Waktu acuan wajib memiliki timezone.')
    now = now.astimezone(WIB)
    closed = frozenset(holidays)
    mapping = None if doctor_room_eligibility is None else {
        rid: frozenset(ids) for rid, ids in doctor_room_eligibility.items()}
    slots = sorted(inputs.slots, key=_key)
    if len({_key(s) for s in slots}) != len(slots):
        raise SchedulingRuleError('Slot preview ganda.')
    existing = tuple(e for e in existing if inputs.begin <= e.window.work_date <= inputs.end)
    if len({e.assignment_id for e in existing}) != len(existing):
        raise SchedulingRuleError('Penugasan existing ganda.')
    by_key = defaultdict(list)
    by_day = defaultdict(list)
    staff_day = defaultdict(list)
    workload = defaultdict(int)
    for e in existing:
        by_key[e.key].append(e)
        by_day[e.window.work_date].append(e)
        staff_day[(e.window.work_date, e.user_id)].append(e)
        workload[e.user_id] += _seconds(e.window)
    # Gap is interpreted conservatively across distinct operating shift IDs on a day.
    # Multiple facilities in one shift ID share the same operational window.
    day_windows = defaultdict(dict)
    bad_days = defaultdict(list)
    def add_window(day, shift_id, w):
        prev = day_windows[day].get(shift_id)
        if prev is not None and prev != w:
            bad_days[day].append('Master shift tidak konsisten untuk satu ID.')
        day_windows[day][shift_id] = w
    for s in slots:
        if s.needed > 0 and s.window is not None:
            try:
                validate_normal_shift(s.window)
            except SchedulingRuleError:
                continue
            add_window(s.day, s.shift_id, s.window)
    for e in existing:
        add_window(e.window.work_date, e.shift_id, e.window)
        try:
            validate_normal_shift(e.window)
        except SchedulingRuleError:
            bad_days[e.window.work_date].append('Ada penugasan lama di luar rentang normal.')
    for day, windows in day_windows.items():
        ordered = sorted(windows.values(), key=lambda w: w.starts_at)
        for a, b in zip(ordered, ordered[1:]):
            try:
                validate_shift_gap(a, b)
            except SchedulingRuleError as exc:
                bad_days[day].append(str(exc))
    for (day, uid), duties in staff_day.items():
        if len(duties) > 1:
            bad_days[day].append('Ada petugas dengan beberapa penugasan existing; perlu review Admin.')
    result = {}
    pending = defaultdict(list)
    known_keys = {_key(s) for s in slots}
    notes = []
    if any(e.key not in known_keys for e in existing):
        notes.append('Ada penugasan aktif di luar kebutuhan efektif; dipertahankan dan perlu ditinjau.')
    for s in slots:
        k = _key(s)
        prior = by_key[k]
        ids = tuple(sorted(e.user_id for e in prior))
        def finish(state, *reasons):
            result[k] = SlotPreview(s, ids, (), state, tuple(dict.fromkeys(reasons)))
        if s.day in closed or s.needed == 0:
            finish('REVIEW' if prior else 'TUTUP',
                   'Penugasan lama tetap ada; penutupan memerlukan tindakan Admin.' if prior
                   else 'Hari libur skenario.' if s.day in closed else 'Kebutuhan nol.')
            continue
        if s.day < now.date():
            finish('LEWAT', 'Tanggal lampau; tidak membentuk penugasan baru.')
            continue
        reasons = list(s.blockers) + bad_days[s.day]
        if s.window is None:
            reasons.append('Jam shift tidak tersedia.')
        qualified = set(s.role_available_ids)
        if s.duty_type == 'DOKTER':
            if mapping is None or s.location_id not in mapping:
                reasons.append('Pemetaan spesialisasi dokter belum tersedia; tidak memilih dokter.')
                qualified.clear()
            else:
                qualified.intersection_update(mapping[s.location_id])
        if len(ids) > s.needed:
            reasons.append('Penugasan existing melebihi kebutuhan.')
        if prior and (len(set(ids)) != len(ids) or any(uid not in qualified for uid in ids)):
            reasons.append('Penugasan existing belum lolos verifikasi ketersediaan/kualifikasi.')
        if reasons:
            finish('REVIEW' if prior else 'TERBLOKIR', *reasons)
            continue
        if len(ids) == s.needed:
            finish('TERPENUHI_EXISTING')
            continue
        try:
            validate_normal_change(now, new=s.window)
        except SchedulingRuleError as exc:
            finish('LEWAT_H8', str(exc))
            continue
        eligible = qualified - {e.user_id for e in by_day[s.day]}
        pending[s.day].append((s, ids, tuple(sorted(eligible))))
    for day, items in sorted(pending.items()):
        choices = {}
        positions = []
        for s, ids, eligible in items:
            k = _key(s)
            for n in range(s.needed-len(ids)):
                position = (k, n)
                positions.append(position)
                choices[position] = eligible
        picked = _matching(positions, choices, workload)
        for s, ids, eligible in items:
            k = _key(s)
            new = tuple(sorted(uid for (key, _), uid in picked.items() if key == k))
            full = len(ids)+len(new) == s.needed
            # Partial results are visible for review only; never silently close a slot.
            result[k] = SlotPreview(s, ids, new, 'USULAN' if full else 'KURANG',
                () if full else ('Kandidat tidak cukup setelah konflik/kompetisi antarslot.',))
            for uid in new:
                workload[uid] += _seconds(s.window)
    notes.extend(('Preview saja; belum ada publikasi atau persetujuan shift tambahan.',
                  'Rotasi memakai durasi terencana di minggu target; histori rotasi belum ditetapkan.',
                  'Cadangan, batas kumulatif, periode terbit, dan libur global persisten belum tersedia.'))
    return SchedulePreview(inputs.begin, inputs.end, tuple(result[_key(s)] for s in slots), tuple(notes))


def _doctor_mapping(conn, inputs):
    """Use the same transaction snapshot as demand and existing assignments."""
    if any(s.duty_type == 'DOKTER' for s in inputs.slots):
        return repo.doctor_room_eligibility(conn)
    return None


def _preview_on_connection(conn, session, week_day):
    # Reuses 01B authorization and repeatable-read/read-only transaction.
    inputs = _read_week_on_connection(conn, session, week_day)
    now = repo.database_now(conn)
    duties = tuple(_duty_from_row(row) for row in repo.existing_assignments(conn, inputs.begin, inputs.end))
    return build_schedule_preview(inputs, now=now, existing=duties,
                                  doctor_room_eligibility=_doctor_mapping(conn, inputs))


def preview_week(session, week_day):
    require_role(session, 'ADMIN')
    from ..config import load_settings
    from ..db import open_connection
    with open_connection(load_settings()) as conn:
        return _preview_on_connection(conn, session, week_day)
