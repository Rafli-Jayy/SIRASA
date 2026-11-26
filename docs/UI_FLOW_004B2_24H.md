# UI-FLOW-004B2 — Dasar interval 24 jam dan preflight operasional

Status: patch fondasi **belum terintegrasi ke aplikasi**. Persetujuan terbaru: rentang jam bebas 24 jam, lintas tengah malam, edit master shift. Tidak ada perubahan UI, database, atau perilaku scheduler aktif. Baseline lokal 004B1 (berkas patch kumulatif), bukan verifikasi source Windows.

## Kontrak keputusan terbaru

- Menggantikan batas 07:00–21:30 dan larangan lintas tengah malam pada kontrak UI V1 untuk target implementasi. Contoh 22:00–06:00 (+1). Tanggal tugas adalah tanggal mulai shift; rentang `[mulai, selesai)` memakai WIB. Mulai = selesai masih ditolak sesuai preview sebelumnya (tidak berarti shift 24 jam penuh).
- Batas perubahan normal 3 jam sebelum mulai; gunakan jam mulai paling awal lama/baru. Satu shift per tanggal awal tugas default; tambahan memerlukan persetujuan dan validasi. Jeda 30 menit dipakai terhadap interval berurutan, termasuk lintas hari dan Minggu–Senin, sebagai asumsi desain untuk mencegah bentrok. Aturan durasi maksimum petugas dan istirahat lintas hari tambahan belum diputuskan; modul bukan otorisasi penugasan.
- Edit master tidak boleh mengubah jadwal yang sudah tersimpan atau sesi yang berlangsung. Usulan implementasi: versi master baru yang dapat dipilih generator, dengan master lama tetap tersedia bagi relasi historis; jangan langsung mengubah jam/menonaktifkan master yang direferensikan. Kebijakan rutin lama harus direvisi secara konsisten saat beralih versi, dengan konfirmasi dampak. ID/index shift harian lama tetap.
- Tanggal awal tugas dan tanggal tiket bukan hal yang sama secara otomatis. Keputusan nomor antrean untuk tiket baru sesudah tengah malam, penanganan antrean yang belum selesai, dan kapan rollover dilakukan **belum disahkan detailnya**. Nomor tiket yang sudah diterbitkan harus tetap sama; tidak boleh reset/menghapus antrean aktif. Jangan menerapkan lintas malam pada sistem hidup sebelum kontrak ini dan semua pembaca diselesaikan.

## File baru

- `app/services/operational_shift_window.py`: tipe interval waktu lokal, durasi, keanggotaan waktu, validasi gap lintas hari, batas 3 jam, satu shift default, dan pola mingguan berulang.
- `tests/test_operational_shift_window_004b2.py`: 31 tes murni Python.
- `sql/diagnostics/verify_operational_shift_004b2.sql`: inventaris constraint, trigger, fungsi dan jumlah referensi master. Read-only; perlu tabel 01G2A/002A terpasang untuk SELECT terakhir. Tidak mengeluarkan data pasien atau kredensial. Belum dijalankan ke PostgreSQL.
- Dokumen ini.

## Pemasangan opsional (tidak menambah fungsi UI)

Backup source dan ekstrak ke root SIRASA, jangan menimpa file dengan nama sama bila sudah ada perubahan lokal. Tidak perlu git apply. Jalankan `python -m pytest -q tests/test_operational_shift_window_004b2.py`. Opsional, buka SQL diagnostics di pgAdmin pada sirasa_db dan jalankan seluruh file untuk memeriksa schema saat ini. Tidak menjalankan migrasi/reset. Jika ada error transaksi, jalankan ROLLBACK; tidak ada penulisan.

## Audit dan penghalang integrasi

Dump `SIRASA_SCHEMA_AKTUAL.sql`: `shifts_check` menolak start>=end; `issue_counter_ticket` memerlukan `da.work_date=v_today`, memakai jam master dan sequence tanggal kalender; `available_clinic_slots` menyusun start/end dari tanggal sesi dan jam master tanpa offset hari. Migrasi 01G2A `ck_daily_shift_hours`, `ex_daily_shift_open_gap`, `check_daily_shift_01g2a` mengunci rentang dan snapshot; 002A membatasi jam rutin dan menggunakan range pada hari acuan. Generator lokal `routine_allocation_service` membentuk interval dari tanggal yang sama; `routine_schedule_service` memakai ShiftWindow lama. Audit GitHub sebelumnya menunjukkan pembaca jam master di Loket, Poli, checkout, monitoring dan penggantian staf; source lokal lengkap modul operasional belum tersedia. Perlu audit source dan schema aktual termasuk rollover dan lock sebelum perubahan database.

Urutan integrasi: (1) satukan pembaca interval harian (fallback master lama untuk legacy), (2) migrasi snapshot/versi dan exclusion range waktu aktual, (3) integrasi pembaca Loket/Poli/checkout/monitoring serta antrean/rollover berdasarkan kontrak tanggal yang disetujui, (4) transaksi perubahan master/jam harian dengan audit, (5) UI sesuai CLI-VISUAL-002 yang sudah disetujui, (6) tes PostgreSQL lintas hari dan terminal nyata. Jangan mengaktifkan tombol sebelum service operasional aman.

## Pengujian

Workspace lokal `/mnt/data/work_shift004b1`: 31 tes baru lulus; seluruh suite tersedia 659 passed, 1 skipped (renderer). Bukan uji PostgreSQL, Windows, atau fitur lintas malam terintegrasi. Tidak ada DDL/DB write. `00_KONTEKS_SIRASA.md` tidak ditemukan. Dibaca kontrak UI V1, standar UI V3.1, bagian DOCX relevan, source lokal, dump dan migrasi.

Untuk presentasi dengan jadwal yang sudah berjalan, tidak perlu memasang patch ini. Master dan jadwal aktif tetap sebagaimana sebelumnya.
