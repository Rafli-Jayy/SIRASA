# AUTO-SCHEDULE-001 — Patch Kandidat Penugasan Otomatis ADMIN

**Status:** patch kandidat, belum dipasang pada laptop pengguna atau repository GitHub, belum diuji pada PostgreSQL nyata.

**Basis yang dibaca:** `Rafli-Jayy/SIRASA`, branch `main`, HEAD `c038096604050726627c709536b22debcebe7eba` (23 Nov 2026); modul `admin_controller.py`, `admin_schedule.py`, `admin_service.py`, `admin_repo.py`, `schedule_service.py`, `schedule_repo.py`.

## Tujuan
ADMIN tidak perlu memilih nama petugas dan menambahkan jadwal mingguan satu per satu. ADMIN cukup memilih role, shift/lokasi (opsional, bisa semua), tanggal, hari layanan, kebutuhan petugas per slot, maksimal hari kerja, dan minimal jeda antarshift. Sistem memilih petugas aktif secara deterministik, membuat preview, lalu hanya menyimpan setelah konfirmasi.

**Alur:** ADMIN → `03 Jadwal & Penugasan` → `01 Buat Jadwal Otomatis` → pilih role → atur parameter → preview → setujui → `duty_assignments` dibuat dalam satu transaksi.

## Isi ZIP / file yang ditambah

- `app/ui/admin_auto_schedule.py` — UI formulir, preview, konfirmasi, rincian.
- `app/services/auto_schedule_service.py` — validasi role/parameter, pembagian jadwal, anti-bentrok, pemerataan sederhana, transaksi, verifikasi ulang preview.
- `app/repositories/auto_schedule_repo.py` — pembacaan DB dan penyimpanan terparameterisasi memakai repository yang ada.
- `PASANG_PATCH.py` — **mengintegrasikan menu** ke file `app/ui/admin_controller.py` dengan tiga anchor ketat dan membuat backup; tidak menimpa file baru yang sudah ada.
- `tests/test_auto_schedule.py` — 14 pengujian dengan fixture/fake DB; tidak membuat database sungguhan.

**File existing yang berubah jika pemasangan berhasil:** `app/ui/admin_controller.py` saja. Script membuat `app/ui/admin_controller.py.before_AUTO-SCHEDULE-001` sebelum menulis. Modul Admin lain, Loket, Poli, Dokter, trigger, skema, `.env` dan aset voice tidak disentuh.

## Instalasi aman (salinan source/branch pengujian dahulu)

1. Backup folder source atau buat branch uji dari `main` terbaru. Simpan pekerjaan lokal yang belum di-commit; **jangan reset/drop DB**.
2. Ekstrak ZIP ini ke folder terpisah (jangan ekstrak menimpa source secara langsung).
3. Dari terminal di root proyek SIRASA, jalankan:

   ```bash
   python <LOKASI_FOLDER_PATCH>/PASANG_PATCH.py .
   ```

   Ganti `<LOKASI_FOLDER_PATCH>` dengan path hasil ekstraksi ZIP di komputermu.
4. Installer memeriksa anchor `admin_controller.py` dan menolak jika kode tidak cocok, file baru sudah ada, atau pemasangan pernah dilakukan.
5. Jalankan aplikasi: `python -m app.launcher --client` untuk client tanpa worker voice lokal, atau entrypoint normal sesuai setup laptopmu.
6. Login **ADMIN** → `03 Jadwal & Penugasan` → `01 Buat Jadwal Otomatis`.

Tidak ada migrasi SQL yang perlu dijalankan untuk patch kode ini. **Namun ketika ADMIN menekan "Ya, simpan penugasan", aplikasi akan INSERT penugasan harian dan audit log pada database yang sedang terhubung; gunakan DB/salinan pengujian terlebih dahulu.** Untuk pilihan DOKTER, sesi Poli yang diperlukan juga dapat dibuat menggunakan mekanisme repository lama.

## Parameter

- **Role:** LOKET/POLI/DOKTER, satu kelompok per operasi (bukan pilih nama petugas).
- **Shift/lokasi:** seluruh master aktif atau satu shift/lokasi tertentu. Lokasi diambil dari counter, clinic, atau room sesuai role.
- **Tanggal:** hari ini atau sesudahnya, maksimal 31 hari; awalnya tujuh hari.
- **Hari layanan:** angka 1=Senin hingga 7=Minggu, dipisah koma; default `1,2,3,4,5`.
- **Kebutuhan petugas per lokasi/shift:** default 1; POLI boleh 1–3; LOKET dan DOKTER harus 1 (lokasi masing-masing punya unit kerja eksklusif).
- **Maks. hari kerja per 7 hari:** default 5. Dihitung sebagai hari berbeda dalam jendela bergulir tujuh hari, termasuk penugasan lama yang masih berstatus TERJADWAL.
- **Jeda minimal antarshift:** default 12 jam; bisa 0–24 jam sesuai aturan yang akan kamu setujui. **Ini parameter contoh proyek, bukan klaim standar hukum ketenagakerjaan.**

## Proteksi

- Preview murni baca. **Tidak ada penugasan dibuat saat membuka menu/preview/refresh/login** oleh modul baru.
- Data lama, termasuk entri yang pernah dibatalkan, tidak diubah, tidak dihidupkan kembali, dan diperhitungkan dalam pengecekan bentrok.
- Pola jadwal mingguan lama dibaca sebagai reservasi; generator lama tetap tersedia. Data sumber lama yang bertabrakan dapat menyebabkan preview tidak bisa disimpan (perlu penanganan terpisah, bukan override diam-diam).
- Bila ada slot yang tidak dapat diisi atau masalah, **seluruh usulan tidak dapat disimpan**. Tidak ada jadwal setengah lengkap.
- Sebelum INSERT: kunci tabel memakai fasilitas dari `schedule_repo.lock_generation`, baca ulang snapshot, verifikasi plan identik; INSERT dan audit dalam transaksi yang sama.
- Pilihan Dokter tetap **hanya penjadwalan**, bukan mengaktifkan dashboard Dokter atau mengubah kesiapan pasien/dokter.

## Yang sengaja belum dicakup / perlu persetujuan terpisah

- Algoritme pemerataan masih heuristik sederhana, **bukan optimizer global**. Bisa gagal mengisi jadwal walaupun kombinasi lain secara matematis mungkin ada.
- Belum ada aturan preferensi pribadi, cuti, libur nasional, pengganti petugas, rotasi khusus kompetensi atau optimisasi rumah sakit nyata.
- Shift lintas tengah malam tidak didukung; preview akan menolak.
- Perubahan parameter **tidak disimpan secara permanen**; admin memasukkan parameter lagi pada periode berikutnya. Menyimpan aturan otomatis berulang membutuhkan rancangan persistensi dan persetujuan DB terpisah.
- Generator mingguan lama tetap otomatis dijalankan ketika Admin login sebagaimana source lama. Tidak dihapus. Jika ada template lama yang bertabrakan, atur dulu lewat rancangan bisnis terpisah.
- Semua lokasi/shift aktif mungkin bukan berarti operasional setiap hari. Sebelum konfirmasi, pilih shift/lokasi serta hari layanan yang benar.
- Tidak ada verifikasi skema database lokal pengguna dan trigger/constraint aktual; mungkin memerlukan perbaikan kompatibilitas setelah uji integrasi. **Jangan mengubah skema tanpa persetujuan.**

## Tes (di folder ZIP)

```bash
python -m compileall -q app
python -m unittest discover -s tests -v
```

Pada lingkungan pembuatan patch: sintaks Python lolos, 14 unit/mock tests berhasil, serta instalasi pada *folder tiruan* berhasil dan pemasangan kedua ditolak. **Belum diuji lewat UI nyata, Windows, PostgreSQL, ataupun data seed laptop pengguna.**

### Skenario uji integrasi wajib

1. Role ADMIN benar, dan role selain ADMIN ditolak.
2. Pilih Loket, satu lokasi, satu shift, tiga hari; lihat preview nama/tanggal, kemudian uji simpan pada DB test.
3. Jalankan preview yang sama lagi; data tidak tergandakan.
4. Coba kekurangan petugas; pilihan simpan tidak tersedia.
5. Uji jadwal mingguan lama, manual harian, dan penugasan dibatalkan; jangan overwrite.
6. Uji dua terminal Admin memproses jadwal beririsan bersamaan; hanya satu hasil konsisten.
7. Untuk Dokter, verifikasi pembuatan `clinic_sessions` dan validasi trigger, tanpa menyentuh layanan Dokter.
8. Regresi Loket AUTO-006, menu Poli, check-in/check-out, dan voice tetap.

## Rollback source (tidak mengubah data DB)

1. Tutup aplikasi SIRASA.
2. Kembalikan `app/ui/admin_controller.py` dari `app/ui/admin_controller.py.before_AUTO-SCHEDULE-001`.
3. Hapus **hanya** tiga file baru `app/ui/admin_auto_schedule.py`, `app/services/auto_schedule_service.py`, `app/repositories/auto_schedule_repo.py` jika memang milik patch ini.
4. Catatan: rollback source **tidak menghapus penugasan yang mungkin sudah tersimpan lewat UI**. Tidak ada reset data otomatis; koreksi data harus dibahas dan disetujui secara terpisah.

## Status

- Rancangan/kebutuhan: disetujui untuk pembuatan kandidat melalui percakapan.
- Patch ZIP: dibuat; belum dipasang ke proyek pengguna.
- Uji otomatis lokal: 14/14 mock/unit lolos.
- Uji PostgreSQL nyata/Windows: belum.
- GitHub commit/PR/merge: belum dilakukan.
