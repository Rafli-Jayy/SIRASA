# UI-SCHED-WIZARD-001 — Buat jadwal satu hari

Basis: GitHub main a209620c89a3e6f4ae807f23658d32fb608d8acb. Memerlukan migrasi 01G2A dan patch sampai 01G2C. Ini patch transisi menuju 01G2D, bukan pengganti publikasi periode resmi 01G5.

## Pasang

1. Tutup SIRASA. Simpan pekerjaan lokal/backup source. Periksa `git status`. Jangan reset atau overwrite file lokal yang berbeda.
2. Ekstrak ZIP ke folder utama SIRASA (isi ZIP berada langsung di root app/, tests/, docs/, patches/). Tidak ada .env, aset, atau SQL migrasi di ZIP.
3. Jalankan `git apply --check patches/UI_SCHED_WIZARD_001.patch`. Jika gagal, hentikan; kirim hasil error. Jangan gunakan --force.
4. Jalankan `git apply patches/UI_SCHED_WIZARD_001.patch`.
5. `python -m pytest -q tests/test_scheduling_wizard_001.py` (target 27 passed).
6. `python -m app.launcher` dan login ADMIN. Pilih Jadwal & Penugasan → Buat jadwal.

## Flow khusus presentasi 26 November 2026

- Pilih tanggal `2026-11-26`, shift Sore yang sudah ada (17:30–21:00).
- Kebutuhan efektif Loket 1 yang sudah dibuat ditandai [Tetap], tidak dibuat ulang. Tambahkan Poli Umum (1 petugas) dan ruang pemeriksaan Umum 1 (1 dokter) dari submenu fasilitas. Pilih Kembali untuk kembali ke ringkasan pilihan tanpa membuang pilihan.
- Buat preview jadwal. Harus tampak kandidat semua fasilitas (user ID; kandidat aktual mengikuti database). Jangan konfirmasi bila ada masalah. Preview read-only; pembatalan tidak menyimpan pilihan baru.
- Tinjau setiap halaman dan konfirmasi. Pada sukses, kebutuhan baru satu hari dan penugasan disimpan dalam satu transaksi. Periksa monitoring / preview mingguan untuk memastikan penugasan terisi. Jangan publikasikan ulang secara manual.
- Pembuatan kebutuhan baru tetap wajib dilakukan sebelum hari pelayanan dan memenuhi H-8. Tidak ada bypass waktu/role.
- Rekonsiliasi shift harian untuk minggu 23 November tetap terpisah (01G2C); wizard tidak mengubah metadata periode.

## File baru

- app/repositories/scheduling_wizard_repo.py — lock konfigurasi/metadata.
- app/services/scheduling_wizard_service.py — orkestrasi, preview in-memory, revalidasi dalam transaksi.
- app/ui/admin_scheduling_wizard_001.py — UI workspace.
- tests/test_scheduling_wizard_001.py — 27 kasus unit dan alur mock.
- docs/PATCH_UI_SCHED_WIZARD_001.md, patches/UI_SCHED_WIZARD_001.patch.

## File lama yang diubah melalui patch

- app/ui/admin_scheduling_01d2.py — empat menu berbasis tujuan; fungsi lama tetap ada di submenu Pengaturan, monitoring lama di Kelola jadwal.
- app/services/scheduling_publication_service.py — ekstraksi penulis preview tervalidasi internal, perilaku API lama dipertahankan; dipakai bersama wizard.

## Batasan dan pengujian

- Hanya satu tanggal mendatang dan satu master aktif yang tersedia. Pembuatan master baru tetap di Pengaturan. Tidak ada wizard multi-hari/multi-shift, pengaturan pola berulang atau perubahan kebutuhan existing dalam wizard.
- Seluruh kebutuhan efektif shift terpilih disertakan dalam preview; [Tetap] tidak dapat dihapus; override nol tidak dibuka. Jika ada usulan tanggal/shift lain di minggu target, wizard menolak publikasi agar tidak menerbitkan tanpa izin; gunakan preview mingguan lama untuk review.
- Bila periode sudah memiliki metadata, hanya draft dengan snapshot cocok dan shift terbuka yang didukung. Tidak membuat periode/shift harian, tidak menetapkan indeks/rank atau mengubah status periode. Tidak membuka sesi Poli atau membuat dokter siap. Tidak menjamin pelayanan end-to-end.
- Generator dan publikasi memakai aturan lama termasuk kualifikasi dokter, ketersediaan, konflik, H-8, satu shift per hari, serta audit. Pola existing dan riwayat tetap dipertahankan; pola baru ditolak jika ada penugasan/override pada shift/tanggal sesuai aturan konservatif 01D2.
- Tes lingkungan terisolasi: 430 lulus (403 lama + 27 baru), termasuk simulasi rollback dan navigasi mock. Bukan tes PostgreSQL nyata, konkurensi nyata atau render terminal Windows. Jalankan preview lokal dahulu dan periksa data sebelum menyimpan. Jika hasil commit tidak diketahui, cek penugasan sebelum mencoba lagi.
- File konteks 00_KONTEKS_SIRASA.md tidak tersedia; standar UI V3.1 dan file GitHub yang relevan diperiksa. Perubahan navigasi ini dipilih agar demonstrasi satu hari lebih sederhana. Tidak ada reset/seed/ubah schema.
