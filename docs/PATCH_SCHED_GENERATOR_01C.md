# SIRASA — SCHED-GENERATOR-01C

## Baseline dan prasyarat
- GitHub Rafli-Jayy/SIRASA main `67a8078f887bf8574b5e78dabd5d8197d2cd3af3` (HEAD diperiksa pada saat pembuatan).
- PostgreSQL 18.6, schema sirasa 28 tabel sesuai snapshot 25 November 2026.
- Patch 01A dan 01B harus sudah terpasang dan lulus uji lokal (54 test). 01C tidak menggantikan keduanya.
- Referensi: Dokumen Keputusan Rancangan SIRASA V1.0, aturan Project V3.1, source 01A/01B aktual.

## Isi ZIP (5 file baru saja)
- `app/repositories/scheduling_generator_repo.py`: query penugasan aktif dan waktu DB.
- `app/services/scheduling_generator_service.py`: generator preview pure dan API service Admin.
- `tools/preview_scheduling_generator_01c.py`: alat uji preview DB dan demo offline.
- `tests/test_scheduling_generator_01c.py`: unit test 01C.
- `docs/PATCH_SCHED_GENERATOR_01C.md`: dokumen ini.

## Cara pasang
Ekstrak ZIP; gabungkan folder app, tools, tests, docs dengan folder SIRASA yang sudah ada. Jangan mengganti folder utuh. Jika file dengan nama yang sama sudah ada, periksa diff dahulu. Tidak ada file SQL, .env, aset voice, atau akun di patch. Tidak perlu migrasi, reset, atau seed.

Dari root SIRASA dengan virtual environment aktif:

```powershell
python -m pytest -q tests/test_scheduling_rules_01a.py tests/test_scheduling_inputs_01b.py tests/test_scheduling_generator_01c.py
python -m tools.preview_scheduling_generator_01c --demo
python -m tools.preview_scheduling_generator_01c --week 2026-11-30
```

Demo menggunakan data fiktif (tanpa login, tanpa DB), 10 posisi Loket selama 5 hari, 4 petugas, 5 jam/shift. Hasil: 10 slot USULAN, distribusi jumlah shift 3,3,2,2 (15,15,10,10 jam). ID di demo tidak merujuk ke akun nyata. Preview DB menggunakan login Admin asli; password tidak terlihat saat mengetik. Tidak perlu mengirim password. Data aktual sebelumnya berisi 5 kebutuhan Layanan Harian 00.00–23.59 sehingga diharapkan 5 TERBLOKIR dan 0 USULAN selama data masih sama.

## Alur fungsi
1. `preview_week()` otorisasi role; membuka koneksi menggunakan config yang sama.
2. `_read_week_on_connection()` dari 01B memulai transaksi REPEATABLE READ, READ ONLY; validasi Admin aktif dan baca snapshot kebutuhan, master, staff, ketidaktersediaan.
3. `database_now()` mengambil jam server; `existing_assignments()` mengambil seluruh assignment TERJADWAL pada periode, termasuk yang tidak memiliki kebutuhan efektif.
4. `build_schedule_preview()` menormalkan jam ke WIB; filter hari lampau, libur skenario, kebutuhan nol, validitas shift dan H-8. Penugasan lama dipertahankan; slot penuh yang sesuai diberi TERPENUHI_EXISTING; slot konflik memerlukan review. Tidak memilih dokter tanpa mapping spesialisasi eksplisit.
5. Untuk setiap hari, maximum-cardinality bipartite matching mencocokkan posisi kebutuhan dan kandidat (satu petugas per hari). Prioritas pencarian: kandidat lebih sedikit, lalu kunci slot; kandidat diurutkan menurut durasi penugasan terencana di minggu target, lalu ID. Augmenting path dapat mengalihkan pilihan sementara untuk mengisi lebih banyak posisi. Ini bukan optimisasi global lintas minggu atau biaya rotasi minimum.
6. Preview melaporkan hasil per slot. Tidak ada insert/update/delete/publikasi/penutupan otomatis. Jam existing diambil dari master saat ini, bukan snapshot historis. Semua query memakai parameter.

## Arti status
- USULAN: kebutuhan slot terpenuhi secara tentatif pada lingkup aturan 01C; **bukan izin publikasi**.
- TERPENUHI_EXISTING: kebutuhan sudah tercakup oleh assignment existing yang lolos verifikasi 01C, tidak menambah assignment.
- KURANG: kandidat setelah alokasi tidak memenuhi seluruh posisi. Usulan sebagian hanya untuk review, tidak boleh langsung diterbitkan.
- TERBLOKIR: kebutuhan memiliki hambatan input/aturan.
- REVIEW: assignment existing perlu ditinjau, termasuk penutupan slot atau petugas tidak eligible. Tidak diganti otomatis.
- LEWAT: tanggal lampau.
- LEWAT_H8: melewati batas normal H-8.
- TUTUP: kebutuhan nol atau tanggal libur pada skenario, tanpa assignment existing terkait.

## Keputusan teknis sementara dan batasan
- Pemerataan dihitung dari durasi **terencana** minggu target, termasuk assignment existing; periode histori dan penggunaan jam aktual belum disepakati. Tie-break ID untuk reproducibility, bukan kebijakan rotasi jangka panjang.
- Interpretasi konservatif: dua ID shift operasional berbeda pada tanggal sama wajib punya jeda 30 menit; banyak fasilitas dalam satu shift ID tidak dianggap bentrok. Konflik existing/shift lama memblokir usulan hari tersebut. Perlu review ketua jika aturan gap semestinya per fasilitas.
- Satu shift per petugas/hari; tidak memberi tambahan shift otomatis. Jika ditemukan beberapa assignment existing pada satu hari bagi petugas yang sama, tandai masalah hari itu, tanpa menebak apakah approval historis sudah ada.
- Data `users` tidak menyimpan spesialisasi dokter. Preview DB **tidak mengusulkan dokter**; pure function dapat diuji dengan mapping room_id -> eligible user_id yang dipasok eksplisit, tetapi mapping ini belum disimpan atau ditawarkan sebagai cara bypass CLI.
- Hari libur global persisten, identitas shift harian/publikasi, cuti H-1 pada write path, HSC, cadangan, batas jam kumulatif, durasi shift min/max, istirahat antarhari, pembentukan clinic_sessions dan publikasi atomik belum diimplementasikan. Tidak ada UI Admin baru; impor lama schedule_service.py belum diperbaiki pada tahap preview ini.
- Generator belum memvalidasi ketercukupan lintas role untuk membuka Poli atau kapasitas pelayanan. Penugasan partial/USULAN tidak boleh dipublikasikan berdasarkan preview ini saja. Data kebutuhan/shift lama dipertahankan. Tidak menghapus akun/data apa pun.
- 01B dapat memblokir slot lebih awal bila kandidat se-role tidak cukup. 01C tidak mencoba mengisi sebagian slot tersebut.

## Pengujian yang dilakukan
Python 3.13.5, pytest 9.0.2, lingkungan terisolasi dengan modul 01A, 01B, 01C dan kontrak session/permissions: 82 passed (23 + 31 + 28). Demo CLI offline berhasil. Uji DB asli, full regression suite, Windows Python lokal, UI Admin, dan concurrent publication belum dijalankan. Query repository baru diuji via fake cursor; PostgreSQL asli harus diuji di laptop.

## Rollback patch
Hapus hanya 5 file baru dalam daftar di atas jika tidak dipakai patch selanjutnya. Database tidak berubah. Tidak perlu reset. Jangan jalankan git reset --hard atau hapus folder aplikasi.
