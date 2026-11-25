# SIRASA — 01E3 Integrasi generator & publikasi Dokter

Baseline GitHub `ac662e5db1da4fa19687865b78e4be126ca7ff15`; file lama yang diubah cocok dengan hash blob di commit itu. Patch 01E1 dan 01E2 yang sudah terpasang tetap diperlukan. `00_KONTEKS_SIRASA.md` tidak tersedia; acuan: schema dump aktual 28 tabel, migrasi 01E1 yang sudah lulus tes di laptop pengguna, source patch 01A–01E2, dan instruksi proyek terkini.

## Pemasangan
- Backup source / periksa `git status --short`. Ekstrak ZIP lalu gabungkan file ke root proyek. Hanya ganti file yang tercantum di bawah; jangan ganti folder app seluruhnya. Tidak perlu `git apply`, tidak perlu migrasi, reset, atau seed ulang.
- Prasyarat: tabel `sirasa.doctor_clinic_eligibility` telah ada, serta 01A–01E2 terpasang. Jangan gunakan jika schema belum sesuai.
- Aktifkan venv lalu jalankan:

```powershell
python -m pytest -q tests/test_scheduling_rules_01a.py tests/test_scheduling_inputs_01b.py tests/test_scheduling_generator_01c.py tests/test_scheduling_publication_01d1.py tests/test_scheduling_management_01d2.py tests/test_doctor_eligibility_01e2.py tests/test_doctor_scheduling_01e3.py
```

Hasil di lingkungan terisolasi: 162 passed (149 regresi dan 13 baru); I/O DB di-mock. Bukan hasil regression seluruh repo, bukan uji PostgreSQL atau terminal Windows nyata.

## File yang berubah
- `app/repositories/scheduling_generator_repo.py`: pemetaan ruang→dokter berkualifikasi efektif (hanya fasilitas, akun dan relasi aktif; role DOKTER). Ruang tanpa kandidat tetap muncul sebagai himpunan kosong.
- `app/services/scheduling_generator_service.py`: membaca pemetaan dalam snapshot read-only yang sama; filter per ruang; aturan 01C tetap.
- `app/repositories/scheduling_publication_repo.py`: lock tabel kualifikasi bersama input, INSERT `room_id` khusus DOKTER, audit 01E3. Semua parameter berikat; tidak ada DELETE/UPDATE penugasan.
- `app/services/scheduling_publication_service.py`: re-preview dengan pemetaan efektif di transaksi terkunci; menolak hasil berubah, memeriksa dokter lagi sebelum INSERT, konfirmasi eksplisit, audit/NOTIFY atomik. Tidak menambah sesi Poli.
- `app/ui/admin_scheduling_01d2.py`, `tools/publish_scheduling_01d1.py`: keterangan lingkup menjadi Loket/Poli/Dokter. Nama entry point tools tetap agar kompatibel.
- `tests/test_scheduling_publication_01d1.py`: kontrak lama yang secara eksplisit menolak DOKTER diperbarui karena scope kini tiga role; tes lama untuk role ADMIN tetap ditolak; parameter `room_id` diuji.
- **Baru:** `tests/test_doctor_scheduling_01e3.py`, `sql/diagnostics/verify_doctor_scheduling_01e3.sql`, dokumen ini.

## Uji nyata bertahap (data fiktif)
1. Login Admin melalui `python -m app.launcher`. Pastikan 4 relasi aktif hasil 01E2 masih ada. Buka Jadwal & Penugasan → Kebutuhan Operasional → Tambah pola mingguan. Untuk uji satu hari, pilih DOKTER, satu ruang aktif, shift Pagi, hari `1`, jumlah `1`, mulai `2026-12-07`, akhir `2026-12-07`. Ulangi per ruang aktif lain (total empat ruang bila master belum berubah). Tanggal tersebut contoh untuk hari Senin mendatang saat patch dibuat. Pilih Senin mendatang yang lain jika tanggal ini sudah lewat/terisi. Jangan gunakan 30 Nov–4 Des yang sudah memiliki penugasan; proteksi 01D2 menolak konfigurasi pada rentang shift dengan penugasan/override.
2. Jalankan `python -m tools.publish_scheduling_01d1 --week 2026-12-07`. Ini preview read-only. Dengan semua fasilitas aktif, tanpa konflik/izin, 4 slot dokter seharusnya USULAN, 2 dokter Umum (12/13 di kedua ruang), Gigi (10), Anak (11); ruang aktual mengikuti master, bukan asumsi ID. Pola Loket berulang mungkin ikut menghasilkan usulan; review **semua** slot. Bila ada masalah, tidak usah publikasikan. Kirim output preview untuk verifikasi.
3. Hanya setelah preview sesuai dan disetujui, jalankan perintah yang sama dengan `--publish`, baca ulang seluruh batch, ketik `SIMPAN` untuk commit atau Enter untuk batal. Ini menulis penugasan nyata pada semua slot yang diusulkan, bukan hanya dokter. Jalankan lagi tanpa flag untuk memastikan `TERPENUHI_EXISTING`. Jangan menjalankan publish jika bukan batch yang diinginkan.
4. Query Tool pgAdmin: buka `sql/diagnostics/verify_doctor_scheduling_01e3.sql` (read-only). pgAdmin dapat menampilkan result set terakhir saja jika dijalankan sekaligus; jalankan SELECT dokter tersimpan secara terpisah bila perlu melihat hasil lengkap. Pastikan qualified_now true dan lima penugasan sebelumnya tetap ada.

## Batasan / keputusan
- Tidak mengubah schema 29 tabel, akun, data pasien, master fasilitas, shift, kebutuhan, atau 5 penugasan existing saat instalasi. Publikasi/configuration eksplisit di laptop akan menulis data; tidak ada reset otomatis.
- Penugasan dokter memakai `room_id` (bukan `clinic_id`), sesuai CHECK constraint schema. Snapshot dibaca ulang dalam transaksi dengan lock tabel; bila pemetaan berubah tetapi hasil preview tetap sama dan dokter tetap memenuhi syarat, publikasi diperbolehkan. Tidak ada klaim optimalitas rotasi lintas minggu.
- Validasi kualifikasi hanya melalui jalur generator/publikasi ini; SQL manual atau jalur lama yang menulis duty_assignments belum mendapat constraint kualifikasi baru. DB trigger 01E1 hanya melindungi tabel relasi. Tidak menambah trigger pada duty_assignments tanpa persetujuan schema.
- Tidak membuat clinic_sessions, tidak mengaktifkan dokter/check-in/siap/pelayanan, belum menyelesaikan kebutuhan seluruh periode, cadangan, libur persisten, izin management, shift tambahan, HSC atau identitas shift harian. Kontrak schema lama masih belum diperbarui. 01E4 akan menguji publikasi Dokter, perlindungan nonaktif kualifikasi, konkurensi/rollback dan integrasi.
- Belum ada commit GitHub oleh asisten. 01E1 dan 01E2 belum terlihat di main saat dicek; pastikan keduanya ikut commit setelah tes lokal.
