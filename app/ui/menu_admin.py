"""Menu Admin: alur dari fungsi `run_admin_dashboard()` di bagian terbawah.

Dashboard -> _manage -> _jalankan_aksi_admin -> _buat_data_admin
-> admin_service -> admin_repo -> PostgreSQL.

Setiap form hanya menerima input dan memanggil tepat satu service.
"""
from __future__ import annotations

from datetime import date

import questionary
from rich.markup import escape
from rich import box
from rich.columns import Columns
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.console import Group
from .visual_components import baris_kartu, data_konteks, panel_keterangan

from ..config import ConfigurationError
from ..utils.permissions import AccessDenied
from ..utils.security import CryptoDependencyError, PasswordPolicyError
from ..session import UserSession
from ..db import DatabaseConnectionError, DatabaseDependencyError, PsycopgError
from ..services import admin_service as admin
from .console import STYLE, clear_and_header, console, pause
from ..utils.formatters import ROLES, DUTIES, time_label
from .tabel import build_detail, build_table


class Cancelled(Exception):
    """Pengguna membatalkan satu form dengan Esc/Ctrl+C."""


def _choose(prompt: str, options) -> object:
    value = questionary.select(prompt, choices=options, qmark=">", pointer=">", style=STYLE).ask()
    if value is None:
        raise Cancelled()
    return value


def _text(prompt: str, *, default: str = "") -> str:
    value = questionary.text(prompt, default=default, qmark=">", style=STYLE).ask()
    if value is None:
        raise Cancelled()
    return value


def _password(prompt: str) -> str:
    value = questionary.password(prompt, qmark=">", style=STYLE).ask()
    if value is None:
        raise Cancelled()
    return value


def _yesno(prompt: str) -> bool:
    value = questionary.confirm(prompt, default=False, qmark=">", style=STYLE).ask()
    if value is None:
        raise Cancelled()
    return bool(value)


def _records(session: UserSession, kind: str) -> list[dict]:
    return admin.list_data(session, kind)


LABELS = {
    "users": "Akun Petugas", "clinics": "Poli", "rooms": "Ruangan",
    "counters": "Loket", "shifts": "Shift Pelayanan",
    "weekly": "Jadwal Mingguan", "daily": "Penugasan Harian",
}


def _show_record_detail(kind: str, row: dict) -> None:
    """Detail dibuka di layar tersendiri, tanpa memperlebar daftar."""
    clear_and_header(f"RINCIAN {LABELS[kind].upper()}", "Informasi lengkap")
    console.print(build_detail(kind, row))
    console.print()
    pause()


def _show_records(session: UserSession, kind: str) -> None:
    """Tampilkan daftar per halaman tanpa menumpuk puluhan baris."""
    data = _records(session, kind)
    page = 0
    while True:
        # Sisakan ruang untuk header, navigasi dan prompt pada terminal kecil.
        page_size = max(3, min(8, console.height - 13))
        page_count = max(1, (len(data) + page_size - 1) // page_size)
        page = min(page, page_count - 1)
        start = page * page_size
        rows = data[start:start + page_size]
        clear_and_header(f"DAFTAR {LABELS[kind].upper()}",
                         f"{len(data)} data  ·  Halaman {page+1}/{page_count}")
        if not data:
            console.print("[dim]Belum ada data. Pilih Tambah dari menu sebelumnya.[/dim]")
            pause()
            return
        console.print(build_table(kind, rows, start=start + 1, width=console.width))
        if console.width < 112:
            console.print("[dim]Informasi lainnya tersedia melalui Lihat rincian.[/dim]")
        options = []
        if page > 0:
            options.append(questionary.Choice("Halaman sebelumnya", value="prev"))
        if page + 1 < page_count:
            options.append(questionary.Choice("Halaman berikutnya", value="next"))
        options.append(questionary.Choice("Lihat rincian data", value="detail"))
        options.append(questionary.Choice("Kembali", value="back"))
        try:
            action = _choose("Navigasi daftar:", options)
            if action == "back":
                return
            if action == "prev":
                page -= 1
            elif action == "next":
                page += 1
            else:
                choices = [questionary.Choice(
                    f"{start+i+1}. {_record_label(kind, record)}", value=i,
                ) for i, record in enumerate(rows)]
                choices.append(questionary.Choice("Kembali ke daftar", value="back_to_list"))
                selected = _choose("Pilih data:", choices)
                if selected != "back_to_list":
                    _show_record_detail(kind, rows[int(selected)])
        except Cancelled:
            return


def _record_label(kind: str, record: dict) -> str:
    """Nama ringkas yang juga dipakai pada pilihan data/penugasan."""
    if kind == "users":
        return f"{record.get('full_name', 'Petugas')} ({record.get('username', '-')})"
    if kind == "rooms":
        return f"{record.get('name', '-')} — {record.get('clinic', '-')}"
    if kind == "shifts":
        return (f"{record.get('name', '-')} "
                f"({time_label(record.get('start_time'))}–{time_label(record.get('end_time'))})")
    if kind in {"weekly", "daily"}:
        return f"{record.get('staff_name') or record.get('username', '-')} — {record.get('location_name') or '-'}"
    return f"{record.get('name', '-')} ({record.get('code', '-')})"


def _select_record(session: UserSession, kind: str, prompt: str,
                   *, required_role: str | None = None, include_inactive: bool = False) -> int:
    rows = _records(session, kind)
    if required_role and kind == "users":
        rows = [r for r in rows if r["role"] == required_role and r["is_active"]]
    elif not include_inactive:
        rows = [r for r in rows if r.get("is_active", True)]
    if not rows:
        raise admin.AdminValidationError(f"Belum ada {LABELS[kind].lower()} yang dapat dipilih.")
    choices = [questionary.Choice(_record_label(kind, r), value=r["id"]) for r in rows]
    return int(_choose(prompt, choices))


def _create_user(session: UserSession) -> None:
    username = _text("Username:")
    full_name = _text("Nama lengkap:")
    role = str(_choose("Jenis petugas:", [
        questionary.Choice(ROLES[value], value=value)
        for value in ("ADMIN", "LOKET", "POLI", "DOKTER")
    ]))
    password = _password("Password awal (minimal 12 karakter):")
    confirmation = _password("Ulangi password:")
    if password != confirmation:
        raise admin.AdminValidationError("Konfirmasi password tidak cocok.")
    admin.create_staff(session, username, full_name, password, role)
    console.print(f"[green]Akun {escape(username)} berhasil dibuat.[/green]")


def _toggle_user(session: UserSession) -> None:
    staff_id = _select_record(session, "users", "Pilih akun:", include_inactive=True)
    active = bool(_choose("Ubah status menjadi:", [
        questionary.Choice("Aktif", value=True),
        questionary.Choice("Nonaktif", value=False),
    ]))
    if not _yesno("Yakin mengubah status akun tersebut?"):
        return
    admin.set_staff_active(session, staff_id, active)
    console.print("[green]Status akun diperbarui.[/green]")


def _create_clinic(session: UserSession) -> None:
    admin.create_clinic(
        session, _text("Kode Poli (contoh UMUM):"), _text("Nama Poli:"),
        _text("Estimasi pemeriksaan (menit):", default="15"),
        _text("Cadangan waktu pemeriksaan (menit):", default="15"),
    )
    console.print("[green]Poli berhasil ditambahkan.[/green]")


def _create_room(session: UserSession) -> None:
    clinic_id = _select_record(session, "clinics", "Pilih Poli:")
    admin.create_room(session, clinic_id, _text("Kode ruang:"), _text("Nama ruang:"))
    console.print("[green]Ruangan berhasil ditambahkan.[/green]")


def _create_location(session: UserSession, kind: str) -> None:
    label = "Loket"
    code, name = _text(f"Kode {label}:"), _text(f"Nama {label}:")
    admin.create_counter(session, code, name)
    console.print(f"[green]{label} berhasil ditambahkan.[/green]")


def _create_shift(session: UserSession) -> None:
    admin.create_shift(session, _text("Nama shift:"),
        _text("Jam mulai (HH:MM):", default="08:00"),
        _text("Jam selesai (HH:MM):", default="12:00"))
    console.print("[green]Shift berhasil ditambahkan.[/green]")


def _pilih_data_penugasan(session: UserSession) -> tuple[str, int, int, int]:
    """Memilih tugas, petugas, shift, dan lokasi dalam urutan yang mudah diikuti."""
    duty_type = str(_choose("Jenis tugas:", [
        questionary.Choice(DUTIES[value], value=value)
        for value in ("LOKET", "POLI", "DOKTER")
    ]))
    location_kind = {
        "LOKET": "counters",
        "POLI": "clinics",
        "DOKTER": "rooms",
    }[duty_type]
    staff_id = _select_record(session, "users", "Pilih petugas:", required_role=duty_type)
    shift_id = _select_record(session, "shifts", "Pilih shift:")
    location_id = _select_record(session, location_kind, "Pilih lokasi tugas:")
    return duty_type, staff_id, shift_id, location_id


def _buat_jadwal_mingguan(session: UserSession, duty_type: str,
                         staff_id: int, shift_id: int, location_id: int) -> None:
    """Tanya hari dan periode, lalu delegasikan penyimpanan ke Admin service."""
    weekday = int(_choose("Hari berulang:", [
        questionary.Choice(label, value=number)
        for number, label in enumerate(
            ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"], 1
        )
    ]))
    valid_from = _text("Berlaku mulai (YYYY-MM-DD):", default=date.today().isoformat())
    valid_until = _text("Berlaku sampai (kosong = tak terbatas):").strip() or None
    admin.create_weekly_schedule(
        session, staff_id, weekday, shift_id, duty_type, location_id,
        valid_from, valid_until,
    )
    console.print("[green]Jadwal mingguan berhasil disimpan.[/green]")
    console.print("[yellow]Jadwal mingguan masih template; penugasan harian dibuat terpisah.[/yellow]")


def _buat_penugasan_harian(session: UserSession, duty_type: str,
                           staff_id: int, shift_id: int, location_id: int) -> None:
    """Tanya tanggal tugas, lalu delegasikan penyimpanan ke Admin service."""
    work_date = _text("Tanggal tugas (YYYY-MM-DD):", default=date.today().isoformat())
    admin.create_daily_assignment(
        session, staff_id, work_date, shift_id, duty_type, location_id
    )
    console.print("[green]Penugasan harian berhasil disimpan.[/green]")


def _create_schedule(session: UserSession, *, weekly: bool) -> None:
    """Alur bersama jadwal: pilih petugas -> shift -> lokasi -> tanggal/hari."""
    duty_type, staff_id, shift_id, location_id = _pilih_data_penugasan(session)
    if weekly:
        _buat_jadwal_mingguan(session, duty_type, staff_id, shift_id, location_id)
    else:
        _buat_penugasan_harian(session, duty_type, staff_id, shift_id, location_id)


def _db_error_message(exc: Exception) -> str:
    code = getattr(exc, "sqlstate", None)
    if code == "23505":
        return "Data sudah ada atau jadwal bertabrakan. Periksa kode, lokasi, dan waktu tugas."
    if code == "23503":
        return "Data yang dipilih tidak ditemukan atau masih digunakan."
    if code in {"23502", "23514"}:
        return "Data tidak memenuhi aturan database. Periksa role, jadwal, dan lokasi."
    if code == "P0001":
        return "Operasi ditolak aturan database (role/penugasan). Periksa isian."
    return "Penyimpanan gagal. Periksa koneksi atau hubungi administrator."


def _pilihan_pengelolaan(kind: str) -> list:
    """Menu tambah/lihat data yang sama untuk semua master data Admin."""
    label = LABELS[kind]
    options = [
        questionary.Choice(f"Lihat daftar {label}", value="list"),
        questionary.Choice(f"Tambah {label}", value="create"),
    ]
    if kind == "users":
        options.append(questionary.Choice("Aktifkan / Nonaktifkan akun", value="status"))
    options.append(questionary.Choice("Kembali ke Admin", value="back"))
    return options


def _buat_data_admin(session: UserSession, kind: str) -> None:
    """Satu jenis master data -> satu fungsi form; service menulis ke DB."""
    callbacks = {
        "users": _create_user,
        "clinics": _create_clinic,
        "rooms": _create_room,
        "counters": lambda s: _create_location(s, "counters"),
        "shifts": _create_shift,
        "weekly": lambda s: _create_schedule(s, weekly=True),
        "daily": lambda s: _create_schedule(s, weekly=False),
    }
    callbacks[kind](session)


def _jalankan_aksi_admin(session: UserSession, kind: str, action: str) -> None:
    """Pisahkan penanganan pilihan dari loop dashboard."""
    if action == "list":
        _show_records(session, kind)
        return
    label = LABELS[kind]
    title = "Ubah status akun" if action == "status" else "Form tambah data"
    clear_and_header(f"ADMIN · {label.upper()}", title)
    if action == "status":
        _toggle_user(session)
    else:
        _buat_data_admin(session, kind)
    pause()


def _manage(session: UserSession, kind: str) -> None:
    """LOOP mudah ditelusuri: tampilkan menu -> pilih -> jalankan satu aksi."""
    label = LABELS[kind]
    while True:
        clear_and_header(f"ADMIN · {label.upper()}", "Pengelolaan data SIRASA")
        try:
            action = _choose("Pilih tindakan:", _pilihan_pengelolaan(kind))
            if action == "back":
                return
            _jalankan_aksi_admin(session, kind, action)
        except Cancelled:
            continue
        except AccessDenied as exc:
            console.print(f"[red]{escape(str(exc))}[/red]")
            pause()
            return
        except (admin.AdminValidationError, PasswordPolicyError, CryptoDependencyError,
                ConfigurationError, DatabaseDependencyError, DatabaseConnectionError) as exc:
            console.print(f"[yellow]{escape(str(exc))}[/yellow]")
            pause()
        except PsycopgError as exc:
            console.print(f"[yellow]{_db_error_message(exc)}[/yellow]")
            pause()


def _status_penugasan(status: str | None) -> str:
    """Label status berbasis catatan penugasan, BUKAN bukti kehadiran."""
    return {
        "DITUGASKAN": "Terjadwal", "AKTIF": "Aktif", "SELESAI": "Selesai",
        "DIBATALKAN": "Dibatalkan",
    }.get(str(status or ""), str(status or "Terjadwal").replace("_", " ").title())


def _peringatan_admin(report: dict) -> list[str]:
    """Fakta yang bisa ditindaklanjuti; bukan alarm klinis atau kehadiran."""
    perhatian = []
    if not report["active_counters"]:
        perhatian.append("Belum ada Loket aktif — kelola fasilitas Loket.")
    if not report["active_clinics"]:
        perhatian.append("Belum ada Poli aktif — kelola master Poli.")
    if not report["active_shifts"]:
        perhatian.append("Belum ada shift aktif — tambahkan shift pelayanan.")
    if not report["today_assignments"]:
        perhatian.append("Belum ada penugasan hari ini — buat penugasan harian.")
    else:
        for role, nama in (("LOKET", "Loket"), ("POLI", "Poli"), ("DOKTER", "Dokter")):
            if not report.get("assignment_by_role", {}).get(role, 0):
                perhatian.append(f"Belum ada penugasan {nama} hari ini.")
    return perhatian


def _tabel_tugas_hari_ini(rows: list[dict]) -> Table:
    """Daftar tugas singkat, status sumber DB tanpa menyimpulkan check-in."""
    table = Table(box=box.SIMPLE_HEAD, expand=True, show_edge=False, pad_edge=False)
    table.add_column("PETUGAS", style="bold white", overflow="ellipsis")
    table.add_column("UNIT", style="cyan", no_wrap=True)
    table.add_column("LOKASI", overflow="ellipsis")
    table.add_column("SHIFT / STATUS", overflow="ellipsis")
    if not rows:
        table.add_row("Belum terjadwal", "—", "—", "—")
        return table
    for row in rows[:5]:
        table.add_row(
            str(row.get("staff_name") or row.get("username") or "Petugas"),
            {"LOKET": "Loket", "POLI": "Poli", "DOKTER": "Dokter"}.get(
                row.get("duty_type"), str(row.get("duty_type") or "—")),
            str(row.get("location_name") or "—"),
            f"{row.get('shift') or '—'} · {_status_penugasan(row.get('status'))}",
        )
    if len(rows) > 5:
        table.add_row(f"+ {len(rows)-5} tugas lain", "", "Buka daftar penugasan", "")
    return table


def _tampilkan_ringkasan_admin(session: UserSession, report: dict) -> None:
    """Dashboard visual: keadaan hari ini, cakupan tugas, perhatian, aksi cepat."""
    clear_and_header("PUSAT KENDALI ADMIN", "Ringkasan operasional dan pengaturan hari ini")
    today = report["today_assignments"]
    warna_info = "yellow" if _peringatan_admin(report) else "green"
    console.print(Panel(
        data_konteks([
            ("ADMINISTRATOR", session.full_name),
            ("TANGGAL", str(report.get("today_date", date.today()).strftime("%d-%m-%Y")
                           if hasattr(report.get("today_date", date.today()), "strftime")
                           else report.get("today_date"))),
            ("PETUGAS AKTIF", f"{report['active_staff']} dari {report['total_staff']} akun"),
            ("PENUGASAN", f"{len(today)} tercatat hari ini"),
        ]), title=" KONDISI SISTEM ", title_align="left",
        border_style="blue", box=box.ROUNDED, padding=(0, 1),
    ))
    covered = report.get("assignment_by_role", {})
    console.print(baris_kartu([
        ("LOKET TERJADWAL", covered.get("LOKET", 0), "penugasan hari ini", "cyan"),
        ("POLI TERJADWAL", covered.get("POLI", 0), "penugasan hari ini", "green"),
        ("DOKTER TERJADWAL", covered.get("DOKTER", 0), "penugasan hari ini", "magenta"),
    ], lebar=console.width))
    table = _tabel_tugas_hari_ini(today)
    console.print(Panel(table, title=" PENUGASAN HARI INI ",
                        title_align="left", border_style="blue", padding=(0, 1)))
    fasilitas = (
        f"{report['active_counters']} Loket   •   {report['active_clinics']} Poli   •   "
        f"{report['active_rooms']} Ruang   •   {report['active_shifts']} Shift"
    )
    perhatian = _peringatan_admin(report)
    if perhatian:
        konten = "\n".join(f"• {item}" for item in perhatian[:3])
        if len(perhatian) > 3:
            konten += f"\n• +{len(perhatian)-3} catatan lainnya"
        guidance = panel_keterangan("PERLU DIPERIKSA", konten, warna="yellow")
    else:
        guidance = panel_keterangan("STATUS PENUGASAN", "Semua jenis tugas tercatat hari ini. Periksa kesiapan shift secara terpisah.", warna="green")
    fasilitas_panel = panel_keterangan("FASILITAS AKTIF", fasilitas, warna="cyan")
    if console.width >= 110:
        grid = Table.grid(expand=True, padding=(0, 1))
        grid.add_column(ratio=3)
        grid.add_column(ratio=2)
        grid.add_row(guidance, fasilitas_panel)
        console.print(grid)
    else:
        console.print(guidance)
        console.print(fasilitas_panel)
    console.print("[dim]  Penugasan ≠ kehadiran. Daftar lengkap dan status check-in di modul operasional.[/dim]\n")


def _menu_pilih_data() -> str | None:
    """Daftar pengelolaan yang dikelompokkan sehingga dashboard tidak penuh."""
    options = [
        questionary.Choice(f"{LABELS[kind]}", value=kind)
        for kind in ("users", "clinics", "rooms", "counters", "shifts", "weekly", "daily")
    ]
    options.append(questionary.Choice("Kembali ke dashboard", value="back"))
    try:
        return str(_choose("Data yang dikelola:", options))
    except Cancelled:
        return None


def _buka_kelola_data(session: UserSession) -> None:
    """Daftar kategori sekali; setelah pilih masuk ke halaman yang sesuai."""
    kind = _menu_pilih_data()
    if kind and kind != "back":
        _manage(session, kind)


def _shortcut_admin(session: UserSession, action: str) -> None:
    """Pintasan untuk tugas berulang tanpa masuk banyak submenu."""
    if action == "daily":
        _show_records(session, "daily")
    elif action == "create_daily":
        _jalankan_aksi_admin(session, "daily", "create")
    elif action == "create_user":
        _jalankan_aksi_admin(session, "users", "create")
    elif action == "list_users":
        _show_records(session, "users")
    elif action == "manage":
        _buka_kelola_data(session)


def run_admin_dashboard(session: UserSession) -> None:
    """Entry point Admin 019, satu workspace sepanjang sesi."""
    from .admin_workspace import AdminWorkspace
    from .admin_controller import AdminController
    view = AdminWorkspace(session.full_name)
    view.run(AdminController(session, view).run)
