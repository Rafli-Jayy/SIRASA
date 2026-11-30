"""CHECKOUT-C-001: check-out manual Loket/Poli; tidak menyentuh Dokter atau skema."""
from ..config import load_settings
from ..db import open_connection
from ..utils.permissions import require_role, AccessDenied
from ..repositories import checkout_repo as repo
from ..repositories.admin_repo import log_action
from .checkout_rules import checkout_block


class CheckoutValidationError(ValueError):
    pass


def _role(session):
    if session.role not in ('LOKET', 'POLI'):
        raise AccessDenied('Check-out ini hanya untuk petugas Loket atau Poli.')
    require_role(session, session.role)
    return session.role


def _account(conn, user_id, role):
    with conn.cursor() as cur:
        cur.execute('SELECT role,is_active FROM sirasa.users WHERE id=%s', (user_id,))
        if cur.fetchone() != (role, True):
            raise AccessDenied('Akun petugas tidak aktif atau role berubah.')


def pending(session):
    """Read-only, termasuk penugasan hari sebelumnya yang masih terbuka."""
    role = _role(session)
    with open_connection(load_settings()) as conn:
        _account(conn, session.user_id, role)
        return repo.open_duties(conn, session.user_id, role)


def check_out(session, assignment_id):
    """Satu transaksi: lock -> validasi -> update -> audit; gagal = rollback."""
    role = _role(session)
    try:
        assignment_id = int(assignment_id)
        if assignment_id <= 0:
            raise ValueError
    except (TypeError, ValueError) as exc:
        raise CheckoutValidationError('ID penugasan tidak valid.') from exc
    with open_connection(load_settings()) as conn:
        from ..repositories.operational_repo import lock
        lock(conn)
        _account(conn, session.user_id, role)
        duty = repo.lock_assignment(conn, session.user_id, assignment_id, role)
        if duty is None:
            raise CheckoutValidationError('Penugasan aktif tidak ditemukan.')
        attendance = repo.lock_attendance(conn, assignment_id)
        if attendance is None:
            raise CheckoutValidationError('Petugas belum check-in.')
        attendance_id, checked_out = attendance
        if checked_out is not None:
            raise CheckoutValidationError('Check-out sudah tercatat dan tidak dapat diulang.')
        if role == 'LOKET':
            if repo.ongoing_loket(conn, attendance_id):
                raise CheckoutValidationError('Selesaikan pendaftaran aktif sebelum check-out.')
        else:
            if duty['clinic_id'] is None or not repo.lock_poli_queue(conn, duty['clinic_id']):
                raise CheckoutValidationError('Pengendali antrean Poli tidak tersedia.')
            if repo.ongoing_poli(conn, duty, attendance_id):
                raise CheckoutValidationError('Selesaikan panggilan Poli aktif yang menjadi tanggung jawab Anda.')
        # Same transaction/operational lock as the existing checkout path.
        status = repo.checkout_status(conn, attendance_id)
        reason = checkout_block(*status) if status is not None else checkout_block(None, None)
        if reason:
            raise CheckoutValidationError(reason)
        if not repo.set_checkout(conn, attendance_id):
            raise CheckoutValidationError('Check-out sudah dilakukan dari terminal lain.')
        log_action(conn, session.user_id, 'CHECK_OUT', 'attendances', attendance_id,
                   f'Check-out manual petugas {role} pada penugasan {assignment_id}')
        return True
