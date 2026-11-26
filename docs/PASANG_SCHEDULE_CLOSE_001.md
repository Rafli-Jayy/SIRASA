# SIRASA — SCHEDULE-CLOSE-001 (kandidat parsial SCHEDULE-COMPLETE-001)

**Belum patch gabungan lengkap.** Menambahkan satu tindakan fungsional pada tanggal/shift yang sudah tersimpan: Tutup shift normal, sebelum mulai. Tidak mengaktifkan perubahan jam, edit master terpakai, 24 jam, lintas malam, fasilitas terpilih atau hari libur eksplisit. Tidak ada migrasi. Jangan menganggap pengujian mock membuktikan operasi PostgreSQL nyata.

## Prasyarat dan pemasangan
Baseline patch UI-FLOW-002A, 002B/003, CLI-VISUAL-001, 004A, CLI-VISUAL-002, serta database yang sudah memiliki `daily_shifts`, `scheduling_periods`, pengaturan rutin, kebutuhan dan kelayakan dokter. CLI-VISUAL-003A tidak mengubah file controller kalender yang dipatch. Patch 004B3 **tidak wajib** untuk penutupan normal dengan jam snapshot sama dengan master. Sumber Windows terbaru tidak tersedia; kalender berhasil direkonstruksi dari ZIP sebelumnya, bukan checkout Windows. `00_KONTEKS_SIRASA.md` tidak ditemukan. Dasar: kontrak UI V1, standar V3.1, dump schema aktual dan migrasi 01G2A. Jangan pasang langsung pada database presentasi sebelum uji salinan database.

1. Tutup aplikasi/worker; buat backup source dan DB. Ekstrak ZIP di root SIRASA. Dua file Python baru dan satu file tes ditambahkan; satu controller diubah melalui diff.
2. PowerShell: `git apply --check patches/SCHEDULE_CLOSE_001.patch`. Jika tidak lulus, hentikan, jangan force/--reject. Kirim output dan source controller lokal tanpa rahasia.
3. `git apply patches/SCHEDULE_CLOSE_001.patch`
4. `python -m pytest -q tests/test_shift_closure_complete_001.py` (target 27 passed).
5. Pada DB uji, jalankan `python -m app.launcher`.

## Uji CLI/DB yang belum dilakukan
- Admin → Jadwal & Penugasan → Lihat & Ubah Jadwal → pilih tanggal → pilih shift → Tutup shift. Gunakan tanggal uji mendatang, shift terkelola, tanpa sesi/check-in/pasien aktif.
- Masukkan alasan minimal 3 karakter; pilih Kembali pada preview untuk membatalkan. Pastikan tidak ada perubahan.
- Ulang, periksa dampak, konfirmasi. Halaman detail diperbarui menjadi Ditutup. Kembali ke jadwal harian. Periksa shift lain tetap, ID/index/jam tetap, seluruh penugasan aktif shift target berubah DIBATALKAN tanpa menghapus baris, kebutuhan fasilitas target menjadi 0. Audit per baris dan shift tercatat. Tidak mengubah master/pola rutin/pasien.
- Uji penolakan saat batas H-3 lewat, check-in/sesi target sudah ada, pasien tanggal itu aktif atau jadwal berubah. Jangan gunakan pasien nyata. Periksa login Loket/Poli, shift tertutup tidak muncul sebagai penugasan aktif; lakukan percobaan check-in yang telah terbuka sebelum penutupan. Trigger existing memeriksa status penugasan. Periksa generator dan monitoring tidak menawarkan kembali kebutuhan shift tertutup.
- Penutupan adalah perubahan data sungguhan, bukan simulasi. Jangan uji pada jadwal demo yang ingin dipertahankan. Tidak ada buka kembali otomatis. Reverse patch hanya mengembalikan kode, BUKAN data yang sudah ditutup. Untuk pemulihan gunakan salinan/backup uji, jangan reset DB aktif.

## Perubahan
- `app/repositories/shift_closure_repo.py`: lock konfigurasi/publikasi dan transaksi operasional, baca kewajiban pasien, UPDATE status penugasan, UPDATE/INSERT kebutuhan nol, UPDATE status daily_shifts. Semua nilai query parameterized.
- `app/services/shift_closure_service.py`: validasi role/akun, batas H-3, alasan, snapshot, sesi/check-in/pasien; preview read-only, revalidasi dengan lock dan cutoff sebelum commit; audit dan notifikasi. Tidak menghapus penugasan, tidak mengubah jam atau indeks.
- `patches/SCHEDULE_CLOSE_001.patch`: controller kalender; tambah tindakan Tutup shift pada shift terkelola terbuka yang masih memenuhi batas waktu, satu konfirmasi setelah preview. UI memakai Page/Field dan tema existing.
- `tests/test_shift_closure_complete_001.py`: 27 tes aturan/layanan (mock transaksi), bukan uji PG.

## Batasan/keputusan konservatif
- Jika ada kewajiban pasien aktif pada **tanggal yang sama**, seluruh penutupan normal ditolak karena tiket belum memiliki referensi tujuan shift yang andal. Shift yang memiliki riwayat check-in/sesi target juga ditolak. Tidak menghapus data pasien atau memindahkan penugasan otomatis. Shift legacy tanpa identitas/snapshot tidak sama dengan master atau tanpa kebutuhan/penugasan perlu audit. Tidak ada jalur darurat/bypass.
- Lock tabel yang luas bersifat konservatif dan berpotensi timeout/deadlock dengan transaksi pelayanan. Existing lock_timeout 3 detik; aplikasi harus membatalkan transaksi jika gagal. Belum diuji konkurensi PostgreSQL nyata. Tidak ada pekerjaan background.
- Tidak mengubah aturan H-3/jeda 30 menit atau AUTO-006. Jangan aktifkan shift lintas malam sebelum kontrak nomor antrean/rollover dan integrasi pembaca diselesaikan. Tidak mengklaim generator atau reader lama telah diuji end-to-end.
- Menyimpan penutupan hanya satu shift, bukan menetapkan libur resmi. Hari libur H-1 jam dan pembatalannya masih memerlukan desain representasi dan pengujian.

## Bukti uji pada sesi ini
- `python -m pytest -q tests/test_shift_closure_complete_001.py tests/test_shift_change_004b1.py tests/test_operational_shift_window_004b2.py tests/test_scheduling_rules_01a.py`: 106 passed (27 baru, 79 regresi terpilih), 0.16s pada rekonstruksi subset source. Tes PostgreSQL dimock. Sempat ada mismatch repository dari urutan ekstraksi ZIP; diperbaiki untuk workspace uji dengan file dari ZIP 01E3, bukan perubahan yang dipaketkan.
- Import service, kompilasi tiga file Python, apply-check/apply/reverse-check diff pada controller baseline hasil rekonstruksi lulus. Bukan uji checkout lengkap, Windows, DB live, atau acceptance lintas role. Tidak ada DB pengguna yang diakses/diubah. Tidak menyertakan .env, data dump, aset, seed, atau source lain.
