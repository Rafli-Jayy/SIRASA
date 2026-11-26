# SIRASA — 01G2C Rekonsiliasi draft shift harian

Baseline: GitHub `a209620c89a3e6f4ae807f23658d32fb608d8acb`, patch 01G2A (SQL, user reported 19 PASS) dan 01G2B (user reported 364 PASS). Hash source scheduling_inputs_repo, scheduling_inputs_service dan scheduling_rules dicocokkan dengan GitHub. File 00_KONTEKS_SIRASA.md tidak ditemukan; acuan tambahan master status, standar UI V3.1, schema aktual dan SQL 01G2A.

## Scope
Utilitas terminal transisi, bukan menu permanen Admin. Input minggu eksplisit (1–8 minggu unik, dinormalisasi Senin–Minggu). Mengelompokkan semua status penugasan lama dengan tanggal/master shift; perlu setidaknya satu TERJADWAL per kelompok. Menambah metadata DRAFT dan shift TERBUKA dengan indeks NULL berdasarkan master aktif saat ini. Jam bukan rekonstruksi historis. Status TERBUKA hanya rencana; bukan kesiapan pelayanan. Tidak menulis kembali penugasan, master shift, sesi, override, izin, atau kualifikasi. Tidak melakukan publikasi, alokasi indeks, backfill FK, regenerasi, reset, seed, perubahan schema, atau operasi pasien. H-8 tidak digunakan karena hanya penambahan metadata, bukan penjadwalan tugas; publikasi/perubahan nyata tetap mengikuti aturan yang berlaku.

## Pemasangan
Ekstrak ZIP di root SIRASA. Semua 6 file baru. Pastikan 01G2A telah dimigrasikan dan 01G2B terpasang. Tidak perlu git apply atau SQL migrasi tambahan. Jangan menimpa perubahan lokal jika nama file sudah ada; periksa dahulu. Backup DB sebelum apply.

```powershell
python -m pytest -q tests/test_daily_shift_reconciliation_01g2c.py
python -m tools.reconcile_daily_shifts_01g2c --week 2026-11-30 --week 2026-12-07
```

Login Admin; password input tersembunyi. Preview hanya baca dan tidak memegang lock saat menunggu manusia. Target jika data belum berubah: 2 periode baru, 10 shift harian baru; 17 record penugasan (13 TERJADWAL, 3 DIGANTIKAN, 1 DIBATALKAN), 13 akun, 5 izin, 1 override. ID harian/period tidak diprediksi karena sequence bisa maju akibat rollback.

Periksa preview: kelompok 7 Des harus memasukkan #68 sebagai riwayat, tidak menutup shift Pagi seluruhnya. Jika tidak ada blocker dan hasil sesuai, jalankan ulang:

```powershell
python -m tools.reconcile_daily_shifts_01g2c --week 2026-11-30 --week 2026-12-07 --apply
```

Preview dibuat ulang; hanya ketik `SIMPAN DRAFT` jika masih sesuai. Service mengunci input dan tabel baru, memeriksa role ADMIN aktif dan DB sirasa_db, membandingkan snapshot dengan preview, dan menulis seluruh metadata serta activity log dalam satu koneksi/transaction. Lock timeout 3 s; statement timeout 30 s. Jika berubah/gagal, exception memicu rollback oleh context manager psycopg; jika koneksi putus saat commit, periksa preview sebelum mencoba lagi. Setelah apply, preview ulang harus menghasilkan 0 baru (selama kondisi tidak berubah); tidak ada mutasi saat preview atau no-op. Jalankan SELECT diagnostik satu per satu dan bandingkan count dengan sebelum apply. Tidak ada indeks atau tanggal publikasi; status DRAFT.

## Batas
Ditahan jika periode bukan draft, snapshot lama berbeda/berindeks, kelompok hanya riwayat, master tidak aktif/invalid, jadwal lampau tanpa snapshot, gap <30 menit, role penerbit lama, atau sesi/override/shift harian tanpa kelompok penugasan. Tidak menebak hari tutup penuh dari satu override fasilitas. Tidak mengaudit kelayakan seluruh staffing, kapasitas, status check-in, atau kelengkapan kebutuhan mingguan; bukan tanda layak publikasi. Periode yang tidak memiliki penugasan tidak dibuat. Tidak otomatis mengadopsi shift draft ekstra; review manual. Jika periode sudah berisi data lain, gunakan review manual. Snapshot jam master untuk penugasan masa depan perlu disetujui Admin; tidak ada bukti jam asli jika master pernah diedit. Perubahan tabel master setelah transaksi belum dikunci permanen oleh integrasi 01G5. Uji PostgreSQL nyata/concurrency belum dilakukan.

## Pengujian
39 unit/service mock tests baru; 403 regression tests lulus di lingkungan terisolasi (0.75 s pada run gabungan). Tests memeriksa pengelompokan, history, draft idempotent, gap, blocker, auth, snapshot berubah, audit, read-only, exception pada insert, output. Tidak ada PostgreSQL nyata; failure test menggunakan mock dan bukan bukti rollback DB. Uji lokal Windows masih diperlukan. Full suite legacy 6 collection error belum diaudit (01I). Tidak mengklaim seluruh test repo lulus.

## UI berikutnya
01G2D menggabungkan menu 05 Monitoring Jadwal menjadi Jadwal Harian & Periode (usulan UI sebelumnya), tetap lima menu utama. Akses hari ini langsung, pilih tanggal, detail periode. Detail shift/fasilitas melalui submenu kontekstual; tidak menambah menu rekonsiliasi. Tampilkan draft tanpa indeks, bukan PUBLISHED, dan pisahkan status penugasan dengan kesiapan pelayanan. Tidak ada UI produksi yang berubah di patch ini.
