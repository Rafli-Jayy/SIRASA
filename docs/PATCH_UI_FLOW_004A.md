# UI-FLOW-004A — Tambah shift pelayanan pada tanggal terjadwal

Baseline: CLI-VISUAL-001 (setelah UI-FLOW-002B + 003), kontrak UI V1.0 dan standar CLI Ringkas V1.0. Batas perubahan normal 3 jam, jeda minimum 30 menit. Ini bagian pertama UI-FLOW-004; bukan seluruh pengelolaan shift. Persetujuan revisi schema diberikan pengguna, tetapi bagian ini tidak memerlukan migrasi. Jangan ubah constraint jam harian hingga pembaca jam operasional telah terintegrasi.

## Pasang (PowerShell)

Tutup aplikasi, backup source lokal (jangan sertakan rahasia), ekstrak ZIP ke root SIRASA. Tidak ada file .env, voice, database atau seed dalam ZIP. File kode baru juga ada di unified diff; cukup apply sekali.

```powershell
git apply --check patches/UI_FLOW_004A.patch
git apply patches/UI_FLOW_004A.patch
python -m pytest -q tests/test_shift_append_004a.py
python -m app.launcher
```

Lanjut apply hanya jika check berhasil. Jika gagal, hentikan dan kirim output; jangan pakai --reject/force. Target 22 passed.

## Uji nyata

Gunakan tanggal uji mendatang (bukan jadwal presentasi) dengan shift yang sudah disimpan oleh generator baru. Pastikan ada satu template aktif lain yang tidak bentrok, masih memenuhi batas 3 jam, dan masih ada petugas Loket, Poli, dokter berkualifikasi yang belum dijadwalkan hari itu. Buka Admin → Jadwal & Penugasan → Lihat & Ubah Jadwal → pilih tanggal → Tambah shift. Pilih jam tersedia, periksa rancangan dan dampak kekurangan fasilitas; jika perlu lihat rincian, lalu simpan dan konfirmasi. Kembali langsung ke jadwal tanggal itu. Coba batal dulu; seharusnya tidak ada penambahan. Setelah simpan, shift lama dan petugas lama tetap. Pilihan yang sudah tercatat tidak dapat ditambahkan ulang. Uji tanpa menyimpan jika tidak ingin mengubah data.

Jika opsi tidak muncul atau tidak tersedia, lihat alasan: tanggal lampau, jadwal legacy tanpa daily_shifts, hari ditutup, template tidak aktif, jeda kurang dari 30 menit, cutoff terlewati, metadata tidak konsisten, atau kebutuhan/sesi lama tidak memiliki identitas shift. Jika semua petugas sudah bertugas, generator tidak memaksakan shift kedua. Tidak mengubah kualifikasi, izin, master shift, maupun kebijakan rutin. Tidak ada auto reset.

## File berubah

- `app/ui/admin_schedule_flow_004.py`: tindakan Tambah shift dari jadwal harian; ringkasan, rincian opsional, satu konfirmasi, kembali ke jadwal setelah simpan.
- `app/services/shift_append_service.py`: snapshot, pilihan template valid, generator yang sama dengan FLOW-004, pengecualian petugas yang telah dijadwalkan pada hari itu, rekonsiliasi kebutuhan lama khusus shift target, revalidasi setelah lock, simpan atomik dengan audit. Mempertahankan data lama.
- `app/repositories/shift_append_repo.py`: query parameterized untuk dependensi dan periode serta INSERT satu shift baru.
- `tests/test_shift_append_004a.py`: 22 kasus (mock DB / UI controller, allocator dan aturan asli).

## Batasan

- Hanya satu shift tambahan dari template jam yang sudah tersedia. Jam khusus, ubah jam shift tersimpan, tutup shift, libur dan ubah fasilitas masih belum tersedia. Tidak menambah tombol palsu. Generator mingguan utama masih melindungi tanggal terkelola; penambahan dilakukan melalui detail tanggal. Melengkapi shift kosong lintas tanggal masih belum selesai.
- Periode DRAFT yang belum berindeks tetap belum berindeks; tidak menetapkan nomor secara prematur. Jika periode PUBLISHED sudah konsisten dan semua shift berindeks, indeks baru = maksimum termasuk shift tertutup + 1. Tidak renumber. DRAFT yang sudah memiliki indeks ditolak sampai rekonsiliasi publikasi. Tidak mempublikasikan periode DRAFT secara resmi.
- Data lama tanpa identitas harian atau kebutuhan/sesi tanpa shift harian diblok secara konservatif. Tidak melakukan rekonsiliasi otomatis. Tidak membuka kembali hari yang seluruhnya ditutup.
- Menggunakan allocator yang sudah ada: heuristik, bukan optimasi global; tidak mengaktifkan shift tambahan per petugas atau rotasi historis baru. Jika tidak ada rantai pelayanan lengkap, tidak menyimpan shift.
- PostgreSQL nyata dan Windows belum diuji. Tes transaksi menggunakan mock, bukan bukti constraint/lock aktual. Kalender dan renderer lengkap dari laptop belum tersedia; patch tidak mengubah renderer bersama. `00_KONTEKS_SIRASA.md` belum ditemukan. Dasar source lokal CLI-VISUAL-001 dan kontrak V1 yang tersedia, bukan HEAD laptop yang terverifikasi.
- Revisi schema untuk jam harian masih harus mengintegrasikan pembaca jam Loket/Poli, kapasitas, check-in/checkout, generator, penggantian, audit dan constraint. Jangan hanya melonggarkan trigger 01G2A; dapat membuat jam UI berbeda dari jam operasional. Tidak ada migration dalam paket ini.

## Bukti workspace pengujian

`python -m pytest -q tests --disable-warnings --maxfail=1`: 595 passed (573 regresi + 22 baru), 2.50s. Kompilasi tiga file kode dan pemeriksaan patch di baseline lokal dilakukan. Tidak ada perubahan pada DB pengguna.
