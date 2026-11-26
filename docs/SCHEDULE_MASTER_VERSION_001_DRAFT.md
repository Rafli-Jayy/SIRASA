# SCHEDULE-MASTER-VERSION-001 — kandidat edit master terpakai

**Status:** kandidat uji, belum ACC mekanisme versi terpisah. Bukan penggantian master otomatis atau dukungan 24 jam. Tidak ada perubahan skema/data live.

## Perilaku yang diusulkan
- Master belum memiliki referensi: edit biasa 004B4 tetap.
- Master aktif yang sudah memiliki referensi: menu Edit master shift (buat versi baru). Form memuat jam lama, mengusulkan nama berbeda seperti `Siang v2`. Nama baru unik, maksimum 40 karakter, dapat disesuaikan; bila nama sudah terpakai masukkan nama lain.
- Setelah konfirmasi, transaksi mengunci konfigurasi, memverifikasi ulang akun ADMIN aktif dan kondisi master, memeriksa penggunaan, menyisipkan master baru dengan ID baru, mencatat sumber ID pada activity log, mengirim notifikasi. Tidak menulis referensi lama atau menonaktifkan master lama. Tidak ada tabel lineage baru. Versi baru adalah template baru dengan audit sumber, bukan versioning database lengkap.
- Pola mingguan lama tetap menggunakan ID lama. Admin perlu membuat pengaturan mingguan baru dengan mengganti centang versi lama ke versi baru, memeriksa konflik dan tanggal berlaku. Jangan mencentang keduanya bila jam bertabrakan. Tidak otomatis mengubah generator, pengaturan, jadwal, penugasan, tiket, atau sesi lama. Kedua master tetap aktif/terlihat. Master lama yang terpakai tidak dapat dinonaktifkan via 004B4. Ini pilihan sementara karena pembaca operasional dan constraint belum terintegrasi penuh.
- Batas lama 07:00–21:30 (bukan keputusan akhir 24 jam) masih berlaku. Tidak ada Ubah Fasilitas. Tidak ada migrasi/reset, tidak menyentuh .env atau aset.

## File berubah
`app/services/master_shift_service.py`, `app/ui/admin_master_shift.py`, `tests/test_master_shift_004b4.py` melalui diff; file baru `tests/test_master_version_001.py`. Tidak mengganti file penuh.

## Pemasangan hanya setelah menyetujui mekanisme di atas, pada salinan uji
Prasyarat 004B4_MASTER sudah terpasang, source modul cocok. Backup source/DB dan hentikan seluruh proses. Ekstrak ZIP ke root proyek. Jalankan:

```powershell
git apply --check patches/SCHEDULE_MASTER_VERSION_001.patch
```

Jika check gagal, jangan paksa; gunakan source terbaru untuk rekonsiliasi. Jika berhasil:

```powershell
git apply patches/SCHEDULE_MASTER_VERSION_001.patch
python -m pytest -q tests/test_master_shift_004b4.py tests/test_master_version_001.py
python -m app.launcher
```

Admin > Jadwal & Penugasan > Pengaturan Hari & Jam Buka > Kelola pilihan jam shift > pilih master yang telah digunakan > Edit master shift (buat versi baru). Uji pembatalan, nama duplikat, izin role, jam tidak valid, lalu simpan contoh versi baru. Cek referensi jadwal lama tetap identik, audit tercatat, baris baru muncul di grid. Bila diperlukan, ubah pola mingguan untuk tanggal mendatang secara eksplisit. Uji generator pada salinan DB. Tidak menginstal kandidat migrasi lain untuk keperluan ini.

## Uji aktual dan batasan
88 tes terpilih lulus (15 baru, 73 regresi): master 004B4, master version 001, routine policy 002B, routine schedule 001. Tes memakai mock/fungsi murni; bukan bukti transaksi PostgreSQL nyata. Rekonstruksi /tmp dari ZIP sebelumnya, bukan checkout Windows. Dua tes grid VISUAL-003/003A gagal koleksi karena source renderer rekonstruksi belum memuat `viewport`; tidak diklaim lulus. Tes routine schedule awal gagal koleksi karena tool preview belum ada, lalu tool yang sesuai diekstrak dari ZIP ROUTINE_SCHEDULE_001 dan tes lulus. `git diff --check`, reverse-check, dan pemeriksaan ZIP dilakukan. Tidak ada SQL dijalankan. `00_KONTEKS_SIRASA.md` tidak tersedia; acuan 08_KONTRAK_FLOW_UI_PENJADWALAN_V1.md, 004B4, dump aktual, keputusan terbaru. Kontrak meminta ACC mekanisme versi. Jangan memasang pada DB demo tanpa uji. Rollback source dengan reverse-check/reverse patch hanya mengembalikan kode; tidak menghapus master baru yang mungkin sudah tersimpan. Jangan menghapus data untuk rollback tanpa audit.
