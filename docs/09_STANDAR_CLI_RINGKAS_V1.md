# SIRASA — Standar CLI Ringkas V1.0

**CLI-VISUAL-001 · 25 November 2026**

Pelengkap 04_STANDAR_UI_V3_1.md dan 08_KONTRAK_FLOW_UI_PENJADWALAN_V1.md. Dasar: keluhan dan permintaan pengguna mengenai konsistensi CLI. Tidak mengubah flow, aturan bisnis, hak akses, generator, atau schema. Diterapkan dahulu pada area penjadwalan Admin; gunakan sebagai standar build UI selanjutnya. Perlu penerimaan tampilan nyata di Windows sebelum rollout ke modul lain.

## Pakem layout

- Satu fullscreen workspace prompt_toolkit; jangan menumpuk output, jangan membersihkan layar dengan print dari service. Pertahankan tema, header SIRASA, identitas, breadcrumb, footer, motion, dan Esc.
- Untuk halaman menu penjadwalan, gunakan `schedule_page()` dari `app.ui.admin_schedule_layout` (Page dengan `schedule_compact=True`). Lebar kartu dan menu standar maksimum 84 kolom, menyesuaikan lebar terminal. Tidak ada lebar 48 kolom untuk menu di dalam area informasi 84 kolom. Header branding masih memakai aturan workspace yang ada. Form tabel boleh lebih kecil sesuai isi; tidak dipaksa memenuhi lebar/tinggi terminal.
- Satu pemilik nomor: renderer. Controller mengirim label tanpa nomor manual. Nomor urut hanya untuk tindakan/pilihan objek, tidak untuk centang, Kembali, atau perpindahan halaman. Kunci aksi periode tidak menggunakan `prev`/`next` yang dikhususkan untuk navigasi halaman.
- Perataan: teks daftar mulai dari posisi yang sama; baris kalender memakai hari, tanggal, status secara konsisten. Jangan center setiap baris data panjang. Label dan jam aktual tidak boleh di-hardcode. Teks panjang boleh wrap dengan indent konsisten; jangan potong informasi penting.
- Gunakan judul dan ringkasan pendek, satu informasi cukup ditampilkan sekali. Gunakan data ringkas di halaman utama; rincian lengkap di halaman detail yang sudah disetujui. Untuk halaman panjang, gunakan mekanisme pinned/PgUp/PgDn agar tindakan utama tetap tersedia pada terminal yang cukup tinggi. Jangan memaksa pengguna melihat setiap halaman sebelum mengonfirmasi.
- Ringkasan rancangan: tanggal, status, shift dan jam, jumlah Loket/Poli/Dokter, jumlah fasilitas tidak terisi, jumlah catatan. Peringatan agregat terlihat di ringkasan dan konfirmasi. Nama fasilitas, alasan asli, dan nama petugas tetap di rincian opsional; jangan menyembunyikan dampak atau mengubah keputusan generator.
- Grid mingguan: 7 baris hari + baris Pilihan; kolom shift dinamis, panah untuk pindah sel, Enter/Spasi untuk centang, Tab/Shift-Tab untuk tindakan dan tanggal, Esc batal. Lebar mengikuti jumlah shift dan terminal; tinggi mengikuti konten, scroll hanya saat diperlukan. Tidak ada blok kosong memenuhi layar. Jangan menduplikasi petunjuk di dalam form dan footer.
- Pertahankan satu konfirmasi mutasi, kembali ke kalender setelah simpan, serta semua aturan H-3 jam dan flow yang sudah ACC. Tidak mengaktifkan tindakan yang belum didukung backend.

## Checklist penerimaan untuk setiap build selanjutnya

1. Cek terminal 40, 80, dan 200 kolom; tinggi 25, 40, dan 55 baris; cek resize dan teks panjang. Uji juga kondisi jumlah shift lebih dari tiga.
2. Nomor tepat 01, 02, 03, 04; tidak ada nomor ganda atau terlewat, termasuk opsi Minggu Depan. Checkbox konsisten.
3. Ringkasan jelas tanpa daftar alasan berulang; seluruh dampak dan alasan tetap dapat dibaca dari detail, dan jumlah terdampak tetap muncul sebelum simpan.
4. Tabel/form tidak mempunyai ruang kosong berlebihan; fokus keyboard bisa mencapai semua tindakan, termasuk pada terminal pendek. Pastikan Esc tidak menyimpan.
5. Bandingkan output aktual dengan preview yang disetujui. Tidak menambahkan submenu atau aksi bisnis untuk mengatasi keterbatasan komponen. Jika perlu perubahan flow/schema, bahas dahulu.
6. Nyatakan apakah pengujian memakai mock, prompt_toolkit nyata dalam workspace terisolasi, Windows, atau PostgreSQL nyata. Jangan mengklaim UI lain ikut berubah bila belum menerapkan komponen ini.

## Contoh kalender (data ilustratif)

```text
JADWAL PELAYANAN
23–29 November 2026

01   Senin   23/11  |  Lewat · tanpa jadwal
02   Selasa  24/11  |  Lewat · tanpa jadwal
03   Rabu    25/11  |  Belum terjadwal
04   Kamis   26/11  |  Belum terjadwal
05   Jumat   27/11  |  Belum terjadwal
06   Sabtu   28/11  |  Belum terjadwal
07   Minggu  29/11  |  Belum terjadwal
     Minggu sebelumnya
     Minggu berikutnya
08   Lompat ke tanggal tertentu
     Kembali
```

Standar ini tidak menggantikan kontrak bisnis. Penyempurnaan tampilan lintas role menunggu scope tugas masing-masing.
