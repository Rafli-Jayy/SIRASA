# ROUTINE-002B — Pengaturan pelayanan rutin

Prasyarat: ROUTINE-001 dan migrasi ROUTINE-002A (11 uji constraint sudah lulus pada DB pengguna). Python CLI Admin workspace. Dua patch menu alternatif: gunakan **satu saja**, sesuai source lokal. Tidak ada migrasi SQL, reset, seed, perubahan `.env`, atau perubahan modul pelayanan.

## Pemasangan
1. Tutup aplikasi. Backup/commit source lokal yang relevan, jangan commit rahasia. Ekstrak ZIP di root SIRASA.
2. Bila UI-SCHED-WIZARD-001 sudah diterapkan, jalankan `git apply --check patches/ROUTINE_002B_wizard.patch` lalu `git apply patches/ROUTINE_002B_wizard.patch`. Bila masih menu lama 01G1, gunakan `git apply --check patches/ROUTINE_002B_legacy.patch` lalu `git apply patches/ROUTINE_002B_legacy.patch`. Jangan pasang kedua patch. Bila check gagal, berhenti dan kirim source `app/ui/admin_scheduling_01d2.py`, jangan paksa patch.
3. `python -m pytest -q tests/test_routine_policy_002b.py` (target 28 passed).
4. `python -m app.launcher`. Admin > Jadwal & Penugasan > Pengaturan penjadwalan > Pengaturan Pelayanan Rutin (wizard); atau Admin > Jadwal & Penugasan > 06 Pengaturan Pelayanan Rutin (menu lama).

## Alur
Pilih Atur hari dan shift pelayanan. Centang shift Senin–Jumat dengan Enter (pilihan boleh kosong jika hanya ingin akhir pekan). Pilih Gunakan pilihan ini. Pada daftar tujuh hari, pilih hari untuk mengubah pilihan hari itu. Sabtu dan Minggu kosong secara default; bukan hari libur global. Pilih Lanjut ke tanggal berlaku. Tentukan tanggal mendatang; lihat seluruh halaman preview, lalu konfirmasi. Esc sebelum konfirmasi membatalkan tanpa menulis. Shift Pagi 07:00–12:00 dan Siang lama 12:00–17:00 tidak dapat dipilih bersama. Untuk uji, pilih Pagi dan Sore jika memang itu konfigurasi yang dikehendaki; preview lalu batal bila hanya uji. Tidak ada konfigurasi default yang tersimpan otomatis.

Tanggal mulai berlaku harus lebih besar dari tanggal server WIB dan tanggal versi terakhir. Versi mendatang tidak bisa dikoreksi/diganti pada tanggal yang sama saat ini; jangan menyimpan konfigurasi percobaan yang tidak diinginkan. Nama master pada riwayat adalah nama terkini, jam adalah snapshot. Penyimpanan tidak mengubah jam master, pola lama, penugasan, periode, antrean, atau status hari libur. Generator lama BELUM memakai konfigurasi rutin ini. Tidak ada validasi kebutuhan fasilitas/petugas pada tahap ini.

## Verifikasi PostgreSQL read-only
```sql
SELECT p.id,p.effective_from,p.sealed_at,COUNT(s.shift_id) AS shift_per_minggu
FROM sirasa.routine_service_policies p
LEFT JOIN sirasa.routine_service_policy_shifts s ON s.policy_id=p.id
GROUP BY p.id,p.effective_from,p.sealed_at ORDER BY p.effective_from;
```
Jika benar-benar menyimpan versi Senin–Jumat dengan dua shift dan Sabtu satu shift, jumlah baris pilihan adalah 11. Jika hanya preview lalu batal, tidak ada versi baru.

## Implementasi dan pengujian
- `app/repositories/routine_policy_repo.py`: SQL parameterized, lock, insert parent/child, seal.
- `app/services/routine_policy_service.py`: role/akun aktif, DB clock, preview read-only, revalidasi di transaksi dengan lock konfigurasi yang ada, audit dan notify. Semua insert/seal/audit atomik.
- `app/ui/admin_routine_policy_002b.py`: submenu existing Page/Field; pengaturan massal Senin–Jumat dan per hari, riwayat paginasi.
- dua patch alternatif pada `app/ui/admin_scheduling_01d2.py`.
- `tests/test_routine_policy_002b.py`: 28 tes repository mock termasuk rollback simulasi, stale preview, role, gap, versi mendatang, detail.
- Hasil lokal workspace terisolasi: 481 passed pada kumpulan tes scheduling yang tersedia; bukan full suite aplikasi. Compile dan git apply check kedua alternatif lulus. Belum diuji UI Windows, PostgreSQL nyata/konkurensi, maupun generator baru. Baseline menu diambil dari patch 01G1 dan wizard 001; source laptop tidak diakses. `00_KONTEKS_SIRASA.md` tidak ditemukan; standar UI V3.1 dan source aktual patch digunakan.
