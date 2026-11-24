# SIRASA — Tahap 00 (audit statis) + Tahap 01A (fondasi kebutuhan)

**Task:** SCHEDULE-DEMAND-001A  
**Acuan:** `Rafli-Jayy/SIRASA`, branch `main`, HEAD yang dibaca `abbb8d81721f1a545a4332475ed56c548914d6e0` (24 Nov 2026).  
**Status:** **PATCH DIBUAT**; belum dipasang pada source laptop, belum diuji di PostgreSQL/Windows aktual, belum di-merge.  
**Batas:** hanya file baru; tidak ada skema berubah, tidak ada data dibaca/ditulis saat test Python, tidak ada modifikasi source yang sudah ada.

## Tahap 00 — audit source aktual

| Area | As-Is yang ditemukan | Risiko/gap menuju konsep ACC |
|---|---|---|
| `app/services/auto_schedule_service.py:propose()` | `for day` → `for shift` → `for loc`; kebutuhan mengikuti semua lokasi/shift aktif, kecuali dipersempit parameter | Generator tidak tahu fasilitas mana yang *memang* dibuka |
| `sql/schema_current.sql:weekly_schedules` | Memiliki `user_id`, `weekday`, `shift_id`, dan ID lokasi | Ini pola **nama petugas**, BUKAN kebutuhan operasional tanpa nama |
| `sql/schema_current.sql:duty_assignments` | Jadwal per petugas/tanggal/shift/lokasi; status `TERJADWAL`, `DIGANTIKAN`, `DIBATALKAN` | Tepat untuk output generator, bukan untuk menyimpan kebutuhan |
| `app/ui/admin_controller.py:run()` | `ScheduleController(self).auto()` dipanggil saat masuk ADMIN | Jalur tersebut dapat menulis penugasan tanpa preview dari pengguna saat login |
| `app/repositories/auto_schedule_repo.py:snapshot()` | Mengambil users, shifts, locations, daily dan weekly; tidak ada tabel kebutuhan | Belum ada sumber kebutuhan independen |
| `app/services/schedule_service.py:make_plan()` | Jadwal mingguan lama dapat menghasilkan penugasan dan sesi | Dua metode generate perlu disatukan pada Tahap 03 |
| `app/repositories/poli_repo.py` | Antrean per shift diikat ke sesi Dokter | Risiko kesinambungan Poli saat shift; Tahap 06, bukan patch ini |
| `app/services/loket_service.py` | Validasi tindakan tergantung `in_shift` | Aturan finishing pekerjaan aktif perlu desain Tahap 05 |

**Batas audit:** hanya source GitHub dan referensi `sql/schema_current.sql`. Struktur database yang terpasang di laptop **belum diperiksa**. File `00_KONTEKS_SIRASA.md` tidak tersedia di lampiran sesi saat ini. Gunakan instruksi V3.1 dan keputusan terbaru ketua.

### Audit skema lokal tanpa modifikasi

Jalankan `sql/diagnostics/inspect_schedule_schema_readonly.sql` pada database lokal melalui Query Tool di pgAdmin. Simpan hasil metadata (nama/tipe kolom, constraints, indeks, trigger; **jangan** kirim data pasien atau password). SQL hanya `SELECT`. Dari metadata itu baru dapat dinilai apakah perlu migrasi untuk pola operasional independen, ketidaktersediaan, atau perubahan shift. **Jangan menjalankan schema_current.sql pada DB berisi data.**

## Tahap 01A — apa yang *benar-benar* diimplementasikan

`app/services/operational_demand_service.py` adalah **mesin domain murni** untuk menyusun **kebutuhan pelayanan**, BUKAN penugasan petugas:

- `WeeklyDemand`: hari ISO, role, shift, lokasi, jumlah orang, periode berlaku, aktif/tidak.
- `build_demand_preview`: mengembangkan pola menjadi kebutuhan per tanggal, maksimal 31 hari, tanpa query DB.
- Validasi: hanya LOKET/POLI/DOKTER; Loket dan ruang Dokter 1 petugas per shift; Poli hingga 3; ID positif; tanggal valid; pola slot duplikat ditolak.
- `inspect_coverage`: membandingkan kebutuhan dengan penugasan aktif yang diberikan pemanggil sebagai data read-only. **Bukan** validasi keseluruhan ketersediaan/bentrok/status dokter.
- `tools/preview_operational_demand.py` + contoh JSON memperlihatkan keluaran terminal tanpa menghubungkan ke PostgreSQL. **Contoh JSON bukan penyimpanan jadwal produksi** dan ID di sana fiktif.

Pemisahan layer untuk kelanjutan: `AdminWorkspace/UI` (Tahap 03) → `operational_demand_service.py` → **repository kebutuhan** (perlu desain + izin DB pada Tahap 01B) → PostgreSQL. Pada 01A service belum terhubung ke UI/admin dan belum menulis jadwal.

## Yang tidak dibuat di patch ini

Tidak menambah fitur Check-in/Check-out, serah-terima Loket/Poli/Dokter, ketersediaan petugas, algoritme pembagi nama petugas, pilihan UI baru, migration SQL, API, trigger, suara, atau Mode Simulasi Waktu. Flow Loket AUTO-006 dan status tiket tidak disentuh. Generator lama masih sama; **hindari menggunakan generator lama untuk membuktikan model kebutuhan baru.**

## Urutan berikutnya

1. **Tahap 01B** — usulan skema penyimpanan pola kebutuhan operasional independen, audit DB nyata, draft migrasi aman + rollback, **minta ACC khusus DB sebelum coding migrasi**.
2. **Tahap 02** — pengaturan ketersediaan universal per tanggal/shift atau waktu sesuai kontrak final.
3. **Tahap 03** — sambungkan kebutuhan + ketersediaan ke generator ADMIN dan UI, preview, perbaikan slot kosong, konfirmasi, hentikan auto-generate login melalui patch teruji.
4. **Tahap 04–07** — perubahan jadwal, kesinambungan Loket/Poli, integrasi Dokter.
5. **Tahap 08** — rebase Mode Simulasi Waktu kandidat lama ke source hasil integrasi; jangan instal ZIP lama sekarang.

## Tes dan batasan

- Unit test dapat dijalankan dengan `python -m unittest discover -s tests -p "test_operational_demand_001.py" -v` dari root proyek.
- Uji contoh offline dengan `python -m tools.preview_operational_demand --input examples/operational_demand_demo.json`.
- **Tidak diuji**: database PostgreSQL lokal, skema aktual, navigasi CLI Windows, antarterminal, voice, dan instalasi patch pada source pengguna.
- Rollback patch 01A cukup menghapus **berkas baru dari patch ini**, setelah memastikan tidak dipakai perubahan lain. **Jangan hapus atau reset tabel.**

