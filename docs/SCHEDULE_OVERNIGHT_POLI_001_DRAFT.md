# SCHEDULE-OVERNIGHT-POLI-001 — kandidat integrasi tanggal pelayanan Poli

**Status DRAFT.** Hanya untuk checkpoint/ujicoba terisolasi. Jangan apply ke aplikasi atau database presentasi. Baseline GitHub `Rafli-Jayy/SIRASA`, commit `b38cfb8e184c1582119a02b37ca70b620e10be9c` (branch `feature/schedule-complete`); file diperiksa langsung melalui konektor GitHub: `app/repositories/poli_repo.py` blob `4a8d2f897fe33315453bb212cd429caf005fa150`, `app/services/poli_service.py` blob `a742f7c2734c813fef90930a5936eb2a72290390`. Diff dibuat dari source tersebut dengan asumsi perubahan JOIN Poli pada 004B3 sudah diterapkan. File `00_KONTEKS_SIRASA.md` tidak ditemukan; acuan pendukung adalah kontrak V1, status V3.1, dump schema aktual dan keputusan terbaru pengguna. Tidak ada perubahan database, UI, fasilitas, Dokter, atau flow bisnis Poli. Tidak mengubah AUTO-006.

## Isi ZIP (file baru saja)
- `patches/candidates/SCHEDULE_OVERNIGHT_POLI_001.patch` — kandidat diff terhadap dua file Poli, tidak mengganti source aktif saat ekstraksi.
- `tests/test_overnight_poli_candidate_001.py` — cek diff, kontrak statis, dan pengujian terhadap source baseline Git jika tersedia.
- Dokumen ini.

## Perubahan
- Model `PoliDuty` membawa `work_date` bertipe date. Data tanggal yang hilang atau tidak valid ditolak, bukan diganti tanggal kalender.
- Penugasan kemarin ditampilkan hanya ketika interval jam efektif masih berjalan. Menggunakan `starts_at <= statement_timestamp() < ends_at`, memeriksa `daily_status` bukan DITUTUP; hari ini tetap terlihat seperti sebelumnya, dan aksi di luar jam tetap ditolak. Tidak membuka check-in lebih awal.
- Dashboard, pencarian panggilan aktif, pemilihan nomor menunggu, geser lima, daftar tertunda, reaktivasi dan layar publik menyaring sesi berdasarkan `duty.work_date`, clinic_id, shift_id (atau queue_control_id yang sudah terkunci). Tanggal dikirim sebagai parameter SQL.
- Pemilihan ruang dokter mempertahankan syarat SIAP, akun/ruang aktif, ketiadaan pemeriksaan/claim aktif, serta lock attendance. Tambahan pemeriksaan interval jam efektif dokter, shift aktif, dan status snapshot bukan DITUTUP. Tidak mengubah pemilihan ruang manual atau FIFO Poli yang ada.
- Sesi kunjungan dan tanggal tiket harus tetap sama sesuai `validate_new_visit`. Kandidat Loket sebelumnya menangani pembuatan sesi tersebut; patch ini tidak mengganti fungsi penerbit tiket.

## Pemasangan draft dan pemeriksaan tanpa mengubah aplikasi
Ekstrak ZIP ke root SIRASA pada branch feature. Jangan menjalankan SQL kandidat atau mengaktifkan diff ini.

```powershell
python -m pytest -q tests/test_overnight_poli_candidate_001.py
```

Tes exact baseline mengambil file melalui `git show` dari commit di atas, menambahkan perubahan JOIN 004B3 pada salinan sementara, lalu apply-check, kompilasi dan menjalankan fungsi query dengan cursor tiruan. Tidak mengubah worktree dan tidak mengakses PostgreSQL. Jika commit tidak tersedia, sepuluh kasus exact baseline dilewati. Target 34 lulus hanya bila semua kasus berhasil; bukan hasil yang sudah diperoleh di laptop pengguna.

Boleh simpan 3 file ini sebagai checkpoint setelah review; jangan merge main atau memasukkan SQL draft dalam jalur deploy otomatis. Jangan stage rahasia, dump data/hash, .env, atau aset lokal.

## Prasyarat aktivasi (belum dipenuhi)
004B3 SQL dan diff efektif, constraint 24 jam, fungsi penerbitan tiket lintas malam, kandidat Loket, guard rollover, audit checkout/monitoring (UI menu Poli masih memakai tanggal kalender untuk daftar checkout tertunda), dan validasi generator/izin/penutupan lintas hari harus disatukan serta diuji di PostgreSQL terisolasi. Audit seluruh pemanggil repo dan fixture yang membuat `PoliDuty` karena field wajib baru; fixture lama mungkin perlu `work_date`. Pastikan semua perubahan kompatibel dengan source dan database aktual. Jangan paksa diff dengan --reject. Tidak ada migrasi baru dari paket ini. Jangan mengaktifkan shift malam hanya karena diff lolos tes statis.

## Pengujian yang benar-benar dilakukan
- `24 passed, 10 skipped` di container: 1 cek numstat, 1 apply/reverse pada fixture konteks hunk, 8 cek guard/tanggal, 10 cek propagasi tanggal, 4 cek urutan parameter secara statis. Bukan uji fungsi penuh.
- Sepuluh kasus exact baseline (kompilasi 2 file dan 9 cek query dengan cursor tiruan) dilewati karena objek Git tidak tersedia di container; `git ls-remote` gagal DNS. Source lengkap dibaca lewat konektor, bukan clone. Tidak ada pengujian PostgreSQL/Windows atau regresi seluruh aplikasi.
- ZIP akan diperiksa integritas saat pembuatan.

## Uji penerimaan akhir yang diperlukan
Fixture fiktif shift 22:00–06:00: panggil nomor yang sama sebelum/sesudah tengah malam; nomor tanggal baru tidak ikut dipanggil; recall/hadir/missed/reaktivasi menggunakan tanggal awal shift; dokter shift lain/tutup/tidak siap ditolak; dua petugas tidak melakukan panggilan ganda; saat 06:00 aksi baru ditolak; checkout, kapasitas, rollover dan UI Loket AUTO-006 tetap benar. Uji legacy siang, kondisi konflik, dan rollback transaksi nyata. Dokter belum menjadi modul operasional baru.
