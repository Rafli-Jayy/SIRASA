# 01F3B1 — Pemeriksaan dampak darurat saat shift

## Baseline dan lingkup
- GitHub main `93c7418afb1073ee4b5d6d2c0c8786b3066f8355` (`NEW PATCH`): UI 01F2B cocok dengan blob ZIP 01F2B. 01F3A belum ada di main; gunakan ZIP 01F3A yang sudah dibuat sebagai baseline. Jangan pasang 01F3B1 langsung di atas 01F2B.
- Menu 05 baru di Admin → Jadwal & Penugasan → Ketersediaan Petugas. Menu 01–04 dipertahankan.
- Menampilkan penugasan TERJADWAL hari ini yang telah mulai atau mempunyai riwayat kehadiran, serta kehadiran terbuka hari ini/hari lampau (termasuk penugasan yang statusnya berubah). Waktu WIB dari PostgreSQL. Tidak menganggap akhir shift berarti checkout.
- Indikator: pendaftaran aktif per attendance, pemeriksaan aktif per attendance, panggilan/layanan aktif berdasarkan event terbaru, klaim fasilitas belum selesai (lintas tanggal, konservatif), kunjungan terbuka dan sesi Poli terkait tanggal/shift/klinik. Indikator dapat tumpang tindih; tidak dijumlahkan sebagai jumlah pasien unik. Klaim dan kunjungan bersama bukan bukti tanggung jawab individual. Nilai nol tidak memberi izin penggantian. Tidak membaca identitas pasien.
- Hanya snapshot REPEATABLE READ, READ ONLY, role ADMIN aktif, parameterized queries, refresh manual. Tidak ada mutasi, audit mutasi, reset, migrasi, checkout paksa, pemindahan pasien, perubahan kualifikasi, pemberhentian pelayanan, atau penggantian setelah shift mulai. Menu 04 tetap hanya sebelum shift.
- Eksekusi darurat saat pelayanan masih tertunda sampai penanganan kehadiran, serah terima, kontrol penerimaan pasien, dan sisa durasi tugas siap (01F3B2 setelah integrasi dependensi tahap 02/04/05). Jangan menganggap 01F3 lengkap.

## Pasang
1. Pastikan 01F3A terpasang (file `app/services/staff_emergency_service.py` tersedia dan menu 04 berfungsi). Hanya satu file lama ditimpa: `app/ui/admin_staff_availability_01f1.py`. Simpan perubahan lokal file itu jika ada sebelum ekstraksi.
2. Ekstrak ZIP ke root SIRASA. Tidak perlu git apply atau SQL migrasi. Jangan salin ke folder app saja.
3. Cek `git diff -- app/ui/admin_staff_availability_01f1.py`. Perubahan hanya import service, pilihan menu 05, routing, dan metode pemeriksaan. Jika baseline berbeda, hentikan dan merge dengan source aktual.

## File
- BARU `app/repositories/staff_emergency_impact_repo.py`
- BARU `app/services/staff_emergency_impact_service.py`
- UPDATE `app/ui/admin_staff_availability_01f1.py`
- BARU `tests/test_staff_emergency_impact_01f3b1.py`
- BARU dokumen ini.

## Pengujian
Jalankan dari root dengan venv aktif:
```
python -m pytest -q tests/test_scheduling_rules_01a.py tests/test_scheduling_inputs_01b.py tests/test_scheduling_generator_01c.py tests/test_scheduling_publication_01d1.py tests/test_scheduling_management_01d2.py tests/test_doctor_eligibility_01e2.py tests/test_doctor_scheduling_01e3.py tests/test_staff_availability_01f1.py tests/test_staff_replacement_01f2a.py tests/test_staff_replacement_01f2b.py tests/test_staff_emergency_01f3a.py tests/test_staff_emergency_impact_01f3b1.py
```
Hasil di lingkungan terisolasi: 304 passed (272 sebelumnya + 32 baru). Uji memakai data simulasi, UI mock dan query mock, bukan PostgreSQL nyata. Kompilasi tiga modul Python berhasil. Pengujian full repository tidak dilakukan; enam collection error lama masih perlu audit. Query baru diperiksa terhadap dump schema aktual, belum dieksekusi di PostgreSQL. Windows terminal sempit belum diuji.

## Uji UI dan kondisi kosong
`python -m app.launcher` → Admin → Jadwal & Penugasan → Ketersediaan Petugas → 05 Periksa darurat saat shift. Jika tidak ada penugasan hari ini yang sudah mulai atau kehadiran terbuka, tampil `TIDAK ADA PENUGASAN` dan Kembali. Tidak perlu membuat penugasan palsu atau mengubah waktu. Jika ada penugasan, pilih satu; halaman menunjukkan fase, status kehadiran dan indikator dampak, hanya Kembali dan Periksa ulang. Refresh tidak boleh mengubah data. Jalankan juga menu 04 untuk kondisi kosong atau tugas sebelum shift. Simpan hasil untuk checkpoint, jangan mengklaim transaksi darurat nyata sudah diuji.

## Keterbatasan
Dokter belum operasional; count pemeriksaan baru dapat diuji nyata saat modul siap. Snapshot dapat berubah setelah refresh; tidak boleh digunakan sebagai otorisasi penghentian tugas. Tidak mengecek seluruh pipeline pasien global, tidak menghitung kapasitas, tidak menyediakan pengganti. File konteks 00_KONTEKS_SIRASA.md tidak tersedia; gunakan dokumen master/UI V3.1, schema aktual dan source patch. Tidak ada perubahan DB atau commit otomatis.
