"""01E2 — pengelolaan kualifikasi eksplisit Admin; bukan penugasan."""
from __future__ import annotations
from ..repositories import doctor_eligibility_repo as repo
from ..repositories import scheduling_inputs_repo as inputs
from ..repositories import scheduling_generator_repo as generator
from ..utils.permissions import AccessDenied, require_role
from .scheduling_rules import WIB


class EligibilityError(ValueError):
    """Perubahan tidak dapat dilakukan secara aman."""


def _connect():
    from ..config import load_settings
    from ..db import open_connection
    return open_connection(load_settings())


def _authorize(conn, session):
    require_role(session,'ADMIN')
    if inputs.account_status(conn,session.user_id) != ('ADMIN',True):
        raise AccessDenied('Akun Admin tidak aktif atau role berubah.')


def _snapshot(conn):
    return {'doctors':repo.doctors(conn),'clinics':repo.clinics(conn),
            'mappings':repo.mappings(conn)}


def snapshot(session):
    require_role(session,'ADMIN')
    with _connect() as conn:
        inputs.begin_read_only(conn)
        _authorize(conn,session)
        return _snapshot(conn)


def mapping_version(row):
    """None for absent; compare status + update timestamp from reviewed snapshot."""
    return None if row is None else (row['is_active'],row['updated_at'])


def find_mapping(data, doctor_id, clinic_id):
    return next((r for r in data['mappings'] if r['doctor_user_id']==doctor_id
                 and r['clinic_id']==clinic_id),None)


def change(session, doctor_id, clinic_id, active, *, expected, confirmed=False):
    require_role(session,'ADMIN')
    if confirmed is not True:
        raise EligibilityError('Konfirmasi Admin diperlukan.')
    if any(type(i) is not int or i<=0 for i in (doctor_id,clinic_id)) or type(active) is not bool:
        raise EligibilityError('Dokter, Poli, atau status tidak valid.')
    with _connect() as conn:
        repo.lock_changes(conn)
        _authorize(conn,session)
        data=_snapshot(conn)
        old=find_mapping(data,doctor_id,clinic_id)
        if mapping_version(old)!=expected:
            raise EligibilityError('Kualifikasi berubah sejak preview; muat ulang.')
        if active:
            if not any(r['id']==doctor_id and r['is_active'] for r in data['doctors']):
                raise EligibilityError('Pilih akun Dokter aktif.')
            if not any(r['id']==clinic_id and r['is_active'] for r in data['clinics']):
                raise EligibilityError('Pilih Poli aktif.')
        elif old is None:
            raise EligibilityError('Kualifikasi belum tersedia.')
        if old is not None and old['is_active']==active:
            raise EligibilityError('Status kualifikasi sudah sama.')
        if not active:
            today=generator.database_now(conn).astimezone(WIB).date()
            protected=repo.protected_assignments(conn,doctor_id,clinic_id,today)
            if protected:
                ids=', '.join(str(r['id']) for r in protected[:5])
                raise EligibilityError(f'Ada {len(protected)} penugasan terbit/kehadiran terbuka (ID {ids}); selesaikan penugasan terlebih dahulu.')
        if old is None:
            repo.insert_mapping(conn,doctor_id,clinic_id,session.user_id)
        else:
            repo.set_active(conn,doctor_id,clinic_id,active)
        repo.audit(conn,session.user_id,doctor_id,clinic_id,None if old is None else old['is_active'],active)
        repo.notify(conn)
