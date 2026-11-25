# SIRASA — 01F3A Darurat sebelum shift

## Baseline dan batasan
- GitHub main diperiksa pada commit `33b1c9fa1df47c351969fdb6379d58e84353baee` (01E3). Source patch 01F1, 01F2A, 01F2B dipakai sebagai lapisan incremental; bukan klaim source lokal Windows identik. `00_KONTEKS_SIRASA.md` tidak tersedia di lingkungan kerja; digunakan master status V3.1, instruksi project, SQL aktual lama + migrasi 01E1 dan source patch.
- Khusus darurat hari kalender WIB yang sama, sebelum shift mulai, tepat satu tugas aktif, belum ada riwayat check-in/sesi Poli terkait dan tidak ada kehadiran terbuka petugas. Tidak mendukung multi-shift, darurat setelah shift mulai, checkout paksa, atau pengalihan pasien. Tidak memundurkan jam DB. H-1/H-8 tidak diberlakukan hanya pada jalur ini, bukan pada izin normal.
- Seluruh validasi 01F2A selain H-8 tetap berlaku. Petugas pengganti harus aktif, sesuai role/kualifikasi, tidak izin/bertugas/berkehadiran terbuka. Penutupan hanya bila tidak ada kandidat dan kebutuhan efektif tepat satu. Tidak ada sesi baru/penutupan pelayanan pasien secara langsung. Admin memastikan pengganti bersedia.
- Izin dicatat sesuai jam shift penuh; audit `staff_unavailability` memiliki `new_data.mode=DARURAT_SEBELUM_SHIFT`. Izin hari ini tidak dapat dicabut lewat menu pencabutan izin mendatang; tidak ada pemulihan otomatis.
- Tidak ada perubahan schema, .env, voice, data master, reset/seed, atau modul Loket/Poli/Dokter. Memakai lock/transaction 01F2A; uji konkurensi nyata belum dilakukan. Waktu dicek ulang sebelum akhir transaksi; bukan jaminan commit terjadi tepat sebelum batas dalam semua kondisi DB.

## Pemasangan
1. Pastikan 01F2B sudah terpasang. Simpan checkpoint lokal dengan Git; periksa diff agar tidak menimpa perubahan sendiri. Ekstrak ZIP ke root SIRASA, hanya file di bawah ini.
2. `app/services/staff_replacement_service.py` (UPDATE: guard darurat internal; default normal tetap H-8).
3. `app/services/staff_emergency_service.py` (BARU: daftar, preview, apply darurat).
4. `app/ui/admin_staff_availability_01f1.py` (UPDATE: menu 04 dan reuse konfirmasi).
5. `tests/test_staff_emergency_01f3a.py`, `sql/diagnostics/verify_staff_emergency_01f3a.sql`, dokumen ini (BARU).
6. Tidak perlu git apply, SQL migration atau seed. SQL diagnostik hanya SELECT.

## Pengujian
Jalankan PowerShell:
```powershell
python -m pytest -q tests/test_scheduling_rules_01a.py tests/test_scheduling_inputs_01b.py tests/test_scheduling_generator_01c.py tests/test_scheduling_publication_01d1.py tests/test_scheduling_management_01d2.py tests/test_doctor_eligibility_01e2.py tests/test_doctor_scheduling_01e3.py tests/test_staff_availability_01f1.py tests/test_staff_replacement_01f2a.py tests/test_staff_replacement_01f2b.py tests/test_staff_emergency_01f3a.py
```
272 passed di lingkungan patch terisolasi (245 lama + 27 baru); repository suite penuh, PostgreSQL nyata, dan UI Windows belum diuji. Mock menguji rollback, stale preview, check-in, H-1 normal, batas waktu darurat, role, kandidat, penutupan dan konfirmasi UI. Enam collection error suite lama tetap backlog.

Jalankan `python -m app.launcher`; Admin → Jadwal & Penugasan → Ketersediaan Petugas → 04 Ketidaktersediaan darurat. Saat tidak ada jadwal hari ini yang belum mulai, target: TIDAK ADA PENUGASAN / Tidak ada data diubah. Ini uji UI tanpa mutasi. Saat ada penugasan yang benar-benar memenuhi syarat (cek SQL diagnostik), pilih tugas, masukkan alasan administrasi tanpa detail medis, periksa PREVIEW DARURAT. Kirim preview sebelum simpan. Untuk uji tanpa mutasi pilih Kembali. Bila sudah disetujui, konfirmasi penggantian/penutupan hanya pada data simulasi yang memang boleh berubah. Hasil akhir mengikuti ID sebenarnya, cek query audit. Jangan buat jadwal retroaktif atau mengubah jam untuk memaksakan tes. Hasil positif DB boleh menunggu kesempatan jadwal yang sesuai; belum terbukti hanya dari unit test.

## Lanjutan
01F3B: analisis kondisi setelah check-in / saat shift sudah dimulai dan penghentian aman, belum dibuat. 01F2B SQL/regression lokal masih perlu diverifikasi bila belum dijalankan. Tidak ada commit otomatis.
