# SIRASA — 01E1 Doctor Eligibility

Baseline GitHub main `ac662e5db1da4fa19687865b78e4be126ca7ff15` (01D1 dan 01D2). Tipe BIGINT dan nama objek dikonfirmasi pada backup schema 28 tabel tanggal 25 November 2026. Pengujian lokal pengguna menunjukkan 124 unit test lulus dan penugasan Loket 61–65 tersimpan. Tidak ada akses database laptop dari lingkungan pembuat patch.

## File baru
- `sql/migrations/20261125_doctor_eligibility_01e1.sql`: satu tabel, PK gabungan, tiga FK RESTRICT, satu index lookup aktif, satu fungsi dan trigger untuk validasi relasi. Transaksi atomik, preflight, lock/statement timeout. Tidak mengisi data otomatis.
- `sql/diagnostics/verify_doctor_eligibility_01e1.sql`: metadata read-only, jumlah akun, penugasan 61–65 dan pemetaan.
- `sql/diagnostics/test_doctor_eligibility_01e1_rollback.sql`: 7 skenario pengujian PostgreSQL, seluruh insert/update uji dibatalkan dengan ROLLBACK; tanpa perubahan akun atau fasilitas.
- Dokumen ini.

## Pemasangan
1. Backup `sirasa_db` melalui pgAdmin (simpan lokal, jangan commit; backup data dapat berisi hash password). Tutup CLI dan koneksi pelayanan lain pada saat migrasi.
2. Ekstrak ZIP ke root SIRASA. Tidak ada file lama yang perlu ditimpa.
3. Di pgAdmin pilih database **sirasa_db**, Query Tool baru. Buka file migration di atas dan Execute seluruh isi (F5), tanpa menyeleksi potongan. Hasil akhir COMMIT. Jika gagal, jangan ulang otomatis; baca Messages, jalankan `ROLLBACK;` bila transaksi masih aborted, dan laporkan error. Bila tabel sudah ada, gunakan file verifikasi.
4. Query Tool baru: jalankan file verify; periksa jumlah tabel (29 bila baseline 28), 4 view, 13 akun dan 5 penugasan uji bila tidak diubah, 0 pemetaan. pgAdmin dapat menampilkan hanya grid terakhir jika menjalankan banyak SELECT; jalankan per SELECT secara terpisah bila diperlukan.
5. Query Tool baru: jalankan seluruh file test rollback. Di Messages target PASS 1–7 dan ROLLBACK. Bila gagal, jalankan `ROLLBACK;`, laporkan pesan. Jangan menjalankan subset test atau COMMIT. Uji membutuhkan dua Poli aktif belum dipetakan untuk satu dokter, Admin aktif, Loket aktif. Jalankan sebelum pengisian mapping nyata.
6. Jalankan verify kembali: pemetaan tetap 0; akun dan penugasan tetap sama. Jalankan suite unit test 01A–01D2 untuk regression Python.

## Kontrak dan batasan
- Mapping dokter–Poli eksplisit, many-to-many. Tidak ada tebakan spesialisasi berdasarkan nama. Akun dan Poli aktif diperlukan saat mapping diaktifkan. Pemetaan nonaktif tetap tersimpan; metadata awal immutable; updated_at diatur server. `created_by` adalah Admin pencipta, bukan identitas actor setiap perubahan; otorisasi sesi Admin dan activity log perubahan dilakukan di 01E2. DB trigger tidak membuktikan identitas Admin yang benar-benar menjalankan SQL, akses SQL langsung tetap hanya pengelola DB.
- Perubahan role/status master setelah mapping dibuat tidak otomatis menghapus/nonaktifkan mapping; pembacaan efektif 01E2/01E3 harus join akun dan Poli aktif. Proteksi pencabutan mapping terhadap penugasan terbit, pengelolaan actor dan audit, check-in, filter generator, validasi publikasi/penugasan langsung serta sesi Poli baru di tahap selanjutnya. Tidak ada perubahan flow pelayanan atau trigger lama pada 01E1.
- `schema_contract.py` dan `schema_current.sql` belum diubah; ini migration incremental, bukan schema fresh install. Kontrak objek wajib diperbarui bersama integrasi berikutnya. Tidak boleh menggunakan fitur kualifikasi sebagai aturan operasional sebelum 01E3/01E4.
- Tidak ada reset, penghapusan, backfill, perubahan akun, .env atau voice. Tes PostgreSQL harus dijalankan di laptop; tidak ada klaim bahwa migrasi sudah dipasang atau SQL runtime lulus di lingkungan pembuat patch.
