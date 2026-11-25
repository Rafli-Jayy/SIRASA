# SIRASA — SCHED-INPUTS-01B

Baseline: GitHub `main`, commit `67a8078f887bf8574b5e78dabd5d8197d2cd3af3` (HEAD diverifikasi saat pembuatan); SCHED-FOUNDATION-01A (23 tes lulus di Windows berdasarkan laporan pengguna); PostgreSQL `sirasa_db`, schema `sirasa`, 28 tabel, dump aktual 25 November 2026.

## Tujuan

Lapisan pembacaan input penjadwalan: pola mingguan, override harian, ketidaktersediaan petugas, master shift/lokasi, akun aktif. Menghasilkan snapshot mingguan efektif yang kelak dipakai generator 01C. Ini **preview read-only**, bukan CRUD konfigurasi, jadwal terbit, atau perbaikan menu Admin. Tidak membuat/mengubah/menghapus data, tidak ada migrasi atau reset. Izin menghapus data dari ketua tidak digunakan.

## File patch (semuanya baru)

| File | Fungsi |
|---|---|
| `app/repositories/scheduling_inputs_repo.py` | SELECT parameterized ke tiga tabel aktual dan master; satu transaksi repeatable read, read only |
| `app/services/scheduling_inputs_service.py` | Otorisasi Admin, periode Senin–Minggu, merge override, blocker, kandidat awal per role |
| `tools/preview_scheduling_inputs_01b.py` | Alat verifikasi terminal memakai login Admin yang sudah ada |
| `tests/test_scheduling_inputs_01b.py` | Unit test aturan dan mock repository/service |
| `docs/PATCH_SCHED_INPUTS_01B.md` | Panduan ini |

## Instalasi Windows

1. Pastikan root proyek dan virtual environment yang digunakan pada 01A. Jangan uninstall 01A. `git status -sb` untuk melihat file lokal; 01A boleh belum di-commit. Jangan reset/pull paksa.
2. Ekstrak ZIP ini ke folder sementara. Salin lima file baru ke path yang sama di root proyek. Jangan mengganti folder utuh. Contoh jika ZIP diekstrak ke `Downloads/SIRASA_PATCH_SCHED_INPUTS_01B`:

```powershell
$patch = Join-Path $HOME 'Downloads\SIRASA_PATCH_SCHED_INPUTS_01B'
$files = @('app/repositories/scheduling_inputs_repo.py', 'app/services/scheduling_inputs_service.py', 'tools/preview_scheduling_inputs_01b.py', 'tests/test_scheduling_inputs_01b.py', 'docs/PATCH_SCHED_INPUTS_01B.md')
foreach ($f in $files) {
    if ((Test-Path $f) -or !(Test-Path (Join-Path $patch $f))) {
        throw "Target sudah ada atau sumber tidak ditemukan: $f"
    }
}
foreach ($f in $files) {
    New-Item -ItemType Directory -Force (Split-Path -Parent $f) | Out-Null
    Copy-Item (Join-Path $patch $f) -Destination $f
}
```

Jika ada benturan file, hentikan dan review. Tidak perlu mengubah `.env`, database, aset voice, atau menjalankan seed.

## Tes lokal wajib

```powershell
python -m pytest -q tests/test_scheduling_rules_01a.py tests/test_scheduling_inputs_01b.py
```

Ekspektasi: `54 passed`. Hasil aktual pembuatan: 54 tes lulus (23 lama + 31 baru) dalam lingkungan Python 3.13 terisolasi, dengan salinan minimal `session.py`, `utils/permissions.py` dari source yang diperiksa dan 01A asli. Tes repository memakai cursor palsu; tidak mengeksekusi SQL di PostgreSQL. Ini bukan uji seluruh proyek. `compileall` pada tiga file Python baru dan tes juga diperiksa. Hasil Windows dan PostgreSQL masih perlu diverifikasi.

## Preview PostgreSQL asli (tanpa menulis)

Dari root SIRASA:

```powershell
python -m tools.preview_scheduling_inputs_01b --week 2026-11-30
```

Masukkan username dan password Admin yang sudah ada. Password tidak ditampilkan oleh `getpass` pada terminal normal; jangan kirim username/password/hash atau `.env` ke chat. Program memakai autentikasi existing, lalu service memeriksa role dan status akun aktif kembali pada snapshot transaksi read-only. Bila DB tidak tersedia atau schema tidak cocok, tampilkan gagal, bukan membuat tabel.

Berdasarkan dump 25 November 2026, jika data belum berubah, hasil diharapkan 5 slot Senin 30 November–Jumat 4 Desember 2026, semua `TERBLOKIR` karena shift `Layanan Harian` 00.00–23.59 di luar 07.00–21.30. Ini bukan error; data master lama sengaja tidak diperbaiki otomatis. Override dan periode tidak tersedia pada minggu tersebut diperkirakan 0. Untuk melihat periode yang sebelumnya tercatat 26 November:

```powershell
python -m tools.preview_scheduling_inputs_01b --week 2026-11-25
```

Jika data belum berubah, minggu 23–29 November memiliki 1 periode tidak tersedia dan 0 slot kebutuhan. Kondisi DB bisa berubah setelah dump. Kirim output preview (tanpa kredensial) dan pytest. Tidak ada menu baru di launcher pada 01B.

## Kontrak evaluasi

- `read_week(session, week_day)` mengembalikan `WeekInputs`; `week_day` tanggal apa pun dalam minggu. Service memakai `week_bounds` 01A. Snapshot tidak menggunakan data pasien, username, password hash, atau isi log.
- Pola aktif dipakai pada hari yang cocok dan rentang tanggal berlaku inklusif. Tidak ada kebutuhan implisit bila data kosong. Override mengalahkan pola pada kombinasi tanggal/role/shift/lokasi yang sama dan dapat menambahkan kebutuhan baru. Nilai 0 berarti `TUTUP` pada preview input, **bukan** penutupan fasilitas yang sudah operasional. Batas schema aktual: Loket dan Dokter masing-masing 1 per lokasi/shift, Poli 1–3; override boleh 0.
- Shift/lokasi tidak aktif, shift di luar jam normal, atau kandidat awal kurang dari kebutuhan ditandai `TERBLOKIR`; tidak dihapus. Untuk Dokter, ruang dan Poli induk harus aktif. Konflik kebutuhan ganda memicu error; tidak dipilih sepihak.
- Ketidaktersediaan aktif (belum dicabut) menggunakan interval setengah terbuka `[mulai, selesai)` dan waktu lokal WIB tanpa timezone sesuai schema. Staff dengan periode yang beririsan dengan shift dikeluarkan dari daftar kandidat awal se-role. Periode tepat berakhir saat shift mulai atau mulai saat shift selesai tidak dianggap overlap.
- `role_available_ids` adalah pool awal per slot, bukan penugasan dan bukan kandidat dokter yang sudah lolos spesialisasi. Satu orang bisa muncul di beberapa pool. Status `KEBUTUHAN` hanya berarti lolos evaluasi awal; bukan bukti jadwal bisa diterbitkan. Tidak menerapkan H-8 atau memotong hari lampau pada pembacaan ini agar data audit tetap terlihat. 01C harus menerapkan filter 01A, konflik penugasan, rotasi, kebutuhan seluruh fasilitas, hari libur, spesialisasi dan approval.
- Belum ada CRUD pola/override/izin, karena perubahan pada kebutuhan yang sudah dipublikasi harus tunduk pada H-8/H-1, audit, keselamatan transaksi dan validasi terkunci. Ini menunggu desain/integrasi publikasi. Tidak mengubah `schema_contract.py` global; jika tabel tambahan tidak ada, preview gagal tanpa migrasi.
- Belum memperbaiki import `schedule_service.py` lama atau dua tool preview historis yang masih merujuk modul hilang. Tool baru mempunyai nama berbeda agar tidak menimpa file lama.
- Belum ada patch UI, kapasitas, jadwal otomatis, HSC, atau DEV Mode. Tidak ada commit/push GitHub. `00_KONTEKS_SIRASA.md` tidak tersedia saat pembuatan patch. Rujukan: dokumen keputusan, 01A, dokumen status/tim V3.1, source HEAD dan schema aktual.
