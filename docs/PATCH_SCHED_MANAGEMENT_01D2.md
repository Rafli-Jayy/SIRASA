# SIRASA — SCHED-MANAGEMENT-01D2

Baseline source GitHub: 472bfd42ce0b0d127dc0ae55f1959df1404fcb60, plus patch lokal 01D1 (99 tes lokal lulus). PostgreSQL schema sirasa 28 tabel. Tidak ada migrasi SQL. Jangan gunakan untuk pelayanan nyata: publikasi masih terbatas Loket/Poli, bukan periode operasional lengkap.

## Instalasi
Ekstrak ZIP dan salin file sesuai struktur root SIRASA. Seluruh file baru kecuali `app/ui/admin_controller.py` yang diubah menggunakan diff kecil untuk mempertahankan kode lama. Jalankan dari root:

```powershell
git apply --check patches/SCHED_01D2_admin_controller.patch
git apply patches/SCHED_01D2_admin_controller.patch
git diff -- app/ui/admin_controller.py
python -m pytest -q tests/test_scheduling_rules_01a.py tests/test_scheduling_inputs_01b.py tests/test_scheduling_generator_01c.py tests/test_scheduling_publication_01d1.py tests/test_scheduling_management_01d2.py
```

Jika `--check` gagal, jangan paksa apply atau reset. Kirim output dan file `app/ui/admin_controller.py` aktual. Jangan jalankan apply kedua kali bila sudah berhasil. Patch tidak mengandung file .env, backup database, cache, voice, atau akun.

## Tes Windows dan PostgreSQL (belum dijalankan oleh pembuat patch)
1. `python -m app.launcher`, login ADMIN. Pilih 04 Jadwal & Penugasan. Pastikan Esc/Kembali tidak menulis data. Master Shift menampilkan tiga master bila data sama dengan backup; Pagi 07:00–12:00 valid, Layanan Harian 00:00–23:59 tidak valid. Tidak perlu membuat master jika Pagi sudah ada.
2. Kebutuhan Operasional > Pindah pola mendatang ke shift lain > Layanan Harian > Pagi. Tinjau semua pola melalui halaman rincian. Bila masih lima pola Loket 1 mulai 30 November 2026, H-8 terpenuhi, dan tidak ada penugasan/override pada rentang shift, konfirmasi. Ini menonaktifkan lima pola lama dan membuat lima baru; tidak menghapus data. Bila periode sudah berlaku atau tenggat lewat, operasi ditolak; jangan manipulasi tanggal/waktu. Data master dan akun tetap.
3. Preview & Publikasi Terbatas > 2026-11-30. Harapan jika kondisi DB dan waktu sama: 5 slot USULAN, bukan TERBLOKIR; tiap slot memiliki 1 usulan. Periksa rincian halaman, lalu Kembali untuk uji pembatalan. Bisa ulang CLI preview 01D1.
4. Untuk uji tulis pengembangan secara eksplisit (bukan pelayanan), ulang preview lalu pilih Lanjut ke konfirmasi dan Ya, lanjutkan. Harapan: lima penugasan disimpan, audit tercatat. Preview ulang menunjukkan TERPENUHI_EXISTING, tidak menggandakan penugasan. Jangan lanjut jika hasil berbeda.
5. Jalankan unit test kembali. Jangan menguji dengan reset/seed otomatis. Cek bahwa menu Admin lain dan flow Loket tidak berubah. Uji tampilan terminal sempit, Esc, dan konfirmasi. Full suite repository belum diuji; tes rollback lama yang sengaja mengharuskan menu jadwal hilang mungkin memerlukan peninjauan.

## Batasan
- Master shift hanya tambah dan daftar, tidak ubah/hapus. Master lama tetap ada. Jeda antar-shift pada kombinasi kebutuhan diverifikasi generator 01C, bukan saat menambah master.
- Pola baru hanya tanggal mendatang (lebih konservatif dari aturan H-8 untuk hari ini), bukan CRUD bebas. Pemindahan hanya pola belum berlaku; semua pola aktif yang belum berlaku pada shift asal ditampilkan dan dikonfirmasi sebagai satu batch; pola lama dinonaktifkan dengan audit, bukan dihapus. Menolak jika ada penugasan aktif atau override pada rentang shift asal/tujuan, sekalipun lokasi berbeda (konservatif). Constraint overlap database tetap berlaku.
- Override dan ketidaktersediaan masih dibaca, belum dikelola di submenu. Dokter tidak dapat dipublikasikan karena belum ada pemetaan spesialisasi. Sesi Poli, libur global, cadangan, identitas shift harian, HSC, H-3 runtime, dan pembaruan penugasan terbit belum tersedia. Jalur façade schedule_service lama tidak dipakai oleh submenu ini, belum diperbaiki.
- Mutasi eksplisit Admin: transaksi psycopg, parameter SQL, lock dengan timeout, audit dan NOTIFY dalam transaksi. Validasi ulang input dan H-8; tidak ada mutasi dari render/refresh. Belum diuji DB nyata atau konkurensi nyata. Tidak ada perubahan DB dilakukan oleh pembuat patch.
- 124 tes lulus di lingkungan terisolasi (99 sebelumnya + 25 baru; fake repo/transaction dan mock alur UI); compileall lulus. Diff dicocokkan dengan potongan source GitHub dan diuji sintaks pada fixture, bukan keseluruhan checkout Windows.
