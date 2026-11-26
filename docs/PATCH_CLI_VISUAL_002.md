# CLI-VISUAL-002 — Kalender & jadwal harian

Baseline: UI-FLOW-004A + CLI-VISUAL-001 (25 November 2026). Sesuai ACC tampilan tabel kalender dan jadwal harian. Tidak ada migrasi, reset, perubahan generator, maupun navigasi baru. File 00_KONTEKS_SIRASA.md tidak ditemukan. Kontrak Flow V1 dan standar visual V1 tetap berlaku.

## Pasang
Tutup aplikasi, backup source (tanpa menyertakan rahasia), ekstrak ZIP ke root SIRASA. Gunakan PowerShell dari root:

```powershell
git apply --check patches/CLI_VISUAL_002.patch
git apply patches/CLI_VISUAL_002.patch
python -m pytest -q tests/test_calendar_visual_002.py
python -m app.launcher
```
Jalankan apply hanya apabila check berhasil; jangan force atau overwrite. Jika gagal, kirim keluaran check dan source terkait. Target tes baru pada repo lengkap: 9 passed. Workspace lokal parsial menghasilkan 8 passed, 1 skipped (renderer lengkap tidak tersedia). Regresi total 603 passed, 1 skipped. Tes tambahan memakai renderer Admin lengkap dengan DummyOutput pada 40/80/200 kolom; belum dijalankan di Windows. Hunk renderer disusun dari source GitHub dan diff VISUAL-001, dicek pada fragmen sumber, bukan file lengkap. Tidak mengklaim integrasi langsung atau PostgreSQL diuji.

## File yang berubah
- app/ui/admin_schedule_layout.py — model presentasi tabel dan metric card padat; satu pemilik lebar/status.
- app/ui/admin_schedule_flow_004.py — kalender & jadwal harian, termasuk kalender setelah simpan.
- app/ui/admin_workspace.py — renderer opt-in schedule_compact: lebar garis header, tabel sejajar, kunci tanggal/shift, nomor lanjutan, warna status dan fokus.
- tests/test_calendar_visual_002.py — tes model, controller, metrik, lebar, dan renderer pada repo lengkap.
- docs/09_STANDAR_CLI_RINGKAS_V2.md — adendum standar visual.

## Uji manual
1. Admin → Jadwal & Penugasan → Lihat & Ubah Jadwal. Kalender menampilkan 7 baris, nama shift dari data, ringkasan jumlah hari/shift, status. Angka 01–07, lompat tanggal 08. Minggu sebelumnya/berikutnya tetap bekerja.
2. Pilih hari terjadwal. Tabel menampilkan shift, jam, jumlah petugas Loket/Poli/Dokter, status; tombol Tambah Shift sesuai kelayakan lama. Masuk detail dan Esc kembali.
3. Pilih hari kosong: tindakan buat jadwal tetap sama. Hari lampau tidak menambah aksi mutasi. Uji tampilan terminal sempit dan resize. Tabel turun menjadi daftar field apabila tidak muat, bukan membuang data.
4. Tidak perlu menyimpan jadwal untuk uji visual. Jangan menggunakan perubahan jadwal produksi untuk mencoba UI.

## Batasan dan keputusan visual
Ringkasan harian menjumlahkan penugasan aktif, bukan jumlah fasilitas fisik unik lintas shift. Hari terjadwal mingguan berarti terdapat shift tidak ditutup dengan penugasan aktif; hari lampau dapat memiliki riwayat jadwal. Belum terjadwal menghitung tanggal tanpa jadwal yang tidak lewat/dilindungi. Status bukan kesiapan check-in atau bukti publikasi periode. Semua aksi lama dipertahankan. Ubah jam, ubah fasilitas, tutup shift, libur, dan pengaturan jam bebas belum dibuat dalam patch ini. Database tidak disentuh. Renderer penuh harus lulus check dan pengujian pada source lokal sebelum patch dianggap terpasang.
