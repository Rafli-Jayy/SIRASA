# UI-FLOW-004B3 — Pembaca jam harian kompatibilitas

**Status: kandidat integrasi, belum diuji dengan PostgreSQL nyata. Jangan pasang pada database presentasi sebelum demo.** Tidak ada perubahan menu; kontrak UI V1 dan CLI-VISUAL-002 tetap. Revisi jam bebas/lintas malam dan edit master sudah ACC, tetapi belum diaktifkan. Aturan tanggal antrean setelah tengah malam masih perlu keputusan sebelum perubahan constraint dan operasi malam.

## Lingkup

Migrasi menambah fungsi SQL `sirasa.effective_shift_window_004b3(date,bigint)` dan mengganti badan dua fungsi SQL `available_clinic_slots` dan `issue_counter_ticket` dari dump aktual yang tersedia. Pembaca memilih snapshot `daily_shifts` (tanggal + master ID), fallback master untuk legacy. Ia mengembalikan interval WIB (siap menghitung akhir hari berikutnya); `is_active` tetap flag master, bukan kesiapan ataupun izin tutup shift. Fungsi tiket tetap memakai tanggal kalender dan jam dalam satu hari; tidak membuka layanan lintas malam. Perhitungan kapasitas, otorisasi yang ada, sequence dan nomor tiket, serta row lock penerbitan dipertahankan. Tidak ada perubahan data, constraint, tabel, seed, .env, ataupun aset. Fungsi baru tidak memperbolehkan perubahan jam.

Diff berisi 11 perubahan JOIN pada 8 repository, tanpa perubahan controller atau API service:
- `loket_repo.py`: penugasan dan pencarian shift dokter;
- `poli_repo.py`: penugasan;
- `checkout_repo.py`: penugasan terbuka;
- `admin_monitor_repo.py`: kehadiran, sesi Poli, rincian tugas;
- `admin_repo.py`: penugasan (bukan template mingguan);
- `staff_replacement_repo.py`: detail penugasan;
- `staff_emergency_impact_repo.py`: dampak darurat;
- `schedule_calendar_repo.py`: detail penugasan (query snapshot harian tidak diubah).

## Pemasangan (hanya pada salinan DB uji/maintenance setelah backup)

Prasyarat patch 01G2A, 002A, 004A, CLI-VISUAL-002 dan 004B1/2 sebagai baseline pengembangan. Source 5 repo pertama diperiksa dari GitHub main, 3 lainnya dari salinan lokal 004B1. Periksa source aktual terlebih dahulu; tidak menimpa file lengkap. Tutup seluruh proses aplikasi/worker dan backup source serta DB. Ekstrak ZIP ke root repo. Jalankan `git apply --check patches/UI_FLOW_004B3_READERS.patch`. Jika gagal, hentikan; kirim error, jangan paksa apply. Jangan melanjutkan jika schema atau source lokal berbeda tanpa audit.

Pada DB uji bernama `sirasa_db` (bukan DB demo), jalankan seluruh `sql/migrations/20261126_effective_shift_reader_004b3.sql` di pgAdmin Query Tool sebagai pemilik schema. Guard memeriksa DB, keberadaan tabel, body hash kedua fungsi SQL dari dump (whitespace dinormalisasi), dan kesamaan snapshot/master untuk menjaga perilaku sekarang. Jika gagal, `ROLLBACK;`, jangan edit guard. Migrasi DDL satu transaksi; tidak ada penghapusan data. Kemudian jalankan `sql/diagnostics/verify_effective_shift_reader_004b3.sql`. Bila berhasil, baru jalankan `git apply patches/UI_FLOW_004B3_READERS.patch`. Jika gagal, jangan menjalankan aplikasi sebelum source dan DB kembali konsisten. Jalankan `python -m pytest -q tests/test_effective_shift_reader_004b3.py`. Tes ini hanya memeriksa kontrak teks SQL/diff.

Uji nyata pada DB uji: kalender membaca jadwal lama dan snapshot, login Loket/Poli, check-in dalam shift, penerbitan nomor tiket fiktif dengan data uji, kapasitas dokter, checkout, monitoring, dan pembatalan. Bandingkan perilaku sebelum/sesudah. AUTO-006 tetap. Tidak memakai pasien atau transaksi asli, tidak reset otomatis. Cek pemberian EXECUTE/SELECT bagi role database aplikasi jika permission berbeda; jangan memberi grant luas tanpa audit. Jangan gunakan lintas malam atau edit master sebelum gate integrasi berikutnya.

## Pemulihan

Sebelum ada perubahan snapshot atau patch lanjutan, hentikan aplikasi/worker, backup, jalankan `git apply --reverse --check patches/UI_FLOW_004B3_READERS.patch` dan `git apply --reverse patches/UI_FLOW_004B3_READERS.patch` apabila patch telah diterapkan. Kemudian jalankan `sql/rollback/rollback_effective_shift_reader_004b3.sql`. Rollback mengembalikan kedua definisi fungsi lama dari dump, hanya menghapus pembaca baru tanpa CASCADE, dan menolak rollback jika snapshot/master sudah berbeda atau body fungsi telah berubah. Jika rollback gagal, jangan paksa; cek backup dan kondisi aktual.

## Pengujian yang benar-benar dilakukan

- 7 tes statis paket lulus.
- 659 lulus, 1 skipped pada workspace lokal dengan **3 repository lokal** dipatch; lima repository operasional dari GitHub tidak tersedia sebagai file lengkap pada workspace tersebut. Bukan regresi penuh seluruh diff.
- `git apply --check`, apply dan reverse-check lulus pada fixture potongan source GitHub dan tiga file lokal utuh. Belum diverifikasi pada checkout Windows penuh.
- PostgreSQL tidak tersedia pada container ini; SQL migrasi, rollback, diagnostik dan operasi pasien belum dijalankan. Bukan klaim bahwa SQL sudah berhasil di server.
- `00_KONTEKS_SIRASA.md` tidak ditemukan. Acuan: kontrak UI V1, standar V3.1, dokumentasi 004B2, dump schema aktual, migrasi 01G2A, potongan GitHub main, source lokal 004B1. Tidak mengubah UI atau database live.

## Gate berikutnya

Selesaikan pembaca jam pada input generator/validasi penugasan, semua query yang masih memakai master, status penutupan, penentuan tanggal antrean lintas malam serta rollover. Lalu revisi constraint snapshot dan master dengan migrasi yang diuji, transaksi edit master ber-versi dan penyesuaian pengaturan mingguan; baru aktifkan tombol edit dan shift malam. Jangan menganggap semua pembaca sudah terintegrasi hanya karena patch ini. Pertahankan jam jadwal tersimpan, indeks tetap, jeda 30 menit, H-3 jam normal. Tidak ada perubahan keputusan bisnis lain.
