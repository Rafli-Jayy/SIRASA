"""01D1 — persetujuan eksplisit, re-preview dengan lock, insert atomik.

01E3: Loket/Poli/Dokter dengan kualifikasi efektif. Bukan publikasi
periode operasional lengkap: libur persisten, shift harian dan sesi belum terintegrasi.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..repositories import scheduling_publication_repo as repo
from ..repositories import scheduling_generator_repo as generator_repo
from ..utils.permissions import require_role
from .scheduling_generator_service import (SchedulePreview, build_schedule_preview,
                                           _duty_from_row, _doctor_mapping, preview_week)
from .scheduling_inputs_service import _load_week_snapshot
from .scheduling_rules import validate_normal_change, week_bounds


class PublicationError(ValueError):
    """Preview tidak dapat disimpan secara aman."""


@dataclass(frozen=True)
class PublicationResult:
    begin: date
    end: date
    assignment_ids: tuple[int, ...]


def publication_blockers(preview: SchedulePreview) -> tuple[str, ...]:
    """Tidak menyimpan sebagian slot kurang/bermasalah secara diam-diam."""
    reasons = []
    allowed = {'USULAN', 'TERPENUHI_EXISTING', 'TUTUP', 'LEWAT', 'LEWAT_H3'}
    if not any(p.proposed_ids and p.state == 'USULAN' for p in preview.slots):
        reasons.append('Tidak ada usulan penugasan baru yang dapat disimpan.')
    if any('di luar kebutuhan efektif' in note for note in preview.notes):
        reasons.append('Penugasan existing di luar kebutuhan efektif perlu ditinjau.')
    for p in preview.slots:
        s = p.slot
        label = f'{s.day} / {s.duty_type} / {s.location_name}'
        if p.state not in allowed:
            reasons.append(f'{label}: {p.state}; selesaikan masalah sebelum publikasi.')
        if p.state == 'USULAN':
            if s.duty_type not in ('LOKET','POLI','DOKTER'):
                reasons.append(f'{label}: role tidak didukung.')
            if not p.proposed_ids or s.window is None or len(p.existing_ids)+len(p.proposed_ids) != s.needed:
                reasons.append(f'{label}: usulan tidak lengkap.')
        elif p.proposed_ids:
            reasons.append(f'{label}: ada usulan pada status yang tidak dapat disimpan.')
    return tuple(reasons)


def _require_publishable(preview):
    blockers = publication_blockers(preview)
    if blockers:
        raise PublicationError(blockers[0] + (f' (+{len(blockers)-1} masalah)' if len(blockers)>1 else ''))


def _publish_on_connection(conn, session, expected):
    require_role(session, 'ADMIN')
    _require_publishable(expected)
    if week_bounds(expected.begin) != (expected.begin, expected.end):
        raise PublicationError('Periode preview bukan minggu Senin–Minggu.')
    # Must be first DB operation on this new connection.
    repo.lock_publication(conn)
    inputs = _load_week_snapshot(conn, session, expected.begin)
    existing = tuple(_duty_from_row(r) for r in generator_repo.existing_assignments(conn, inputs.begin, inputs.end))
    mapping = _doctor_mapping(conn, inputs)
    actual = build_schedule_preview(inputs, now=generator_repo.database_now(conn), existing=existing,
                                    doctor_room_eligibility=mapping)
    if actual != expected:
        raise PublicationError('Data/waktu penjadwalan berubah. Buat dan konfirmasi preview baru.')
    return _write_validated_preview(conn, session, actual, mapping)


def _write_validated_preview(conn, session, actual, mapping):
    """Internal writer: caller must own locks and revalidate the confirmed plan."""
    require_role(session, 'ADMIN')
    _require_publishable(actual)
    created = []
    windows = []
    for p in actual.slots:
        if p.state != 'USULAN':
            continue
        s = p.slot
        windows.append(s.window)
        validate_normal_change(generator_repo.database_now(conn), new=s.window)
        for uid in p.proposed_ids:
            # Defense in depth: never insert a doctor outside the locked mapping.
            if s.duty_type == 'DOKTER' and (mapping is None or uid not in mapping.get(s.location_id, ())):
                raise PublicationError('Kualifikasi Dokter tidak sesuai ruang; preview ulang.')
            assignment_id = repo.insert_assignment(conn, user_id=uid, day=s.day,
                shift_id=s.shift_id, role=s.duty_type, location_id=s.location_id,
                actor_id=session.user_id)
            repo.log_assignment(conn, session.user_id, assignment_id)
            created.append(assignment_id)
    repo.notify_admin(conn)
    # Last deadline check; rollback all if the batch crossed a deadline.
    now = generator_repo.database_now(conn)
    for window in windows:
        validate_normal_change(now, new=window)
    return PublicationResult(actual.begin, actual.end, tuple(created))


def publish_week(session, expected: SchedulePreview, *, confirmed: bool = False) -> PublicationResult:
    require_role(session, 'ADMIN')
    if confirmed is not True:
        raise PublicationError('Persetujuan Admin diperlukan; tidak ada data ditulis.')
    if not isinstance(expected, SchedulePreview):
        raise PublicationError('Preview yang dikonfirmasi wajib tersedia.')
    _require_publishable(expected)
    from ..config import load_settings
    from ..db import open_connection
    # psycopg context manager commits on clean exit and rolls back on exception.
    with open_connection(load_settings()) as conn:
        result = _publish_on_connection(conn, session, expected)
    return result
