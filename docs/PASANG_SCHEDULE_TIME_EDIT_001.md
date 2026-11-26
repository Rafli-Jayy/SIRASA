# SCHEDULE-TIME-EDIT-001 — kandidat edit jam harian

Status: kode UI → service → repository → UPDATE sudah ditulis; **belum disetujui untuk pemasangan produksi/demo**. Tidak ada perubahan database live. SQL DDL masih draf dan harus diuji pada DB uji dahulu. Tidak ada menu Ubah fasilitas pelayanan. Tidak mengubah .env, aset, master, pola mingguan, penugasan, kebutuhan fasilitas, tiket atau tanggal lain.

## Alur
Jadwal & Penugasan → Lihat & Ubah Jadwal → tanggal → shift → Ubah jam shift. Form berisi jam lama. Isi jam baru HH:MM → periksa dampak → satu konfirmasi → kembali ke rincian shift. Validasi normal H-3 jam dari awal paling dini, jeda 30 menit, izin, akun aktif, kualifikasi, check-in, sesi Poli. Tolak bila petugas memiliki penugasan lain di hari yang sama atau tanggal telah memiliki tiket (proteksi konservatif). Tidak otomatis mengganti petugas. Pertahankan ID, indeks, tanggal, master dan seluruh penugasan. Transaksi memakai lock konfigurasi/penugasan dan pelayanan dari SCHEDULE-CLOSE-001, mengulangi pemeriksaan, UPDATE bersyarat, audit, pemeriksaan cutoff dan notify; setiap exception harus menyebabkan rollback via context manager DB.

## Prasyarat
Baseline hasil rekonstruksi SCHEDULE-DAY-CLOSE-001 atau kandidat HOLIDAY-001 (pilih tepat satu varian patch UI). 004B1, 01G2A, 002A dan SCHEDULE-CLOSE-001 diperlukan. 004B3_READERS (SQL dan patch 8 repository) wajib sudah diinstal dan diuji bersama semua klien. Dua pembaca tambahan generator dan izin ada dalam paket ini. File 00_KONTEKS_SIRASA.md tidak tersedia; acuan kontrak V1, dump aktual, ZIP patch lama dan rekonstruksi sumber. Bukan checkout Windows penuh. Kandidat HOLIDAY-001 tidak menjadi prasyarat dan jangan instal hanya demi edit jam.

## Pemasangan pada salinan uji saja
1. Tutup seluruh proses CLI di semua komputer dan worker; backup source dan DB. Pastikan versi sumber cocok, jangan menimpa file lokal. Ekstrak paket ke root SIRASA. Semua app/ dalam ZIP merupakan file baru. Jangan jalankan migrasi sekarang bila belum disetujui.
2. Setelah 004B3 sudah diterapkan dan diverifikasi, periksa:
   ```powershell
   git apply --check patches/SCHEDULE_TIME_EDIT_READERS.patch
   git apply --check patches/SCHEDULE_TIME_EDIT_DAY_CLOSE.patch
   ```
   Jika sudah menggunakan HOLIDAY-001, gunakan `SCHEDULE_TIME_EDIT_HOLIDAY.patch` sebagai ganti `SCHEDULE_TIME_EDIT_DAY_CLOSE.patch`. Jangan paksa apply atau jalankan kedua varian.
3. Pada DB uji dengan nama `sirasa_db`, setelah ACC DDL, jalankan SQL `sql/migrations/20261126_daily_time_edit_001_DRAFT.sql` utuh. Migrasi mengganti guard trigger yang dahulu melarang semua edit jam. Hash body trigger lama dan tiga fungsi 004B3 harus cocok, tidak menghapus constraint, tidak mengubah data. Jika gagal, ROLLBACK; hentikan. Jangan mengubah guard untuk memaksanya lolos.
4. Apply patch reader, lalu satu varian UI yang lolos check. Jalankan `python -m pytest -q tests/test_shift_time_edit_001.py tests/test_shift_change_004b1.py`. Jalankan aplikasi. Kode menolak edit jika fungsi database belum tersedia atau file pembaca tidak cocok dengan pemeriksaan minimum. Pemeriksaan ini bukan bukti semua proses lain sudah diperbarui.
5. Pada jadwal fiktif tanggal mendatang, edit misalnya Siang 12:00–17:00 menjadi 12:30–16:30, lalu cek waktu baru di kalender dan penugasan Loket/Poli, cek jadwal tanggal lain serta master tidak berubah. Uji bentrok, izin, check-in, tiket, audit, stale preview, batas H-3 dan rollback pada DB nyata. Uji penerbitan tiket, kapasitas, checkout dan monitoring dengan jam baru; semua harus konsisten. Jangan melakukan operasi pada pasien nyata.

## Batasan dan pemulihan
- Rentang lama 07:00–21:30 dan satu tanggal tetap berlaku. Dukungan 24 jam, edit master terpakai dan lintas tengah malam belum aktif. Tidak ada perubahan fasilitas/penugasan otomatis. Jika bentrok, edit ditolak.
- Guard append/closure lama masih menolak snapshot yang berbeda dari master. Setelah jam berubah, tambah/tutup shift (termasuk tutup hari dan holiday) pada tanggal terkait mungkin masih terkunci. Karena itu ini kandidat uji, bukan final untuk demo. Jangan menonaktifkan guard lama. Perlu integrasi lanjutan dan pengujian seluruh modul.
- 004B3 harus diuji DB nyata; source reader operasional penuh tidak tersedia pada workspace. Migrasi DDL belum pernah dieksekusi. Service tests menggunakan mock untuk alur transaksi; bukan bukti rollback PostgreSQL. Uji 136 tes terpilih lulus sebelum penerapan diff. Kompilasi enam file serta apply/reverse-check pada source rekonstruksi lulus; bukan bukti terminal Windows. 
- Jangan rollback pembaca jam 004B3 jika ada snapshot yang sudah berubah. Gunakan backup DB/source sebelum uji; setelah edit nyata diperlukan rencana pemulihan data yang diaudit, bukan reset otomatis. Tidak ada skrip reset dalam paket.
