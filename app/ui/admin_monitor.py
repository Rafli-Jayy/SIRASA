"""Halaman monitoring 020: presentasi read-only dari snapshot service."""

from .admin_workspace import Page, Field
from . import admin_dashboards as dashboards
from ..utils.formatters import date_label, time_label
from ..services.admin_monitor_service import ROLES

BACK = ("back", "Kembali")
MONITOR_CHOICES = [
    ("loket", "Monitoring seluruh Loket"),
    ("poli", "Monitoring Poli & kapasitas"),
    ("back", "Kembali"),
]
HISTORY_LABELS = {
    "service": "Riwayat pendaftaran",
    "calls": "Riwayat panggilan",
    "tts": "Riwayat suara (TTS)",
    "activity": "Log aktivitas",
    "attendance": "Riwayat kehadiran",
}
MAIN_CHOICES = [
    ("monitor", "01  Monitoring Pelayanan"),
    ("users", "02  Manajemen Petugas"),
    ("facilities", "03  Manajemen Fasilitas"),
    ("schedules", "04  Jadwal & Penugasan"),
    ("attendance", "05  Kehadiran & Kesiapan Petugas"),
    ("history", "06  Riwayat & Aktivitas Sistem"),
    ("voice", "07  Pengaturan Suara & Pengumuman"),
    ("rollover", "08  Penutupan Harian"),
    ("hsc", "09  Kendali khusus"),
    ("logout", "Logout"),
]


def label(value):
    return str(value).replace("_", " ") if value is not None else "—"


def num(row):
    n = row.get("daily_number")
    return f"{n:03d}" if n is not None else "—"


def stamp(value):
    return value.strftime("%H:%M:%S") + " WIB" if value is not None else "—"


def duty_line(row):
    return f"{row['staff']} · {label(row['state'])}"


def assignment_counts(data):
    rows = [r for r in data["attendance"] if r["assignment_status"] == "TERJADWAL"]
    return {
        role: (
            sum(r["on_duty"] for r in rows if r["role"] == role),
            sum(r["in_shift"] for r in rows if r["role"] == role),
            sum(1 for r in rows if r["role"] == role),
        )
        for role in ROLES
    }


def dashboard_page(data):
    t = data["totals"]
    counts = assignment_counts(data)
    attention = [
        f"{r['location']}: {r['staff']} · {label(r['state'])}"
        for r in data["attendance"]
        if r["in_shift"]
        and r["assignment_status"] == "TERJADWAL"
        and r["state"]
        in ("BELUM CHECK-IN", "BELUM_SIAP", "NONAKTIF", "ISTIRAHAT", "CHECK-OUT")
    ]
    if t.get("old_claims"):
        attention.insert(
            0, f"{t['old_claims']} klaim tanggal lama · buka Penutupan Harian."
        )
    for k, name in [("counters", "Loket"), ("clinics", "Poli"), ("shifts", "shift")]:
        if not t[k]:
            attention.append("Belum ada " + name + " aktif.")
    for role, (_, scheduled, _) in counts.items():
        if not scheduled:
            attention.append("Tidak ada shift berlangsung untuk " + role + ".")
    cards = [
        (
            "PETUGAS · " + date_label(data["day"]),
            [f"{r} {a}/{s}" for r, (a, s, _) in counts.items()]
            + [
                "Check-in aktif / penugasan dalam shift",
                "Termasuk istirahat dan belum siap; bukan jumlah dokter siap.",
            ],
        ),
        ("PELAYANAN HARI INI", []),
        ("MENUNGGU LOKET", [f"{t['loket_waiting']} pasien"]),
        ("MENUNGGU POLI", [f"{t['poli_waiting']} pasien"]),
        (
            "PERLU PERHATIAN",
            attention[:2]
            + (
                [f"+ {len(attention)-2} catatan lain · buka Kehadiran"]
                if len(attention) > 2
                else []
            )
            or ["Tidak ada catatan dari pemeriksaan ini."],
        ),
    ]
    summary = f"{t['counters']} Loket · {t['clinics']} Poli · {t['rooms']} Ruang · {t['shifts']} Shift · {t['active_staff']}/{t['total_staff']} akun aktif"
    metrics = {r: a for r, (a, _, _) in counts.items()}
    metrics.update(
        {
            "Tiket": t["issued"],
            "Terdaftar": t["registered"],
            "Selesai": t["completed"],
            "Loket menunggu": t["loket_waiting"],
            "Poli menunggu": t["poli_waiting"],
        }
    )
    return Page(
        "PUSAT KENDALI ADMIN",
        cards=cards,
        choices=MAIN_CHOICES,
        metrics=metrics,
        card_metrics={
            1: [
                ("Tiket", t["issued"], "class:number"),
                ("Terdaftar", t["registered"], "class:number"),
                ("Selesai", t["completed"], "class:success"),
            ]
        },
        card_bands=[(0, 1), (2, 3), (4,)],
        card_kinds={
            0: "stats",
            1: "stats",
            2: "metric",
            3: "metric",
            4: "alert" if attention else "center",
        },
        summary=summary,
    )


def loket_operational_note(data):
    """Ringkasan berbasis snapshot, bukan aktivitas formulir/animasi terminal."""
    counters = data.get("counters", [])
    today = data["day"]
    active_counter_ids = {r["id"] for r in counters if r["is_active"]}
    ready = "—"
    if "attendance" in data:
        # Duty.can_work Loket mensyaratkan availability AKTIF, shift, dan
        # fasilitas aktif. Snapshot attendance_state sudah mengecek syarat lain.
        ready_ids = {
            r["counter_id"]
            for r in data["attendance"]
            if r.get("role") == "LOKET"
            and r.get("state") == "AKTIF"
            and r.get("in_shift")
            and r.get("assignment_status") == "TERJADWAL"
            and r.get("counter_id") in active_counter_ids
        }
        ready = str(len(ready_ids))
    called = len(
        {
            r["id"]
            for r in counters
            if r.get("status") == "DIPANGGIL" and r.get("service_date") == today
        }
    )
    registering = len(
        {
            r["id"]
            for r in counters
            if r.get("status") == "DILAYANI" and r.get("service_date") == today
        }
    )
    return f"OPERASIONAL · Siap {ready} · Dipanggil {called} · Pendaftaran aktif {registering}"


def loket_substatus(row, day):
    """Substatus terkonfirmasi. DIPROSES tidak membuktikan audio PLAYING."""
    if row.get("service_date") is not None and row["service_date"] != day:
        return "Klaim tanggal lama · perlu pemeriksaan", False
    if row.get("status") == "DILAYANI":
        return "Pendaftaran aktif · nomor sedang ditangani", False
    if row.get("status") != "DIPANGGIL":
        return "Status pelayanan belum terverifikasi", False
    state = row.get("voice_state")
    # Playback hanya terkonfirmasi jika speaker heartbeat fresh dan
    # event_id sama (validasi dilakukan di admin_monitor_service).
    if state == "DIPROSES" and row.get("voice_phase") == "PLAYING":
        return "Pengumuman sedang diputar", True
    if state == "DIPROSES" and row.get("voice_phase") == "SYNTHESIZING":
        return "Menyiapkan audio", True
    labels = {
        "MENUNGGU": ("Menunggu giliran pengumuman suara", True),
        "DIPROSES": ("Audio sedang diproses · fase belum pasti", True),
        "DIPUTAR": ("✓ Audio selesai · menunggu keputusan hadir", False),
        "GAGAL": ("Pengumuman suara gagal", False),
        "DILEWATI": ("Pengumuman suara dilewati", False),
    }
    return labels.get(state, ("Status suara tidak terverifikasi", False))


def loket_live_activity(row, now, day):
    """Teks operasional memakai timestamp DB, bukan status form/keyboard.

    Penghitungan durasi dimulai dari event panggilan/pendaftaran yang tersimpan.
    Waktu tidak diketahui -> tetap menampilkan tanda —, bukan asumsi.
    """
    status = row.get("status")
    if row.get("daily_number") is None:
        return ["Aktivitas: Belum ada nomor aktif", "Durasi: —"]
    if row.get("service_date") not in (None, day):
        return ["Aktivitas: Klaim tanggal lama", "Durasi: —"]
    if status == "DILAYANI":
        start = row.get("registration_started_at")
        action = (
            "Mulai daftar" if start is not None else "Waktu mulai daftar tidak tersedia"
        )
    elif status == "DIPANGGIL":
        start = row.get("last_called_at")
        call = row.get("last_call_type")
        action = (
            (
                "Panggilan ulang"
                if call == "ULANG"
                else "Panggilan awal" if call == "AWAL" else "Panggilan tercatat"
            )
            if start is not None
            else "Waktu panggilan tidak tersedia"
        )
    else:
        return ["Aktivitas: Status belum terverifikasi", "Durasi: —"]
    time = start.strftime("%H:%M:%S") + " WIB" if start is not None else "—"
    exact = loket_duration_since(now, start) if now is not None else "—"
    if exact == "—":
        duration = "—"
    else:
        # Dashboard dibulatkan ke menit agar highlight tidak terulang tiap detik.
        hh, mm, _ = (int(part) for part in exact.split(":"))
        minutes = hh * 60 + mm
        duration = f"{minutes} menit" if minutes else "<1 menit"
    return [f"Aktivitas: {action} · {time}", f"Durasi: {duration}"]


def page_slice(rows, index, size=2):
    pages = max(1, (len(rows) + size - 1) // size)
    index = max(0, min(index, pages - 1))
    choices = []
    if index:
        choices.append((("page", index - 1), "Halaman sebelumnya"))
    if index + 1 < pages:
        choices.append((("page", index + 1), "Halaman berikutnya"))
    return (
        rows[index * size : (index + 1) * size],
        f"Halaman {index+1}/{pages} · {len(rows)} data",
        choices,
        index,
    )


def loket_page(data, index):
    groups = data["groups"]
    counts = {
        c: sum(
            r["count"]
            for r in groups
            if r["category"] == c and r["status"] == "MENUNGGU"
        )
        for c in ("REGULER", "PRIORITAS")
    }
    suspended = sum(r["count"] for r in groups if r["status"] == "DITANGGUHKAN")
    rows, info, choices, _ = page_slice(data["counters"], index)
    cards = [
        ("ANTREAN LOKET · " + date_label(data["day"]), [loket_operational_note(data)])
    ]
    number_width = max([3] + [len(num(r)) for r in data["upcoming"]])
    next_list = [
        f'{i}. {num(r):>{number_width}} · {r["category"]:<9}'
        for i, r in enumerate(data["upcoming"], 1)
    ] or ["Belum ada kandidat"]
    cards.append(
        (
            "PERKIRAAN ANTREAN SELANJUTNYA",
            next_list
            + ["Seluruh Loket; bukan reservasi."]
            + (
                ["Urutan terhambat / kontrol belum tersedia."]
                if data["blocked"]
                else []
            ),
        )
    )
    # Hasil pelayanan ditampilkan singkat hanya dari event database terverifikasi.
    # Klaim aktif tetap lebih penting daripada hasil nomor sebelumnya.
    results = {r["counter_id"]: r for r in data.get("recent_results", [])}
    result_labels = {
        "BERHASIL": "PENDAFTARAN BERHASIL",
        "DIBATALKAN": "PENDAFTARAN DIBATALKAN",
        "KAPASITAS": "PENDAFTARAN GAGAL",
        "DIKEMBALIKAN": "ANTREAN DIKEMBALIKAN",
        "DITANGGUHKAN": "PASIEN DITANGGUHKAN",
        "TIDAK_HADIR": "TIDAK HADIR",
    }
    animated_loket_cards = set()
    for r in rows:
        staff = [
            x
            for x in data["attendance"]
            if x["counter_id"] == r["id"]
            and x["in_shift"]
            and x["assignment_status"] == "TERJADWAL"
        ]
        if r["daily_number"] is not None:
            substatus, pending = loket_substatus(r, data["day"])
            active = f'{num(r)} · {label(r["category"])} · {label(r["status"])} · {substatus}'
            # TTS proses atau pendaftaran tetap bergerak; setelah audio
            # DIPUTAR, hanya indikator MENUNGGU HADIR yang scanning.
            # Tidak mengklaim speaker sedang PLAYING.
            if r.get("service_date") == data["day"] and (
                (
                    r["status"] == "DIPANGGIL"
                    and (pending or substatus.startswith("✓ Audio selesai"))
                )
                or r["status"] == "DILAYANI"
            ):
                animated_loket_cards.add(len(cards))
        else:
            event = results.get(r["id"])
            result_label = (
                result_labels.get(event.get("result_kind")) if event else None
            )
            if result_label and event.get("daily_number") is not None:
                # HASIL hanya marker presentasi; tidak menulis status antrean.
                active = (
                    f'{int(event["daily_number"]):03d} · '
                    f'{label(event["category"])} · HASIL · {result_label}'
                )
            else:
                active = "Belum ada pasien aktif"
        notes = loket_live_activity(r, data.get("now"), data["day"])
        # Metadata khusus renderer: jangan klaim SIAP jika petugas hanya
        # terjadwal tetapi belum AKTIF atau fasilitas sedang nonaktif.
        duty_ready = bool(
            r["is_active"]
            and any(
                x.get("role") == "LOKET"
                and x.get("state") == "AKTIF"
                and x.get("in_shift")
                and x.get("assignment_status") == "TERJADWAL"
                for x in staff
            )
        )
        notes.append("Kesiapan: SIAP" if duty_ready else "Kesiapan: BELUM SIAP")
        notes.append("Fasilitas " + ("aktif" if r["is_active"] else "nonaktif"))
        if r.get("service_date") and r["service_date"] != data["day"]:
            notes.append("KLAIM TANGGAL LAMA " + date_label(r["service_date"]))
        notes.extend(
            [duty_line(x) for x in staff]
            or ["Tidak ada penugasan pada shift berlangsung."]
        )
        cards.append((r["name"], [active, *notes]))
    detail_choices = [(("loket_detail", r["id"]), "Rincian " + r["name"]) for r in rows]
    return Page(
        "MONITORING SELURUH LOKET",
        cards=cards,
        choices=choices + detail_choices + [BACK],
        metrics={**counts, "Ditangguhkan": suspended},
        empty=not rows,
        # Tetap tata letak original: ringkasan, estimasi, dua Loket.
        card_bands=[(0,), (1,)] + ([tuple(range(2, len(cards)))] if rows else []),
        card_metrics={
            0: [
                ("REGULER", counts["REGULER"], "class:number"),
                ("PRIORITAS", counts["PRIORITAS"], "class:warning"),
                ("Ditangguhkan", suspended, "class:muted"),
            ]
        },
        pagination=info,
        card_kinds={1: "queue", **{i: "status" for i in range(2, len(cards))}},
        # Renderer workspace tetap memakai voice_cards untuk animasi,
        # tanpa mengganti listener real-time 001C.
        voice_cards=animated_loket_cards,
        breadcrumb="Admin / Monitoring Pelayanan",
    )


def poli_page(data, index):
    rows, info, choices, actual = page_slice(data["clinics"], index, 1)
    cards = [
        (
            "ANTREAN POLI · " + date_label(data["day"]),
            ["Antrean hari ini; kapasitas dihitung per sesi berjalan."],
        )
    ]
    metrics = {"Menunggu Poli": sum(r["waiting"] for r in data["clinics"])}
    card_metrics = {}
    for r in rows:
        doctors = [
            x
            for x in data["attendance"]
            if x["role"] == "DOKTER" and x["clinic_id"] == r["id"] and x["on_duty"]
        ]
        ready = sum(x["state"] == "SIAP" for x in doctors)
        busy = {
            z["id"]
            for z in data["rooms"]
            if z["status"] is not None or z.get("exam_active")
        }
        free_ready = sum(
            x["state"] == "SIAP" and x["room_id"] not in busy for x in doctors
        )
        card_metrics[len(cards)] = [
            (k, r[f], tone)
            for k, f, tone in [
                ("Menunggu", "waiting", "class:number"),
                ("Dipanggil", "called", "class:number"),
                ("Dilayani", "serving", "class:success"),
                ("Ditangguhkan", "suspended", "class:muted"),
            ]
        ]
        # Delta scoped to this clinic; page changes reset motion.
        metrics.update(
            {
                k: r[f]
                for k, f in [
                    ("Menunggu", "waiting"),
                    ("Dipanggil", "called"),
                    ("Dilayani", "serving"),
                    ("Ditangguhkan", "suspended"),
                ]
            }
        )
        cards.append(
            (
                r["name"],
                [
                    f"Dokter siap: {ready}",
                    f"Siap & ruang tanpa klaim/pemeriksaan: {free_ready}",
                    "Fasilitas " + ("aktif" if r["is_active"] else "nonaktif"),
                ],
            )
        )
        sessions = [s for s in data["sessions"] if s["clinic_id"] == r["id"]]
        cards.append(
            (
                "KAPASITAS PER SESI",
                [
                    f"{s['shift']} {time_label(s['start_time'])}–{time_label(s['end_time'])}: "
                    + (
                        f"estimasi {s['slots']} slot"
                        if s["slots"] is not None
                        else "tidak dihitung (sesi tidak berjalan/aktif)"
                    )
                    for s in sessions
                ]
                or ["Belum ada sesi hari ini."],
            )
        )
        choices.insert(0, (("rooms", r["id"]), "Rincian ruang dan petugas Poli"))
    return Page(
        "MONITORING POLI & KAPASITAS",
        cards=cards,
        choices=choices + [BACK],
        metrics=metrics,
        empty=not rows,
        card_metrics=card_metrics,
        pagination=info,
        card_bands=[(0, 1), (2,)] if rows else [],
        breadcrumb="Admin / Monitoring Pelayanan",
    )


def room_page(data, clinic_id, index):
    clinic = next((r for r in data["clinics"] if r["id"] == clinic_id), None)
    if not clinic:
        return Page(
            "RINCIAN POLI", choices=[BACK], notice="Poli tidak tersedia.", error=True
        )
    rooms, info, choices, _ = page_slice(
        [r for r in data["rooms"] if r["clinic_id"] == clinic_id], index
    )
    staff = [
        r
        for r in data["attendance"]
        if r["role"] == "POLI"
        and r["clinic_id"] == clinic_id
        and r["in_shift"]
        and r["assignment_status"] == "TERJADWAL"
    ]
    cards = [
        (
            clinic["name"],
            (
                [duty_line(r) for r in staff]
                or ["Tidak ada petugas Poli terjadwal dalam shift."]
            ),
        )
    ]
    for r in rooms:
        doctors = [
            d
            for d in data["attendance"]
            if d["room_id"] == r["id"]
            and d["in_shift"]
            and d["assignment_status"] == "TERJADWAL"
        ]
        claim = (
            f'{num(r)} · {label(r["status"])}'
            if r["status"]
            else "Tidak ada klaim ruang"
        )
        if r["service_date"] and r["service_date"] != data["day"]:
            claim += " · TANGGAL LAMA " + date_label(r["service_date"])
        cards.append(
            (
                r["name"],
                [
                    "Klaim: " + claim,
                    "Pemeriksaan aktif: "
                    + (
                        f"{r['exam_number']:03d} · {date_label(r['exam_date'])}"
                        if r.get("exam_number") is not None
                        else "Ya" if r.get("exam_active") else "Tidak"
                    ),
                    "Ruang " + ("aktif" if r["is_active"] else "nonaktif"),
                ]
                + (
                    [duty_line(d) for d in doctors]
                    or ["Tidak ada dokter terjadwal dalam shift."]
                ),
            )
        )
    return Page(
        "RUANG & PETUGAS POLI",
        cards=cards,
        choices=choices + [BACK],
        empty=not rooms,
        pagination=info,
        card_kinds={i: "info" for i in range(1, len(cards))},
        card_bands=[(0,)] + ([tuple(range(1, len(cards)))] if rooms else []),
        breadcrumb="Admin / Monitoring Poli",
    )


def attendance_page(data, index, role="Semua"):
    all_rows = [r for r in data["attendance"] if role == "Semua" or r["role"] == role]
    scheduled = [r for r in all_rows if r["assignment_status"] == "TERJADWAL"]
    rows, info, choices, _ = page_slice(all_rows, index)
    checked = sum(
        r["check_in"] is not None and r["check_out"] is None for r in scheduled
    )
    outs = sum(r["check_out"] is not None for r in scheduled)
    pending = sum(r["check_in"] is None for r in scheduled)
    cards = [
        (
            "KEHADIRAN · " + date_label(data["day"]),
            [
                f"Filter: {role}",
                "Ringkasan hanya penugasan TERJADWAL hari ini; bukan kesiapan.",
            ],
        )
    ]
    counts = assignment_counts(dict(attendance=all_rows))
    progress = [
        f"{r}: {dashboards.progress(a,s)}"
        for r, (a, s, _) in counts.items()
        if role in ("Semua", r)
    ]
    progress.append("Check-in aktif / penugasan dalam shift")
    doctors = [r for r in all_rows if r["role"] == "DOKTER" and r["on_duty"]]
    if role in ("Semua", "DOKTER"):
        progress.extend(
            [
                f'Dokter {label(s).lower()}: {sum(r["state"]==s for r in doctors)}'
                for s in ("SIAP", "BELUM_SIAP", "ISTIRAHAT")
            ]
        )
    cards.append(("KEHADIRAN DALAM SHIFT", progress))
    for r in rows:
        cards.append(
            (
                r["staff"],
                [
                    f"Role: {r['role']}",
                    f"Lokasi: {r['location']}",
                    f"Shift: {r['shift']} ({time_label(r['start_time'])}–{time_label(r['end_time'])})",
                    f"Status: {label(r['state'])}",
                    f"Jadwal: {label(r['assignment_status'])}",
                    f"Check-in: {stamp(r['check_in'])}",
                    f"Check-out: {stamp(r['check_out'])}",
                    f"Kesiapan tercatat: {label(r['availability'])}",
                ],
            )
        )
    return Page(
        "KEHADIRAN & KESIAPAN PETUGAS",
        cards=cards,
        choices=choices + [("filter", "Filter role"), BACK],
        metrics={
            "Check-in terbuka": checked,
            "Belum check-in": pending,
            "Check-out": outs,
        },
        empty=not rows,
        pagination=info,
        card_metrics={
            0: [
                ("Check-in terbuka", checked, "class:success"),
                ("Belum check-in", pending, "class:warning"),
                ("Check-out", outs, "class:muted"),
            ]
        },
        card_kinds={i: "info" for i in range(1, len(cards))},
        card_bands=[(0, 1)] + ([tuple(range(2, len(cards)))] if rows else []),
    )


def history_line(kind, r):
    if kind == "attendance":
        return f"{r['staff']} · {r['role']} · {r['shift']} · {stamp(r['check_in'])}"
    time = stamp(r["at"]).replace(" WIB", "")
    if kind == "activity":
        return f"{time} · {label(r['action'])} · {r['staff']}"
    status = r.get("state", r.get("result", r.get("call_type")))
    return (
        f"{time} · {num(r)} · {label(status)} · {r.get('location',r.get('stage','—'))}"
    )


# (field, heading, preferred width, minimum, optional on narrow terminals)
HISTORY_COLUMNS = {
    "attendance": [
        ("staff", "Nama petugas", 23, 13, False),
        ("role", "Role", 8, 6, False),
        ("shift", "Shift", 18, 9, True),
        ("check_in", "Check-in", 12, 8, False),
    ],
    "calls": [
        ("at", "Waktu", 8, 8, False),
        ("daily_number", "Tiket", 7, 5, False),
        ("call_type", "Jenis", 10, 5, False),
        ("location", "Lokasi", 23, 10, False),
    ],
    "service": [
        ("at", "Waktu", 8, 8, False),
        ("daily_number", "Tiket", 7, 5, False),
        ("result", "Hasil", 16, 9, False),
        ("location", "Lokasi", 23, 10, False),
    ],
    "tts": [
        ("at", "Waktu", 8, 8, False),
        ("daily_number", "Tiket", 7, 5, False),
        ("state", "Status", 15, 9, False),
        ("stage", "Tahap", 8, 5, False),
    ],
    "activity": [
        ("at", "Waktu", 8, 8, False),
        ("action", "Aksi", 32, 12, False),
        ("staff", "Petugas", 28, 12, False),
    ],
}


def history_cells(kind, row):
    return {
        key: (
            stamp(row.get(key)).replace(" WIB", "")
            if key in ("at", "check_in")
            else num(row) if key == "daily_number" else label(row.get(key))
        )
        for key, _, _, _, _ in HISTORY_COLUMNS[kind]
    }


def history_details(kind, r):
    fields = {
        "at": "Waktu",
        "daily_number": "Nomor tiket",
        "service_date": "Tanggal tiket",
        "category": "Kategori",
        "stage": "Tahap",
        "location": "Lokasi",
        "staff": "Petugas",
        "call_type": "Jenis panggilan",
        "cycle_number": "Kesempatan",
        "attempt_number": "Percobaan",
        "state": "Status TTS",
        "claimed_at": "Mulai diproses",
        "finished_at": "Selesai",
        "has_failure_note": "Catatan kegagalan ada",
        "result": "Hasil pendaftaran",
        "clinic": "Poli",
        "visit_status": "Status kunjungan",
        "action": "Aksi",
        "entity_name": "Entitas",
        "work_date": "Tanggal tugas",
        "role": "Role",
        "assignment_status": "Status penugasan",
        "shift": "Shift",
        "start_time": "Jam mulai",
        "end_time": "Jam selesai",
        "check_in": "Check-in",
        "check_out": "Check-out",
        "availability": "Kesiapan tercatat",
    }
    details = []
    for key, name in fields.items():
        if key not in r:
            continue
        v = r[key]
        text = (
            stamp(v)
            if key in ("at", "claimed_at", "finished_at", "check_in", "check_out")
            else (
                date_label(v)
                if key in ("service_date", "work_date")
                else (
                    time_label(v)
                    if key in ("start_time", "end_time")
                    else (
                        num(r)
                        if key == "daily_number"
                        else (
                            ("Ya" if v else "Tidak")
                            if key == "has_failure_note"
                            else label(v)
                        )
                    )
                )
            )
        )
        details.append(f"{name}: {text}")
    if kind == "tts":
        details.append("DIPROSES tidak membedakan sintesis dan pemutaran.")
    return details


def loket_duration_since(now, started_at):
    """Durasi berdasar timestamp DB; jangan mengarang waktu aksi UI."""
    if started_at is None:
        return "—"
    seconds = int((now - started_at).total_seconds())
    if seconds < 0:
        return "—"
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def loket_detail_page(data):
    """Halaman detail read-only; aktivitas dari event DB, bukan status keyboard."""
    counter, day, now = data["counter"], data["day"], data["now"]
    daily_number = num(counter)
    status = counter.get("status")
    old = counter.get("service_date") not in (None, day)
    overview = [
        "Fasilitas: " + ("Aktif" if counter["is_active"] else "Nonaktif"),
        "Kode: " + label(counter.get("code")),
        "Tanggal monitoring: " + date_label(day),
    ]
    if status is None:
        current = ["Belum ada nomor aktif pada Loket ini."]
    else:
        current = [
            f'Nomor: {daily_number} · {label(counter.get("category"))}',
            "Tahap database: " + label(status),
        ]
        if old:
            current.append(
                "KLAIM TANGGAL LAMA · " + date_label(counter["service_date"])
            )
            current.append("Durasi tahap tidak dihitung untuk klaim tanggal lama.")
        else:
            current.append(loket_substatus(counter, day)[0])
        if not old and status == "DILAYANI":
            started_at = counter.get("registration_started_at")
            current.extend(
                [
                    "Pendaftaran dimulai: " + stamp(started_at),
                    "Durasi sejak pendaftaran dimulai: "
                    + loket_duration_since(now, started_at),
                ]
            )
            current.append("Durasi tidak membuktikan formulir sedang diketik.")
        elif not old and status == "DIPANGGIL":
            started_at = counter.get("last_called_at")
            current.extend(
                [
                    "Panggilan terakhir: " + stamp(started_at),
                    "Durasi sejak panggilan: " + loket_duration_since(now, started_at),
                ]
            )
    events = data["events"]
    activity = []
    for event in events:
        detail = label(event.get("detail"))
        action = label(event["event_type"])
        if detail != "—":
            action += " · " + detail
        actor = event.get("staff")
        activity.append(
            f'{stamp(event["at"])} · {num(event)} · {action}'
            + (" · " + actor if actor else "")
        )
    if not activity:
        activity = ["Belum ada panggilan atau pendaftaran tercatat hari ini."]
    activity.append("Hanya event DB; tidak merekam klik atau ketikan petugas.")
    return Page(
        "RINCIAN AKTIVITAS " + counter["name"].upper(),
        cards=[
            ("STATUS FASILITAS", overview),
            ("NOMOR AKTIF", current),
            ("5 AKTIVITAS TERCATAT TERAKHIR", activity),
        ],
        choices=[("refresh", "Muat ulang rincian"), BACK],
        card_bands=[(0, 1), (2,)],
        card_kinds={0: "info", 1: "info", 2: "info"},
        breadcrumb="Admin / Monitoring Pelayanan / Rincian Loket",
    )


class MonitoringController:
    def __init__(self, controller):
        self.ctrl = controller

    async def choose(self):
        import asyncio

        while True:

            def load():
                return self.ctrl.context_page(
                    "monitor", "MONITORING PELAYANAN", MONITOR_CHOICES
                )

            a = await self.ctrl.view.menu(await asyncio.to_thread(load), load=load)
            if a in (None, "back"):
                return
            await self.live(a)

    async def live(self, kind, clinic_id=None):
        import asyncio
        from .admin_controller import ERRORS, error_message

        index = 0
        role = "Semua"
        while True:

            def load():
                try:
                    d = self.ctrl.service.monitoring_snapshot(
                        self.ctrl.session, "poli" if kind == "rooms" else kind
                    )
                    p = (
                        loket_page(d, index)
                        if kind == "loket"
                        else (
                            poli_page(d, index)
                            if kind == "poli"
                            else (
                                room_page(d, clinic_id, index)
                                if kind == "rooms"
                                else attendance_page(d, index, role)
                            )
                        )
                    )
                    return p
                except ERRORS as exc:
                    return Page(
                        "MONITORING TIDAK TERSEDIA",
                        notice=error_message(exc),
                        error=True,
                        choices=[BACK],
                    )

            a = await self.ctrl.view.menu(await asyncio.to_thread(load), load=load)
            if a in (None, "back"):
                return
            if isinstance(a, tuple) and a[0] == "page":
                index = a[1]
            elif isinstance(a, tuple) and a[0] == "rooms":
                await self.live("rooms", a[1])
            elif kind == "loket" and isinstance(a, tuple) and a[0] == "loket_detail":
                await self.loket_detail(a[1])
            elif a == "filter":
                result = await self.ctrl.view.form(
                    "FILTER KEHADIRAN",
                    [Field("role", "Role", role, [(r, r) for r in ("Semua", *ROLES)])],
                )
                if result is not None:
                    role = result["role"]
                    index = 0

    async def loket_detail(self, counter_id):
        """Submenu rincian Loket: refresh hanya membaca snapshot baru."""
        import asyncio
        from ..services import admin_monitor_detail_service as detail_service
        from ..utils.permissions import AccessDenied
        from .admin_controller import ERRORS, error_message

        def load():
            try:
                return loket_detail_page(
                    detail_service.snapshot(self.ctrl.session, counter_id)
                )
            except AccessDenied:
                return Page(
                    "AKSES DITOLAK",
                    notice="Rincian Loket khusus Admin.",
                    error=True,
                    choices=[BACK],
                )
            except ERRORS as exc:
                return Page(
                    "RINCIAN LOKET TIDAK TERSEDIA",
                    notice=error_message(exc),
                    error=True,
                    choices=[BACK],
                )

        while True:
            action = await self.ctrl.view.menu(await asyncio.to_thread(load), load=load)
            if action in (None, "back"):
                return
            # Pilihan 'refresh' memuat snapshot baru pada iterasi berikutnya.

    async def histories(self):
        import asyncio

        while True:
            kind = await self.ctrl.view.menu(
                await asyncio.to_thread(
                    self.ctrl.context_page,
                    "history",
                    "RIWAYAT & AKTIVITAS SISTEM",
                    [*HISTORY_LABELS.items(), BACK],
                )
            )
            if kind in (None, "back"):
                return
            await self.history(kind)

    async def history(self, kind):
        from .admin_controller import ERRORS, error_message

        data = await self.ctrl.call("contextual_history", kind)
        index = 0
        size = 6
        while True:

            def make_page(start, stop, per_page):
                rows = data["rows"][start:stop]
                total = len(data["rows"])
                choices = []
                if start:
                    choices.append(
                        (("page", start // per_page - 1), "Halaman sebelumnya")
                    )
                if stop < total:
                    choices.append(
                        (("page", start // per_page + 1), "Halaman berikutnya")
                    )
                info = f"Halaman {start//per_page+1}/{max(1,(total+per_page-1)//per_page)} · {total} data"
                note = (
                    "Daftar maks. 100; statistik seluruh tanggal."
                    if not data["truncated"]
                    else "Daftar dibatasi 100; statistik seluruh tanggal."
                )
                opts = (
                    [(i, history_line(kind, r)) for i, r in enumerate(rows)]
                    + choices
                    + [
                        ("date", "Pilih tanggal (WIB)"),
                        ("refresh", "Muat ulang riwayat"),
                        BACK,
                    ]
                )
                return Page(
                    HISTORY_LABELS[kind].upper(),
                    cards=[
                        (
                            "RIWAYAT · " + date_label(data["day"]),
                            [
                                info,
                                note,
                                *dashboards.history_lines(kind, data["counts"]),
                            ],
                        )
                    ],
                    card_metrics={0: dashboards.history_metrics(kind, data["counts"])},
                    choices=opts,
                    empty=not rows,
                    breadcrumb="Admin / Riwayat & Aktivitas",
                    table_columns=HISTORY_COLUMNS[kind],
                    table_rows={
                        i: (start + i + 1, history_cells(kind, r))
                        for i, r in enumerate(rows)
                    },
                    compact=True,
                )

            old_size = size
            if hasattr(self.ctrl.view, "table_capacity"):
                size = self.ctrl.view.table_capacity(
                    lambda start, stop, cap: make_page(start, stop, cap),
                    len(data["rows"]),
                )
            if size != old_size:
                index = index * old_size // size
            rows, _, _, index = page_slice(data["rows"], index, size)
            show = getattr(self.ctrl.view, "table_menu", self.ctrl.view.menu)
            a = await show(make_page(index * size, index * size + len(rows), size))
            if a in (None, "back"):
                return
            if isinstance(a, tuple) and a[0] == "page":
                index = a[1]
            elif a == "refresh":
                data = await self.ctrl.call("contextual_history", kind, data["day"])
            elif a == "date":
                result = await self.ctrl.view.form(
                    "PILIH TANGGAL",
                    [Field("date", "Tanggal (YYYY-MM-DD)", str(data["day"]))],
                )
                if result is not None:
                    try:
                        data = await self.ctrl.call(
                            "contextual_history", kind, result["date"]
                        )
                        index = 0
                    except ERRORS as exc:
                        await self.ctrl.message(
                            "TANGGAL TIDAK VALID", error_message(exc), error=True
                        )
            else:
                await self.ctrl.view.menu(
                    Page(
                        "RINCIAN RIWAYAT",
                        cards=[("INFORMASI", history_details(kind, rows[a]))],
                        choices=[BACK],
                        breadcrumb="Admin / Riwayat & Aktivitas",
                    )
                )