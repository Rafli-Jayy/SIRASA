# SIRASA — STAFF-AVAILABILITY-01F1

Baseline: source 01E3 yang tersedia dalam ZIP lokal, GitHub main ac662e5 (01D1/01D2). 01E1–01E3 terpasang menurut hasil pengujian pengguna; belum terverifikasi commit. `00_KONTEKS_SIRASA.md` tidak tersedia. Tidak ada perubahan schema atau seed. Patch terdiri dari 3 modul baru, 1 diff UI, 1 test, dan panduan ini.

## Lingkup

Admin mencatat periode ketidaktersediaan normal H-1 kalender WIB (bukan 24 jam), maksimal 31 hari sesuai constraint tabel. Interval lokal timestamp tanpa timezone, setengah terbuka [mulai, akhir). Hanya petugas aktif LOKET/POLI/DOKTER. Alasan administratif 3–200 karakter dicatat dalam activity_logs; jangan tulis informasi medis atau pribadi sensitif. Preview menampilkan ID periode bertumpang tindih dan penugasan yang terdampak. Jika ada penugasan terdampak atau periode bertumpang tindih, penyimpanan ditolak. Ini keputusan pembatasan sementara: 01F2 akan menangani penggantian/penutupan terbit, karena check-in lama belum mengintegrasikan izin. Cabut izin hanya untuk tanggal mendatang (H-1), tanpa menghapus riwayat. Tidak ada pembatalan, penggantian otomatis, izin darurat, atau perubahan shift. Daftar menampilkan periode hari ini/mendatang (termasuk yang dicabut), bukan seluruh sejarah.

Service validasi ulang otorisasi dan preview setelah lock, transaksi menyimpan perubahan + audit + NOTIFY. Lock tabel dengan timeout 3 detik, mengikuti first-lock duty_assignments dari publication. Generator 01B/C sudah mengecualikan periode aktif; tidak ada perubahan generator pada patch ini. Jalur lama/SQL langsung masih bisa melewati aturan aplikasi; jangan gunakan untuk pelayanan nyata. Uji konkurensi/rollback nyata belum dilakukan.

## Pasang

Backup source dan database. Tutup CLI. Salin file sesuai lokasi tanpa menimpa folder. `git apply --check patches/STAFF_01F1_admin_scheduling.patch`, kemudian `git apply patches/STAFF_01F1_admin_scheduling.patch` jika check berhasil. Jangan ulang apply. Tidak ada SQL migrasi.

## Uji lokal

```
python -m pytest -q tests/test_scheduling_rules_01a.py tests/test_scheduling_inputs_01b.py tests/test_scheduling_generator_01c.py tests/test_scheduling_publication_01d1.py tests/test_scheduling_management_01d2.py tests/test_doctor_eligibility_01e2.py tests/test_doctor_scheduling_01e3.py tests/test_staff_availability_01f1.py
```
187 lulus di lingkungan Python terisolasi (162 regression + 25 baru), repository/service diuji via mock; tidak ada PostgreSQL nyata, UI Windows atau full test suite. 6 collection error tes lama masih tercatat. py_compile modul baru dan UI yang diubah serta git apply --check berhasil.

Jalankan `python -m app.launcher`, Admin → Jadwal & Penugasan → Ketersediaan Petugas. 

1. Catat izin normal Bima Saputra, mulai 2026-12-07 07:00, akhir 2026-12-07 12:00, alasan `Uji izin normal`. Jika tanggal masih H-1 atau lebih awal dan penugasan 68 belum berubah, preview harus menampilkan ID 68 dan hanya pilihan kembali, tanpa simpan. Jangan ubah penugasan itu.
2. Catat izin normal Bima Saputra tanggal 2026-12-08 07:00–12:00, alasan `Uji izin normal`. Berdasarkan hasil publikasi yang dilaporkan, tidak ada jadwal Bima pada tanggal tersebut; bila ada perubahan data atau periode tumpang tindih, pilih tanggal mendatang lain tanpa penugasan dan sesuai H-1. Konfirmasi setelah preview tanpa blocker. Lihat daftar izin, lalu cabut izin uji dengan alasan `Selesai pengujian`. Ini menulis data periode dan audit; tidak menghapus data. Jika sudah lewat tanggal uji, pakai tanggal mendatang yang sesuai.
3. Verifikasi melalui pgAdmin (read-only):
```
SELECT p.id,u.full_name,p.starts_at,p.ends_at,p.revoked_at
FROM sirasa.staff_unavailability p JOIN sirasa.users u ON u.id=p.staff_user_id
ORDER BY p.id DESC;
```
ID baru tidak ditentukan; setelah cabut, revoked_at terisi. Jangan kirim kredensial. Jalankan preview minggu 7 Desember bila perlu memastikan sembilan existing tetap utuh.

Tahap berikutnya: 01F2 penggantian terbit dan penutupan terjaga; jangan menganggap semua fungsi penjadwalan sudah lengkap. Akun, kualifikasi, penugasan, data pasien, .env dan aset voice tidak diubah oleh instalasi patch. Tidak ada commit/push otomatis.
