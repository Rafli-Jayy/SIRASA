# SCHEDULE-COMPLETE-001 — paket preflight kumulatif

**Bukan rilis operasional. Tidak menjalankan SQL, tidak memasang diff ke source aktif, dan tidak mengubah database.** Acuan commit GitHub `b38cfb8e184c1582119a02b37ca70b620e10be9c`, branch `feature/schedule-complete`. `00_KONTEKS_SIRASA.md` belum ditemukan. Standar UI V3.1, kontrak 08 V1, keputusan terbaru dan source GitHub digunakan. Ubah fasilitas pelayanan di luar scope; AUTO-006 tidak diubah.

## Langkah pengguna (root SIRASA)

Ekstrak ZIP. Enam file Poli/monitoring dari dua paket terakhir ikut disertakan karena belum terdapat dalam checkpoint b38cfb8. Jika file tersebut sudah ada, hanya timpa bila identik; hentikan jika berbeda. Paket tidak berisi `.env`, aset, data pasien, schema dump, ataupun migration baru. Tidak perlu mengulang ekstraksi patch lama yang sudah masuk commit b38cfb8.

```powershell
python tools/preflight_schedule_complete_001.py
```

Perintah membaca source **commit** b38cfb8 dari Git lokal, bukan working tree, mengambil patch lama dari commit tersebut, memverifikasi hash blob, kemudian memeriksa dan menerapkan 9 diff berurutan dalam direktori sementara. Dua diff terbaru diambil dari ZIP dengan hash yang diverifikasi. Kompilasi sintaks Python hanya jika seluruh diff cocok; file sementara otomatis dibuang. Tidak menjalankan aplikasi atau import modul, SQL, pytest aplikasi, perubahan branch, atau commit. Bila gagal, kirim seluruh output. Jangan memaksa `git apply`.

Profil default `core` tidak memasukkan usulan hari libur dan versi master. Untuk mengaudit kedua usulan **hanya pada salinan source sementara**, tanpa memberi persetujuan migrasi:

```powershell
python tools/preflight_schedule_complete_001.py --profile all
```

`all` menyimulasikan 11 diff; menggunakan tepat satu varian TIME_EDIT/TIME_COMPAT sesuai profil. Tidak memasang ulang CLOSE, DAY_CLOSE atau CLI-VISUAL-003A karena bagian tersebut sudah masuk source checkpoint. Bila HEAD berubah, tool tetap menguji commit b38cfb8 dan menampilkan pemberitahuan; jangan menganggap HEAD baru diuji. Simpan hasil terminal. Pemeriksaan ini bukan bukti rilis siap.

## Urutan integrasi yang diperiksa
1. Pembaca 004B3; tambahan pembaca generator dan izin.
2. Opsional kandidat holiday; kemudian varian edit jam harian dan kompatibilitas tambah/tutup sesuai profil.
3. Opsional versi master (masih perlu keputusan versi baru dan penggantian pola).
4. Guard rollover, kandidat Loket, Poli, checkout/monitoring.

## Gate database (tidak otomatis, belum dilakukan)
- Source b38cfb8 `scheduling_rules.py` masih memiliki OPEN_TIME 07:00, CLOSE_TIME 21:30, `ShiftWindow` menolak end <= start; generator, pola rutin, izin, penutupan dan UI perlu konsistensi lintas tanggal. Jangan menonaktifkan validasi untuk membuka layanan malam.
- SQL 24h dan issuer masih eksperimen rollback-only; belum ada migrasi permanen 24h yang lengkap. 004B3 dan time edit punya guard berbeda dari SQL eksperimen. Jangan gabungkan dengan mengganti ROLLBACK menjadi COMMIT.
- Setelah approval schema, restore backup ke DB terisolasi `sirasa_24h_test`. Jalankan **terpisah**, seluruh file `sql/diagnostics/test_shift_24h_schema_001_rollback.sql` dan `sql/diagnostics/test_overnight_ticket_001_rollback.sql` sesuai guard dan panduan masing-masing. Keduanya harus diakhiri rollback; jika error, rollback sesi. Jangan jalankan migrasi bernama `sirasa_db` pada DB presentasi untuk mengejar preflight. Jangan salin data riil pasien. Tidak perlu mengubah .env operasional.
- Perlu audit fungsi kapasitas, `validate_new_visit`, `v_public_active_calls`, trigger dan worker voice, lock konkurensi dan seluruh pemanggil API; uji jam normal, shift malam, batas 06:00, reset tanggal pelayanan yang benar, rasio Loket, check-in/out, registrasi, panggilan Poli, rollback, master dan hari libur; uji AUTO-006 di Windows. Dokter belum operasional.
- Tidak ada penghapusan data/rollback otomatis pada DB aktif. Tidak ada izin deploy hanya karena preflight lulus.

## Hasil aktual
- 11 patch lama dalam ZIP sebelumnya dicocokkan hash blob GitHub pada commit b38cfb8, semuanya cocok.
- 15 dari 16 file yang dicek pada rekonstruksi lokal memiliki blob identik dengan GitHub. Dalam subset yang identik, 004B3 lulus untuk 3 dari 8 repository; time edit readers, edit/compat day-close dan holiday, holiday diff, master version diff lulus pada urutan masing-masing. Rollover tidak tersedia sebagai blob identik lokal. Kandidat operasional belum diuji terhadap seluruh source dalam satu checkout. Tidak diklaim sebagai preflight full.
- `python -m pytest -q tests/test_schedule_complete_preflight_001.py tests/test_overnight_poli_candidate_001.py tests/test_overnight_monitor_candidate_001.py`: 67 passed, 11 skipped (exact Git baseline unavailable), termasuk 12 tes tool baru. Python lokal, Git apply fixture, bukan PostgreSQL/Windows. Tool preflight pada commit penuh perlu dijalankan oleh pengguna.
- Keputusan implementasi paket: profil default core untuk menghindari memasukkan usulan schema holiday/versi master dalam skenario default; keduanya masih dapat diperiksa hipotetis dengan all. Ini bukan patch gabungan produksi, dan tidak mengklaim semua fitur selesai.
