"""Safe first increment: only unreferenced master shifts can change in place."""
from dataclasses import dataclass
from datetime import date
from . import scheduling_management_service as management
from .scheduling_rules import ShiftWindow, validate_normal_shift, format_shift_clock
from ..repositories import master_shift_repo as repo
from ..utils.permissions import require_role


@dataclass(frozen=True)
class MasterDetail:
    shift: dict
    usage: tuple

    @property
    def editable(self):
        return not any(count for _, count in self.usage)


def detail(session, shift_id):
    require_role(session, 'ADMIN')
    with management._connect() as conn:
        management.inputs.begin_read_only(conn)
        management._authorized(conn, session)
        shift = next((s for s in management.inputs.shifts(conn) if s['id'] == shift_id), None)
        if shift is None:
            raise management.ManagementError('Master shift tidak ditemukan.')
        return MasterDetail(shift, repo.usage(conn, shift_id))


def change(session, expected, name, start, end, *, deactivate=False, confirmed=False):
    management._require_confirmed(session, confirmed)
    if type(deactivate) is not bool:
        raise management.ManagementError('Tindakan tidak valid.')
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40 or not name.isprintable():
        raise management.ManagementError('Nama shift wajib 1–40 karakter yang dapat ditampilkan.')
    name = name.strip()
    with management._connect() as conn:
        management.repo.lock_configuration(conn)
        management._authorized(conn, session)
        # FOR UPDATE conflicts with foreign-key key-share locks. Check references
        # only after obtaining it, under READ COMMITTED (set by lock_configuration).
        fresh = repo.lock_shift(conn, expected['id'])
        if fresh != expected:
            raise management.ManagementError('Master shift sudah berubah. Buka ulang detail shift.')
        if any(count for _, count in repo.usage(conn, fresh['id'])):
            raise management.ManagementError('Master sudah digunakan. Jam dan status lama dilindungi sampai perubahan versi tersedia.')
        if not fresh['is_active']:
            raise management.ManagementError('Master tidak aktif.')
        if deactivate:
            # Deactivation is not a concealed edit; legacy hours may be invalid.
            if (name, start, end) != (fresh['name'], fresh['start_time'], fresh['end_time']):
                raise management.ManagementError('Nonaktifkan tidak boleh sekaligus mengubah jam atau nama.')
        else:
            validate_normal_shift(ShiftWindow(date(2000, 1, 1), start, end))
        if any(s['id'] != fresh['id'] and s['name'].casefold() == name.casefold()
               for s in management.inputs.shifts(conn)):
            raise management.ManagementError('Nama shift sudah digunakan.')
        active = not deactivate
        if (name, start, end, active) == (fresh['name'], fresh['start_time'], fresh['end_time'], fresh['is_active']):
            return False
        repo.update(conn, fresh['id'], name, start, end, active)
        reason = (f"Master: {fresh['name']} {fresh['start_time']:%H:%M}–{format_shift_clock(fresh['end_time'],end=True)} "
                  f"-> {name} {start:%H:%M}–{format_shift_clock(end,end=True)}; aktif={active}")
        management.repo.audit(conn, session.user_id, 'UPDATE', 'shifts', fresh['id'], reason)
        management.pub.notify_admin(conn)
    return True
