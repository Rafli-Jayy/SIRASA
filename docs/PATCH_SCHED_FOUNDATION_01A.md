# SIRASA — SCHED-FOUNDATION-01A

**Baseline:** `main` / `67a8078f887bf8574b5e78dabd5d8197d2cd3af3`, PostgreSQL 18.6, schema `sirasa`, 28 tabel (dump 25 November 2026). HEAD dicek kembali saat pembuatan patch. Referensi keputusan: Dokumen Keputusan Rancangan SIRASA V1.0, SCH-01, SCH-05, SCH-06, SCH-ADD-001–005, pengingat H-3.

## Ruang lingkup

Modul aturan murni Python, belum dihubungkan ke menu Admin atau transaksi database. Pemisahan ini memungkinkan pengujian batas waktu sebelum generator dan repository dibuat. Tidak menghapus data, tidak mengubah konfigurasi, dan tidak memperbaiki import generator lama pada tahap ini.

| File | Perubahan |
|---|---|
| `app/services/scheduling_rules.py` | Baru — model jendela shift dan fungsi aturan murni |
| `tests/test_scheduling_rules_01a.py` | Baru — unit test aturan dan batas waktu |
| `docs/PATCH_SCHED_FOUNDATION_01A.md` | Baru — petunjuk pemasangan dan batasan |

## Cara memasang (Windows PowerShell)

1. Simpan ZIP di Downloads. Buka PowerShell pada root SIRASA yang berisi `app`, `tests`, `sql` dan `.git`.
2. Periksa `git status -sb`, `git branch --show-current`, `git rev-parse HEAD`. Jika baseline berbeda atau salah satu dari tiga file target sudah ada, jangan menimpa; review perbedaan terlebih dahulu. Gunakan branch pengembangan yang disetujui ketua.
3. Ekstrak ZIP ke folder sementara, misalnya `Downloads\SIRASA_PATCH_01A`. ZIP memuat folder `app`, `tests`, `docs` langsung, bukan seluruh proyek. Salin ketiga file baru tersebut ke path yang sama di root proyek. Jangan mengganti folder utuh. Contoh setelah ekstrak:

```powershell
$patch = Join-Path $HOME 'Downloads\SIRASA_PATCH_01A'
$files = @('app/services/scheduling_rules.py', 'tests/test_scheduling_rules_01a.py', 'docs/PATCH_SCHED_FOUNDATION_01A.md')
foreach ($f in $files) {
    if ((Test-Path $f) -or !(Test-Path (Join-Path $patch $f))) {
        throw "Target sudah ada atau file sumber tidak tersedia: $f"
    }
}
foreach ($f in $files) {
    Copy-Item (Join-Path $patch $f) -Destination $f
}
```

4. Dari root proyek dengan virtual environment yang biasa dipakai:

```powershell
python -m pytest -q tests/test_scheduling_rules_01a.py
```

Jika pytest belum tersedia di virtual environment, instal dengan `python -m pip install pytest`, kemudian ulangi. Jangan jalankan tes integrasi database atau seed/reset dalam tahap ini.

5. Periksa `git status -sb` dan review tiga file baru. Belum ada menu baru yang terlihat saat launcher dijalankan; hal ini memang disengaja. Kirim hasil pytest untuk verifikasi Windows. Jangan push/merge tanpa review.

## Kontrak fungsi

- `ShiftWindow`: tanggal, jam mulai/akhir lokal; tidak lintas tengah malam. Menggunakan WIB UTC+7 secara eksplisit sehingga tidak bergantung pada database tzdata OS. Bukan identitas shift publikasi.
- `validate_normal_shift`: rentang 07.00–21.30.
- `validate_shift_gap`: overlap dan jeda minimal 30 menit untuk dua shift pada tanggal sama.
- `validate_staff_assignment`: satu shift/hari secara default; tambahan hanya jika approval Admin yang telah diverifikasi oleh service pemanggil. Flag ini bukan otorisasi dan tidak membatasi maksimum jam yang belum disepakati.
- `normal_change_deadline` / `validate_normal_change`: H-8, memakai waktu mulai yang lebih awal untuk perubahan; hanya shift lama untuk penutupan, shift baru untuk penambahan/pembukaan. Tepat H-8 diterima sebagai asumsi terdokumentasi.
- `validate_normal_leave`: H-1 menurut tanggal WIB; tidak memproses izin darurat.
- `week_bounds` / `eligible_generation_windows`: periode Senin–Minggu, filter H-8, tidak membuat jadwal lampau atau hari libur yang diberikan. Tidak menggeser jam. Master invalid pada tanggal kandidat menghasilkan error untuk ditinjau, bukan diperbaiki otomatis.
- `next_period_reminder_due`: boolean pengingat H-3 hingga hari akhir periode, hanya bila periode berikut belum siap.
- `holiday_deadline` / `validate_holiday_cutoff`: H-1 jam sebelum waktu paling awal antara indeks 01 dan pembukaan aktual; tepat cutoff diterima sebagai pilihan teknis yang masih perlu review. Belum mengecek transaksi aktif atau menyimpan libur.

## Pengujian aktual pembuatan patch

`python -m pytest -q tests/test_scheduling_rules_01a.py`: **23 passed** di lingkungan Python terisolasi, tanpa koneksi PostgreSQL dan tanpa source penuh proyek. Ini bukan uji suite SIRASA, Windows, UI, voice atau integrasi lintas terminal.

## Batas dan keputusan yang tidak diambil sepihak

- Tidak ada SQL, migration, seed, reset, pengubahan master shift, akun, konfigurasi atau aset voice. Izin penghapusan data bukan perintah reset; tidak digunakan.
- Shift master lama tetap ada. `Layanan Harian` (00.00–23.59) tidak memenuhi validasi normal, dan Pagi/Siang lama tidak memenuhi jeda bila dipakai berturut-turut. Penyesuaian master menunggu tahap integrasi.
- Minimum/maksimum durasi shift, batas shift tambahan/jam kumulatif, jeda antarhari, periode histori rotasi dan kualifikasi dokter belum diputuskan. Jangan pakai modul ini sebagai satu-satunya pengaman transaksi.
- Belum ada generator, preview UI, persistensi periode/index/rank/libur, kapasitas, Force Scheduling, penanganan transaksi aktif, cek role/shift dari DB, atau perubahan schema. Service berikutnya harus mengotorisasi, lock, revalidasi dan audit secara atomik.
- `admin_service.schedule_preview/generate/sessions` masih merujuk `schedule_service.py` yang tidak ada pada HEAD. Tidak ditambah stub yang berpura-pura bekerja.
- Rollback patch ini: jika belum di-commit dan tidak ada perubahan tambahan, hapus hanya tiga file baru yang tercantum. Tidak ada perubahan database untuk di-rollback.
