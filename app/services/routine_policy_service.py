"""Versioned routine configuration only; never generate or alter assignments."""
from dataclasses import dataclass
from datetime import date, datetime
from ..repositories import routine_policy_repo as repo
from ..repositories import scheduling_inputs_repo as inputs
from ..repositories import scheduling_generator_repo as gen
from ..repositories import scheduling_management_repo as config_repo
from ..repositories import scheduling_publication_repo as pub
from ..utils.permissions import require_role
from . import scheduling_management_service as management
from .routine_schedule_service import RoutineShift, available_masters, build_routine
from .scheduling_rules import WIB


class RoutinePolicyError(ValueError):
    pass


@dataclass(frozen=True)
class PolicyPreview:
    effective_from: date
    rows: tuple[RoutineShift, ...]
    latest_version: tuple[int, date] | None


def _today(conn):
    return gen.database_now(conn).astimezone(WIB).date()


def _latest(versions):
    return (versions[0]['id'], versions[0]['effective_from']) if versions else None


def _prepare(conn, session, effective_from, selection):
    management._authorized(conn, session)
    if not isinstance(effective_from, date) or isinstance(effective_from, datetime) or effective_from <= _today(conn):
        raise RoutinePolicyError('Tanggal mulai berlaku harus mendatang.')
    latest = _latest(repo.versions(conn))
    if latest and effective_from <= latest[1]:
        raise RoutinePolicyError(f'Versi terakhir berlaku mulai {latest[1]}. Pilih tanggal setelahnya; koreksi versi lama belum tersedia.')
    rows = build_routine(selection, inputs.shifts(conn))
    return PolicyPreview(effective_from, rows, latest)


def snapshot(session):
    require_role(session, 'ADMIN')
    with management._connect() as conn:
        inputs.begin_read_only(conn)
        management._authorized(conn, session)
        today = _today(conn)
        versions = repo.versions(conn)
        current = next((v for v in versions if v['effective_from'] <= today), None)
        upcoming = next((v for v in reversed(versions) if v['effective_from'] > today), None)
        all_masters = tuple(inputs.shifts(conn))
        return {'today': today, 'masters': available_masters(all_masters),
                'all_masters': all_masters,
                'versions': versions, 'current': current, 'upcoming': upcoming}


def detail(session, policy_id):
    require_role(session, 'ADMIN')
    with management._connect() as conn:
        inputs.begin_read_only(conn)
        management._authorized(conn, session)
        version = next((v for v in repo.versions(conn) if v['id'] == policy_id), None)
        if version is None:
            raise RoutinePolicyError('Versi pengaturan tidak ditemukan.')
        return version, tuple(RoutineShift(r['weekday'], r['shift_id'], r['name'], r['start_time'], r['end_time'])
                              for r in repo.selections(conn, policy_id))


def preview(session, effective_from, selection):
    require_role(session, 'ADMIN')
    with management._connect() as conn:
        inputs.begin_read_only(conn)
        return _prepare(conn, session, effective_from, selection)


def save(session, expected, *, confirmed=False):
    require_role(session, 'ADMIN')
    if confirmed is not True or not isinstance(expected, PolicyPreview):
        raise RoutinePolicyError('Preview dan konfirmasi Admin diperlukan.')
    selection = {}
    for row in expected.rows:
        selection.setdefault(row.weekday, []).append(row.shift_id)
    with management._connect() as conn:
        repo.lock_policies(conn)
        actual = _prepare(conn, session, expected.effective_from, selection)
        if actual != expected:
            raise RoutinePolicyError('Master atau versi pengaturan berubah. Buat preview baru.')
        policy_id = insert_prepared(conn, session, actual)
        pub.notify_admin(conn)
    return policy_id


def insert_prepared(conn, session, actual):
    """Caller must hold policy write locks and revalidate the approved preview."""
    policy_id = repo.insert_version(conn, actual.effective_from, session.user_id)
    for row in actual.rows:
        repo.insert_selection(conn, policy_id, row)
    repo.seal(conn, policy_id)
    config_repo.audit(conn, session.user_id, 'CREATE', 'routine_service_policies', policy_id,
                      'Konfigurasi hari dan shift rutin disegel')
    return policy_id
