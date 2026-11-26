# SIRASA — SCHEDULE-DAY-CLOSE-001

Prasyarat: SCHEDULE-CLOSE-001 sudah terpasang; kalender CLI-VISUAL-002 dan patch lanjutannya. Tidak ada migrasi atau reset. Ini penutupan normal atas semua shift tersimpan pada satu tanggal, **bukan hari libur resmi**. Tidak ada penanda libur pada schema yang tersedia. Untuk hari libur resmi (termasuk tanggal kosong, cutoff H-1 jam), diperlukan persetujuan penambahan tabel `sirasa.operational_holidays`, integrasi proteksi semua jalur generator dan penerbitan penugasan, dan uji PostgreSQL. Pembatalan libur belum dirancang final. Tidak mengaktifkan 24 jam atau perubahan jam/master/fasilitas satu per satu.

## Pemasangan
Tutup CLI/worker, backup source dan DB. Ekstrak ZIP ke root SIRASA. Jalankan PowerShell:

```powershell
git apply --check patches/SCHEDULE_DAY_CLOSE_001.patch
git apply patches/SCHEDULE_DAY_CLOSE_001.patch
python -m pytest -q tests/test_day_closure_001.py tests/test_shift_closure_complete_001.py
python -m app.launcher
```
Jika apply-check gagal, berhenti dan kirim error; jangan force. Pada salinan DB uji, pilih Admin > Jadwal & Penugasan > Lihat & Ubah Jadwal > tanggal mendatang dengan minimal dua shift terbuka terkelola sebelum batas H-3. Pilih Tutup semua shift, masukkan alasan, baca dampak, pilih Kembali untuk membatalkan atau konfirmasi untuk menyimpan. Hasil kembali ke jadwal harian. Tidak ada submenu baru; ada tindakan massal baru di halaman harian sebagai perluasan penutupan normal, bukan aksi Tetapkan hari libur. Jika hanya satu shift terbuka, gunakan Tutup shift existing. Shift tertutup tetap tercatat; tidak dihapus.

## File
- `app/services/day_closure_service.py` (baru): preview seluruh shift, revalidasi di bawah lock yang sama dengan closure existing, satu transaksi, satu notifikasi, cutoff dicek ulang sebelum commit.
- `patches/SCHEDULE_DAY_CLOSE_001.patch`: refactor penulis internal `shift_closure_service.py` agar bisa dipakai bersama; controller `admin_schedule_flow_004.py` menambahkan aksi massal, form alasan, satu konfirmasi, ringkasan hasil.
- `tests/test_day_closure_001.py` (baru): 19 tes unit/mocked transaction.

## Pengujian dan batasan
`python -m pytest -q tests/test_day_closure_001.py tests/test_shift_closure_complete_001.py tests/test_shift_change_004b1.py tests/test_operational_shift_window_004b2.py tests/test_scheduling_rules_01a.py`: 125 passed, termasuk 19 tes baru. Kompilasi, apply-check/apply/reverse-check pada baseline rekonstruksi lulus. Tidak menguji PostgreSQL nyata, konkurensi nyata, checkout Windows atau renderer. File 00_KONTEKS_SIRASA.md tidak tersedia. Source direkonstruksi dari ZIP; kompatibilitas checkout pengguna perlu apply-check. Model menggunakan lock dan pemeriksaan konservatif dari CLOSE-001: legacy, kewajiban pasien pada tanggal terkait, sesi/check-in, jam master berbeda, dan data stale ditolak. Tidak mengubah data pasien. Cakupan hanya shift yang telah tersimpan, bukan seluruh kemungkinan pola rutin/legacy. Generator ROUTINE-003 melindungi tanggal dengan metadata shift; generator legacy dan jalur manual lain belum divalidasi end-to-end. Perubahan nyata perlu DB uji; jika penutupan tersimpan, reverse patch tidak membatalkan perubahan data. Jangan reset DB. Tidak menyertakan .env, seed, dump atau aset.
