# SCHEDULE-24H-SCHEMA-001 — eksperimen constraint

Status: kandidat SQL rollback-only, bukan patch operasional. Tidak mengubah UI, layanan, antrean, source aktif, atau database produksi. Tidak menggantikan patch sebelumnya. File baru: `sql/diagnostics/test_shift_24h_schema_001_rollback.sql` dan panduan ini.

## Keputusan yang dipertahankan
- Waktu bebas 00:00–23:59; jam mulai sama dengan selesai ditolak. Jam selesai lebih kecil berarti tanggal berikutnya. Waktu 24:00 PostgreSQL sengaja ditolak agar kompatibel dengan Python `datetime.time` (gunakan 00:00).
- Jeda 30 menit lintas tanggal termasuk Minggu–Senin. Tepat 30 menit diperbolehkan. Shift ditutup tidak memblokir rentang harian. Tidak mengubah identitas shift dan jadwal lama.
- Hari libur belum terpasang; perubahan fasilitas dikeluarkan dari scope.

## Uji opsional — tidak diperlukan untuk presentasi
1. Jangan jalankan pada `sirasa_db` aktif. Buat salinan database terisolasi dengan nama `sirasa_24h_test`, dari backup schema/data fiktif yang sesuai dan sudah memiliki migrasi 01G2A/002A. Jangan menyalin kredensial atau data nyata ke luar perangkat. Jangan mengubah `.env` aplikasi aktif.
2. Ekstrak file ke root SIRASA. Buka Query Tool pgAdmin yang terhubung ke database uji, jalankan **seluruh** `sql/diagnostics/test_shift_24h_schema_001_rollback.sql`. Script memeriksa prasyarat, mengganti constraint di dalam transaksi, lalu menggunakan tabel temporer untuk skenario konflik. Tidak ada COMMIT. Jika error, jalankan `ROLLBACK;` dan hentikan, jangan menghilangkan guard.
3. Bila berhasil, Messages akan memuat `PASS: interval lintas hari...` dan transaksi diakhiri rollback. Tidak ada schema atau data permanen yang diubah. Jika constraint baru menemukan pola historis yang bentrok, itu blocker yang harus dibahas; jangan hapus jadwal.

## Hasil dan batasan
SQL ditulis berdasarkan dump schema dan migrasi 01G2A/002A yang tersedia, belum dieksekusi: PostgreSQL server/client tidak tersedia di lingkungan ini. Uji Python interval 004B2 dijalankan ulang terpisah, bukan uji SQL. Tidak ada klaim bahwa DDL atau aplikasi 24 jam bekerja. `00_KONTEKS_SIRASA.md` tidak tersedia. Source Windows terbaru belum tersedia.

## Penghalang rilis yang belum selesai
- Sinkronkan generator, rutin, penjadwalan petugas, check-in, checkout, monitoring dan validasi H-3 dengan interval yang membawa tanggal akhir; review transisi kebijakan rutin efektif serta jeda terhadap jadwal tetangga aktual.
- Selaraskan Loket, Poli, issue_counter_ticket, available_clinic_slots, voice dan rollover. Dump memperlihatkan ticket menggunakan tanggal kalender v_today, dan log rollover menunjukkan tiket hari sebelumnya dibatalkan. Jangan mengaktifkan overnight hanya dengan DDL.
- Usulan kontrak untuk disetujui: shift 22:00–06:00 tanggal D tetap beridentitas tanggal D; tiket baru selama shift malam itu menggunakan service_date D dan melanjutkan sequence D; tiket yang sudah ada tidak berubah; rollover tidak membatalkan tiket selama shift tersebut berjalan, dan kasus aktif tetap dilindungi setelah selesai. Shift berikutnya memakai tanggal awalnya sendiri. Ini keputusan yang belum diterapkan, bukan kontrak yang sudah di-ACC.
- Perlu checkout aktual terbaru, schema-only setelah patch terpasang, uji PostgreSQL nyata termasuk publikasi/izin/antrean lintas hari, serta uji CLI Windows sebelum rilis. Jangan memasang DDL produksi dari file eksperimen ini.
