# Tahap 02A: Fondasi Ketersediaan — Keputusan dan Batasan

## Keputusan bisnis yang sudah ACC

1. Ketersediaan untuk **perencanaan** adalah dimensi berbeda dari penugasan terbit, check-in, check-out, dan kesiapan Dokter.
2. Tidak wajib menyimpan alasan pribadi. ADMIN dapat menerima informasi dari petugas lewat kanal lain lalu mencatat pengecualian di CLI pada tahap integrasi.
3. Tidak ada pengecualian berarti `TERSEDIA` **sebagai kandidat**, bukan konfirmasi/kehadiran/izin melakukan pelayanan.
4. Jika pengecualian menimpa jadwal terbit, hasil baca ditandai `PERLU_PENGGANTI` (konsep UI mendatang); **jadwal tidak dibatalkan atau diganti otomatis**.
5. Hanya Loket/Poli/Dokter termasuk kebijakan yang disetujui. Ini bukan mekanisme baru penerbitan tiket; Loket AUTO-006 tidak berubah.

## Kontrak minimal untuk kode murni 02A

- Interval setengah-terbuka: pengecualian 07.00–12.00 **tidak** menolak shift 12.00–16.00.
- Bila sebagian waktu slot beririsan pengecualian, petugas dikeluarkan dari kandidat **untuk slot utuh**. Granularitas dan langkah manual menutup kekosongan belum difinalkan.
- Pengecualian tidak berisi alasan medis dan tidak mengubah `attendances`.
- Demo dan unit test memakai **jam lokal WIB naive**; kontrak penyimpanan DB belum diputuskan. Jangan menafsirkan nilai naive sebagai UTC.
- Konsistensi dengan rules generator (role/istirahat/max-day/shift aktif) perlu diterapkan di lapisan service **sesudah** penyaringan ketersediaan, bukan dianggap sudah tercakup oleh file ini.

## Tahap 02B yang masih memerlukan source lokal dan ACC DB

- Audit perubahan lokal pada `app/ui/admin_controller.py`, `app/ui/admin_auto_schedule.py`, `app/ui/admin_auto_schedule_multi.py`, `app/services/auto_schedule_multi_service.py`, `app/repositories/auto_schedule_multi_repo.py`, serta storage demand 01B.
- Tentukan skema persisten ketersediaan: FK `users`, rentang mulai–selesai, aturan tumpang tindih, status aktif/nonaktif, penanggung jawab pencatatan, audit log, perlindungan waktu lampau dan penugasan sudah terbit.
- Tentukan cara merevisi/mencabut pengecualian, jam per shift vs parsial, serta penanganan pengecualian yang dilaporkan saat pelayanan sedang berlangsung (tanpa membatalkan transaksi pasien).
- Lakukan **preflight SQL read-only, backup, dan ACC spesifik** sebelum migrasi; jangan auto reset atau `DROP` tabel lama.
- Perlu integrasi `UI ADMIN → service → repository → DB` dengan locking/optimistic check, role ADMIN, dan pengamanan transaksi.
- Uji dua tahap: unit/mock kemudian PostgreSQL nyata dan regresi Loket AUTO-006. Jangan klaim hasil live tanpa traceback/hasil perintah lokal.

**Status:** fondasi perhitungan offline saja, bukan fitur ketersediaan ADMIN yang siap dipakai.
