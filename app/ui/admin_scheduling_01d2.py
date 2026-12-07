"""Submenu scheduling pada workspace Admin; tidak ada SQL atau mutasi saat render."""

from __future__ import annotations
import asyncio
from datetime import date, time, timedelta
from .admin_workspace import Field
from .admin_schedule_layout import schedule_page as Page
from .admin_controller import ERRORS, error_message
from ..services import scheduling_management_service as management
from ..services import scheduling_generator_service as generator
from ..services import scheduling_publication_service as publication
from ..services.routine_schedule_service import available_masters
from ..services.scheduling_rules import format_shift_clock

BACK = ("back", "Kembali")
BREAD = "Admin / Jadwal & Penugasan"
DAYS = ("Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu")


def _date(value):
    return date.fromisoformat(value.strip())


def _time(value):
    return time.fromisoformat(value.strip())


def _normal_shifts(data):
    return [(s["id"], _shift_label(s)) for s in available_masters(data["shifts"])]


def _shift_label(s):
    return f"{s['name']} · {s['start_time']:%H:%M}–{format_shift_clock(s['end_time'], end=True)}"


def _pattern_label(row, data):
    role = row["duty_type"]
    field = {"LOKET": "counter_id", "POLI": "clinic_id", "DOKTER": "room_id"}[role]
    loc = next(
        (
            l["name"]
            for l in data["locations"]
            if l["id"] == row[field] and l["duty_type"] == role
        ),
        "?",
    )
    shift = next((s["name"] for s in data["shifts"] if s["id"] == row["shift_id"]), "?")
    return f"#{row['id']} · {DAYS[row['weekday']-1]} · {role} · {loc} · {shift} · {row['needed']}"


class SchedulingController:
    def __init__(self, parent):
        self.parent = parent
        self.session = parent.session
        self.view = parent.view

    async def call(self, fn, *args, **kwargs):
        return await asyncio.to_thread(fn, self.session, *args, **kwargs)

    async def choose(self):
        while True:
            action = await self.view.menu(
                Page(
                    "JADWAL & PENUGASAN",
                    cards=[
                        (
                            "PILIH PEKERJAAN",
                            [
                                "Buat Jadwal Pelayanan: pilih waktu, periksa rancangan, lalu simpan penugasan.",
                                "Lihat & Ubah Jadwal: periksa tanggal dan shift.",
                                "Pengaturan Hari & Jam Buka: atur acuan rutin, atau tentukan langsung saat membuat jadwal.",
                            ],
                        )
                    ],
                    choices=[
                        ("wizard", "01  Buat Jadwal Pelayanan"),
                        ("monitor", "02  Lihat & Ubah Jadwal"),
                        ("availability", "03  Izin & Penggantian Petugas"),
                        ("settings", "04  Pengaturan Hari & Jam Buka"),
                        BACK,
                    ],
                    breadcrumb=BREAD,
                )
            )
            if action in (None, "back"):
                return
            try:
                if action == "wizard":
                    from .admin_schedule_flow_004 import ScheduleFlowController

                    await ScheduleFlowController(self).choose()
                elif action == "settings":
                    await self.settings()
                elif action == "availability":
                    from .admin_staff_availability_01f1 import (
                        StaffAvailabilityController,
                    )

                    await StaffAvailabilityController(self.parent).choose()
                elif action == "monitor":
                    from .admin_schedule_flow_004 import ScheduleCalendarController

                    await ScheduleCalendarController(self).choose()
            except ERRORS + (ValueError,) as exc:
                await self.parent.message("PENJADWALAN", error_message(exc), error=True)

    async def settings(self):
        from ..services import routine_policy_service as policy

        settings_bread = f"{BREAD} / Pengaturan Hari & Jam Buka"
        shift_cols = [
            ("name", "Master shift", 24, 12, False),
            ("hours", "Jam pelayanan", 16, 11, False),
            ("status", "Status", 12, 8, False),
        ]
        while True:
            data = await self.call(management.snapshot)
            pol = await self.call(policy.snapshot)
            shifts = sorted(data["shifts"], key=lambda s: (s["start_time"], s["id"]))
            active_shifts = sum(1 for s in shifts if s["is_active"])
            latest_ver = pol["versions"][-1] if pol.get("versions") else None
            routine_days = (
                len({r.weekday for r in latest_ver.rows})
                if latest_ver and hasattr(latest_ver, "rows")
                else 0
            )
            metrics = [
                (
                    "Master shift aktif",
                    active_shifts,
                    "class:success" if active_shifts else "class:warning",
                ),
                ("Hari rutin aktif", routine_days, "class:number"),
                ("Pola lama relevan", len(data["patterns"]), "class:muted"),
            ]
            guide = [
                "01  Atur & Lihat Hari / Shift Rutin : Acuan jam buka Senin–Minggu untuk jadwal otomatis.",
                "02  Kelola Master Shift             : Template jam shift beserta validasi jeda minimal 30 menit.",
                "03  Pengaturan Penugasan Lama       : Mode manual/historis untuk pola kebutuhan lama.",
            ]
            table_rows = {
                s["id"]: (
                    idx,
                    {
                        "name": s["name"],
                        "hours": f"{s['start_time']:%H:%M}–{format_shift_clock(s['end_time'], end=True)}",
                        "status": "Aktif" if s["is_active"] else "Nonaktif",
                    },
                )
                for idx, s in enumerate(shifts, 1)
            }
            action = await self.view.menu(
                Page(
                    "PENGATURAN HARI & JAM BUKA",
                    cards=[("RINGKASAN KONFIGURASI", []), ("PANDUAN MENU", guide)],
                    card_metrics={0: metrics},
                    card_kinds={1: "info"},
                    table_columns=shift_cols if table_rows else [],
                    table_rows=table_rows,
                    choices=[
                        ("routine", "01  Atur & Lihat Hari / Shift Rutin"),
                        ("shifts", "02  Kelola Master Shift"),
                        ("legacy", "03  Pengaturan Penugasan Lama"),
                        BACK,
                    ],
                    breadcrumb=settings_bread,
                )
            )
            if action in (None, "back"):
                return
            if action == "routine":
                from .admin_routine_policy_002b import RoutinePolicyController

                await RoutinePolicyController(self).choose()
            elif action == "shifts":
                await self.shifts()
            elif action == "legacy":
                await self.legacy_settings()

    async def legacy_settings(self):
        legacy_bread = f"{BREAD} / Pengaturan Penugasan Lama"
        while True:
            action = await self.view.menu(
                Page(
                    "PENGATURAN PENUGASAN LAMA",
                    cards=[
                        (
                            "MODE LAMA",
                            [
                                "Jalur cadangan berbasis kebutuhan lokasi manual (bukan acuan rutin baru).",
                                "01  Kelola pola kebutuhan manual     : Tambah atau pindah pola mingguan lama.",
                                "02  Preview & simpan penugasan       : Generator mingguan berbasis pola lama.",
                                "03  Jadwal khusus manual             : Wizard pengisian 1 tanggal tertentu.",
                            ],
                        )
                    ],
                    card_kinds={0: "info"},
                    choices=[
                        ("patterns", "01  Kelola pola kebutuhan manual"),
                        ("preview", "02  Preview & simpan penugasan mingguan"),
                        ("manual", "03  Jadwal khusus manual (jalur lama)"),
                        BACK,
                    ],
                    breadcrumb=legacy_bread,
                )
            )
            if action in (None, "back"):
                return
            if action == "patterns":
                await self.patterns()
            elif action == "preview":
                await self.preview()
            elif action == "manual":
                from .admin_scheduling_wizard_001 import WizardController

                await WizardController(self).choose()

    async def confirm(self, title, lines):
        return (
            await self.view.menu(
                Page(
                    title,
                    cards=[("PERIKSA PERUBAHAN", lines)],
                    choices=[BACK, ("confirm", "Ya, lanjutkan")],
                    breadcrumb=BREAD,
                )
            )
            == "confirm"
        )

    async def list_pages(
        self, title, rows, *, review=False, review_label="Lanjut ke konfirmasi"
    ):
        index = 0
        size = 4
        while True:
            choices = []
            if index:
                choices.append(("prev", "Halaman sebelumnya"))
            if index + size < len(rows):
                choices.append(("next", "Halaman berikutnya"))
            action = await self.view.menu(
                Page(
                    title,
                    cards=[
                        (
                            f"DATA {index+1 if rows else 0}–{min(index+size,len(rows))} / {len(rows)}",
                            rows[index : index + size] or ["Belum ada data."],
                        )
                    ],
                    choices=choices
                    + (
                        [("continue", review_label)]
                        if review and index + size >= len(rows)
                        else []
                    )
                    + [BACK],
                    breadcrumb=BREAD,
                )
            )
            if action == "next":
                index += size
            elif action == "prev":
                index -= size
            else:
                return action == "continue"

    async def shifts(self):
        from .admin_master_shift import MasterShiftController

        await MasterShiftController(self).choose()

    async def patterns(self):
        while True:
            data = await self.call(management.snapshot)
            action = await self.view.menu(
                Page(
                    "KEBUTUHAN OPERASIONAL",
                    cards=[
                        (
                            "POLA MINGGUAN",
                            [
                                f"{len(data['patterns'])} pola aktif relevan",
                                "Tambah atau pindah pola yang belum berlaku.",
                            ],
                        )
                    ],
                    choices=[
                        ("list", "Lihat pola aktif"),
                        ("add", "Tambah pola mingguan"),
                        ("move", "Pindah pola mendatang ke shift lain"),
                        BACK,
                    ],
                    breadcrumb=BREAD,
                )
            )
            if action in (None, "back"):
                return
            if action == "list":
                await self.list_pages(
                    "DAFTAR POLA",
                    [
                        f"{_pattern_label(r,data)} · mulai {r['valid_from']} s.d. {r['valid_until'] or 'terbuka'}"
                        for r in data["patterns"]
                    ],
                )
            elif action == "add":
                await self.add(data)
            elif action == "move":
                await self.move(data)

    async def add(self, data):
        role = await self.view.menu(
            Page(
                "ROLE KEBUTUHAN",
                choices=[(r, r) for r in ("LOKET", "POLI", "DOKTER")] + [BACK],
                breadcrumb=BREAD,
            )
        )
        if role in (None, "back"):
            return
        locations = [
            (l["id"], l["name"])
            for l in data["locations"]
            if l["duty_type"] == role and l["is_active"]
        ]
        shifts = _normal_shifts(data)
        if not locations or not shifts:
            raise ValueError("Belum ada lokasi atau shift normal aktif.")
        v = await self.view.form(
            "TAMBAH POLA MINGGUAN",
            [
                Field("loc", "Lokasi", None, [(None, "Pilih ..."), *locations]),
                Field("shift", "Shift", None, [(None, "Pilih ..."), *shifts]),
                Field("days", "Hari 1–7, pisahkan koma", "1,2,3,4,5"),
                Field("needed", "Jumlah petugas", "1"),
                Field(
                    "start", "Mulai YYYY-MM-DD", str(data["today"] + timedelta(days=1))
                ),
                Field("end", "Akhir YYYY-MM-DD (opsional)"),
            ],
        )
        if v is None:
            return
        if v["loc"] is None or v["shift"] is None:
            raise ValueError("Lengkapi lokasi dan shift.")
        days = tuple(int(x.strip()) for x in v["days"].split(","))
        needed = int(v["needed"])
        start = _date(v["start"])
        end = _date(v["end"]) if v["end"].strip() else None
        if await self.confirm(
            "KONFIRMASI POLA",
            [
                f"{role} · {dict(locations)[v['loc']]} · {dict(shifts)[v['shift']]}",
                f"Hari: {v['days']} · {needed} petugas",
                f"{start} s.d. {end or 'terbuka'}",
            ],
        ):
            ids = await self.call(
                management.add_patterns,
                weekdays=days,
                role=role,
                shift_id=v["shift"],
                location_id=v["loc"],
                needed=needed,
                start=start,
                end=end,
                confirmed=True,
            )
            await self.parent.message(
                "KEBUTUHAN OPERASIONAL",
                f"{len(ids)} pola berhasil dibuat.",
                success=True,
            )

    async def move(self, data):
        rows = [r for r in data["patterns"] if r["valid_from"] > data["today"]]
        shifts = [
            (s["id"], _shift_label(s))
            for s in data["shifts"]
            if any(r["shift_id"] == s["id"] for r in rows)
        ]
        if not shifts:
            raise ValueError("Tidak ada pola aktif yang belum berlaku.")
        origin = await self.view.menu(
            Page("PILIH SHIFT ASAL", choices=shifts + [BACK], breadcrumb=BREAD)
        )
        if origin in (None, "back"):
            return
        selected = [r for r in rows if r["shift_id"] == origin]
        targets = [s for s in _normal_shifts(data) if s[0] != origin]
        if not targets:
            raise ValueError("Tidak ada shift tujuan normal lain.")
        target = await self.view.menu(
            Page(
                "PILIH SHIFT TUJUAN",
                cards=[
                    (
                        "POLA TERPILIH",
                        [f"{len(selected)} pola mendatang dari {dict(shifts)[origin]}"],
                    )
                ],
                choices=targets + [BACK],
                breadcrumb=BREAD,
            )
        )
        if target in (None, "back"):
            return
        if not await self.list_pages(
            "RINCIAN POLA YANG AKAN DIPINDAH",
            [_pattern_label(r, data) for r in selected],
            review=True,
        ):
            return
        if await self.confirm(
            "KONFIRMASI PINDAH POLA",
            [
                f"{len(selected)} pola ke {dict(targets)[target]}",
                "Seluruh pola terpilih dinonaktifkan dan dibuat penggantinya.",
                "Tidak mengubah jam master atau penugasan lama.",
            ],
        ):
            ids = await self.call(
                management.move_patterns, selected, target, confirmed=True
            )
            await self.parent.message(
                "KEBUTUHAN OPERASIONAL",
                f"{len(ids)} pola pengganti berhasil dibuat.",
                success=True,
            )

    async def preview(self):
        data = await self.call(management.snapshot)
        v = await self.view.form(
            "PERIODE PREVIEW",
            [
                Field(
                    "week",
                    "Tanggal dalam minggu YYYY-MM-DD",
                    str(data["today"] + timedelta(days=7)),
                )
            ],
        )
        if v is None:
            return
        plan = await self.call(generator.preview_week, _date(v["week"]))
        blockers = publication.publication_blockers(plan)
        reviewed = await self.list_pages(
            "RINCIAN PREVIEW",
            [
                f"{p.slot.day} · {p.slot.duty_type} · {p.slot.shift_name} · {p.slot.location_name} · {p.state} | existing {list(p.existing_ids)} / usulan {list(p.proposed_ids)}"
                + (" · " + "; ".join(p.reasons) if p.reasons else "")
                for p in plan.slots
            ],
            review=True,
            review_label=(
                "Lihat alasan penolakan" if blockers else "Lanjut ke konfirmasi"
            ),
        )
        if not reviewed:
            return
        if blockers:
            await self.list_pages("PUBLIKASI DITOLAK", list(blockers))
            return
        count = sum(len(p.proposed_ids) for p in plan.slots if p.state == "USULAN")
        # No automatic submit from render/refresh. Preserve the exact confirmed preview.
        if await self.confirm(
            "PUBLIKASI TERBATAS",
            [
                f"{plan.begin} s.d. {plan.end} · {count} penugasan baru",
                "Loket/Poli/Dokter; tidak membuka sesi Poli.",
                "Untuk uji pengembangan, belum siap pelayanan.",
            ],
        ):
            result = await self.call(publication.publish_week, plan, confirmed=True)
            await self.parent.message(
                "PUBLIKASI TERBATAS",
                f"{len(result.assignment_ids)} penugasan disimpan.",
                success=True,
            )
