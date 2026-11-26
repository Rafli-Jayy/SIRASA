# SCHEDULE-HOLIDAY-001 — kandidat, belum siap produksi

**Jangan pasang atau jalankan migrasi sebelum ACC schema dan pengujian DB salinan.**
Patch didasarkan pada rekonstruksi `/tmp/sirasa_qa` dari ZIP patch proyek, termasuk SCHEDULE-CLOSE-001 dan SCHEDULE-DAY-CLOSE-001. Source Windows terakhir belum tersedia; `00_KONTEKS_SIRASA.md` tidak ditemukan. Kontrak 08 V1 menjadi dasar.

## Lingkup
- Menu harian: Tetapkan hari libur, alasan, preview dan satu konfirmasi.
- Tanggal libur dapat dicatat tanpa shift tersimpan. Bila ada shift terbuka, penutupan, pembatalan penugasan, audit dan pencatatan hari libur berada dalam satu transaksi dengan lock penjadwalan dan operasional yang sudah ada.
- H-1 jam sebelum yang lebih awal dari indeks 01 atau shift terbuka terawal. Untuk DRAFT tanpa indeks dipakai shift tersimpan terawal. Untuk hari kosong dipakai pembukaan dari kebijakan rutin/weekly demand yang berlaku; jika tanpa acuan, hari ini ditolak dan tanggal mendatang memakai batas 23:00 hari sebelumnya. Dua fallback ini konservatif, **usulan yang memerlukan ACC**, bukan aturan lama yang sudah disepakati.
- Tidak mengubah master, pengaturan rutin, hari lain, tiket atau pasien. Semua riwayat tiket, sesi Poli dan check-in pada tanggal target memblokir libur. Kebutuhan positif tanpa shift harian terbuka juga memblokir libur. Tidak ada pembatalan libur pada tahap ini.
- Generator aktif ROUTINE/FLOW-004 membaca libur sebagai tanggal dilindungi (`LIBUR`); kalender menunjukkan hari libur. Jalur generator legacy tidak diselaraskan penuh, trigger diusulkan untuk menolak penulisan jadwal baru, bukan menjamin preview legacy bersih. Jangan memakai jalur legacy atau writer SQL langsung. Integrasi shift malam/24 jam belum termasuk.

## File
Baru: `app/repositories/holiday_repo.py`, `app/services/holiday_service.py`, `tests/test_holiday_001.py`, `sql/migrations/20261126_operational_holidays_001.sql`. Patch untuk enam file existing: `shift_closure_service.py`, `routine_allocation_repo.py`, `routine_allocation_service.py`, `schedule_calendar_service.py`, `admin_schedule_flow_004.py`, `admin_schedule_layout.py`. Tidak ada `.env`, data seed, aset suara atau reset.

## Instalasi — hanya setelah ACC dan pada salinan DB
1. Backup schema + data melalui pgAdmin, hentikan CLI dan worker. Buat salinan database, jangan gunakan database presentasi. Prasyarat: 01G2A dan ROUTINE-002A telah terpasang, patch SCHEDULE-DAY-CLOSE-001 sudah diterapkan, CLI-VISUAL-002 tersedia.
2. Ekstrak ZIP ke salinan source, cek `git apply --check patches/SCHEDULE_HOLIDAY_001.patch`. Bila gagal, berhenti; jangan force apply.
3. Review SQL. Di Query Tool database salinan, cek `SELECT current_database(), to_regclass('sirasa.daily_shifts'), to_regclass('sirasa.routine_service_policies'), to_regclass('sirasa.operational_holidays');`. Dua tabel pertama harus ada, holidays belum ada. SQL membuat satu tabel dan trigger perlindungan di tabel terkait. Jangan menjalankan SQL jika prasyarat belum terpenuhi. Setelah review dan ACC, jalankan **seluruh** `20261126_operational_holidays_001.sql` sekali. Transaksi eksplisit, tidak reset data.
4. Pada source salinan jalankan `git apply patches/SCHEDULE_HOLIDAY_001.patch`, kemudian `python -m pytest -q tests/test_holiday_001.py` dan `python -m app.launcher`. Jangan mengaktifkan kode sebelum migrasi di salinan karena kalender akan membaca tabel baru.
5. Uji lewat Admin: pilih tanggal kosong mendatang, tetapkan hari libur, konfirmasi, pastikan status kalender; generate periode yang mencakup tanggal itu, pastikan tidak ada jadwal baru pada tanggal libur. Uji tanggal terjadwal dengan dua shift, pastikan seluruh penugasan ditutup dan audit tercatat; uji tanggal dengan tiket/check-in, pastikan ditolak dan tidak ada perubahan. Uji penulisan bersamaan (dua sesi Admin), kasus lock timeout, generator legacy, hak akses, rollback bila salah satu shift gagal. Periksa juga alur Loket/Poli pada tanggal biasa dan saat libur. Uji database nyata ini belum dilakukan.
6. Verifikasi read-only `SELECT service_date, reason, created_at FROM sirasa.operational_holidays ORDER BY service_date;`. Pastikan tidak ada `TERBUKA`/`TERJADWAL` dan override positif pada tanggal libur. Jangan menghapus tabel jika sudah ada riwayat libur. Untuk rollback uji, kembalikan **salinan** dari backup dan pulihkan versi kode; tidak ada rollback destruktif otomatis.

## Hasil lokal
26 tes baru lulus (uji Python dan simulasi transaksi, bukan PostgreSQL). Dalam gabungan 135 tes terpilih: 134 lulus, 1 gagal. Kegagalan `test_ui_save_confirmed_and_show_saved` akibat `_load_week_snapshot` tidak dapat diimpor dari `scheduling_inputs_service`; kegagalan sama direproduksi pada rekonstruksi sebelum perubahan. Kompilasi Python berhasil. Renderer penuh dan PostgreSQL tidak tersedia dalam workspace ini. SQL baru belum dijalankan, trigger dan konkurensi belum diuji secara nyata; tidak ada klaim siap produksi. Jika patch apply gagal pada checkout terbaru, perlu source aktual.
