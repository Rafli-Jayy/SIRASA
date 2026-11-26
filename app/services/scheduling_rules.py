"""Aturan murni penjadwalan normal SIRASA (SCHED-FOUNDATION-01A).

Tidak membaca/menulis DB, tidak mengotorisasi Admin, tidak membuat penugasan.
Waktu diberikan oleh pemanggil agar batas dapat diuji secara deterministik.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Iterable, Literal
import re

WIB = timezone(timedelta(hours=7), name="WIB")
MIN_GAP = timedelta(minutes=30)
EDIT_LEAD = timedelta(hours=3)
HOLIDAY_LEAD = timedelta(hours=1)


class SchedulingRuleError(ValueError):
    """Rancangan jadwal tidak memenuhi aturan yang telah disepakati."""



# 24:00 is an end-of-day boundary, not a datetime.time and not 00:00.
END_OF_DAY: Literal["24:00"] = "24:00"
ShiftEnd = time | Literal["24:00"]
_CLOCK = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9](?:\.[0-9]{1,6})?)?", re.ASCII)
_MIDNIGHT_END = re.compile(r"24:00(?::00(?:\.0{1,6})?)?", re.ASCII)


def parse_shift_clock(value: str, *, end: bool = False) -> ShiftEnd:
    """Parse local clock text, including exact PostgreSQL end-of-day text.

    This pure adapter does not install a database driver codec. UI callers
    can impose HH:MM formatting separately; no timezone or rounding here.
    """
    if not isinstance(value, str):
        raise SchedulingRuleError("Jam wajib berupa teks lokal.")
    if end and _MIDNIGHT_END.fullmatch(value):
        return END_OF_DAY
    if not _CLOCK.fullmatch(value):
        raise SchedulingRuleError("Jam tidak valid; 24:00 hanya untuk jam selesai.")
    return time.fromisoformat(value)


def shift_clock_key(value: ShiftEnd, *, end: bool = False) -> int:
    """Exact microseconds since start of date; use instead of mixed sorting."""
    if end and type(value) is str and value == END_OF_DAY:
        return 86_400_000_000
    if not isinstance(value, time) or value.tzinfo is not None:
        raise SchedulingRuleError("Jam shift harus lokal; 24:00 hanya untuk akhir.")
    return ((value.hour * 60 + value.minute) * 60 + value.second) * 1_000_000 + value.microsecond


def shift_clock_sql(value: ShiftEnd, *, end: bool = False) -> str:
    """For a future parameterized %s::time write, never SQL interpolation."""
    shift_clock_key(value, end=end)
    return "24:00:00" if value == END_OF_DAY else value.isoformat()


def format_shift_clock(value: ShiftEnd, *, end: bool = False) -> str:
    """Display minute precision without converting 24:00 to 00:00."""
    shift_clock_key(value, end=end)
    return END_OF_DAY if value == END_OF_DAY else value.strftime("%H:%M")


def _wib(now: datetime) -> datetime:
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise SchedulingRuleError("Waktu acuan wajib memiliki timezone.")
    return now.astimezone(WIB)


def _date_only(day: date) -> None:
    if not isinstance(day, date) or isinstance(day, datetime):
        raise SchedulingRuleError("Tanggal tugas harus berupa date.")


@dataclass(frozen=True)
class ShiftWindow:
    """Interval WIB dalam satu tanggal; 24:00 eksklusif di batas hari."""

    work_date: date
    start_time: time
    end_time: ShiftEnd

    def __post_init__(self) -> None:
        _date_only(self.work_date)
        start = shift_clock_key(self.start_time)
        end = shift_clock_key(self.end_time, end=True)
        if start >= end:
            raise SchedulingRuleError("Shift harus selesai setelah mulai pada tanggal yang sama.")
        if self.end_time == END_OF_DAY and self.work_date == date.max:
            raise SchedulingRuleError("Tanggal selesai di luar rentang kalender.")

    @property
    def starts_at(self) -> datetime:
        return datetime.combine(self.work_date, self.start_time, WIB)

    @property
    def ends_at(self) -> datetime:
        if self.end_time == END_OF_DAY:
            return datetime.combine(self.work_date + timedelta(days=1), time.min, WIB)
        return datetime.combine(self.work_date, self.end_time, WIB)

    @property
    def duration(self) -> timedelta:
        return self.ends_at - self.starts_at


def validate_normal_shift(shift: ShiftWindow) -> None:
    """Rentang 00:00–24:00; batas durasi normal lama (<24 jam) dipertahankan."""
    if not isinstance(shift, ShiftWindow) or not timedelta(0) < shift.duration < timedelta(days=1):
        raise SchedulingRuleError("Durasi shift wajib positif dan kurang dari 24 jam.")


def validate_shift_gap(first: ShiftWindow, second: ShiftWindow) -> None:
    """Jeda operasional 30 menit, termasuk batas tanggal layanan."""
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
    others = tuple(existing)
    same_day = [shift for shift in others if shift.work_date == candidate.work_date]
    for shift in others:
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
    Interval tidak valid ditolak, bukan diubah secara diam-diam.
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
