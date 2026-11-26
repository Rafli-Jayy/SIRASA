# CLI-VISUAL-002 — Adendum standar dashboard CLI

Melengkapi 09_STANDAR_CLI_RINGKAS_V1.md dan kontrak UI V1.0. ACC tampilan kalender/jadwal harian pada 25 November 2026. Tidak mengubah kontrak bisnis.

- Daftar dengan banyak objek menggunakan tabel asli workspace, bukan card per item atau spasi manual.
- Ringkasan dashboard menggunakan metric cell horizontal yang ringkas: angka di atas label; responsif jika kolom tidak cukup. Satu lebar konten 84 kolom maksimum, termasuk garis header, tabel, dan aksi; pada terminal kecil gunakan lebar tersedia.
- Kalender: hari, tanggal, nama shift yang terjadwal, status. Tanggal merupakan baris yang dapat dipilih. Jumlah hari/shift dihitung dari data, bukan perkiraan.
- Jadwal harian: shift (identitas jika tersedia), jam, jumlah petugas per role, status. Total penugasan bukan jumlah fasilitas unik. Jangan tampilkan status hadir/siap tanpa data yang sah.
- Status eksplisit: terjadwal hijau, belum terjadwal/perlu pemeriksaan kuning, lampau/ditutup abu-abu. Fokus cyan didahulukan. Tetap tampilkan teks status agar tidak bergantung pada warna.
- Nomor urut satu sumber; baris 01–07, tindakan bernomor meneruskan 08; kontrol kembali dan pergantian halaman tanpa nomor. Checkbox tidak bernomor.
- Jangan menghapus informasi karena ukuran terminal: fallback field bertumpuk dan scroll bila diperlukan. Hindari ruang kosong dekoratif. Jangan mengulang detail panjang di ringkasan.
- Pertahankan menu, konfirmasi, dan aturan yang disepakati. Uji renderer pada source lengkap dan terminal nyata sebelum rollout ke role lain.
