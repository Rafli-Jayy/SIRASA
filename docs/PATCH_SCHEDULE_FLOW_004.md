# SCHEDULE-FLOW-004 — Buat jadwal sampai tersimpan

Baseline: ROUTINE-003-NAVIGATION, sudah memasang 01G2A/B/C, wizard 001, ROUTINE-001/002A/002B. Source pengembangan terisolasi dari patch sebelumnya, bukan working tree Windows. Tidak memerlukan migrasi. Backup source sebelum ekstrak; jangan menimpa `.env`, data DB, aset voice. Jangan jalankan reset/seed.

## Pemasangan

Tutup CLI. Ekstrak ZIP ke root SIRASA. Periksa diff (hanya `app/ui/admin_scheduling_01d2.py`):

```powershell
git apply --check patches/SCHEDULE_FLOW_004.patch
git apply patches/SCHEDULE_FLOW_004.patch
python -m pytest -q tests/test_routine_publish_004.py
python -m app.launcher
```

Jika check gagal, jangan apply atau overwrite; kirim error dan file UI aktual. Tes baru mengimpor fixture `tests/test_routine_allocation_003.py`, yang harus sudah ada dari ROUTINE-003.

## Cara penggunaan

1. Admin > Jadwal & Penugasan > Buat Jadwal Pelayanan > Sisa Minggu Ini / Minggu Depan / Keduanya / Tanggal Tertentu.
2. Jika belum ada pengaturan rutin yang berlaku: pilih jam khusus tanggal yang belum diatur (tidak menyimpan kebijakan rutin), atau atur jam rutin di alur ini. Pengaturan rutin yang disetujui pada jalur kedua disimpan secara mandiri; membatalkan jadwal setelah itu tidak membatalkan pengaturan rutin. Pilih master shift sekali untuk beberapa tanggal, sesuaikan hari tertentu (kosongkan shift bila tidak ingin pelayanan pada tanggal itu).
3. Periksa rancangan. Pilih tanggal untuk melihat detail dan memilih ulang shift sebelum penyimpanan. Status DIPERTAHANKAN berarti tanggal/metadata lama tidak disentuh; PERLU DIKELOLA berarti kebutuhan lama tidak cocok.
4. Pilih Simpan penugasan yang diusulkan, baca seluruh dampak (termasuk slot tidak teralokasi dan tanggal dilewati), konfirmasi eksplisit. Setelah berhasil, pilih tanggal untuk membuka hasil dari database. Jangan anggap semua tanggal terbit; periode tetap DRAFT.
5. Alternatif: Lihat Jadwal > pilih tanggal. Tanggal kosong dapat langsung dibuat dari halaman tersebut. Tanggal terkelola hanya dapat dilihat pada patch ini. Jalur manual lama masih ada di Pengaturan Hari & Jam Buka > Pengaturan Penugasan Lama.

### Presentasi 26 November 2026

Jika tanggal masih kosong dan master Sore 17:30–21:00 tersedia, gunakan Tanggal Tertentu dan pilih Sore. Kebutuhan Loket 1 yang pernah dibuat akan digunakan kembali jika cocok dengan alokasi (jumlah 1); tidak digandakan. Jika sudah ada assignment, override, sesi, shift harian atau periode PUBLISHED, tanggal dilindungi. H-8 tetap berlaku (09:30 WIB untuk Sore tersebut). Jangan menyamakan jadwal tersimpan dengan dokter SIAP atau layanan pasien end-to-end.

## Kontrak teknis

- Preview menggunakan snapshot REPEATABLE READ READ ONLY, role ADMIN aktif. Tanggal target 1–14 hari dalam rentang maksimal 14 hari; acuan tanggal/jam DB WIB.
- Pemilihan sementara per tanggal tidak menulis `routine_service_policies`. Menggunakan `build_preview` ROUTINE-003, pemeriksaan ketersediaan, kualifikasi, satu shift/person/day, alokasi rantai pelayanan, pemerataan beban minggu target, H-8 dan jeda 30 menit.
- Konfirmasi mengulang preview identik dalam transaksi terkunci (lock penugasan dahulu seperti service lama). Jika berbeda, tolak dan preview ulang. Parameterized SQL; seluruh penyimpanan rollback jika ada exception. Lock timeout mengikuti `lock_configuration`.
- Untuk kebutuhan hasil alokasi yang tidak memiliki pola lama identik, INSERT override positif `needed=1` per tanggal. Ini pilihan implementasi kompatibilitas dengan generator, monitoring, dan penggantian lama; tidak membuat pola berulang baru. Pola lama yang cocok dipertahankan. Bila ada kebutuhan lama yang tidak dapat dipenuhi/dipetakan, seluruh tanggal dilewati dan ditandai. Tidak menutup/mengubah pola lama otomatis.
- INSERT periode DRAFT jika belum ada, daily shift dengan snapshot master dan indeks NULL, duty_assignments TERJADWAL, audit per insert, notify. Semua dalam satu transaksi; tidak membuka clinic session atau attendance. Hanya shift dengan alokasi yang disimpan. Jam master tidak diubah.
- Tidak mengubah penugasan lama, periode terbit, akun, jam shift, .env, schema atau role lain. Tidak menambahkan tombol tindakan yang belum memiliki backend.

## Batasan eksplisit

Periode masih DRAFT, belum publikasi resmi PUBLISHED/index. Kebijakan tanggal terkelola konservatif: seluruh tanggal yang memiliki penugasan/riwayat/override/sesi/shift harian dipertahankan, termasuk jika hanya satu shift ada; belum dapat melengkapi shift lain pada tanggal tersebut. Ubah jam shift harian memang dilarang trigger 01G2A saat ini; perlu rancangan migrasi dan persetujuan tersendiri serta integrasi pembacaan snapshot di Loket/Poli/Dokter. Tidak ada otomatisasi hari libur global. Alokasi greedy, bukan solver optimal; cadangan/rotasi lintas minggu belum selesai. Kebijakan rutin versi lama tidak dapat dikoreksi langsung. Belum menjalankan PostgreSQL nyata maupun tampilan terminal Windows.

## Uji

Pada salinan source terisolasi: 30 tes baru + 514 tes sebelumnya = 544 passed. Tes transaksi memakai mock (commit/rollback simulated), UI memakai mock workspace. Compileall berhasil dan git apply --check pada baseline ROUTINE-003 berhasil. Tidak berarti tes Windows, PostgreSQL, voice, atau full suite GitHub berhasil. `00_KONTEKS_SIRASA.md` tidak ditemukan; memakai 04_STANDAR_UI_V3_1.md, source patch 003, migrasi 01G2A dan schema dump aktual sebelumnya.

Uji lokal: preview tanpa simpan; batal sebelum konfirmasi; simpan satu tanggal yang benar-benar diinginkan; ulang preview (tanggal dipertahankan), buka Lihat Jadwal. Verifikasi SQL read-only:

```sql
SELECT id,work_date,shift_id,duty_type,user_id,status
FROM sirasa.duty_assignments
WHERE work_date=DATE '2026-11-26' ORDER BY id;
SELECT id,work_date,shift_id,start_time,end_time,shift_index,status
FROM sirasa.daily_shifts
WHERE work_date=DATE '2026-11-26' ORDER BY id;
```

Jangan melakukan simpan ulang bila hasil commit belum diketahui; periksa data dahulu. Tahap berikutnya adalah alokasi tambahan pada tanggal terkelola, lalu revisi schema dan integrasi perubahan jam (dengan ACC).
