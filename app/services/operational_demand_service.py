"""Tahap 01A: kontrak kebutuhan operasional mingguan (tanpa akses database).

Kebutuhan fasilitas terpisah dari identitas petugas. Modul ini TIDAK menyusun
penugasan, menulis DB, membuat sesi Dokter, atau mengubah kehadiran pasien.
Saat menghubungkan ke PostgreSQL, ID shift/lokasi harus divalidasi terhadap
master aktif pada repository dan tanggal harus diverifikasi ulang saat simpan.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable, Mapping


ROLES = ("LOKET", "POLI", "DOKTER")
LOCATION_COLUMN = {"LOKET": "counter_id", "POLI": "clinic_id", "DOKTER": "room_id"}


class OperationalDemandError(ValueError):
    """Kebutuhan jadwal tidak valid; tidak ada perubahan database."""


@dataclass(frozen=True)
class WeeklyDemand:
    """Kebutuhan pada hari ISO 1=Senin ... 7=Minggu (BUKAN jadwal nama petugas)."""

    weekday: int
    role: str
    shift_id: int
    location_id: int
    needed: int
    valid_from: date
    valid_until: date | None = None
    enabled: bool = True


@dataclass(frozen=True)
class DemandSlot:
    day: date
    role: str
    shift_id: int
    location_id: int
    needed: int

    @property
    def key(self) -> tuple[date, str, int, int]:
        return (self.day, self.role, self.shift_id, self.location_id)


@dataclass(frozen=True)
class SlotCoverage:
    slot: DemandSlot
    scheduled: int

    @property
    def missing(self) -> int:
        return max(self.slot.needed - self.scheduled, 0)

    @property
    def excess(self) -> int:
        return max(self.scheduled - self.slot.needed, 0)


@dataclass(frozen=True)
class DemandPreview:
    begin: date
    end: date
    slots: tuple[DemandSlot, ...]

    @property
    def total_positions(self) -> int:
        return sum(slot.needed for slot in self.slots)


def _positive_int(value: object, label: str) -> int:
    # bool adalah int dalam Python; jangan terima True sebagai ID 1.
    if type(value) is not int or value <= 0:
        raise OperationalDemandError(f"{label} harus angka bulat positif.")
    return value


def validate_weekly_demand(pattern: WeeklyDemand) -> None:
    if not isinstance(pattern, WeeklyDemand):
        raise OperationalDemandError("Pola kebutuhan harus bertipe WeeklyDemand.")
    if type(pattern.weekday) is not int or not 1 <= pattern.weekday <= 7:
        raise OperationalDemandError("Hari harus 1 (Senin) sampai 7 (Minggu).")
    if pattern.role not in ROLES:
        raise OperationalDemandError("Role harus LOKET, POLI, atau DOKTER.")
    _positive_int(pattern.shift_id, "ID shift")
    _positive_int(pattern.location_id, "ID lokasi")
    _positive_int(pattern.needed, "Jumlah petugas")
    if pattern.needed > 3:
        raise OperationalDemandError("Kebutuhan per lokasi/shift maksimal 3 pada rancangan awal.")
    if pattern.role in ("LOKET", "DOKTER") and pattern.needed != 1:
        raise OperationalDemandError("Satu Loket/ruang Dokter hanya satu petugas per shift.")
    if type(pattern.valid_from) is not date:
        raise OperationalDemandError("Tanggal mulai harus berupa date.")
    if pattern.valid_until is not None and type(pattern.valid_until) is not date:
        raise OperationalDemandError("Tanggal akhir harus berupa date atau None.")
    if pattern.valid_until is not None and pattern.valid_until < pattern.valid_from:
        raise OperationalDemandError("Tanggal akhir pola tidak boleh sebelum tanggal mulai.")
    if type(pattern.enabled) is not bool:
        raise OperationalDemandError("Status aktif pola harus boolean.")


def build_demand_preview(
    patterns: Iterable[WeeklyDemand], begin: date, end: date
) -> DemandPreview:
    """Ekspansi kebutuhan untuk maksimal 31 hari, deterministik dan read-only.

    Pola duplikat pada tanggal+role+shift+lokasi ditolak; jangan menjumlahkan
    diam-diam karena dapat menghasilkan penugasan berlebih.
    """
    if type(begin) is not date or type(end) is not date:
        raise OperationalDemandError("Periode harus berupa tanggal date.")
    if end < begin or (end - begin).days >= 31:
        raise OperationalDemandError("Rentang tanggal harus berurutan, maksimal 31 hari.")
    entries = tuple(patterns)
    for pattern in entries:
        validate_weekly_demand(pattern)
    slots: dict[tuple[date, str, int, int], DemandSlot] = {}
    for day_offset in range((end - begin).days + 1):
        day = begin + timedelta(days=day_offset)
        for pattern in entries:
            if not pattern.enabled or day.isoweekday() != pattern.weekday:
                continue
            if day < pattern.valid_from or (pattern.valid_until and day > pattern.valid_until):
                continue
            slot = DemandSlot(day, pattern.role, pattern.shift_id, pattern.location_id, pattern.needed)
            if slot.key in slots:
                raise OperationalDemandError(
                    f"Pola ganda pada {day}: {slot.role}, shift {slot.shift_id}, "
                    f"lokasi {slot.location_id}."
                )
            slots[slot.key] = slot
    return DemandPreview(
        begin, end,
        tuple(sorted(slots.values(), key=lambda s: (s.day, ROLES.index(s.role), s.shift_id, s.location_id)))
    )


def inspect_coverage(
    preview: DemandPreview, assignments: Iterable[Mapping[str, object]]
) -> tuple[SlotCoverage, ...]:
    """Bandingkan kebutuhan dengan penugasan TERJADWAL yang sudah ada.

    Ini hanya pemeriksaan cakupan slot; belum menilai bentrok, kelayakan
    petugas, status Check-in, ataupun kecukupan sesi dokter.
    """
    counts: dict[tuple[date, str, int, int], set[int]] = {}
    for row in assignments:
        if row.get("status") != "TERJADWAL":
            continue
        role = row.get("duty_type")
        if role not in LOCATION_COLUMN:
            continue
        user_id = row.get("user_id")
        day, shift_id = row.get("work_date"), row.get("shift_id")
        location_id = row.get(LOCATION_COLUMN[role])
        if type(user_id) is not int or user_id <= 0:
            continue
        key = (day, role, shift_id, location_id)
        counts.setdefault(key, set()).add(user_id)
    return tuple(SlotCoverage(slot, len(counts.get(slot.key, ()))) for slot in preview.slots)
