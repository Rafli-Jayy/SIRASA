# SCHEDULE-OVERNIGHT-TICKET-001 — uji penerbitan tiket lintas malam

Status **kandidat SQL rollback-only**, belum operasional. Hanya tiga file baru, tidak menimpa source, .env, aset Piper, atau database aktif. Bukan patch kumulatif. `00_KONTEKS_SIRASA.md` tidak tersedia; gunakan kontrak V1 dan revisi terbaru pengguna, dump `SIRASA_SCHEMA_AKTUAL.sql`, migrasi 01G2A dan paket pembaca 004B3, serta source GitHub main `loket_repo.py`/`loket_service.py` yang diperiksa pada turn ini. Checkout Windows aktual belum tersedia.

## Perubahan kandidat

- Fungsi `sirasa.issue_counter_ticket(varchar,bigint,bigint)` tetap memakai kategori, ID attendance, ID counter. Tidak menerima tanggal/jam bebas dari CLI. `v_service_date` berasal dari `duty_assignments.work_date` yang terotorisasi. `effective_shift_window_004b3` menyediakan waktu absolut; snapshot ditutup menolak tiket. Fallback master hanya jika tidak ada snapshot, seperti 004B3. Flag master aktif tetap diperiksa (versi/nonaktif master belum final).
- Sequence `daily_ticket_sequences` memakai tanggal awal tugas; `ON CONFLICT` tetap atomik. Tiket tetap diterbitkan satu kali oleh Loket, trigger membuat queue entry, bukan oleh Kios. Tidak mengubah kategori, kapasitas, prioritas, flow Hadir/Belum Hadir, atau lokasi penerbit.
- Kandidat memperketat validasi attendance (check-in tidak boleh di masa depan terhadap waktu observasi) dan memakai lock SHARE NOWAIT pada master/snapshot + row lock NOWAIT pada attendance/assignment. Uji integrasi dua koneksi dan dampak kontensi belum dijalankan; bila lock konflik, transaksi harus gagal dan UI perlu menangani error dengan benar. Lock luas ini pendekatan sementara, perlu review sebelum rilis.
- QA menguji body kandidat yang sama dengan mengganti satu ekspresi clock menggunakan fungsi sementara `pg_temp.qa_issue_ticket`. Fungsi asli memakai clock DB, tidak ada override waktu publik. Timestamp `issued_at` dalam fixture tetap clock aktual karena default tabel; QA hanya menguji identitas tanggal pelayanan dan penomoran, bukan seluruh transaksi berbasis jam simulasi.
- Fixture memasukkan data fiktif pada 2099-12-31 dan 2100-01-01 dan menguji penolakan sebelum/akhir shift, kategori invalid, counter salah, istirahat, checkout dan snapshot ditutup; perubahan master tidak menggeser snapshot. Menelusuri empat queue entry dan sequence 3/1. SQL mengubah sementara dua constraint jam dan exclusion untuk fixture; bukan revisi schema produksi. Constraint mingguan tidak diubah. Tidak ada reset.

## File baru

- `sql/diagnostics/test_overnight_ticket_001_rollback.sql` — eksperimen terisolasi (DDL + DML + QA + ROLLBACK).
- `tests/test_overnight_ticket_sql_001.py` — pemeriksaan statis kontrak SQL, tidak memerlukan DB.
- `docs/SCHEDULE_OVERNIGHT_TICKET_001_UJI.md` — panduan ini.

## Uji opsional pada salinan database

1. Ekstrak ZIP ke root SIRASA. Jalankan `python -m pytest -q tests/test_overnight_ticket_sql_001.py` (target 9 passed). Tidak memasang perubahan aplikasi.
2. **Jangan pakai database operasional atau mengubah nama database aktif.** Siapkan salinan terisolasi bernama `sirasa_24h_test` dengan data fiktif, baseline dump yang sesuai dan migrasi 01G2A. Script menerima fungsi penerbit versi dump atau 004B3; reader dibuat ulang dari baseline di dalam transaksi. Constraint master/harian harus masih bernama seperti baseline 01G2A. Tidak perlu menjalankan paket eksperimen 24H-SCHEMA dahulu. Hindari koneksi CLI/worker lain. Jika preflight atau DDL gagal, audit definisi aktual dan jangan menghapus guard.
3. Di pgAdmin Query Tool pada salinan itu, buka dan jalankan **seluruh** `sql/diagnostics/test_overnight_ticket_001_rollback.sql`, jangan menjalankan potongan CREATE/ALTER terpisah. Bila berhasil, Messages menunjukkan `PASS: midnight and year boundary...` lalu ROLLBACK. Bila error, jalankan `ROLLBACK;` dan catat pesan. Data fixture dan DDL dibatalkan. **Identity sequence PostgreSQL dapat maju walaupun transaksi rollback**; inilah salah satu alasan wajib menggunakan salinan uji yang bisa dibuang.

## Hasil yang benar-benar diverifikasi

9 tes statis baru lulus. 38 tes sebelumnya (31 interval 004B2 + 7 statis pembaca 004B3) dijalankan ulang dari workspace lama dan lulus. PostgreSQL client/server tidak tersedia, sehingga tidak ada eksekusi SQL atau uji konkurensi. Jumlah 47 tes ini bukan bukti fitur operasional. ZIP diuji integritasnya.

## Blocker rilis

GitHub `loket_repo.py` dan `loket_service.py` masih mengunci/memeriksa penugasan berdasarkan tanggal kalender, serta `queue_summary`, `current_entry`, panggil, registration, pemilihan dokter dan sesi masih mengasumsikan hari ini. `poli_repo.py` juga memakai tanggal kalender. Guard rollover kandidat sebelumnya belum teruji nyata. Karena itu hanya mengaktifkan fungsi SQL di database produksi bisa membuat tiket malam tidak terlihat. Untuk melanjutkan: bawa `work_date` penugasan ke semua query terkait tiket/sesi, cek otorisasi dan interval absolut pada check-in/check-out, jangan ubah identitas tiket saat serah terima; review voice/monitoring, generator, libur dan izin. Tetap pertahankan AUTO-006. Fitur edit master dan jadwal harian serta 24 jam belum dinyatakan selesai. Scope ubah fasilitas telah dikeluarkan. Butuh source ZIP terbaru tanpa rahasia dan hasil uji PostgreSQL sebelum paket final kumulatif.
