"""Navigasi ADMIN; penjadwalan terbatas melalui submenu 01D2.

Tidak ada publikasi otomatis pada login atau refresh dashboard.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from ..services import admin_service as admin
from ..config import ConfigurationError
from ..db import DatabaseConnectionError, DatabaseDependencyError, PsycopgError
from ..utils.permissions import AccessDenied
from ..utils.security import CryptoDependencyError, PasswordPolicyError
from ..utils.formatters import ROLES, format_value, date_label
from .tabel import DETAIL_COLUMNS
from .admin_workspace import Page, Field, clip
from prompt_toolkit.utils import get_cwidth
from .menu_admin import LABELS, _record_label, _db_error_message
from . import admin_monitor, admin_dashboards

ERRORS = (
    admin.AdminValidationError,
    PasswordPolicyError,
    CryptoDependencyError,
    ConfigurationError,
    DatabaseDependencyError,
    DatabaseConnectionError,
    PsycopgError,
)
GROUPS = {"facilities": ("Manajemen Fasilitas", ("counters", "clinics", "rooms"))}
MAIN_CHOICES = [
    ("users", "01  Manajemen Petugas"),
    ("facilities", "02  Manajemen Fasilitas"),
    ("logout", "Logout"),
]
BACK = ("back", "Kembali")


def error_message(exc):
    return _db_error_message(exc) if isinstance(exc, PsycopgError) else str(exc)


def dashboard_page(report):
    """Kompatibilitas ringkasan 019; dashboard runtime memakai admin_monitor."""
    roles = report["assignment_by_role"]
    counts = {r: int(roles.get(r, 0)) for r in ("LOKET", "POLI", "DOKTER")}
    attention = []
    for key, name in [
        ("active_counters", "Loket"),
        ("active_clinics", "Poli"),
        ("active_shifts", "shift"),
    ]:
        if not report[key]:
            attention.append("Belum ada " + name + " aktif.")
    for role, n in counts.items():
        if not n:
            attention.append("Belum ada catatan penugasan " + role + " hari ini.")
    return Page(
        "PUSAT KENDALI ADMIN",
        cards=[
            (
                "PENUGASAN HARI INI · " + date_label(report["today_date"]),
                [
                    f"LOKET  {counts['LOKET']}   │   POLI  {counts['POLI']}   │   DOKTER  {counts['DOKTER']}",
                    "Jumlah catatan penugasan, bukan kehadiran.",
                ],
            ),
            (
                "FASILITAS & AKUN AKTIF",
                [
                    f"{report['active_counters']} Loket   ·   {report['active_clinics']} Poli   ·   {report['active_rooms']} Ruang",
                    f"{report['active_shifts']} Shift   ·   {report['active_staff']}/{report['total_staff']} akun aktif",
                ],
            ),
            (
                "PERLU PERHATIAN",
                (
                    attention[:3]
                    + (
                        [f"+ {len(attention)-3} catatan lain"]
                        if len(attention) > 3
                        else []
                    )
                    if attention
                    else [
                        "Catatan tugas semua role tersedia.",
                        "Kehadiran dan kesiapan belum diverifikasi.",
                    ]
                ),
            ),
        ],
        choices=MAIN_CHOICES,
        metrics=counts,
    )


class AdminController:
    def __init__(self, session, view, service=admin):
        self.session, self.view, self.service = session, view, service

    async def call(self, method, *args):
        return await asyncio.to_thread(
            getattr(self.service, method), self.session, *args
        )

    def dashboard(self):
        try:
            page = admin_monitor.dashboard_page(
                self.service.monitoring_snapshot(self.session, "dashboard")
            )
            return page
        except ERRORS as exc:
            return Page(
                "PUSAT KENDALI ADMIN",
                choices=list(admin_monitor.MAIN_CHOICES),
                notice=error_message(exc),
                error=True,
            )
        except AccessDenied as exc:
            return Page(
                "AKSES DITOLAK",
                choices=[("logout", "Logout")],
                notice=str(exc),
                error=True,
            )

    async def message(self, title, notice, *, success=False, error=False):
        await self.view.menu(
            Page(title, choices=[BACK], notice=notice, success=success, error=error)
        )

    async def run(self):
        try:
            if self.session.role != "ADMIN":
                raise AccessDenied("Akses khusus Admin.")
            # Tidak ada proses otomatis jadwal pada login ADMIN.
            while True:
                action = await self.view.menu(
                    await asyncio.to_thread(self.dashboard), load=self.dashboard
                )
                if action in (None, "logout"):
                    return
                try:
                    if action == "monitor":
                        await admin_monitor.MonitoringController(self).choose()
                    elif action == "attendance":
                        await admin_monitor.MonitoringController(self).live(
                            "attendance"
                        )
                    elif action == "history":
                        await admin_monitor.MonitoringController(self).histories()
                    elif action == "voice":
                        from .admin_voice import VoiceController

                        await VoiceController(self).choose()
                    elif action == "rollover":
                        from .admin_rollover import RolloverController

                        await RolloverController(self).choose()
                    elif action == "hsc":
                        from . import admin_hsc

                        await admin_hsc.show(self)
                    elif action == "schedules":
                        from .admin_scheduling_01d2 import SchedulingController

                        await SchedulingController(self).choose()
                    elif action == "users":
                        await self.manage("users")
                    elif action in GROUPS:
                        await self.group(action)
                except ERRORS as exc:
                    await self.message(
                        "OPERASI TIDAK BERHASIL", error_message(exc), error=True
                    )
        except AccessDenied as exc:
            await self.message("AKSES DITOLAK", str(exc), error=True)

    def context_page(self, kind, title, choices):
        try:
            data = self.service.contextual_dashboard(self.session, kind)
            return admin_dashboards.build(kind, data, title, choices)
        except ERRORS as exc:
            return Page(
                title,
                choices=choices,
                notice="Dashboard tidak tersedia: " + error_message(exc),
                error=True,
            )

    async def group(self, key):
        title, kinds = GROUPS[key]
        while True:
            choices = [(kind, "Kelola " + LABELS[kind]) for kind in kinds]
            selected = await self.view.menu(
                await asyncio.to_thread(
                    self.context_page, key, title.upper(), choices + [BACK]
                )
            )
            if selected in (None, "back"):
                return
            await self.manage(selected)

    async def manage(self, kind):
        if kind not in ("users", "counters", "clinics", "rooms"):
            raise admin.AdminValidationError(
                "Fitur pengelolaan jadwal dan shift telah dihapus."
            )
        while True:
            choices = [
                ("list", "Lihat daftar " + LABELS[kind]),
                ("create", "Tambah " + LABELS[kind]),
            ]
            if kind == "users":
                choices.append(("status", "Aktifkan / Nonaktifkan akun"))
                choices.append(("doctor_eligibility", "Kualifikasi Dokter"))
            action = await self.view.menu(
                await asyncio.to_thread(
                    self.context_page, kind, LABELS[kind].upper(), choices + [BACK]
                )
            )
            if action in (None, "back"):
                return
            try:
                if action == "list":
                    await self.records(kind)
                elif action == "create":
                    await self.create(kind)
                elif action == "status":
                    await self.status()
                elif action == "doctor_eligibility" and kind == "users":
                    from .admin_doctor_eligibility import DoctorEligibilityController

                    await DoctorEligibilityController(self).choose()
            except ERRORS as exc:
                await self.message(
                    "OPERASI TIDAK BERHASIL", error_message(exc), error=True
                )

    def record_columns(self, kind):
        columns = {
            "users": [
                ("full_name", "Nama petugas", 24),
                ("username", "Username", 16),
                ("role", "Role", 17),
                ("is_active", "Status", 9),
            ],
            "clinics": [
                ("code", "Kode", 12),
                ("name", "Poli", 30),
                ("estimated_exam_minutes", "Estimasi", 12),
                ("is_active", "Status", 9),
            ],
            "rooms": [
                ("name", "Ruang", 24),
                ("clinic", "Poli", 24),
                ("is_active", "Status", 9),
            ],
            "counters": [
                ("code", "Kode", 12),
                ("name", "Loket", 30),
                ("is_active", "Status", 9),
            ],
        }
        return columns[kind]

    def table_spec(self, kind):
        optional = {
            "users": {"username"},
            "clinics": {"code", "estimated_exam_minutes"},
            "rooms": set(),
            "counters": {"code"},
        }
        minimum = {
            "full_name": 13,
            "username": 10,
            "role": 6,
            "is_active": 8,
            "name": 12,
            "clinic": 10,
            "code": 5,
            "estimated_exam_minutes": 7,
        }
        return [
            (k, label, w, max(len(label), minimum.get(k, 8)), k in optional[kind])
            for k, label, w in self.record_columns(kind)
        ]

    def row_label(self, kind, record=None, index=None):
        pieces = [" No." if record is None else f"{index:3}."]
        for key, label, width in self.record_columns(kind):
            text = clip(
                label if record is None else format_value(kind, key, record), width
            )
            pieces.append(text + " " * (width - get_cwidth(text)))
        return "  ".join(pieces)

    async def records(self, kind):
        if kind not in ("users", "counters", "clinics", "rooms"):
            raise admin.AdminValidationError("Data jadwal tidak tersedia pada ADMIN.")
        rows = await self.call("list_data", kind)
        page = 0
        query = ""
        role = "Semua"
        size = 6
        while True:
            filtered = [
                r
                for r in rows
                if (role == "Semua" or r.get("role") == role)
                and query.casefold()
                in " ".join(
                    format_value(kind, c.field, r) for c in DETAIL_COLUMNS[kind]
                ).casefold()
            ]
            start = page * size
            chunk = filtered[start : start + size]
            pages = max(1, (len(filtered) + size - 1) // size)
            choices = [
                (i, self.row_label(kind, r, start + i + 1)) for i, r in enumerate(chunk)
            ]
            if page:
                choices.append(("prev", "Halaman sebelumnya"))
            if page + 1 < pages:
                choices.append(("next", "Halaman berikutnya"))
            choices += [
                ("filter", "Cari / filter data"),
                ("refresh", "Muat ulang daftar"),
                BACK,
            ]
            data = Page(
                "DAFTAR " + LABELS[kind].upper(),
                cards=[
                    (
                        "DAFTAR DATA",
                        [
                            f"{len(filtered)} data · Halaman {page+1}/{pages}",
                            (
                                "Pilih baris untuk melihat rincian."
                                if chunk
                                else "Belum ada data yang cocok."
                            ),
                        ],
                    )
                ],
                choices=choices,
                columns_header=self.row_label(kind) if chunk else "",
                empty=not chunk,
                table_columns=self.table_spec(kind),
                table_rows={
                    i: (
                        start + i + 1,
                        {
                            k: format_value(kind, k, r)
                            for k, _, _ in self.record_columns(kind)
                        },
                    )
                    for i, r in enumerate(chunk)
                },
                breadcrumb="Admin / " + LABELS[kind],
            )
            selected = await self.view.menu(data)
            if selected in (None, "back"):
                return
            if selected == "prev":
                page = max(0, page - 1)
            elif selected == "next":
                page = min(pages - 1, page + 1)
            elif selected == "refresh":
                rows = await self.call("list_data", kind)
            elif selected == "filter":
                fields = [Field("query", "Cari nama / informasi", query)]
                if kind == "users":
                    fields.append(
                        Field("role", "Role", role, [(x, x) for x in ("Semua", *ROLES)])
                    )
                result = await self.view.form("FILTER " + LABELS[kind].upper(), fields)
                if result is not None:
                    query = result["query"].strip()
                    role = result.get("role", "Semua")
                    page = 0
            elif isinstance(selected, int) and 0 <= selected < len(chunk):
                row = chunk[selected]
                details = [
                    f"{c.label}: {format_value(kind,c.field,row)}"
                    for c in DETAIL_COLUMNS[kind]
                ]
                await self.view.menu(
                    Page(
                        "RINCIAN " + LABELS[kind].upper(),
                        cards=[("INFORMASI", details)],
                        choices=[BACK],
                        breadcrumb="Admin / " + LABELS[kind],
                    )
                )

    async def options(self, kind, role=None, include_inactive=False):
        rows = await self.call("list_data", kind)
        choices = [
            (r["id"], _record_label(kind, r))
            for r in rows
            if (include_inactive or r.get("is_active", True))
            and (role is None or r.get("role") == role)
        ]
        if not choices:
            raise admin.AdminValidationError(
                "Belum ada " + LABELS[kind].lower() + " yang dapat dipilih."
            )
        return [(None, "Pilih ..."), *choices]

    async def save(self, title, fields, submit, *, note=""):
        notice = ""
        while True:
            values = await self.view.form(title, fields, notice=notice)
            if values is None:
                return
            try:
                if any(values[f.key] is None for f in fields if f.options is not None):
                    raise admin.AdminValidationError(
                        "Lengkapi seluruh pilihan yang diperlukan."
                    )
                await submit(values)
            except ERRORS as exc:
                notice = error_message(exc)
                fields = [
                    replace(f, default="" if f.secret else values[f.key])
                    for f in fields
                ]
                continue
            finally:
                for f in fields:
                    if f.secret:
                        values[f.key] = ""
            await self.message(
                title,
                "Data berhasil disimpan." + (" " + note if note else ""),
                success=True,
            )
            return

    async def create(self, kind):
        f = Field
        title = "TAMBAH " + LABELS[kind].upper()
        note = ""
        if kind == "users":
            fields = [
                f("name", "Nama lengkap"),
                f("username", "Username"),
                f(
                    "role",
                    "Jenis petugas",
                    None,
                    [(None, "Pilih role ..."), *ROLES.items()],
                ),
                f("password", "Password awal (minimal 12 karakter)", secret=True),
                f("confirm", "Ulangi password", secret=True),
            ]

            async def submit(v):
                if v["password"] != v["confirm"]:
                    raise admin.AdminValidationError("Konfirmasi password tidak cocok.")
                await self.call(
                    "create_staff", v["username"], v["name"], v["password"], v["role"]
                )

        elif kind == "clinics":
            fields = [
                f("code", "Kode Poli"),
                f("name", "Nama Poli"),
                f("exam", "Estimasi pemeriksaan (menit)", "15"),
                f("buffer", "Cadangan waktu (menit)", "15"),
            ]

            async def submit(v):
                await self.call(
                    "create_clinic", v["code"], v["name"], v["exam"], v["buffer"]
                )

        elif kind == "rooms":
            fields = [
                f("clinic", "Poli terkait", None, await self.options("clinics")),
                f("code", "Kode ruang"),
                f("name", "Nama ruang"),
            ]

            async def submit(v):
                await self.call("create_room", v["clinic"], v["code"], v["name"])

        elif kind == "counters":
            fields = [f("code", "Kode Loket"), f("name", "Nama Loket")]

            async def submit(v):
                await self.call("create_counter", v["code"], v["name"])

        else:
            raise admin.AdminValidationError("Penjadwalan petugas tidak tersedia.")
        await self.save(title, fields, submit, note=note)

    async def status(self):
        fields = [
            Field(
                "staff",
                "Pilih akun",
                None,
                await self.options("users", include_inactive=True),
            ),
            Field(
                "active",
                "Status baru",
                None,
                [(None, "Pilih status ..."), (True, "Aktif"), (False, "Nonaktif")],
            ),
        ]
        result = await self.view.form("UBAH STATUS AKUN", fields)
        if result is None:
            return
        if result["staff"] is None or result["active"] is None:
            await self.message(
                "UBAH STATUS AKUN", "Pilih akun dan status terlebih dahulu.", error=True
            )
            return
        label = next(
            label for key, label in fields[0].options if key == result["staff"]
        )
        action = await self.view.menu(
            Page(
                "KONFIRMASI STATUS",
                cards=[
                    (
                        "UBAH STATUS AKUN",
                        [
                            label,
                            "Status baru: "
                            + ("Aktif" if result["active"] else "Nonaktif"),
                        ],
                    )
                ],
                choices=[BACK, ("confirm", "Ya, ubah status akun")],
            )
        )
        if action == "confirm":
            await self.call("set_staff_active", result["staff"], result["active"])
            await self.message("STATUS AKUN", "Status akun diperbarui.", success=True)
