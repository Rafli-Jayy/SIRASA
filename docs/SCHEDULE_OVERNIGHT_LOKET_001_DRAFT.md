# SCHEDULE-OVERNIGHT-LOKET-001 — kandidat pembaca tanggal pelayanan

Status: DRAFT, jangan pasang ke database/CLI operasional. Bukan paket final kumulatif. Tidak ada migrasi, perubahan UI, atau reset. Scope hanya Loket (UI tetap AUTO-006); Ubah Fasilitas tidak termasuk. `00_KONTEKS_SIRASA.md` belum tersedia; kontrak V1 dan revisi pengguna digunakan. Baseline: source GitHub `Rafli-Jayy/SIRASA` main, blob repository `c13f44ab4fbe1ba9b334014ddde5189369261640`, service `c58fdb244e8c342512e0a633035474ccfa03a9de`. Repository Loket dalam diff mengasumsikan dua join pembaca efektif dari UI-FLOW-004B3 sudah diterapkan. Source Windows aktual belum tersedia.

## Isi
- `patches/candidates/SCHEDULE_OVERNIGHT_LOKET_001.patch`: diff untuk `app/repositories/loket_repo.py` dan `app/services/loket_service.py`, disimpan sebagai kandidat (tidak mengganti app saat ekstraksi).
- `tests/test_overnight_loket_candidate_001.py`: pemeriksaan statis diff dan eksekusi fungsi utuh yang terkandung di hunk menggunakan cursor tiruan.
- Dokumen ini.

## Perubahan
- Penugasan: jam efektif absolut `starts_at <= statement_timestamp() < ends_at`, tidak menerima snapshot DITUTUP; hari sebelumnya terlihat hanya jika shift masih berjalan. Waktu berasal dari DB, bukan input bebas. Jam snapshot via pembaca 004B3. Pemeriksaan role, user, counter, attendance serta lock dasar tetap ada.
- Service meneruskan `duty.work_date` ke summary, statistik, preview, pemanggilan, pencarian nomor aktif (guard klaim lama tetap), panggil ulang, ketidakhadiran, daftar tertunda, reaktivasi, dan pembatalan pendaftaran. Posisi tunggu juga dibatasi tanggal tersebut. Tanggal tidak valid ditolak; jika tanggal tiket terbit berbeda dengan tugas, exception sebelum audit/commit dimaksudkan membatalkan transaksi.
- Pendaftaran menggunakan `entry['service_date']` untuk memilih Dokter yang sedang bertugas dan membentuk sesi Poli, agar cocok dengan `validate_new_visit`. Jika dokter pada tanggal pelayanan itu tidak ada, tetap ditolak. Tidak mengubah kategori atau nomor tiket.
- Rasio 2:1 dipertahankan; kandidat menghitung jatah dari maksimal dua event AWAL terakhir pada tanggal/queue yang sama, bukan menggunakan nilai global dari tanggal lain. Global queue control tetap dikunci sebelum baca histori/pilih nomor, dan kolom priority_streak masih di-update oleh jalur panggil lama. Pengurutan event berdasarkan ID. Perubahan ini adalah keputusan implementasi untuk isolasi tanggal; perlu tes SQL nyata termasuk konkurensi dan perbandingan perilaku legacy.

## Pemeriksaan opsional
Ekstrak ZIP ke root, jangan jalankan migrasi yang belum disetujui, jangan apply patch ini untuk demo. Jalankan:

```powershell
python -m pytest -q tests/test_overnight_loket_candidate_001.py
```

Target 12 passed (memerlukan Git dan pytest). Tes hanya mengukur integritas hunk, apply-check pada scaffold konteks diff, parameter SQL dengan cursor tiruan untuk tiga fungsi utuh, dan kontrak statis. Tidak menguji semua fungsi service, sintaks SQL di server, aplikasi live, atau rollback transaksi nyata. `git apply --numstat` berhasil. `git apply --check` terhadap source lengkap **belum** dijalankan; hanya scaffold konteks. Koneksi jaringan dari container ke GitHub tidak tersedia; source diperiksa melalui konektor, bukan di-clone ke workspace.

Untuk audit kompatibilitas pada branch uji yang sudah memiliki dua perubahan JOIN LATERAL 004B3:

```powershell
git apply --check patches/candidates/SCHEDULE_OVERNIGHT_LOKET_001.patch
```

Jika gagal, simpan output dan jangan paksa (termasuk jangan pakai --reject). Jika berhasil, ini hanya bukti konteks diff cocok, bukan izin aktivasi. Jangan apply sebelum SQL penerbit lintas malam, constraint 24h, reader 004B3, proteksi rollover dan integrasi Poli divalidasi bersama. API repo berubah; audit pemanggil eksternal dan tes lokal lama sebelum rilis. Checkout/manual attendance lintas malam, worker voice, monitoring global, jadwal generator, izin dan libur juga perlu audit. Handoff ke Poli belum operasional lintas malam; UI tidak disentuh dan belum ada uji AUTO-006 di Windows.

## Checkpoint Git
Boleh commit draft/diagnostic pada branch feature terpisah. Tinjau git diff --cached; jangan stage .env, data pribadi, dump schema dengan hash/credential, .venv, aset Piper, atau migrasi kandidat ke alur deploy otomatis. Jangan merge main hingga uji integrasi. Setelah push, catat branch dan commit (git rev-parse HEAD). Gunakan checkpoint aktual untuk membuat paket final, bukan menebak dari rekonstruksi patch.
