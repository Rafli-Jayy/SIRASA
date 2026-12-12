"""Fullscreen Poli/Dokter. Reuse Loket Workspace; no SQL, no writes during refresh."""

import asyncio
from ..config import ConfigurationError
from ..db import DatabaseConnectionError, DatabaseDependencyError, PsycopgError
from ..utils.permissions import AccessDenied
from ..services import clinical_service as s
from ..services.checkout_rules import clinical_checkout_block
from ..services.voice_call_service import call_label
from ..services.scheduling_rules import WIB
from .loket_workspace import Choice, Page, Workspace, card_lines

ERRORS = (
    ValueError,
    ConfigurationError,
    DatabaseConnectionError,
    DatabaseDependencyError,
    PsycopgError,
)
BACK = Choice("Kembali", "back")
LOGOUT = Choice("Logout", "logout")


def line(t, style=""):
    return (f"class:{style}" if style else "", str(t))


def message(exc):
    if isinstance(exc, PsycopgError):
        return "Database menolak tindakan atau data berubah. Segarkan halaman."
    return str(exc)


def clock(d):
    a = d["starts_at"].astimezone(WIB)
    b = d["ends_at"].astimezone(WIB)
    return f"{a:%H.%M}–" + ("24.00" if b.date() != a.date() else f"{b:%H.%M}") + " WIB"


def doctor_label(row):
    if row["attendance_id"] is None:
        return "Belum check-in"
    if row["checked_out_at"] is not None:
        return "Check-out"
    if row["examining"]:
        return "Memeriksa"
    if row["claimed"]:
        return "Dialokasikan"
    if not row["allowed"]:
        return "Di luar shift / tidak tersedia"
    return {"SIAP": "Siap", "ISTIRAHAT": "Istirahat", "BELUM_SIAP": "Belum siap"}.get(
        row["availability"], "Tidak tersedia"
    )


def summary(data):
    d = data["duty"]
    rows = data["patients"]
    state = data["state"]
    status = (
        "Belum check-in"
        if d["attendance_id"] is None
        else (
            "Check-out" if d["checked_out_at"] is not None else str(d["availability"])
        )
    )
    if d["role"] == "DOKTER" and rows:
        p = rows[0]
        status = (
            "Memeriksa"
            if p["examination_id"]
            else (
                "Pasien diterima"
                if p["accepted"]
                else (
                    "Menunggu penerimaan"
                    if p["status"] == "DILAYANI"
                    else "Dialokasikan"
                )
            )
        )
    context = [
        line(
            f"{d['clinic_name']}" + (f" · {d['room_name']}" if d["room_name"] else "")
        ),
        line(f"{d['work_date']:%d/%m/%Y} · {d['shift_name']} · {clock(d)}"),
        line(
            f"Status: {status}", "success" if status in ("SIAP", "AKTIF") else "warning"
        ),
        line(
            {
                "PREP": "Persiapan H-15 · belum boleh melayani",
                "OPEN": "Dalam jam pelayanan",
                "ENDED": "Shift telah berakhir",
                "SOFT": "Soft Closing · hanya pasien yang sudah diterima",
                "EARLY": "Belum waktunya check-in",
                "BLOCKED": "Penugasan tidak tersedia",
            }[state],
            "muted",
        ),
    ]
    if d["availability"] == "ISTIRAHAT" and d["rest_until"] is not None:
        context.append(
            line(
                f"Istirahat sampai {d['rest_until'].astimezone(WIB):%H:%M:%S}",
                "warning",
            )
        )
    if d.get("checkout_seconds") is not None:
        context.append(
            line(f"Auto check-out: {d['checkout_seconds']} detik", "warning")
        )
    elif (
        state == "ENDED"
        and d["attendance_id"] is not None
        and d["checked_out_at"] is None
    ):
        context.append(line("Menunggu validasi executor.", "muted"))
    lines = card_lines("INFORMASI PENUGASAN", context)
    if d["role"] == "POLI":
        counts = [
            ("Menunggu", "MENUNGGU"),
            ("Ditangguhkan", "DITANGGUHKAN"),
            ("Dipanggil", "DIPANGGIL"),
            ("Diserahkan", "DILAYANI"),
        ]
        lines += card_lines(
            "ANTREAN POLI",
            [
                line(f'{name}: {sum(r["status"]==key for r in rows)}')
                for name, key in counts
            ],
        )
    return lines


def can_work(data):
    d = data["duty"]
    return (
        data["state"] in ("OPEN", "SOFT")
        and d["attendance_id"] is not None
        and d["checked_out_at"] is None
        and d["availability"] == ("AKTIF" if d["role"] == "POLI" else "SIAP")
    )


def dashboard(data, notice=""):
    d = data["duty"]
    choices = []
    if d["attendance_id"] is None and data["state"] in ("PREP", "OPEN"):
        choices.append(Choice("Check-in", "checkin"))
    if (
        d["role"] == "DOKTER"
        and d["attendance_id"] is not None
        and d["checked_out_at"] is None
        and data["state"] in ("PREP", "OPEN", "SOFT")
        and d["availability"] not in ("SIAP", "ISTIRAHAT")
    ):
        choices.append(Choice("Nyatakan siap melayani", "ready"))
    choices.append(Choice("01  Pelayanan Pasien", "patients"))
    if d["role"] == "POLI":
        choices.extend(
            [
                Choice("02  Monitoring Dokter", "monitor"),
                Choice("03  Layar Antrean", "public"),
            ]
        )
    choices.append(Choice("Shift & Penugasan", "shift"))
    return Page(
        "Dashboard " + ("Poli" if d["role"] == "POLI" else "Dokter"),
        summary(data),
        choices + [BACK, LOGOUT],
        (d["assignment_id"], data["state"], d["availability"], d["checked_out_at"]),
        data,
        notice,
    )


def patient_page(data, notice=""):
    d = data["duty"]
    rows = data["patients"]
    choices = []
    lines = summary(data)
    if d["role"] == "POLI":
        if (
            can_work(data)
            and s.select_doctor(data["doctors"]) is not None
            and s.select_patient(rows, (), d["now"]) is not None
        ):
            choices.append(Choice("Panggil pasien berikutnya", "next"))
        elif can_work(data):
            lines.append(line("Menunggu antrean atau dokter yang siap.", "muted"))
        for r in rows:
            if r["status"] in ("DIPANGGIL", "DILAYANI"):
                choices.append(
                    Choice(
                        f"{r['daily_number']:03d} · {r['room_name']} · {r['status']}",
                        ("patient", r["queue_id"]),
                    )
                )
    else:
        for r in rows:
            choices.append(
                Choice(
                    f"{r['daily_number']:03d} · {r['status']}",
                    ("patient", r["queue_id"]),
                )
            )
    if not rows:
        lines.append(line("Belum ada pasien aktif.", "muted"))
    return Page(
        "Pelayanan Pasien",
        lines,
        choices + [BACK],
        (
            d["assignment_id"],
            tuple((r["queue_id"], r["status"], r["call_cycles"]) for r in rows),
        ),
        data,
        notice,
    )


def detail_page(data, qid, notice=""):
    r = next((r for r in data["patients"] if r["queue_id"] == qid), None)
    d = data["duty"]
    if r is None:
        return Page(
            "Pasien tidak aktif",
            [line("Data pasien telah berubah.", "warning")],
            [BACK],
            None,
            data,
            notice,
        )
    lines = card_lines(
        "NOMOR PASIEN",
        [
            line(f"{r['daily_number']:03d}", "number"),
            line(r["category"], "title"),
            line(r["room_name"] or d["clinic_name"]),
            line(f"ID simulasi: {r['simulated_nik']}"),
            line(f"Nama: {r['full_name']}"),
            line(f"Panggilan {r['call_cycles']}/3"),
        ],
    )
    if r.get("voice"):
        style, label = call_label(r["voice"])
        lines.append(line(label, style))
    choices = []
    if d["role"] == "POLI" and can_work(data) and r["status"] == "DIPANGGIL":
        choices = [
            Choice("Hadir · verifikasi identitas", "arrive"),
            Choice("Belum hadir", "absent"),
        ]
        if r.get("voice") and r["voice"].get("state") != "DIPUTAR":
            choices.append(
                Choice("Belum hadir setelah panggilan manual", "manual_absent")
            )
    elif d["role"] == "DOKTER" and r["status"] == "DILAYANI":
        if (
            r["examination_id"]
            and r["examiner_id"] == d["attendance_id"]
            and d["checked_out_at"] is None
        ):
            choices.append(Choice("Selesaikan pemeriksaan", "finish"))
            if (
                data["state"] == "OPEN"
                and not d["rest_used"]
                and (d["ends_at"] - d["now"]).total_seconds() >= 900
            ):
                choices.append(Choice("Selesai & istirahat 15 menit", "finish_rest"))
        elif can_work(data):
            choices.append(
                Choice("Mulai pemeriksaan", "start")
                if r["accepted"]
                else Choice("Terima pasien", "accept")
            )
    else:
        lines.append(line("Menunggu serah terima atau tindakan dokter.", "muted"))
    return Page(
        "Detail Pasien",
        lines,
        choices + [BACK],
        (
            qid,
            r["call_cycles"],
            r["status"],
            r["call_id"],
            r["accepted"],
            r["examination_id"],
        ),
        r,
        notice,
        speaker=data.get("speaker"),
    )


class Controller:
    def __init__(self, session, view):
        self.session = session
        self.view = view
        self.notice = ""

    async def read(self, fn, *args, **kw):
        return await asyncio.to_thread(fn, self.session, *args, **kw)

    async def action(self, fn, *args, **kw):
        try:
            result = await self.read(fn, *args, **kw)
            self.notice = "Tindakan berhasil."
            return True, result
        except AccessDenied:
            raise
        except ERRORS as exc:
            self.notice = message(exc)
            return False, None

    async def live(self, title, load):
        def safe():
            try:
                return load()
            except AccessDenied:
                raise
            except ERRORS as exc:
                return Page(
                    title,
                    [line("Data tidak dapat diperbarui.", "warning")],
                    [BACK],
                    None,
                    None,
                    message(exc),
                    True,
                )

        return await self.view.menu(await asyncio.to_thread(safe), safe)

    async def confirm(self, label, lines):
        answer, _ = await self.view.menu(
            Page(
                label,
                lines,
                [Choice("Tidak / kembali", "no"), Choice("Ya, konfirmasi", "yes")],
            )
        )
        return answer == "yes"

    def data(self, ident):
        return s.overview(self.session, ident)

    async def run(self):
        while True:

            def load():
                duties = s.list_duties(self.session)
                rows = [
                    Choice(
                        f"{d['work_date']:%d/%m} · {d['clinic_name']} · {d['room_name'] or d['shift_name']} · {clock(d)}",
                        d["assignment_id"],
                    )
                    for d in duties
                ]
                return Page(
                    "Pilih Penugasan",
                    [
                        line(
                            "Pilih penugasan yang tersedia."
                            if rows
                            else "Belum ada penugasan. Hubungi Admin."
                        )
                    ],
                    rows + [LOGOUT],
                    tuple(d["assignment_id"] for d in duties),
                    duties,
                    self.notice,
                )

            action, duties = await self.live("Pilih Penugasan", load)
            if action in (None, "back", "logout"):
                return
            if await self.work(action) == "logout":
                return

    async def work(self, ident):
        while True:

            def load():
                return dashboard(self.data(ident), self.notice)

            action, data = await self.live("Dashboard", load)
            if action in (None, "back", "logout"):
                return action
            d = data["duty"]
            self.view.location = d["room_name"] or d["clinic_name"]
            self.view.shift = d["shift_name"]
            if action == "checkin":
                if await self.confirm("Konfirmasi Check-in", summary(data)):
                    await self.action(s.check_in, ident)
            elif action == "ready":
                await self.action(s.ready, ident)
            elif action == "patients":
                await self.patients(ident)
            elif action == "monitor":

                def monitor():
                    rows = self.data(ident)["doctors"]
                    lines = [
                        line(
                            f"{r['room_name']} · {r['doctor_name']} · {doctor_label(r)}"
                        )
                        for r in rows
                    ] or [line("Belum ada dokter check-in.")]
                    return Page("Monitoring Dokter", lines, [BACK], ident)

                await self.live("Monitoring Dokter", monitor)
            elif action == "public":

                def public():
                    rows = s.public_screen(self.session, ident)
                    return Page(
                        "Layar Antrean Poli",
                        card_lines(
                            "PANGGILAN TERAKHIR",
                            [
                                line(
                                    f"{r['ticket_number']} · {r['room_name']}", "number"
                                )
                                for r in rows
                            ]
                            or [line("Belum ada panggilan.")],
                        ),
                        [BACK],
                        ident,
                    )

                await self.live("Layar Antrean Poli", public)
            elif action == "shift":
                await self.shift(ident)

    async def shift(self, ident):
        while True:

            def load():
                data = self.data(ident)
                d = data["duty"]
                choices = []
                if (
                    data["state"] == "OPEN"
                    and can_work(data)
                    and not d["rest_used"]
                    and (d["ends_at"] - d["now"]).total_seconds() >= 900
                    and (d["role"] == "POLI" or not data["patients"])
                ):
                    choices.append(Choice("Istirahat 15 menit", "rest"))
                lines = summary(data)
                if d["attendance_id"] is not None and d["checked_out_at"] is None:
                    reason = clinical_checkout_block(d)
                    if reason:
                        lines.append(line(reason, "warning"))
                    else:
                        choices.append(Choice("Check-out final", "checkout"))
                return Page(
                    "Shift & Penugasan",
                    lines,
                    choices + [BACK],
                    (ident, data["state"], d["availability"]),
                    data,
                    self.notice,
                )

            action, data = await self.live("Shift & Penugasan", load)
            if action in (None, "back"):
                return
            if await self.confirm(
                "Konfirmasi " + ("Istirahat" if action == "rest" else "Check-out"),
                summary(data),
            ):
                await self.action(s.rest if action == "rest" else s.check_out, ident)

    async def patients(self, ident):
        while True:
            action, data = await self.live(
                "Pelayanan Pasien", lambda: patient_page(self.data(ident), self.notice)
            )
            if action in (None, "back"):
                return
            if action == "next":
                ok, r = await self.action(s.call_next, ident)
                if ok:
                    await self.detail(ident, r["queue_id"])
            elif isinstance(action, tuple):
                await self.detail(ident, action[1])

    async def detail(self, ident, qid):
        while True:
            action, r = await self.live(
                "Detail Pasien", lambda: detail_page(self.data(ident), qid, self.notice)
            )
            if action in (None, "back"):
                return
            cycle = r["call_cycles"]
            lines = [
                line(f"Nomor {r['daily_number']:03d}", "number"),
                line(f"{r['simulated_nik']} · {r['full_name']}"),
            ]
            if action == "arrive":
                if await self.confirm("Identitas sudah sesuai?", lines):
                    ok, _ = await self.action(
                        s.confirm_arrival,
                        ident,
                        qid,
                        cycle,
                        (r["simulated_nik"], r["full_name"]),
                    )
                    if ok:
                        return
            elif action in ("absent", "manual_absent"):
                label = (
                    "Konfirmasi sudah memanggil manual & pasien tidak hadir?"
                    if action == "manual_absent"
                    else "Konfirmasi pasien belum hadir?"
                )
                if await self.confirm(label, lines):
                    ok, result = await self.action(
                        s.mark_absent,
                        ident,
                        qid,
                        cycle,
                        r["call_id"],
                        manual=action == "manual_absent",
                    )
                    if ok:
                        self.notice = result
                        return
            elif action in ("accept", "start", "finish", "finish_rest"):
                if await self.confirm(
                    {
                        "accept": "Terima pasien",
                        "start": "Mulai pemeriksaan",
                        "finish": "Selesaikan pemeriksaan",
                        "finish_rest": "Selesaikan & istirahat",
                    }[action],
                    lines,
                ):
                    if action in ("finish", "finish_rest"):
                        ok, _ = await self.action(
                            s.finish_exam,
                            ident,
                            qid,
                            cycle,
                            take_rest=action == "finish_rest",
                        )
                        if ok:
                            return
                    else:
                        await self.action(
                            s.accept if action == "accept" else s.start_exam,
                            ident,
                            qid,
                            cycle,
                        )


def run_clinical_dashboard(session, *, show_opening=True):
    if session.role == "DOKTER":
        from .doctor_workspace import DoctorController, DoctorWorkspace

        view = DoctorWorkspace(session.full_name, role_label="Dokter")
        view.run(DoctorController(session, view).run, show_opening=show_opening)
        return
    if session.role == "POLI":
        from .poli_complete import PoliController, PoliWorkspace

        view = PoliWorkspace(session.full_name, role_label="Poli")
        view.run(PoliController(session, view).run, show_opening=show_opening)
        return
    view = Workspace(session.full_name, role_label="Dokter")
    view.run(Controller(session, view).run, show_opening=show_opening)
