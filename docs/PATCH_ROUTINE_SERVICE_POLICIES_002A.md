# ROUTINE-002A — fondasi penyimpanan pengaturan pelayanan rutin

ACC: pengguna menyetujui dua tabel baru. Tidak ada ALTER/UPDATE/DELETE pada tabel produksi lama dalam migrasi. Tidak ada backfill, reset, seed, perubahan master Siang, atau penugasan baru.

## Cara pasang
1. Backup database dan tutup terminal SIRASA lain. Buka pgAdmin Query Tool pada `sirasa_db` sebagai pemilik schema.
2. Jalankan seluruh file `sql/migrations/20261125_routine_service_policies_002.sql` sekali. Bila error, lakukan ROLLBACK dan kirim pesan error. Jangan ulang jika objek sudah terbentuk.
3. Jalankan `sql/diagnostics/verify_routine_service_policies_002.sql`. Target 33 tabel jika baseline masih 31; dua tabel baru kosong, jumlah data lama tidak berubah. Verifikasi sebelum dan sesudah jika perlu.
4. Jalankan seluruh `sql/diagnostics/test_routine_service_policies_002_rollback.sql` dalam satu eksekusi. Target 11 PASS dan ROLLBACK. Uji menambah master fiktif hanya dalam transaksi yang dibatalkan; sequence ID PostgreSQL dapat tetap maju. Jika gagal, ROLLBACK. Jalankan verifikasi lagi.

## Kontrak versi
- effective_from tanggal mendatang (WIB), unik. Versi efektif untuk tanggal target adalah versi tersegel dengan effective_from terbaru yang tidak melebihi tanggal target. Tidak membuat versi otomatis atau menafsirkan pola lama sebagai kebijakan baru.
- Satu transaksi: INSERT versi belum tersegel, INSERT pilihan hari/shift dengan snapshot jam dari master aktif, UPDATE sealed_at, audit (service mendatang), COMMIT. Deferred constraint mencegah versi separuh tersimpan.
- Pilihan hari berbeda diperbolehkan. Tidak memilih hari berarti tidak ada shift rutin, bukan libur global. Minimal satu shift dalam seminggu. Jeda minimal 30 menit di hari yang sama, jam 07:00–21:30. Versi yang tersegel immutable; perubahan melalui versi baru dengan tanggal berbeda.
- Snapshot tidak mengubah master. Generator berikutnya wajib memeriksa master yang berubah/nonaktif, H-8, izin, kualifikasi, aturan 1 shift/hari, jadwal khusus/terbit dan konflik sebelum membuat penugasan. Konfigurasi bukan publikasi.
- Keputusan yang belum dibahas: penggantian versi yang sudah dijadwalkan pada tanggal efektif sama, tanggal berlaku sebelum versi mendatang lain, serta konfigurasi seluruh minggu tutup. Versi ini tidak menyediakan pengeditan atau penghapusan versi yang sudah tersimpan; kebijakan koreksi harus dibahas sebelum UI penyimpanan produksi. Hak akses runtime/grant untuk dua tabel baru perlu diperiksa sesuai akun DB aplikasi.

## Batasan
Hanya migrasi schema, diagnostik, tes rollback, panduan. Belum ada repository/service penyimpanan, integrasi UI, generator otomatis atau pengubahan master. SQL disusun berdasar dump schema aktual, migrasi 01G2A dan patch ROUTINE-001. Tidak ada PostgreSQL server pada lingkungan pembuatan; SQL belum dieksekusi dan hasil PASS belum dapat diklaim. File 00_KONTEKS_SIRASA.md tidak ditemukan.
