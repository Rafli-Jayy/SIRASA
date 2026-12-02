"""Penutupan transaksi lama dengan preview, penguncian, audit dan konfirmasi."""
from dataclasses import dataclass
from datetime import date
from ..config import load_settings
from ..db import open_connection, PsycopgError
from ..utils.permissions import require_role
from ..repositories import rollover_repo as repo, admin_repo
from ..repositories import rollover_shift_guard_repo as shift_guard
from .admin_service import AdminValidationError, _authorize

SAFE, REGISTRATION, PROTECTED = 'AMAN DITUTUP', 'TINJAU PENDAFTARAN', 'TERLINDUNGI'


def classify(r):
    """Fail closed: hanya kombinasi status konsisten yang boleh diubah."""
    l,p,s,v = (r[k] for k in ('loket_status','poli_status','service_result','visit_status'))
    if (r['final_status'] != 'AKTIF' or r['active_exam'] or r['active_transfer'] or r['has_exam']
            or not r['service_matches'] or not r['visit_matches']):
        return PROTECTED
    if r['visit_id'] is None and r['poli_id'] is None:
        if l in ('MENUNGGU','DIPANGGIL','DITANGGUHKAN') and r['service_id'] is None:
            return SAFE
        if l=='DILAYANI' and s=='SEDANG_PROSES':
            return REGISTRATION
    if l=='SELESAI' and s=='BERHASIL' and r['visit_id'] is not None:
        if (p,v) in (('MENUNGGU','MENUNGGU_POLI'),('DITANGGUHKAN','MENUNGGU_POLI'),('DIPANGGIL','DIPANGGIL_POLI')):
            return SAFE
    return PROTECTED


def recovery_candidate(row):
    """Hanya alokasi Poli lama yang utuh dan belum pernah diterima Dokter.

    Bukti yang hilang atau tidak pasti selalu berarti terlindungi. Kandidat
    tidak masuk bulk closure, bahkan jika pengguna menyetujui penutupan aman.
    """
    return (classify(row) == PROTECTED
            and row.get('final_status') == 'AKTIF'
            and row.get('loket_status') == 'SELESAI'
            and row.get('service_result') == 'BERHASIL'
            and row.get('poli_status') == 'DILAYANI'
            and row.get('visit_status') == 'DIPANGGIL_POLI'
            and all(row.get(k) is not None for k in (
                'ticket_id', 'loket_id', 'poli_id', 'service_id', 'visit_id', 'claimed_room_id'))
            and all(row.get(k) is True for k in ('service_matches', 'visit_matches', 'recovery_context_ok'))
            and all(row.get(k) is False for k in (
                'active_exam', 'has_exam', 'active_transfer', 'has_transfer',
                'doctor_accepted', 'doctor_accept_logged')))


@dataclass(frozen=True)
class Plan:
    day: date
    rows: tuple
    audio: tuple

    @property
    def safe(self): return tuple(r for r in self.rows if classify(r)==SAFE)
    @property
    def registrations(self): return tuple(r for r in self.rows if classify(r)==REGISTRATION)
    @property
    def protected(self): return tuple(r for r in self.rows if classify(r)==PROTECTED)
    @property
    def recoverable(self):
        # Konservatif: TTS belum selesai pada tanggal ini memblokir recovery.
        return tuple(r for r in self.rows if recovery_candidate(r)) if not self.audio else ()

    @property
    def pending(self): return tuple(i for i,state in self.audio if state=='MENUNGGU')


def _day(value, today):
    try:
        day=date.fromisoformat(str(value))
    except (ValueError, TypeError) as exc:
        raise AdminValidationError('Tanggal tidak valid (YYYY-MM-DD).') from exc
    if day>=today: raise AdminValidationError('Hanya tanggal sebelum hari ini (WIB) yang dapat ditutup.')
    return day


def _ensure_shift_ended(conn, day):
    if day in shift_guard.protected_dates(conn, [day]):
        raise AdminValidationError(
            "Tanggal pelayanan masih memiliki shift yang belum berakhir. "
            "Penutupan harian belum diizinkan.")


def _plan(conn, day):
    return Plan(day, tuple(repo.items(conn,day)),repo.audio(conn,day))


def dates(session):
    require_role(session,'ADMIN')
    with open_connection(load_settings()) as conn:
        _authorize(conn,session)
        days = repo.dates(conn,repo.today(conn))
        protected = shift_guard.protected_dates(conn, days)
        return [day for day in days if day not in protected]


def preview(session, value):
    require_role(session,'ADMIN')
    with open_connection(load_settings()) as conn:
        with conn.cursor() as cur:
            cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        _authorize(conn,session)
        day = _day(value,repo.today(conn))
        _ensure_shift_ended(conn, day)
        return _plan(conn, day)


def close(session, expected, registration_number=None):
    require_role(session,'ADMIN')
    if not isinstance(expected,Plan): raise AdminValidationError('Preview penutupan wajib tersedia.')
    try:
        with open_connection(load_settings()) as conn:
            _authorize(conn,session)
            shift_guard.lock_schedule(conn)
            repo.lock_for_closure(conn)
            day=_day(expected.day,repo.today(conn))
            _ensure_shift_ended(conn, day)
            current=_plan(conn,day)
            if current!=expected:
                raise AdminValidationError('Data berubah sejak preview. Tinjau ulang sebelum menutup.')
            if registration_number is not None:
                matches=[r for r in current.registrations if r['daily_number']==registration_number]
                if len(matches)!=1: raise AdminValidationError('Nomor bukan pendaftaran lama yang dapat ditutup.')
                r=matches[0]
                repo.close_item(conn,r,registration=True)
                admin_repo.log_action(conn,session.user_id,'DAILY_ROLLOVER_REGISTRATION','tickets',r['ticket_id'],
                    f'{day} · nomor {registration_number:03d} · pendaftaran dibatalkan, tiket GAGAL_DAFTAR; konfirmasi Admin')
                return 1,0
            if not current.safe and not current.pending: return 0,0
            for r in current.safe:
                repo.close_item(conn,r)
                admin_repo.log_action(conn,session.user_id,'DAILY_ROLLOVER_TICKET','tickets',r['ticket_id'],
                    f'{day} · nomor {r["daily_number"]:03d} · pelayanan berakhir, dibatalkan')
            repo.skip_audio(conn,current.pending)
            admin_repo.log_action(conn,session.user_id,'DAILY_ROLLOVER','tickets',None,
                f'{day} · {len(current.safe)} tiket dibatalkan; {len(current.pending)} TTS dilewati; '
                f'{len(current.registrations)} pendaftaran dan {len(current.protected)} kasus terlindungi tidak diubah')
            return len(current.safe),len(current.pending)
    except PsycopgError as exc:
        if getattr(exc,'sqlstate',None)=='55P03':
            raise AdminValidationError('Ada transaksi pelayanan/worker aktif. Tidak ada perubahan; coba ulang preview.') from exc
        raise


def recover(session, expected, number, reason):
    """Pembatalan satu kandidat yang secara eksplisit ditinjau Admin."""
    require_role(session, 'ADMIN')
    if not isinstance(expected, Plan) or type(number) is not int or number <= 0:
        raise AdminValidationError('Preview dan nomor tiket wajib valid.')
    if not isinstance(reason, str) or not 10 <= len(reason.strip()) <= 200 or not reason.isprintable():
        raise AdminValidationError('Alasan wajib 10–200 karakter cetak, tanpa data pasien.')
    reason = reason.strip()
    try:
        with open_connection(load_settings()) as conn:
            _authorize(conn, session)
            shift_guard.lock_schedule(conn)
            repo.lock_for_closure(conn)
            repo.lock_recovery(conn)
            day = _day(expected.day, repo.today(conn))
            _ensure_shift_ended(conn, day)
            current = _plan(conn, day)
            if current != expected:
                raise AdminValidationError('Data berubah sejak preview. Tinjau ulang.')
            matches = [r for r in current.recoverable if r['daily_number'] == number]
            if len(matches) != 1:
                raise AdminValidationError('Tiket tidak memenuhi syarat pemulihan; tetap terlindungi.')
            row = matches[0]
            repo.close_item(conn, row)
            admin_repo.log_action(conn, session.user_id, 'DAILY_ROLLOVER_RECOVERY',
                                  'tickets', row['ticket_id'],
                                  f'{day} · nomor {number:03d} · pembatalan sebelum pemeriksaan; alasan: {reason}')
            with conn.cursor() as cur:
                cur.execute('SET CONSTRAINTS ALL IMMEDIATE')
            return number
    except PsycopgError as exc:
        if getattr(exc, 'sqlstate', None) == '55P03':
            raise AdminValidationError('Transaksi lain aktif. Tidak ada perubahan; tinjau ulang.') from exc
        raise


def history(session):
    require_role(session,'ADMIN')
    with open_connection(load_settings()) as conn:
        _authorize(conn,session)
        return repo.history(conn)
