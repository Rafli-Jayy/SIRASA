# ROUTINE-SCHEDULE-001 — fondasi kalender pelayanan rutin

## Status
Patch tahap 01: prototipe kalender di memori, bukan konfigurasi persisten,
bukan generator fasilitas/petugas, bukan penerbitan jadwal. Tidak mengubah
file lama, schema, .env, database, aset voice, maupun menu produksi.
Baseline source: checkpoint GitHub a209620 dan snapshot patch Wizard-001.

## Pemasangan
Ekstrak ZIP di root SIRASA. Empat file baru:
- app/services/routine_schedule_service.py
- tools/preview_routine_schedule_001.py
- tests/test_routine_schedule_001.py
- docs/PATCH_ROUTINE_SCHEDULE_001.md

Tidak perlu git apply, migrasi, reset, atau seed. Memerlukan
app/services/scheduling_rules.py (01A). Mode --live juga memerlukan service
manajemen/repository 01D2 dan autentikasi dari source aplikasi.

## Cara uji tanpa database
```powershell
python -m pytest -q tests/test_routine_schedule_001.py
python -m tools.preview_routine_schedule_001 --week 2026-11-30
```
Pilih hari 1,2,3,4,5, lalu ID shift 1,2 pada mode simulasi.
Saat diminta ubah hari, isi 6 lalu ID 1. Enter untuk lihat kalender.
Hasil: sebelas calon waktu layanan pada minggu 30 Nov–6 Des 2026 apabila
waktu acuan masih memenuhi H-8. Jika tanggal sudah lewat, status berubah.
Tidak ada data disimpan. Data master pada mode ini fiktif.

## Master aktual (opsional)
```powershell
python -m tools.preview_routine_schedule_001 --live --week 2026-11-30
```
Login Admin. Pembacaan master dan jam DB memakai transaksi read-only.
Autentikasi mengikuti implementasi aplikasi yang sudah ada. Gunakan ID
master yang tampil, bukan ID contoh. Tidak ada penyimpanan pengaturan atau
penugasan. Mode live belum diuji pada PostgreSQL/Windows nyata.
Jam master yang tidak memenuhi batas normal atau nonaktif tidak ditampilkan.
Jika master Pagi 07–12 dan Siang 12–17 dipilih bersama pada hari yang sama,
pilihan ditolak karena tidak ada jeda 30 menit; tidak mengubah jam master.
Snapshot waktu diambil sebelum pemilihan, bukan validasi publikasi final.

## Pengujian
23 tes baru lulus; seluruh 453 tes pada snapshot scheduling terisolasi lulus.
Uji offline mencakup master, hari, duplikasi, konflik, jeda 30 menit, H-8,
konversi WIB, dan penyesuaian hari dalam prototipe CLI. Bukan bukti tes
seluruh aplikasi produksi atau database. Status CALON_WAKTU hanya berarti
calon jam, bukan jaminan petugas/konflik existing/kapasitas/publikasi.

## Gate schema dan integrasi berikutnya (USULAN, belum dibuat)
1. routine_service_policies: versi konfigurasi, tanggal mulai efektif,
   pembuat Admin dan waktu pembuatan. Versi lama dipertahankan. Versi yang
   berlaku dipilih berdasarkan tanggal pelayanan. Tidak backfill otomatis.
2. routine_service_policy_shifts: FK policy, weekday 1–7, FK master shift;
   unik per policy/day/shift. Tidak ada baris untuk hari yang tidak dipilih.
   Validasi shift aktif/normal dan jeda per hari. Tidak mengubah master lama.
3. Integrasikan pilihan periode dengan generator adaptif setelah kebijakan
   prioritas fasilitas, kecukupan Poli–Dokter–Loket, serta penanganan pola
   lama disetujui. Pertahankan existing dan closure; jangan overwrite atau
   mempublikasikan periode lain diam-diam. H-8, 1 shift/petugas/hari,
   eligibility, izin, transaksi atomik dan re-preview harus tetap berlaku.
4. Hubungkan UI produksi "Pengaturan Pelayanan Rutin" dan "Buat Jadwal
   Pelayanan" setelah schema dan service tersedia. Tidak menambahkan menu
   palsu yang mengaku menyimpan. Tidak mengganti wizard presentasi.

Penyimpanan di PostgreSQL membutuhkan persetujuan perubahan schema dari
ketua. Tidak ada SQL migrasi dalam ZIP ini. Pola lama, 2 periode DRAFT,
10 shift hasil rekonsiliasi, dan kebutuhan khusus tetap utuh.
