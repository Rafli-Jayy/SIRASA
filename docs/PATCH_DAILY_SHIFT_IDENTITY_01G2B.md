# SIRASA — 01G2B: Permanent Index & Dynamic Rank

## Lingkup
Baseline checkpoint GitHub `a209620c89a3e6f4ae807f23658d32fb608d8acb`; hash tiga file relevan (`scheduling_rules.py`, `admin_scheduling_01d2.py`, `admin_scheduling_monitor_01g1.py`) cocok dengan source lokal baseline 01G1. Kontrak tabel dan constraint dibaca dari ZIP migrasi 01G2A yang telah diuji pengguna (19 PASS). File 00_KONTEKS_SIRASA.md tidak tersedia; acuan tambahan adalah standar UI dan master status V3.1.

Patch hanya menambah empat file. Tidak ada migrasi, koneksi DB, update data, perubahan UI produksi, atau perubahan modul lain. Tidak diperlukan git apply. Ekstrak ke root proyek; jangan menimpa file lokal yang kebetulan mempunyai nama sama tanpa membandingkannya.

- `app/services/daily_shift_identity.py`: model immutable `DailyShift`, `IndexAllocation`, `RankedShift`, validasi snapshot dan perencana indeks.
- `tests/test_daily_shift_identity_01g2b.py`: 35 tes baru.
- `tools/preview_daily_shift_identity_01g2b.py`: demo data fiktif, tanpa DB.
- `docs/PATCH_DAILY_SHIFT_IDENTITY_01G2B.md`: panduan ini.

## Uji
Dari root dengan venv aktif:

```powershell
python -m tools.preview_daily_shift_identity_01g2b
python -m pytest -q tests/test_daily_shift_identity_01g2b.py
python -m pytest -q tests/test_scheduling_rules_01a.py tests/test_scheduling_inputs_01b.py tests/test_scheduling_generator_01c.py tests/test_scheduling_publication_01d1.py tests/test_scheduling_management_01d2.py tests/test_doctor_eligibility_01e2.py tests/test_doctor_scheduling_01e3.py tests/test_staff_availability_01f1.py tests/test_staff_replacement_01f2a.py tests/test_staff_replacement_01f2b.py tests/test_staff_emergency_01f3a.py tests/test_staff_emergency_impact_01f3b1.py tests/test_scheduling_monitor_01g1.py tests/test_daily_shift_identity_01g2b.py
```

Hasil aktual di baseline terisolasi: 329 tes lama + 35 baru = 364 passed. Uji seluruh repository Windows belum dilakukan; enam collection error historis masih perlu audit 01I. Tidak ada uji DB untuk patch pure logic ini.

## Aturan dan kontrak
- `plan_initial_indices`: indeks 1..n per tanggal, urutan start/end/id, termasuk baris ditutup; indeks draft yang sudah terisi harus cocok, bukan diperbaiki diam-diam. Tidak menyatakan draft kosong boleh dipublikasikan.
- `plan_appended_indices`: indeks baru max+1 per tanggal termasuk baris ditutup; semua baris existing wajib berindeks. Proposal memakai ID sementara positif dan unik, bukan ID hasil insert. Service berikutnya harus memetakan ke ID nyata, lalu memasukkan shift baru dengan indeks yang telah direncanakan secara atomik.
- `rank_open_shifts`: urutan kronologis shift TERBUKA, rank mulai 1 per hari; DITUTUP tidak punya rank. Pada DRAFT hanya preview. Rank bukan readiness, bukan libur global dan bukan status pasien.
- Tolak data di luar satu periode/minggu, ID/master/indeks duplikat, jam tidak normal, gap kurang 30 menit antar-shift terbuka. Shift ditutup tidak memblokir interval sesuai exclusion 01G2A. Status PUBLISHED, tanggal cakupan, H-8, role, readiness, master aktif, dan izin penugasan wajib divalidasi service berikutnya.
- Service transaksi kelak perlu lock parent periode dahulu, load seluruh baris termasuk ditutup, validasi ulang, audit, commit atomik. Pure function tidak mengatasi konkurensi atau menjalankan publikasi. Jangan mengalokasikan indeks dari halaman yang dipaginasi.

## Analisis flow UI (usulan, belum dipasang)
Menu 05 Monitoring Jadwal dikembangkan menjadi Jadwal Harian & Periode (jumlah pilihan utama tetap lima). Menu 03 Preview & Publikasi Terbatas tetap sementara sampai 01G5. Menu 04 Ketersediaan tidak berubah.

1. Workspace periode: ringkasan minggu berjalan dan berikutnya, status resmi DRAFT/PUBLISHED atau BELUM TERDAFTAR; cakupan terhitung terpisah, pengingat H-3. Pilih hari ini / tanggal lain / detail periode. Default hari ini, tanggal tetap ketika kembali dari detail.
2. Jadwal harian: tanggal, daftar shift ringkas (rank, indeks, jam, status rencana), detail shift sebagai pilihan. Draft unindexed tampil `--`, jangan pakai indeks usulan sebagai indeks resmi. Hari tanpa shift belum berarti libur. Penutupan slot fasilitas tidak menutup seluruh shift.
3. Detail shift: ID permanen sebagai metadata, daftar Loket/Poli/Ruang dan jumlah terjadwal/kebutuhan; detail petugas atas permintaan. Tampilkan perbedaan usulan, penugasan tersimpan, dan siap pelayanan. Pagination untuk data panjang, fokus stabil.
4. Mutasi nanti 01G3/01G4: tindakan kontekstual dari detail, preview dampak, Kembali sebagai pilihan aman default, konfirmasi eksplisit, service validasi ulang. Jangan tampilkan aksi belum aktif. Refresh selalu read-only; tidak boleh membuat jadwal atau memainkan voice.
5. Setelah 01G5: satukan publikasi periode dalam workspace jika user menyetujui setelah uji, tanpa menghapus akses lama sebelum pengganti terbukti.

Standar: gunakan Page/Field dan theme workspace Admin, footer keyboard, ringkas tanpa kartu berulang; uji layar sempit, panjang nama, kosong, Esc, paginasi, fokus, data berubah saat preview, motion on/off. UI produksi baru pada 01G2D setelah rekonsiliasi 01G2C.
