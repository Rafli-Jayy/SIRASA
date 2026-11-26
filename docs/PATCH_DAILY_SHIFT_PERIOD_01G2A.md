# SIRASA — 01G2A Daily Shift & Period Foundation

Baseline: GitHub main `a209620c89a3e6f4ae807f23658d32fb608d8acb`; schema dump 25 November 2026 (28 tabel pada dump, plus migrasi kualifikasi 01E1). Persetujuan ketua: tambah dua tabel, tanpa reset/penghapusan data. Target 31 tabel jika baseline DB 29. Tidak ada file aplikasi di patch ini.

## Instalasi (pgAdmin)

1. Cadangkan database `sirasa_db` (simpan di luar repo, jangan unggah dump yang berisi hash password/rahasia). Pastikan tidak ada operasi pelayanan atau migrasi paralel. Pilih database `sirasa_db`, bukan `postgres`, dan gunakan akun pemilik schema/role migrasi yang berwenang. Jalankan `SELECT current_database();` untuk memastikan.
2. Ekstrak ZIP ke root SIRASA. Buka **seluruh** `sql/migrations/20261125_daily_shift_period_01g2a.sql` di Query Tool. Jalankan sekali dengan F5, bukan potongan terpisah. Harus berakhir `COMMIT` tanpa ERROR. Script berhenti jika objek tujuan sudah ada atau prasyarat hilang; jangan gunakan DROP/reset untuk memaksa. Jika gagal dan transaksi masih aborted, jalankan `ROLLBACK;` lalu kirim ERROR pertama. Jika timeout karena lock, jangan paksa putus sesi pelayanan.
3. Buka seluruh `sql/diagnostics/verify_daily_shift_period_01g2a.sql`; jalankan. Periksa hasil tiap SELECT (pgAdmin bisa hanya menampilkan result set terakhir). Bila perlu jalankan SELECT satu per satu. Target 31 tabel dan dua tabel baru kosong. Hitungan tabel/data lama harus tetap sesuai sebelum migrasi.
4. Buka seluruh `sql/diagnostics/test_daily_shift_period_01g2a_rollback.sql`; jalankan. Periksa tab Messages: PASS 01–17; PASS 18–19 jika ada pasangan master shift dengan konflik/jeda <30 menit, selain itu SKIP 18–19. ROLLBACK harus selesai. Fixture hanya di dua tabel baru; negative explicit identity IDs tidak menaikkan sequence. Jika FAIL, jangan commit transaksi; jalankan ROLLBACK. Jalankan verifikasi kembali untuk memastikan kedua tabel kosong.
5. Tidak ada perubahan menu pada 01G2A. Tidak perlu `git apply`, seed, atau memasang ulang aplikasi. Jika hasil valid, commit ke GitHub sebagai checkpoint. Jangan commit backup DB.

## Aturan fondasi

- Periode unik per Senin; akhir tepat Minggu. Status DRAFT/PUBLISHED; publikasi parsial menggunakan `published_from`. DRAFT tidak memiliki metadata terbit. Metadata publikasi yang sudah terbit tetap. Creator/publisher harus merujuk ADMIN aktif ketika dicatat; ini bukan pengganti autentikasi dan audit service.
- Daily shift unik per `(work_date, shift_id)` dan `(work_date, shift_index)`; indeks NULL di draft yang belum diindeks, positif dan tidak dapat diubah setelah ditetapkan. Jam lokal 07:00–21:30, start < end, snapshot awal sama dengan master aktif. Jam snapshot dibekukan pada tahap ini. Shift TERBUKA pada tanggal yang sama tidak dapat overlap atau berjarak kurang dari 30 menit, melalui exclusion constraint GiST pada rentang `[mulai, akhir+30 menit)`. DITUTUP mempertahankan identitas/indeks dan tidak masuk constraint jeda. Status TERBUKA adalah status rencana, bukan kesiapan pasien.
- FK menjaga master, periode, dan akun; identitas dan metadata penciptaan tidak boleh berubah. Baris periode terbit dan shift berindeks tidak dapat dihapus dengan DELETE biasa. Constraint tidak menggantikan hak akses DB; DDL/TRUNCATE oleh pemilik DB di luar kontrak.
- Draft dapat menyiapkan indeks dalam transaksi publikasi nanti. Periode hanya dapat terbit jika seluruh shift yang ada telah memiliki indeks dan berada dalam cakupan `published_from` sampai Minggu. 01G2A tidak menghitung urutan pertama/indeks berikutnya; jangan isi indeks manual. Rank operasional belum dibuat (01G2B). Tidak ada trigger/kolom baru pada tabel lama. Penugasan lama tidak ditandai terbit atau di-backfill.

## Batasan dan pengujian

- SQL ini belum dijalankan pada PostgreSQL di lingkungan pembuat patch; pemeriksaan statis dan integritas ZIP saja. Script rollback adalah pengujian yang harus dijalankan pengguna, bukan laporan PASS aktual. Uji konkurensi belum dilakukan.
- Tidak ada jalur UI/service yang menulis dua tabel baru. Jangan mengubah status/jam/publikasi dengan SQL manual di luar fixture. Constraint belum menilai H-8, kebutuhan efektif, kuota, kehadiran, dan kelayakan publikasi, serta belum menyambungkan `duty_assignments`, `clinic_sessions`, atau override. Status publikasi di tabel baru bukan bukti jadwal operasional lengkap tanpa integrasi 01G5. Perubahan master lama tidak otomatis menyinkronkan snapshot. Rekonsiliasi data historis/master nonaktif dan konflik lama memerlukan review pada 01G2C, bukan pengubahan data otomatis.
- Kunci parent saat penulisan anak mengurangi race pada transaksi biasa READ COMMITTED; belum ada bukti uji konkurensi/isolasi lain. Service publikasi nanti perlu urutan lock yang konsisten, validasi ulang dan audit atomik.
- Tahap lanjut 01G2B: aturan pure indeks permanen, alokasi dan rank; 01G2C rekonsiliasi lama; 01G2D service/UI; 01G2E integrasi. Schema contract source lama perlu diselaraskan setelah audit.
