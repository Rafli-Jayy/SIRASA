"""Menu Poli SIRASA (pola SIBIMA: UI -> service -> repository).

Mulai membaca dari `run_poli_dashboard()` pada bagian akhir.
Alur: pilih Poli petugas -> check-in -> lihat antrean -> panggil ke ruang dokter.
Satu aksi pengguna = satu fungsi UI. Semua status antrean dicek di poli_service.
"""
from __future__ import annotations

import questionary
from rich import box
from rich.markup import escape
from rich.table import Table
from rich.panel import Panel
from rich.text import Text
from rich.align import Align
from rich.console import Group

from ..config import ConfigurationError
from ..db import DatabaseConnectionError, DatabaseDependencyError, PsycopgError
from ..session import UserSession
from ..services import poli_service as service
from ..services import checkout_service as checkout
from datetime import datetime, timedelta, timezone
from ..utils.formatters import time_label
from ..utils.permissions import AccessDenied
from ..services.voice_call_service import speaker_label, call_label
from .console import STYLE, clear_and_header, console, pause
from .panel_kerja import tampilkan_ringkasan


# ---------------------------------------------------------------------------
# 1. Komponen input dan tampilan umum
# ---------------------------------------------------------------------------

def _choose(label: str, options):
    """Meminta pilihan menu, atau None jika dibatalkan."""
    return questionary.select(
        label, choices=options, qmark=">", pointer=">", style=STYLE
    ).ask()


def _confirm(label: str) -> bool:
    """Konfirmasi sebelum tindakan yang mengubah antrean."""
    return questionary.confirm(
        label, default=False, qmark=">", style=STYLE
    ).ask() is True


def _error(exc: Exception) -> None:
    """Sembunyikan detail SQL; tampilkan kesalahan yang dapat ditindaklanjuti."""
    message = (
        "Operasi database gagal. Periksa status terbaru lalu coba kembali."
        if isinstance(exc, PsycopgError) else str(exc)
    )
    console.print(f"\n[yellow]{escape(message)}[/yellow]")
    pause()


def _status(duty: service.PoliDuty) -> None:
    """Tampilkan Poli, shift dan status petugas, bukan ID database."""
    console.print(f"Poli    : [bold]{escape(duty.clinic_name)}[/bold]")
    console.print(
        f"Shift   : {escape(duty.shift_name)} "
        f"({time_label(duty.start_time)}–{time_label(duty.end_time)} WIB)"
    )
    if not duty.clinic_active or not duty.shift_active:
        state = "Poli atau shift nonaktif"
    elif not duty.in_shift:
        state = "Di luar jam shift"
    elif duty.checked_out:
        state = "Sudah check-out"
    elif duty.attendance_id is None:
        state = "Belum check-in"
    elif duty.can_work:
        state = "Siap melayani"
    else:
        state = "Istirahat / tidak tersedia"
    console.print(f"Status  : [cyan]{state}[/cyan]\n")


def _number(value: int) -> str:
    """Nomor tiket tetap sama pada Loket, Poli dan Dokter."""
    return f"{int(value):03d}"


def _active_label(row: dict) -> str:
    """Satu label nomor aktif yang dipakai seluruh menu Poli."""
    state = "Menunggu dokter" if row["status"] == "DILAYANI" else "Dipanggil"
    label = f"{_number(row['daily_number'])} · {row['room_name']} · {state}"
    if row.get('voice') is not None:
        label += ' · '+call_label(row['voice'])[1]
    return label


def _overview(session: UserSession, duty: service.PoliDuty) -> dict:
    """Tampilkan jumlah antrean dan nomor aktif dari service."""
    info = service.overview(session, duty.assignment_id)
    counts = info["counts"]
    console.print(
        f"Menunggu : [bold]{counts.get('MENUNGGU', 0)}[/bold]    "
        f"Dipanggil : [bold]{counts.get('DIPANGGIL', 0)}[/bold]    "
        f"Ditangani : [bold]{counts.get('DILAYANI', 0)}[/bold]"
    )
    active = info["current"]
    if not active:
        console.print("\n[dim]Tidak ada nomor yang sedang dipanggil.[/dim]")
    else:
        console.print("\n[bold]Nomor aktif:[/bold]")
        for entry in active[:6]:
            console.print(f"  • {escape(_active_label(entry))}")
        if len(active) > 6:
            console.print(f"  [dim]...dan {len(active) - 6} nomor aktif lain.[/dim]")
    console.print()
    return info


def _pilih_penugasan(duties: list[service.PoliDuty]) -> service.PoliDuty | None:
    """Pilih Poli sesuai assignment hari ini; petugas tidak bisa memilih Poli lain."""
    if len(duties) == 1:
        return duties[0]
    options = [
        questionary.Choice(
            f"{d.clinic_name} · {d.shift_name} "
            f"({time_label(d.start_time)}–{time_label(d.end_time)})",
            value=d.assignment_id,
        )
        for d in duties
    ]
    options.append(questionary.Choice("Logout", value="logout"))
    selection = _choose("Pilih Poli sesuai penugasan:", options)
    if selection in (None, "logout"):
        return None
    return next(d for d in duties if d.assignment_id == selection)


def _choose_active(active: list[dict], status: str):
    """Minta nomor aktif berstatus tertentu sebelum recall/hadir/terlewat."""
    options = [
        questionary.Choice(_active_label(row), value=int(row["queue_id"]))
        for row in active if row["status"] == status
    ]
    if not options:
        console.print("\n[dim]Tidak ada nomor yang dapat dipilih.[/dim]")
        pause()
        return None
    options.append(questionary.Choice("Kembali", value="back"))
    selected = _choose("Pilih nomor antrean:", options)
    return selected if selected not in (None, "back") else None


# ---------------------------------------------------------------------------
# 2. Satu fungsi untuk satu aksi Poli
# ---------------------------------------------------------------------------

def _call_next(session: UserSession, duty: service.PoliDuty) -> None:
    """Pilih ruangan dokter SIAP -> service mencatat event panggilan."""
    rooms = service.ready_rooms(session, duty.assignment_id)
    if not rooms:
        console.print(
            "\n[yellow]Belum ada ruang dengan Dokter berstatus SIAP. "
            "Pastikan Dokter sudah check-in dan menyatakan siap.[/yellow]"
        )
        pause()
        return
    options = [
        questionary.Choice(
            f"{room['room_name']} · {room['doctor_name']}",
            value=int(room["room_id"]),
        )
        for room in rooms
    ]
    options.append(questionary.Choice("Kembali", value="back"))
    room_id = _choose("Ruang pemeriksaan tujuan:", options)
    if room_id in (None, "back") or not _confirm("Panggil nomor berikutnya ke ruangan ini?"):
        return
    result = service.call_next(session, duty.assignment_id, int(room_id))
    clear_and_header("PANGGILAN POLI", duty.clinic_name)
    console.print(Panel(
        Group(Align.center(Text(_number(result["number"]), style="bold bright_cyan")),
              Align.center(Text(result["room_name"], style="white")),
              Align.center(Text("DIPANGGIL", style="bold green"))),
        title=" NOMOR MENUJU DOKTER ", border_style="cyan", padding=(0, 1),
    ))
    pause()


def _panggil_ulang(session: UserSession, duty: service.PoliDuty, queue_id: int, manual=None, expected=None) -> None:
    """Tambahkan event recall untuk antrean yang masih DIPANGGIL."""
    result = service.recall(session, duty.assignment_id, queue_id, *([manual, expected] if expected is not None else []))
    console.print(f"\n[green]Nomor {_number(result['number'])} dipanggil ulang.[/green]")
    pause()


def _konfirmasi_hadir(session: UserSession, duty: service.PoliDuty, queue_id: int) -> None:
    """Serah-terima ke Dokter; tidak memulai pemeriksaan klinis."""
    if not _confirm("Pasien sudah hadir dan siap diarahkan ke Dokter?"):
        return
    number = service.confirm_arrival(session, duty.assignment_id, queue_id)
    console.print(f"\n[green]Nomor {_number(number)} diserahkan ke Dokter.[/green]")
    pause()


def _tandai_terlewat(session: UserSession, duty: service.PoliDuty, queue_id: int, manual=None, expected=None) -> None:
    """Status terlewat diperiksa dan diproses oleh poli_service."""
    if not _confirm("Dua panggilan ulang sudah dilakukan dan pasien belum hadir?"):
        return
    message = service.mark_missed(session, duty.assignment_id, queue_id, *([manual, expected] if expected is not None else []))
    console.print(f"\n[yellow]{escape(message)}[/yellow]")
    pause()


def _suspended(session: UserSession, duty: service.PoliDuty) -> None:
    """Pilih nomor tertunda, lalu tempatkan kembali di antrean Poli."""
    rows = service.suspended(session, duty.assignment_id)
    if not rows:
        console.print("\n[dim]Tidak ada nomor tertunda.[/dim]")
        pause()
        return
    options = [
        questionary.Choice(
            f"{_number(row['daily_number'])} · {row['category'].title()}",
            value=int(row["queue_id"]),
        )
        for row in rows[:20]
    ]
    options.append(questionary.Choice("Kembali", value="back"))
    selected = _choose("Aktifkan nomor tertunda:", options)
    if selected in (None, "back") or not _confirm("Aktifkan kembali di akhir antrean Poli?"):
        return
    service.reactivate(session, duty.assignment_id, int(selected))
    console.print("\n[green]Nomor kembali ke antrean Poli.[/green]")
    pause()


def _public_screen(session: UserSession, duty: service.PoliDuty) -> None:
    """Tampilan publik: hanya nomor tiket dan ruang, tanpa identitas pasien."""
    while True:
        clear_and_header("LAYAR ANTREAN POLI", duty.clinic_name)
        rows = service.public_screen(session, duty.assignment_id)
        if rows:
            table = Table(box=box.ROUNDED, show_header=True, header_style="bold cyan")
            table.add_column("Nomor", style="bold cyan", no_wrap=True)
            table.add_column("Ruang Tujuan", overflow="fold")
            for row in rows:
                table.add_row(str(row["ticket_number"]), str(row["room_name"]))
            console.print(table)
        else:
            console.print("[dim]Belum ada nomor yang sedang dipanggil.[/dim]")
        console.print(
            "\n[dim]Tampilan ini hanya menampilkan nomor panggilan terkini. "
            "Suara otomatis diputar bila Voice Worker aktif di komputer ini.[/dim]\n"
        )
        action = _choose("Tampilan antrean:", [
            questionary.Choice("Segarkan tampilan", value="refresh"),
            questionary.Choice("Kembali ke Dashboard Poli", value="back"),
        ])
        if action in (None, "back"):
            return


# ---------------------------------------------------------------------------
# 3. Menu dashboard: pilihan -> fungsi aksi -> refresh
# ---------------------------------------------------------------------------

def _pilihan_menu(duty: service.PoliDuty, info: dict) -> list:
    """Urutan menu berdasarkan tindakan yang relevan pada shift saat ini."""
    options = []
    if duty.can_check_in:
        options.append(questionary.Choice("Mulai shift · Check-in", value="checkin"))
    if duty.can_work:
        if any(row["status"] == "DIPANGGIL" for row in info["current"]):
            options.extend([
                questionary.Choice("Pasien hadir · Serahkan ke dokter", value="arrived"),
                questionary.Choice("Panggil ulang nomor aktif", value="recall"),
                questionary.Choice("Tandai terlewat (setelah 2 panggilan ulang)", value="miss"),
            ])
        if info["counts"].get("MENUNGGU", 0) and (
            "ready_rooms" not in info or info["ready_rooms"]
        ):
            options.append(questionary.Choice("Panggil nomor berikutnya", value="call"))
        options.append(questionary.Choice("Aktifkan antrean tertunda", value="reactivate"))
    if duty.attendance_id is not None and not duty.checked_out:
        options.append(questionary.Choice("Selesai Bertugas / Check-out", value="checkout"))
    options.extend([
        questionary.Choice("Tampilkan layar antrean publik", value="public"),
        questionary.Choice("Segarkan data", value="refresh"),
    ])
    return options


def _jalankan_aksi_menu(action: str, session: UserSession,
                        duty: service.PoliDuty, info: dict) -> str:
    """Semua aksi UI didelegasikan; service menjadi pemilik status antrean."""
    if action == "checkin":
        created = service.check_in(session, duty.assignment_id)
        console.print("\n[green]Check-in berhasil.[/green]" if created
                      else "\n[dim]Petugas sudah check-in.[/dim]")
        pause()
        return "refresh"
    if action == "checkout":
        if _confirm('Check-out final? Panggilan aktif Anda harus diselesaikan dahulu.'):
            checkout.check_out(session, duty.assignment_id)
            console.print('[green]Check-out berhasil dicatat.[/green]')
            pause()
        return 'refresh'
    if action == "call":
        _call_next(session, duty)
    elif action == "public":
        _public_screen(session, duty)
    elif action == "reactivate":
        _suspended(session, duty)
    elif action in ("recall", "arrived", "miss"):
        queue_id = _choose_active(info["current"], "DIPANGGIL")
        if queue_id is None:
            return "continue"
        handlers = {
            "recall": _panggil_ulang,
            "arrived": _konfirmasi_hadir,
            "miss": _tandai_terlewat,
        }
        if action in ('recall','miss'):
            row = next(r for r in info['current'] if int(r['queue_id']) == int(queue_id))
            voice = row.get('voice')
            if voice is not None and voice.get('state') != 'DIPUTAR':
                if (voice.get('call_id') is None or (voice.get('state') in ('MENUNGGU','DIPROSES')
                        and info.get('speaker',{}).get('fresh'))):
                    console.print('[yellow]Tunggu suara selesai, lalu segarkan data.[/yellow]')
                    pause(); return 'continue'
                if not _confirm('Sudah memanggil nomor ini secara manual dan memberi waktu pasien hadir?'):
                    return 'continue'
                handlers[action](session, duty, int(queue_id), voice['call_id'], voice['call_id'])
                return 'continue'
        if action in ('recall','miss') and voice and voice.get('call_id') is not None:
            handlers[action](session, duty, int(queue_id), None, voice['call_id'])
        else:
            handlers[action](session, duty, int(queue_id))
    return "continue"


def _cari_poli_terpilih(duties: list[service.PoliDuty], selected_id: int | None) -> service.PoliDuty | None:
    """Mempertahankan pilihan Poli di seluruh aksi, termasuk setelah check-in."""
    if selected_id is not None:
        return next((d for d in duties if d.assignment_id == selected_id), None)
    return _pilih_penugasan(duties)


def _status_singkat(duty: service.PoliDuty) -> str:
    if not duty.clinic_active or not duty.shift_active:
        return "Poli / shift nonaktif"
    if not duty.in_shift:
        return "Di luar jam shift"
    if duty.checked_out:
        return "Sudah check-out"
    if duty.can_check_in:
        return "Belum check-in"
    if duty.can_work:
        return "Siap melayani"
    return "Tidak tersedia"


def _petunjuk_poli(duty: service.PoliDuty, info: dict) -> str:
    if duty.can_check_in:
        return "Check-in untuk mulai melayani antrean Poli."
    if not duty.can_work:
        return "Periksa jadwal shift dan penugasan dengan Admin."
    if any(row["status"] == "DIPANGGIL" for row in info["current"]):
        return "Konfirmasi pasien hadir, atau panggil ulang nomor yang belum datang."
    if info["counts"].get("MENUNGGU", 0):
        if "ready_rooms" in info and not info["ready_rooms"]:
            return "Belum ada Dokter berstatus SIAP. Minta Dokter check-in terlebih dahulu."
        return "Panggil nomor berikutnya ke ruang dengan dokter berstatus SIAP."
    return "Belum ada pasien yang menunggu di Poli ini."


def _tampilkan_dashboard_poli(session: UserSession, duty: service.PoliDuty,
                              info: dict) -> None:
    """Kondisi antrean dan aksi berikutnya selalu terlihat pada satu layar."""
    clear_and_header("DASHBOARD POLI", "Pemanggilan dan serah-terima tanpa bolak-balik menu")
    voice = speaker_label(info.get("speaker"))
    if voice:
        color = {'success': 'green', 'warning': 'yellow', 'error': 'red', 'number': 'cyan'}.get(voice[0], 'dim')
        console.print(Align.center(f"[{color}]{escape(voice[1])}[/{color}]"))
    entries = info["current"]
    active = "; ".join(_active_label(row) for row in entries[:3]) or "Tidak ada"
    if len(entries) > 3:
        active += f" · +{len(entries)-3} nomor lain"
    counts = info["counts"]
    tampilkan_ringkasan(
        petugas=session.full_name, lokasi=duty.clinic_name,
        shift=f"{duty.shift_name} ({time_label(duty.start_time)}–{time_label(duty.end_time)})",
        status=_status_singkat(duty),
        angka=(("Menunggu", counts.get("MENUNGGU", 0)),
               ("Dipanggil", counts.get("DIPANGGIL", 0)),
               ("Diserahkan", counts.get("DILAYANI", 0))),
        nomor_aktif=active, langkah=_petunjuk_poli(duty, info),
        catatan=(
            (f"Ruang Dokter SIAP: {len(info['ready_rooms'])}. " if "ready_rooms" in info else "")
            + "Layar publik hanya menampilkan nomor dan ruang."
        ),
    )


def _menu(session: UserSession, duty: service.PoliDuty, bisa_ganti: bool = False) -> str:
    """Satu siklus dashboard Poli: ringkasan -> satu aksi -> kembali ke ringkasan.

    Tidak membuka loop/menu bertingkat; pilihan lokasi tetap di runner.
    """
    info = service.overview(session, duty.assignment_id) if duty.in_shift and duty.clinic_active and duty.shift_active else {"counts": {}, "current": []}
    if duty.can_work and info["counts"].get("MENUNGGU", 0):
        info["ready_rooms"] = service.ready_rooms(session, duty.assignment_id)
    _tampilkan_dashboard_poli(session, duty, info)
    choices = _pilihan_menu(duty, info)
    if bisa_ganti:
        choices.append(questionary.Choice("Ganti Poli tugas", value="switch"))
    choices.append(questionary.Choice("Logout", value="logout"))
    action = _choose("Tindakan di Poli ini:", choices)
    if action in (None, "logout"):
        return "logout"
    if action == "switch":
        return "switch"
    if action != "refresh":
        _jalankan_aksi_menu(action, session, duty, info)
    return "refresh"


def run_poli_dashboard(session: UserSession) -> None:
    """Satu loop kerja, Poli tetap dipilih kecuali petugas meminta pindah."""
    try:
        old = [r for r in checkout.pending(session) if r['work_date'] < datetime.now(timezone(timedelta(hours=7))).date()]
        if old:
            choices = [questionary.Choice(
                f"{r['work_date']} · {r['location']} · {r['shift_name']}", value=r['assignment_id'])
                for r in old]
            choices.append(questionary.Choice('Nanti / Kembali', value=None))
            selected = _choose('Pengingat: ada shift lama belum check-out:', choices)
            if selected is not None and _confirm('Check-out final untuk shift ini?'):
                checkout.check_out(session, selected)
                console.print('[green]Check-out berhasil dicatat.[/green]')
                pause()
    except (checkout.CheckoutValidationError, AccessDenied, PsycopgError,
            DatabaseConnectionError, DatabaseDependencyError, ConfigurationError) as exc:
        _error(exc)
    selected_id: int | None = None
    while True:
        try:
            duties = service.list_duties(session)
            if not duties:
                clear_and_header("DASHBOARD POLI", "Belum ada penugasan hari ini")
                console.print("[yellow]Belum ada penugasan Poli hari ini dari Admin.[/yellow]")
                console.print("[dim]Minta Admin membuat Penugasan Harian, lalu Segarkan.[/dim]\n")
                action = _choose("Langkah:", [
                    questionary.Choice("Segarkan data", value="refresh"),
                    questionary.Choice("Logout", value="logout"),
                ])
                if action in (None, "logout"):
                    return
                continue
            duty = _cari_poli_terpilih(duties, selected_id)
            if duty is None:
                if selected_id is not None:
                    selected_id = None
                    continue
                return
            selected_id = duty.assignment_id
            result = _menu(session, duty, len(duties) > 1)
            if result == "logout":
                return
            if result == "switch":
                selected_id = None
        except AccessDenied as exc:
            _error(exc)
            return
        except (
            service.PoliValidationError,
            checkout.CheckoutValidationError,
            DatabaseConnectionError,
            DatabaseDependencyError,
            ConfigurationError,
            PsycopgError,
        ) as exc:
            _error(exc)
