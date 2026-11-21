# SIRASA — Instruksi UI Card dan Animasi Semua Role

**Status:** standar rancangan untuk pengembangan berikutnya, bukan klaim bahwa semua modul telah menerapkannya. Sumber desain ialah UI Administrator dan Loket dari source `main` commit `a2b3d26`.

## Referensi implementasi wajib dibaca
- `app/ui/ui_theme.py` (warna/status/action buttons)
- `app/ui/animations.py` (`Motion`; durasi intro, wave, status berhasil, metric delta)
- `app/ui/admin_workspace.py`, `admin_components.py`, `admin_controller.py`
- `app/ui/loket_workspace.py`, `menu_loket.py`
- `app/ui/auth_workspace.py` dan preview UI bila perlu

Admin dan Loket memiliki `Page`/workspace yang **tidak identik**; jangan asal menggabungkan atau menyalin renderer. `prompt_toolkit` fullscreen adalah pola kini Admin/Loket, sementara `Rich` + `Questionary` dipakai Poli. Perubahan Poli/Dokter hanya dengan task dan review pemilik/ketua.

## Aturan tampilan
1. **Satu layar satu konteks**: intro ringan, header `SIRASA`, role/lokasi, breadcrumb, judul, card ringkasan, tindakan dalam submenu, footer petunjuk. Jangan menumpuk output terminal tiap navigasi.
2. **Card responsif**: border sederhana, padding konsisten, label jelas, metrik/nomor aktif lebih dominan, tinggi sejajar bila berbaris. Susun ulang/ringkas untuk terminal sempit. Jangan menyembunyikan informasi kritis ketika lebar mengecil.
3. **Warna semantik**: gunakan tema existing; fokus/nomor, sukses, perhatian, gagal dan informasi sekunder harus konsisten. Warna bukan sumber status bisnis.
4. **Menu**: dikelompokkan menurut pekerjaan, submenu kontekstual, navigasi ↑/↓, Enter, Esc, Tab/Shift+Tab (form), PgUp/PgDn (paginasi) sesuai dukungan komponen. Tunjukkan tombol Kembali/Logout jelas. Jangan menyisipkan aksi berbahaya di pilihan yang otomatis berubah karena refresh.
5. **Form**: satu fokus, input valid, konfirmasi tindakan mutasi, cancel aman, password tersembunyi, data dari DB di-escape agar markup/ANSI tidak mengacaukan UI. Pesan error bisa ditindaklanjuti tanpa membeberkan SQL/data pribadi.
6. **Tabel**: paginasi; kolom ringkas; detail dipisah halaman; hindari ID internal sebagai teks operator. Tampilkan state antrean kosong dan tindakan berikutnya, bukan angka fiktif.
7. **Live refresh**: query baca saja, pertahankan fokus/selection jika masih valid, laporkan konflik data jika sudah berubah. Tidak membuat event TTS, pendaftaran atau klaim antrean hanya dari render/polling.

## Motion: hanya memperjelas status
`Motion` mendukung intro/logo reveal (~1,8 detik), spinner, wave panggilan (~3 detik), tanda berhasil (~2,4 detik), highlight metrik (~2 detik), indikator idle. Angka adalah konstanta **source saat ini**, bukan jaminan setiap halaman selalu memutarnya. Animasi tidak boleh menghambat pilihan Hadir/Belum Hadir, mengganti status secara otomatis atau mensimulasikan proses palsu. Hormati `SIRASA_NO_MOTION=1`; tetap dapat dioperasikan saat animasi dimatikan.

## Kontrak UI masing-masing role
**ADMIN (contoh utama):** workspace satu sesi, menu/monitoring, master petugas-fasilitas, jadwal/penugasan, kehadiran, riwayat, pengaturan suara, penutupan harian. Pertahankan status `pengaturan tersimpan` vs `berhasil diterapkan worker`.

**LOKET (perilaku wajib):** dashboard terpisah kelompok panggilan/pendaftaran, tiket, penugasan; metrik antrean dan nomor aktif. Panggil → langsung Hadir/Belum Hadir → Hadir otomatis formulir. Belum hadir → recall/tunggu/terlewat menurut service, kembali ke status nomor **yang sama**. Jangan tambah pilihan 'Mulai Pendaftaran' kedua.

**POLI (UI aktual Rich/Questionary):** dalam task UI yang disetujui, adopsi gaya card, ringkasan MENUNGGU/DIPANGGIL/DILAYANI, ruang SIAP, submenu panggilan/monitoring/penugasan. Pertahankan aturan room claim, kehadiran, recall, serah terima (bukan pemeriksaan). Jangan ganti service demi visual.

**DOKTER (belum operasional):** baru bisa merancang card penugasan hari ini, status kesiapan, dan pasien diserahterimakan berdasarkan service/kontrak yang disepakati. Jangan menampilkan tombol pemeriksaan seolah fitur sudah sah atau berfungsi.

## Pola alur UI yang baik
```text
[HOME]  S I R A S A / ROLE / LOKASI
  [CARD metrik] [CARD status shift] [CARD nomor aktif]
  Submenu: Panggilan | Monitoring | Shift
      ↓ pilih -> detail/form fokus -> sukses/gagal -> kembali konteks
  Footer: ↑↓ pilih | Enter konfirmasi | Esc kembali
```
Ini **wireframe konseptual**, bukan screenshot aplikasi.

## Checklist verifikasi UI
- Uji terminal sempit/lebar, teks panjang, daftar kosong, data berubah ketika menu terbuka, cancel/esc, role salah, shift mati, error DB.
- Uji motion on/off, refresh tanpa event bisnis, tombol submit tidak dobel, navigasi tidak menumpuk, fokus stabil.
- Uji regresi Loket AUTO-006 dan Poli panggilan ke ruang dokter SIAP saja.
- Laporan harus memisahkan preview/mock, pytest, dan uji nyata Windows/PostgreSQL.
- Patch hanya file baru/diubah beserta panduan, risiko dan rollback. Perubahan lintas modul memerlukan persetujuan.
