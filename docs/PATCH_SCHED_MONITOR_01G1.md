# SIRASA — 01G1 Monitoring Jadwal Harian & Cakupan Periode

## Baseline dan scope
GitHub `93c7418afb1073ee4b5d6d2c0c8786b3066f8355`; `admin_scheduling_01d2.py`, input service dan input repo cocok dengan hash GitHub sebelum edit. Source patch 01F3A dan 01F3B1 digunakan untuk regresi lokal karena belum ditemukan pada commit tersebut. 00_KONTEKS_SIRASA.md tidak tersedia. Schema berdasarkan dump aktual sebelumnya plus migrasi 01E1; belum diverifikasi ulang pada DB laptop. Tidak ada migrasi baru atau write SQL. Role ADMIN saja; revalidasi akun DB. Snapshot repeatable read read-only dengan clock PostgreSQL WIB. Memakai generator yang sudah ada sebagai evaluasi, tidak memublikasikan usulan.

## File
- `app/services/scheduling_monitor_service.py` (baru)
- `app/ui/admin_scheduling_monitor_01g1.py` (baru)
- `app/ui/admin_scheduling_01d2.py` (ubah: tambah menu 05 dan route saja)
- `tests/test_scheduling_monitor_01g1.py` (baru)
- `docs/PATCH_SCHED_MONITOR_01G1.md` (baru)

## Instalasi
Pastikan patch 01F3B1 sebelumnya sudah dipasang. Backup/commit perubahan lokal. Ekstrak ZIP ke root SIRASA, hanya izinkan penggantian file `app/ui/admin_scheduling_01d2.py` jika tidak memiliki perubahan lokal lain yang perlu dipertahankan. Bila ada, gabungkan dua perubahan menu/route secara manual, jangan menimpa file lokal tanpa review. Tidak ada .env, aset, DB, seed atau git apply. Jalankan `git diff -- app/ui/admin_scheduling_01d2.py` untuk review.

## Uji
```powershell
python -m pytest -q tests/test_scheduling_rules_01a.py tests/test_scheduling_inputs_01b.py tests/test_scheduling_generator_01c.py tests/test_scheduling_publication_01d1.py tests/test_scheduling_management_01d2.py tests/test_doctor_eligibility_01e2.py tests/test_doctor_scheduling_01e3.py tests/test_staff_availability_01f1.py tests/test_staff_replacement_01f2a.py tests/test_staff_replacement_01f2b.py tests/test_staff_emergency_01f3a.py tests/test_staff_emergency_impact_01f3b1.py tests/test_scheduling_monitor_01g1.py
```
Target 329 passed (304 baseline, 25 baru). Uji terisolasi/mock, bukan uji DB Windows nyata. Full test suite lama memiliki collection error terpisah.

`python -m app.launcher` → Admin → Jadwal & Penugasan → 05 Monitoring Jadwal → 01 Jadwal harian → `2026-12-07`. Jika data sebelumnya tetap sama: 1 Loket + 3 dokter aktif, slot dokter Gigi 0/0 TUTUP karena override #1. Halaman dipaginasi; lihat sampai akhir. Cek 2026-11-25 (kosong jika tidak ada penugasan/kebutuhan). Menu 02 cakupan periode: pada 25 Nov minggu 23–29 Nov, berikutnya 30 Nov–6 Des; H-3 mulai 26 Nov hanya jika cakupan berikutnya belum tervalidasi terisi. Periksa ulang hanya baca, tidak ada publikasi otomatis. Cakupan bukan catatan periode terbit resmi; tanggal lampau ditandai LEWAT, jumlah tetap ditampilkan. Slot usulan tidak dihitung sebagai penugasan. Tidak ada kebutuhan bukan bukti libur global. Slot TUTUP dengan penugasan aktif masuk REVIEW. Semua slot tutup tidak dianggap bukti periode siap. Penugasan di luar kebutuhan tampil untuk review. Tidak memvalidasi kesiapan pasien atau check-in.

## Batas
Urutan berdasarkan jam master, bukan index shift permanen atau rank buka. Belum membuat/mengubah shift harian, periode resmi, libur global, atau jadwal terbit. Perlu rancangan schema dan persetujuan ketua sebelum tahap berikutnya. Query memakai repository generator/input yang sudah ada; test SQL dan UI nyata belum dilakukan. Tidak ada pekerjaan otomatis. 01F3B2 masih tertunda sampai integrasi pelayanan/kehadiran. Verifikasi SQL/tes lokal 01F2B–01F3B1 belum dikirim. Jangan reset data.

## Rollback patch
Kembalikan hanya file UI yang diubah dari backup/commit sebelum patch; hapus hanya file baru patch setelah memastikan tidak berisi perubahan pengguna. Tidak ada perubahan database dari 01G1.
