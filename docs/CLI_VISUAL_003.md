# CLI-VISUAL-003 — Tabel shift dinamis

ACC pengguna: shift menjadi baris; tujuh hari menjadi kolom. Melengkapi Kontrak Flow UI V1.0, UI V3.1, CLI-VISUAL-001 dan 002. Menggantikan orientasi grid pada Standar CLI Ringkas V1. Tidak mengubah alur atau aturan penjadwalan.

## Standar UI
- Dimensi tetap (hari Sen–Min) sebagai kolom; data bertambah (master shift) sebagai baris.
- Nama dan jam berasal dari data yang diberikan service. Tampilkan nama/jam penuh untuk baris fokus di bawah tabel, termasuk `(+1)` bila waktu selesai lebih awal dari mulai. Ini representasi waktu, bukan izin shift malam pada backend.
- Lebar grid responsif dengan batas 76 kolom (di bawah batas standar 84); tujuh hari tetap terlihat pada terminal mulai 40 kolom. Pada terminal sangat sempit, viewport hari mengikuti fokus. Nama panjang boleh disingkat dengan elipsis, informasi lengkap tetap di baris fokus.
- Panah atas/bawah memilih shift; kiri/kanan memilih hari; Enter/Spasi mencentang; PgUp/PgDn menggulir kelompok baris. Header hari tetap muncul saat menggulir di grid; maksimal 8 baris terlihat, disesuaikan tinggi terminal. Form induk dapat bergulir saat fokus pindah ke tindakan pada terminal pendek.
- Tab/Shift-Tab memakai navigasi form workspace. Tombol Senin–Jumat, Semua hari, Kosongkan bekerja pada **shift yang disorot saja**, bukan seluruh konfigurasi. Di terminal sempit tombol tersusun vertikal; pada terminal lebar horizontal. Setelah tindakan massal, fokus kembali ke grid.
- Pemilihan batch lama hanya menentukan fokus awal; tidak otomatis mencentang atau menimpa pola. Pilihan lama tetap dimuat. Master tambahan tidak dicentang otomatis. Tanggal mulai berlaku, validasi, ringkasan, konfirmasi dan penyimpanan menggunakan jalur sebelumnya. Esc membatalkan draft.
- Komponen ini digunakan oleh pengaturan rutin mandiri dan checkbox pengaturan mingguan saat membuat jadwal. Tidak ada submenu baru. Tidak ada perubahan kalender, master editor, Loket, Poli, Dokter, schema, generator atau aturan H-3.

## Pemasangan
Baseline: file `admin_weekly_grid.py` dari CLI-VISUAL-001 (tetap sama pada salinan lokal 004B4). Patch ini tidak membutuhkan migrasi 004B3 atau edit master 004B4. Tutup aplikasi, backup source, ekstrak ZIP ke root repo (file tes dan dokumen baru). Jalankan:

```powershell
git apply --check patches/CLI_VISUAL_003.patch
git apply patches/CLI_VISUAL_003.patch
python -m pytest -q tests/test_weekly_grid_002b.py tests/test_schedule_visual_001.py tests/test_weekly_grid_visual_003.py
python -m app.launcher
```

Jangan jalankan `git apply` jika pemeriksaan gagal; kirim pesan error dan file terkait. Tidak ada reset atau migrasi. Untuk rollback source, `git apply -R --check patches/CLI_VISUAL_003.patch` lalu `git apply -R patches/CLI_VISUAL_003.patch` bila check berhasil; file baru dapat dipertahankan atau dihapus manual. Ini bukan rollback konfigurasi yang mungkin pengguna simpan melalui CLI.

## File
- `app/ui/admin_weekly_grid.py` — orientasi, viewport, aksi per shift.
- `tests/test_weekly_grid_002b.py`, `tests/test_schedule_visual_001.py` — sesuaikan ekspektasi orientasi dan urutan keyboard yang berubah sesuai ACC (tiga tombol massal, bukan dua).
- `tests/test_weekly_grid_visual_003.py` — 17 tes baru.
- `docs/CLI_VISUAL_003.md` — standar visual dan panduan ini.

## Uji dan batasan
- 698 passed, 1 skipped pada salinan lokal 004B4 dengan app, tests, tools. Tes renderer Admin penuh dilewati karena file workspace lengkap tidak tersedia. 32 tes grid/visual terfokus termasuk 17 tes baru.
- Input nyata prompt_toolkit lewat pipe input, DummyOutput, shell Linux terisolasi; bukan terminal Windows atau PostgreSQL. Kasus 3/5/10/50 master, lebar grid 34/72/82, terminal 40/80/200, resize 80x40 ke 40x25 dengan 50 baris, fokus baris terakhir/hari Minggu, pembatalan, bulk per shift, nama panjang, validasi lama. Jumlah master 50 adalah data uji, bukan 50 shift aktif dalam satu hari.
- Shift lintas malam dan edit master yang telah direferensikan belum beroperasi. Tidak ada pelonggaran validasi lama. `00_KONTEKS_SIRASA.md` tidak ditemukan pada workspace. Audit UI memakai source patch lokal, standar V3.1 dan kontrak V1 yang tersedia; bukan snapshot terbaru komputer pengguna.
