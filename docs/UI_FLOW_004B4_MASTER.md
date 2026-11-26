# UI-FLOW-004B4 — Master Shift (increment aman)

Status: patch kandidat dengan fungsi edit dan nonaktifkan **master aktif tanpa referensi**. Bukan implementasi versi master yang sudah digunakan, jam 24 jam/lintas malam, atau perubahan jam harian. Tidak ada migrasi. Kontrak UI V1, CLI-VISUAL-002, dan ACC dukungan jam bebas/edit master tetap menjadi target; batas lama 07:00–21:30 masih aktif pada service sampai integrasi selesai. Tidak ada submenu baru di luar daftar master, detail, edit, nonaktifkan, dan penggunaan yang telah dibahas.

## Perubahan
- `app/ui/admin_scheduling_01d2.py` (diff): delegasi halaman Master Shift ke controller baru. Menu pengaturan lain tetap.
- `app/ui/admin_master_shift.py`: tabel nama/jam/status dan metrik, detail, form terisi data lama, konfirmasi, ringkasan penggunaan; hanya menampilkan edit/nonaktifkan jika aman.
- `app/services/master_shift_service.py`: role ADMIN aktif, konfirmasi, penolakan stale preview, nama unik, validasi jam lama, proteksi semua referensi, audit dan notifikasi satu transaksi; pembatalan tidak menulis data.
- `app/repositories/master_shift_repo.py`: audit katalog FK (7 tabel yang dikenal berdasarkan dump dan migrasi 01G2A/002A), hitung referensi semua status termasuk historis, row lock FOR UPDATE sebelum validasi dan update parameterized. Schema berbeda => gagal tertutup.
- `tests/test_master_shift_004b4.py`: 22 tes (mock transaksi/controller, bukan PostgreSQL nyata).

## Pemasangan
Prasyarat source CLI-VISUAL-002 + 004A dan schema 01G2A/002A. Tidak memerlukan migrasi 004B3 karena tidak mengubah jam master yang memiliki referensi. Tutup aplikasi, backup source. Ekstrak hanya file baru ke root proyek, jangan timpa file lokal dengan nama sama tanpa pemeriksaan. Jalankan:

```powershell
git apply --check patches/UI_FLOW_004B4_MASTER.patch
git apply patches/UI_FLOW_004B4_MASTER.patch
python -m pytest -q tests/test_master_shift_004b4.py
python -m app.launcher
```

Jika check gagal, jangan paksa apply; kirim error dan source aktual. Di database uji, buka Admin → Jadwal & Penugasan → Pengaturan Hari & Jam Buka → Kelola Master Shift. Buat master uji unik dalam batas jam lama, edit jam, pastikan ID sama, lalu nonaktifkan. Master yang sudah direferensikan hanya dapat dilihat penggunaan. Uji Esc/batal, role bukan Admin, stale preview serta nama duplikat. Cek audit dan bahwa tidak ada perubahan pada jadwal atau kebijakan lama. Jangan menguji perubahan pada jadwal presentasi.

## Batasan & keputusan implementasi
- Semua referensi langsung ke master (termasuk pengaturan rutin dan data historis) memblokir edit/nonaktifkan. Ini adalah pembatasan sementara untuk menghindari mengubah jadwal lama, bukan target akhir. Tidak ada tombol palsu. Versi master terpakai dan mekanisme perpindahan konfigurasi rutin belum diimplementasikan.
- Belum ada pengaktifan ulang master nonaktif (bukan bagian flow ACC). Tidak ada penghapusan master.
- Tidak mengubah constraint jam, tabel, nomor antrean, konfigurasi rutin, Loket/Poli, data seed, .env atau aset. Dukungan lintas tengah malam memerlukan kesepakatan tanggal pelayanan/tiket dan rollover, verifikasi 004B3, migrasi constraint serta tes operasi lintas hari.
- Hasil aktual workspace salinan `work_shift004b1` (source CLI-VISUAL-002): 22 tes baru lulus, suite 681 passed / 1 skipped. Tidak mencakup 7 tes statis paket 004B3; migrasi 004B3 tidak dipasang. Renderer penuh/Windows dan SQL terhadap PostgreSQL belum diuji. Tidak ada database live diubah. Source lokal pengguna belum diverifikasi. 00_KONTEKS_SIRASA.md tidak ditemukan; acuan kontrak V1, standar UI V3.1, CLI ringkas V1, dokumentasi 004B2/004B3, dump schema dan source lokal.
- Untuk presentasi yang sudah dekat, boleh simpan patch ini dulu. Pengujian DB uji wajib sebelum memasang pada DB demo.
