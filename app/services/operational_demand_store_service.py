"""SCHEDULE-DEMAND-001B: simpan pola kebutuhan dan baca kebutuhan efektif.

Tahap ini BELUM generator jadwal atau UI ADMIN. Create dibatasi untuk tanggal
mendatang agar tidak mengubah ekspektasi unit yang sedang melayani hari ini.
"""
from __future__ import annotations

from datetime import date
from dataclasses import dataclass

from ..config import load_settings
from ..db import open_connection
from ..repositories import operational_demand_repo as repo
from ..utils.permissions import require_role
from .admin_service import _authorize, _date
from .operational_demand_service import (
    DemandPreview, DemandSlot, OperationalDemandError, WeeklyDemand,
    ROLES, build_demand_preview, validate_weekly_demand,
)


@dataclass(frozen=True)
class EffectiveDemandPreview:
    """Kebutuhan efektif + slot sengaja ditutup; ini BUKAN jadwal terbit."""
    begin: date
    end: date
    slots: tuple[DemandSlot, ...]
    closed_slots: tuple[DemandSlot, ...]

    @property
    def total_positions(self):
        return sum(slot.needed for slot in self.slots)


def _positive(value, label):
    if type(value) is not int or value < 1:
        raise OperationalDemandError(f'{label} harus bilangan bulat positif.')
    return value


def _needed(role, needed, *, allow_zero=False):
    if type(needed) is not int or not (0 if allow_zero else 1) <= needed <= 3:
        raise OperationalDemandError('Jumlah kebutuhan tidak valid.')
    if role in ('LOKET','DOKTER') and needed not in ((0,1) if allow_zero else (1,)):
        raise OperationalDemandError('Satu Loket/ruang Dokter maksimal satu petugas per shift.')


def _check_period(begin, end):
    if type(begin) is not date or type(end) is not date or end < begin or (end-begin).days >= 31:
        raise OperationalDemandError('Periode preview harus dua tanggal berurutan, maksimal 31 hari.')


def _patterns(rows):
    result = []
    for row in rows:
        if not row['shift_active'] or not row['location_active']:
            raise OperationalDemandError(
                f'Pola kebutuhan {row["id"]} memakai shift/fasilitas nonaktif; perbaiki master data.')
        result.append(WeeklyDemand(row['weekday'],row['duty_type'],row['shift_id'],
                        row['location_id'],row['needed'],row['valid_from'],
                        row['valid_until'],bool(row['is_active'])))
    return result


def _apply_overrides(preview, rows):
    slots = {slot.key:slot for slot in preview.slots}
    closed = {}
    seen = set()
    for row in rows:
        if not row['shift_active'] or not row['location_active']:
            raise OperationalDemandError(
                f'Pengecualian tanggal {row["id"]} mengacu pada shift/fasilitas nonaktif.')
        key=(row['service_date'],row['duty_type'],row['shift_id'],row['location_id'])
        if key in seen:
            raise OperationalDemandError('Override tanggal ganda pada slot yang sama.')
        seen.add(key)
        if row['needed']==0:
            slots.pop(key,None)
            closed[key]=DemandSlot(*key,0)
        else:
            slots[key]=DemandSlot(*key,row['needed'])
    order=lambda s:(s.day,ROLES.index(s.role),s.shift_id,s.location_id)
    return EffectiveDemandPreview(preview.begin,preview.end,
        tuple(sorted(slots.values(),key=order)),
        tuple(sorted(closed.values(),key=order)))


def preview(session, begin, end):
    """Read-only; jadwal dari DB tidak diubah. Tanpa permintaan membuat tiket/sesi."""
    require_role(session,'ADMIN')
    begin,end=_date(begin,'Tanggal awal'),_date(end,'Tanggal akhir')
    _check_period(begin,end)
    with open_connection(load_settings()) as conn:
        with conn.cursor() as cur:
            cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        _authorize(conn,session)
        result=build_demand_preview(_patterns(repo.weekly(conn,begin,end)),begin,end)
        return _apply_overrides(result,repo.overrides(conn,begin,end))


def create_weekly(session, pattern: WeeklyDemand):
    """ADMIN membuat pola BARU, tidak memperbarui baris atau jadwal lama."""
    require_role(session,'ADMIN')
    validate_weekly_demand(pattern)
    with open_connection(load_settings()) as conn:
        _authorize(conn,session)
        repo.lock_write(conn)
        if pattern.valid_from<=repo.today(conn):
            raise OperationalDemandError('Pola baru hanya berlaku mulai besok; pekerjaan aktif tidak diubah.')
        if not repo.master_is_active(conn,pattern.role,pattern.shift_id,pattern.location_id):
            raise OperationalDemandError('Shift atau fasilitas tujuan tidak aktif/tidak ditemukan.')
        return repo.create_weekly(conn,pattern,session.user_id)


def create_day_override(session, service_date, role, shift_id, location_id, needed, note):
    """Satu pengecualian BARU per slot. Tidak menghapus penugasan yang sudah terbit."""
    require_role(session,'ADMIN')
    if role not in ROLES:
        raise OperationalDemandError('Role kebutuhan harus LOKET, POLI, atau DOKTER.')
    shift_id=_positive(shift_id,'ID shift')
    location_id=_positive(location_id,'ID lokasi')
    _needed(role,needed,allow_zero=True)
    day=_date(service_date,'Tanggal operasional')
    if not isinstance(note,str) or not 3 <= len(note.strip()) <= 200:
        raise OperationalDemandError('Catatan perubahan wajib 3–200 karakter.')
    note=note.strip()
    with open_connection(load_settings()) as conn:
        _authorize(conn,session)
        repo.lock_write(conn)
        if day<=repo.today(conn):
            raise OperationalDemandError('Pengecualian baru hanya untuk besok atau setelahnya pada tahap ini.')
        if not repo.master_is_active(conn,role,shift_id,location_id):
            raise OperationalDemandError('Shift atau fasilitas tujuan tidak aktif/tidak ditemukan.')
        if repo.has_published_assignment(conn,day,role,shift_id,location_id):
            raise OperationalDemandError(
                'Slot sudah punya penugasan terbit. Gunakan alur perubahan jadwal saat tahap 04 tersedia.')
        return repo.create_override(conn,day,role,shift_id,location_id,needed,note,session.user_id)
