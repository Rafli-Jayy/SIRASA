# CLI-VISUAL-003A — Semua master terlihat, grid rapi

Baseline CLI-VISUAL-003. Perbaikan visual dan transparansi daftar master, bukan aktivasi shift 24 jam. Tidak mengubah schema, generator, jam pelayanan yang diizinkan, jadwal tersimpan, atau navigasi yang telah ACC.

## Pemasangan
Tutup aplikasi dan backup source. Ekstrak ZIP ke root SIRASA. Jalankan:

```powershell
 git apply --check patches/CLI_VISUAL_003A.patch
 git apply patches/CLI_VISUAL_003A.patch
 python -m pytest -q tests/test_weekly_grid_visual_003a.py
 python -m app.launcher
```

Jalankan apply hanya jika check berhasil. Target tes baru: 9 passed. Tidak perlu migrasi/reset. Jika check gagal, jangan paksa; kirim output error dan file terkait. Rollback source: `git apply -R --check patches/CLI_VISUAL_003A.patch`, lalu `git apply -R patches/CLI_VISUAL_003A.patch` bila check berhasil. Rollback source tidak mengubah pengaturan yang sudah disimpan pengguna melalui CLI.

## File yang berubah
- `app/services/routine_policy_service.py`: snapshot memberikan `all_masters` terpisah, `masters` untuk generator tetap difilter; otorisasi dan transaksi read-only tetap.
- `app/ui/admin_routine_policy_002b.py`: kedua jalur editor menerima semua master, dengan master yang tidak dapat dipakai diletakkan setelah daftar yang dapat dipilih.
- `app/ui/admin_weekly_grid.py`: kolom Shift dan Jam dengan posisi tetap, jarak antarhari, margin internal pada terminal lebar, frame maksimum 72 kolom, ringkasan jumlah, alasan saat fokus pada master tidak tersedia. Sel tidak tersedia `—`, pilihan lama yang tidak valid `[!]` dapat dihapus eksplisit, tetapi tidak dapat ditambahkan kembali. Validasi tetap dilakukan service sebelum simpan. Jika semua master tidak tersedia, tampilkan semuanya dan tolak penyimpanan konfigurasi kosong; tidak ada penghapusan otomatis.
- `tests/test_weekly_grid_visual_003a.py`: 9 tes tambahan.

## Standar visual berikutnya
- Data yang tidak memenuhi syarat tidak disembunyikan dari editor; tampilkan status dan alasan. Jangan mengaktifkan opsi yang belum aman.
- Pisahkan kolom nama dan jam, jangan menambahkan spasi berdasarkan panjang nama setiap baris. Lebar kolom hari tetap; gunakan gutter jika ruang mencukupi. Terminal kecil mempertahankan tujuh hari bila memungkinkan dan jam lengkap pada detail fokus; terminal sangat sempit menggunakan viewport hari.
- Gunakan satu keterangan ringkas; hilangkan baris error kosong; tinggi mengikuti isi. Tombol bulk berlaku hanya pada shift yang disorot. Tidak ada submenu baru.

## Uji & batasan
707 passed, 1 skipped pada salinan lokal baseline VISUAL-003 (698 regresi + 9 tambahan). Pengujian termasuk prompt_toolkit dengan keyboard pipe dan DummyOutput, snapshot service mock, master nonaktif, 00:00–23:59, lintas malam, kedua jalur editor, penolakan centang/bulk dan validasi penyimpanan, kolom sejajar, serta penghapusan eksplisit pilihan lama yang tidak valid. Renderer Admin lengkap belum tersedia; bukan tes Windows atau PostgreSQL nyata. `00_KONTEKS_SIRASA.md` belum tersedia. Master keempat yang sebenarnya bergantung pada data pengguna; Layanan Harian adalah contoh yang diuji. Batas 07:00–21:30 tetap berlaku sampai integrasi 24 jam selesai. Tidak ada perubahan pada UI pemilihan shift khusus di luar editor mingguan.
