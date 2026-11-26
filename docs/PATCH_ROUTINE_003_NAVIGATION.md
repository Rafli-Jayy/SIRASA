# ROUTINE-003 — navigasi dan rancangan otomatis

## Pemasangan
Prasyarat: ROUTINE-001, ROUTINE-002A, ROUTINE-002B **jalur wizard**, 01G2A, kualifikasi dokter 01E1, UI-SCHED-WIZARD-001. Tutup launcher. Backup source lokal. Ekstrak ZIP di root SIRASA. Tidak ada migrasi, reset, seed atau perubahan .env. Jalankan:

```powershell
git apply --check patches/ROUTINE_003_navigation.patch
```
Jika berhasil:
```powershell
git apply patches/ROUTINE_003_navigation.patch
python -m pytest -q tests/test_routine_allocation_003.py
python -m app.launcher
```
Jika check gagal, jangan apply dan jangan menimpa manual. Kirim error dan source terkait. Tes baru target 33 passed.

## Cara menggunakan
- Admin > Jadwal & Penugasan > 04 Pengaturan Jam Pelayanan > 01 Atur & Lihat Hari / Shift Rutin. Pilih hari dan jam yang benar-benar diinginkan, periksa tanggal berlaku; simpan jika siap. Pengaturan rutin tidak mengubah penugasan lama. Pagi dan Siang master lama belum memiliki jeda 30 menit; jangan pilih bersama. Sore khusus tetap dapat dipilih.
- 01 Buat Jadwal Pelayanan > Sisa Minggu Ini / Minggu Depan / Minggu Ini & Minggu Depan: baca pengaturan rutin berdasarkan tanggal berlaku; pilih tanggal untuk detail. Tidak menyimpan apapun. Jika belum ada konfigurasi pada tanggal target, status BELUM DIATUR. Tanggal tanpa shift rutin bukan hari libur global.
- Tanggal Tertentu: pilih satu tanggal dan master shift. Tidak memerlukan konfigurasi rutin. Preview saja. Untuk presentasi, gunakan 01 > Buat jadwal tanggal tertentu (manual, bisa simpan) jika belum memiliki penugasan; itu wizard lama dengan semua validasi lama. Jangan ulangi bila sudah ada penugasan. 
- 02 Lihat Jadwal: fungsi monitoring lama (read-only). Perubahan shift terbit belum diimplementasikan.
- Pengaturan Jam Pelayanan > 03 Pengaturan Penugasan Lama: pola manual dan publikasi mingguan lama tetap tersedia untuk kompatibilitas, bukan generator rutin baru.

## Perilaku rancangan otomatis
Snapshot repeatable-read/read-only, akun Admin aktif diverifikasi, tanggal/jam DB WIB. Versi rutin berlaku per tanggal (tanggal khusus memakai master terpilih). Jam snapshot harus tetap cocok dengan master aktif, validasi H-8 dan jeda 30 menit. Hari yang sudah memiliki penugasan termasuk riwayat, shift harian, override, sesi atau periode PUBLISHED dilindungi: tidak ada penugasan tambahan yang diusulkan. Kebutuhan pola lama yang berlaku ditandai untuk rekonsiliasi sebelum publikasi; belum dijadikan input kebijakan rutin baru.

Usulan awal: setidaknya satu Loket, satu Poli, satu dokter berkualifikasi dalam Poli yang sama; satu petugas Poli per Poli, satu per Loket/ruang. Semua shift yang memenuhi waktu diupayakan mendapat rantai minimum sebelum perluasan. Lokasi aktif dan kualifikasi eksplisit saja; petugas izin pada jam terkait atau sudah dipilih pada hari tersebut tidak dipilih. Prioritas provisional: urutan shift berdasarkan waktu, lokasi berdasarkan ID, dokter lebih sedikit alternatif klinik dahulu, durasi terencana minggu target dan ID sebagai tie-break. Setelah rantai minimum, tambah klinik, Loket, dan ruang pada klinik teralokasi. Greedy tidak menjamin solusi optimal, rotasi historis, atau pembagian fasilitas merata. Tidak menetapkan kapasitas pasien dan tidak membuktikan kesiapan Dokter/Poli. Tidak membuka atau menutup fasilitas di database.

## File patch
Baru: app/repositories/routine_allocation_repo.py; app/services/routine_allocation_service.py; app/ui/admin_routine_allocation_003.py; tests/test_routine_allocation_003.py; panduan ini. Diff: app/ui/admin_scheduling_01d2.py dan app/ui/admin_routine_policy_002b.py melalui patches/ROUTINE_003_navigation.patch.

## Bukti dan batasan
33 tes baru, seluruh 514 tes penjadwalan yang tersedia pada workspace staging lulus (bukan seluruh suite repo GitHub). Tes service pure/mocked repo dan UI mocked workspace. compileall dan git apply --check serta apply pada salinan baseline 002B-wizard berhasil. Belum diuji di PostgreSQL nyata atau terminal Windows. Tidak mengklaim jadwal terbit. 00_KONTEKS_SIRASA.md tidak tersedia; standar UI V3.1 dan source patch lokal 002B digunakan. Tidak mengubah schema, role lain, data lama, jam master, aset atau env.

## Langkah berikutnya
Uji UI, tampilkan output preview untuk satu tanggal kosong dan minggu depan. Tetapkan prioritas alokasi, kebijakan cadangan/rotasi, rekonsiliasi pola lama, integrasi daily_shifts dan publikasi atomik sebelum mengaktifkan tombol simpan pada rancangan baru.
