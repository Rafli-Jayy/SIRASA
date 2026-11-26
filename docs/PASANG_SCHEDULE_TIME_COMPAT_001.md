# SCHEDULE-TIME-COMPAT-001 — Kandidat integrasi setelah edit jam harian

Bukan patch mandiri atau final operasional. Tidak ada perubahan DB/DDL, UI, fasilitas, .env, aset, maupun data. Prasyarat SCHEDULE-TIME-EDIT-001 dan 004B3 lengkap, sudah diuji di PostgreSQL serta semua klien telah diperbarui. Jangan memasang pada DB presentasi sebelum semua prasyarat lulus. 00_KONTEKS_SIRASA.md tidak ditemukan; acuan kontrak V1, ZIP patch dan rekonstruksi source, bukan checkout terbaru pengguna.

## Perubahan
- `app/services/snapshot_reader_compat.py`: jika jam tersimpan berbeda dari master, periksa gate source/database edit jam dan hasil reader SQL untuk identitas, jam, status dan master aktif. Tidak ada fallback paksa. Gate ini tidak membuktikan semua klien aktif telah diperbarui.
- `app/services/shift_append_service.py`: pakai pemeriksaan di atas; validasi jeda, identitas, petugas dan seluruh aturan lama tetap.
- `app/services/shift_closure_service.py`: cek snapshot efektif sebelum mengizinkan penutupan dengan jam yang berbeda; penutupan massal dan holiday kandidat memanggil service yang sama. Cutoff dan blocker pasien/check-in tetap.
- `tests/test_snapshot_reader_compat_001.py`: 13 kasus baru. Menggunakan fixture test closure yang sudah ada.

## Pemasangan pada source uji saja
Backup, tutup aplikasi semua klien. Pasang prasyarat sesuai panduan mereka setelah persetujuan DDL dan uji DB. Ekstrak ZIP; jangan menimpa file lokal. Di root repo:

```
git apply --check patches/SCHEDULE_TIME_COMPAT_APPEND.patch
```

Pilih tepat satu varian penutupan sesuai source saat ini (bukan sesuai nama ZIP terakhir): jika `shift_closure_service.evaluate` memiliki parameter `holiday_deadline`, pakai HOLIDAY. Jika tidak, pakai DAY_CLOSE. Periksa:

```
git apply --check patches/SCHEDULE_TIME_COMPAT_DAY_CLOSE.patch
```

Atau `git apply --check patches/SCHEDULE_TIME_COMPAT_HOLIDAY.patch`. Jika salah satu gagal, berhenti; jangan paksa. Apply patch APPEND dan satu varian yang lolos dengan `git apply` (hapus `--check`). Jalankan:

```
python -m pytest -q tests/test_snapshot_reader_compat_001.py tests/test_shift_closure_complete_001.py tests/test_day_closure_001.py tests/test_shift_append_004a.py tests/test_shift_time_edit_001.py
```

Bila memakai kandidat holiday, tambahkan `tests/test_holiday_001.py`. Uji nyata pada jadwal fiktif masa depan: edit Siang 12:00–17:00 menjadi 13:00–16:00; coba tambah shift yang memenuhi jeda 30 menit; verifikasi seluruh klien membaca snapshot, uji penutupan dengan H-3 terhadap jam aktual, cek audit dan rollback. Jangan lanjut pada pasien nyata. Jangan menghapus gate. Pemulihan source hanya dari backup atau reverse-check diff yang tepat; jangan rollback pembaca SQL apabila ada snapshot berbeda.

## Hasil dan batasan
196 tes terpilih lulus pada rekonstruksi dengan holiday candidate (13 kasus baru); menggunakan mock koneksi, tidak menguji PostgreSQL. APPEND dan HOLIDAY apply-check lulus pada rekonstruksi time edit; DAY_CLOSE apply-check lulus pada rekonstruksi terpisah tanpa holiday. Tidak ada uji Windows, tidak ada uji DB nyata, tidak ada klaim penerapan pada source pengguna. Versi tanpa holiday belum dijalankan seluruh tes secara terpisah. Ini tidak mengaktifkan jam 24 jam, edit master terpakai, atau menyelesaikan seluruh pembaca. Batas 07:00–21:30 tetap. Ubah fasilitas dikeluarkan dari scope. Langkah berikutnya: verifikasi database uji dan source lengkap sebelum memperluas edit master dan jam lintas malam.
