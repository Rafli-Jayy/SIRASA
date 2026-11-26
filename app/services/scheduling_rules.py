"""Aturan murni penjadwalan normal SIRASA (SCHED-FOUNDATION-01A).

Tidak membaca/menulis DB, tidak mengotorisasi Admin, tidak membuat penugasan.
Waktu diberikan oleh pemanggil agar batas dapat diuji secara deterministik.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Iterable

WIB = timezone(timedelta(hours=7), name="WIB")
OPEN_TIME = time(7)
CLOSE_TIME = time(21, 30)
MIN_GAP = timedelta(minutes=30)
EDIT_LEAD = timedelta(hours=3)
HOLIDAY_LEAD = timedelta(hours=1)


class SchedulingRuleError(ValueError):
    """Rancangan jadwal tidak memenuhi aturan yang telah disepakati."""


def _wib(now: datetime) -> datetime:
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise SchedulingRuleError("Waktu acuan wajib memiliki timezone.")
    return now.astimezone(WIB)


def _date_only(day: date) -> None:
    if not isinstance(day, date) or isinstance(day, datetime):
        raise SchedulingRuleError("Tanggal tugas harus berupa date.")


@dataclass(frozen=True)
class ShiftWindow:
    """Jam shift master pada satu tanggal operasional; bukan ID shift publikasi."""

    work_date: date
    start_time: time
    end_time: time

    def __post_init__(self) -> None:
        _date_only(self.work_date)
        if any(not isinstance(t, time) or t.tzinfo is not None
               for t in (self.start_time, self.end_time)):
            raise SchedulingRuleError("Jam shift harus berupa time lokal tanpa timezone.")
        if self.start_time >= self.end_time:
            raise SchedulingRuleError("Shift harus selesai setelah mulai pada tanggal yang sama.")

    @property
    def starts_at(self) -> datetime:
        return datetime.combine(self.work_date, self.start_time, WIB)

    @property
    def ends_at(self) -> datetime:
        return datetime.combine(self.work_date, self.end_time, WIB)

    @property
    def duration(self) -> timedelta:
        return self.ends_at - self.starts_at


def validate_normal_shift(shift: ShiftWindow) -> None:
    """Batas generator normal; tidak mengubah/menghapus master lama."""
    if shift.start_time < OPEN_TIME or shift.end_time > CLOSE_TIME:
        raise SchedulingRuleError("Shift normal harus berada pada 07.00–21.30 WIB.")


def validate_shift_gap(first: ShiftWindow, second: ShiftWindow) -> None:
    """Jeda 30 menit untuk dua shift pada tanggal yang sama.

    Istirahat minimum antarhari belum diputuskan; tidak diberlakukan di sini.
    """
    if first.work_date != second.work_date:
        return
    earlier, later = sorted((first, second), key=lambda s: s.starts_at)
    if later.starts_at < earlier.ends_at:
        raise SchedulingRuleError("Shift tidak boleh bertumpang tindih.")
    if later.starts_at - earlier.ends_at < MIN_GAP:
        raise SchedulingRuleError("Jeda antar-shift minimal 30 menit.")


def validate_staff_assignment(candidate: ShiftWindow,
                              existing: Iterable[ShiftWindow], *,
                              extra_shift_approved: bool = False) -> None:
    """Satu shift/hari secara default, tambahan perlu approval Admin.

    existing harus berisi penugasan aktif petugas yang sama, tidak termasuk
    baris yang sedang digantikan. Flag bukan bukti otorisasi; service pemanggil
    kelak wajib memverifikasi approval. Batas kumulatif belum ditentukan.
    """
    validate_normal_shift(candidate)
    same_day = [shift for shift in existing if shift.work_date == candidate.work_date]
    for shift in same_day:
        validate_shift_gap(shift, candidate)
    if same_day and extra_shift_approved is not True:
        raise SchedulingRuleError("Shift tambahan memerlukan persetujuan Admin.")


def normal_change_deadline(*, old: ShiftWindow | None = None,
                           new: ShiftWindow | None = None) -> datetime:
    """Tambah/buka: new; tutup: old; ubah: waktu mulai paling awal."""
    windows = [shift for shift in (old, new) if shift is not None]
    if not windows:
        raise SchedulingRuleError("Shift lama atau usulan wajib tersedia.")
    return min(shift.starts_at for shift in windows) - EDIT_LEAD


def validate_normal_change(now: datetime, *, old: ShiftWindow | None = None,
                           new: ShiftWindow | None = None) -> None:
    """Tepat 3 jam sebelum shift diizinkan; tidak ada bypass HSC di 01A."""
    if new is not None:
        validate_normal_shift(new)
    deadline = normal_change_deadline(old=old, new=new)
    if _wib(now) > deadline:
        raise SchedulingRuleError(f"Batas perubahan normal: {deadline:%d-%m-%Y %H:%M} WIB (3 jam sebelum shift).")


def validate_normal_leave(now: datetime, work_date: date) -> None:
    """Izin normal H-1 menurut tanggal WIB; bukan selisih 24 jam."""
    _date_only(work_date)
    if _wib(now).date() >= work_date:
        raise SchedulingRuleError("Izin normal paling lambat satu hari sebelum tugas.")


def week_bounds(day: date) -> tuple[date, date]:
    """Periode tetap Senin–Minggu, termasuk pergantian bulan/tahun."""
    _date_only(day)
    monday = day - timedelta(days=day.weekday())
    return monday, monday + timedelta(days=6)


def eligible_generation_windows(now: datetime, week_day: date,
                                windows: Iterable[ShiftWindow], *,
                                holidays: Iterable[date] = ()) -> tuple[ShiftWindow, ...]:
    """Filter tanggal/shift dalam minggu yang masih memenuhi 3 jam sebelum shift.

    Tidak menggeser jam dan tidak membuat jadwal. Validasi kebutuhan, konflik,
    publikasi lama, serta availability belum menjadi tanggung jawab filter ini.
    Shift master di luar rentang ditolak, bukan diubah secara diam-diam.
    """
    current = _wib(now)
    begin, end = week_bounds(week_day)
    closed_dates = frozenset(holidays)
    result = []
    for shift in windows:
        if not begin <= shift.work_date <= end or shift.work_date in closed_dates:
            continue
        if shift.work_date < current.date():
            continue
        validate_normal_shift(shift)
        if current <= normal_change_deadline(new=shift):
            result.append(shift)
    return tuple(sorted(result, key=lambda s: (s.starts_at, s.ends_at)))


def next_period_reminder_due(now: datetime, period_end: date, *,
                             next_period_ready: bool) -> bool:
    """H-3 kalender WIB sampai periode habis; bukan notifikasi terjadwal."""
    _date_only(period_end)
    today = _wib(now).date()
    return (not next_period_ready
            and period_end - timedelta(days=3) <= today <= period_end)


def holiday_deadline(index_one: ShiftWindow,
                     earliest_open: ShiftWindow) -> datetime:
    """Cutoff libur global: satu jam sebelum pembukaan paling awal.

    Pemanggil memasok shift indeks 01 dan shift buka terawal dari snapshot
    publikasi; ID/index/ranking dan status publikasi belum disimpan modul ini.
    """
    if index_one.work_date != earliest_open.work_date:
        raise SchedulingRuleError("Referensi shift libur harus pada tanggal yang sama.")
    return min(index_one.starts_at, earliest_open.starts_at) - HOLIDAY_LEAD


def validate_holiday_cutoff(now: datetime, index_one: ShiftWindow,
                            earliest_open: ShiftWindow) -> None:
    if _wib(now) > holiday_deadline(index_one, earliest_open):
        raise SchedulingRuleError("Batas konfirmasi libur operasional telah lewat.")
