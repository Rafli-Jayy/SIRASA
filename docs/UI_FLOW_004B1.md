# UI-FLOW-004B1 — Fondasi pemeriksaan perubahan jam

Status: tahap backend read-only, bukan implementasi penuh Ubah Jam. Baseline lokal CLI-VISUAL-002. Kontrak Flow UI V1 tetap: tidak ada perubahan menu, ID, index, master atau jadwal rutin. H-3 jam (batas paling awal dari jam lama dan baru) dan jeda 30 menit tetap. Persetujuan revisi schema sudah diterima; tahap ini sengaja tidak membuka trigger atau mengubah schema.

## Pasang
Tutup aplikasi dan backup source. Ekstrak ZIP ke folder utama SIRASA. Hanya file baru, tidak ada diff yang perlu `git apply`. Jangan timpa file dengan nama sama apabila sudah ada perubahan lokal. Tidak menimpa `.env`, Piper, seed atau DB. Tidak perlu migrasi. Jalankan:

```powershell
python -m pytest -q tests/test_shift_change_004b1.py
```

Target 25 tes. Bila ingin memeriksa rancangan jam, jalankan SQL diagnostik `sql/diagnostics/verify_shift_change_004b1.sql` di Query Tool pgAdmin pada `sirasa_db`. Hasil pertama memberikan `daily_id`. Pilih identitas shift yang nyata, tanggal dan jam yang valid. Contoh (ganti 8 dan tanggal sesuai hasil query):

```powershell
python -m tools.preview_shift_change_004b1 --date 2026-11-26 --daily-id 8 --start 18:00 --end 21:30
```

Masuk dengan akun Admin. Pemeriksaan penjadwalan memakai transaksi read-only, tanpa save atau opsi --apply. Login mengikuti auth existing (efek audit login mengikuti implementasi lokal). Validasi lulus bukan bukti perubahan dapat disimpan. Tidak wajib menjalankan diagnostik untuk presentasi.

## Perubahan file
- `app/repositories/shift_change_repo.py`: baca penugasan, check-in dan sesi terkait.
- `app/services/shift_change_service.py`: pemeriksaan jam baru, bentrok, izin, role, fasilitas, kualifikasi, identitas.
- `tools/preview_shift_change_004b1.py`: dry-run admin, tanpa navigasi baru pada aplikasi.
- `tests/test_shift_change_004b1.py`: unit test dan mock read-only snapshot.
- `sql/diagnostics/verify_shift_change_004b1.sql`: pemeriksaan identitas dan kandidat fungsi pembaca jam.
- dokumen ini.

## Gate sebelum penyimpanan perubahan jam
Audit dump SIRASA_SCHEMA_AKTUAL.sql: `available_clinic_slots(bigint)` dan `issue_counter_ticket(varchar,bigint,bigint)` masih membaca jam master. Trigger `guard_daily_shift_01g2a` sengaja memblokir perubahan snapshot. Audit GitHub main: `loket_repo` (_DUTIES, current_doctor_shift), `poli_repo` (_DUTIES), `checkout_repo` (open_duties), `admin_monitor_repo` (attendance, poli), `staff_replacement_repo` (duty), `staff_emergency_impact_repo` (duties), `admin_repo` (urutan penugasan), dan `scheduling_generator_repo` (existing_assignments) membaca jam master. Kalender repo juga memakai master untuk legacy. Daftar ini hasil audit terbatas, bukan bukti seluruh source sudah diperiksa atau bahwa HEAD sama dengan instalasi Windows. Perlu integrasi pembaca berdasarkan tanggal + shift, lalu uji transaksi, trigger, check-in, tiket, kapasitas, checkout dan perubahan jadwal. Jangan membuka trigger sebelum integrasi itu selesai. Tidak ada bypass. Jangan gunakan perubahan manual SQL untuk menyiapkan demo.

Batasan: preview menolak secara konservatif shift dengan riwayat attendance/sesi, identitas legacy yang belum lengkap, atau petugas dengan tugas lain pada hari yang sama. Belum menawarkan pengganti, belum mendukung persetujuan shift tambahan atau pemindahan jam dari UI. Ini bukan keputusan penutupan/replacement baru; penyelesaian tersebut memerlukan integrasi berikutnya. Belum diuji terhadap PostgreSQL nyata atau terminal Windows. File 00_KONTEKS_SIRASA.md tidak tersedia; acuan kontrak V1 dan source aktual paket lokal.
