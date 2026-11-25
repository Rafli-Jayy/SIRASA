# SIRASA — SCHED-PUBLICATION-01D1

Baseline: GitHub main `472bfd42ce0b0d127dc0ae55f1959df1404fcb60`.
Prasyarat: 01A, 01B, 01C sudah terpasang; 28 tabel aktual, PostgreSQL 18.6.

## Lingkup
01D1 adalah publikasi terbatas penugasan Loket/Poli, bukan penerbitan periode
operasional lengkap. Menu Admin sengaja tetap seperti baseline rollback sampai
01D2. Tidak memperbaiki import lama `schedule_service` atau mengaktifkan generator
lama. Tidak ada SQL migrasi, seed, reset, akun baru, atau perubahan `.env`.

## File patch
- UBAH `app/services/scheduling_inputs_service.py`: ekstrak pembacaan snapshot
  agar dapat digunakan kembali dalam transaksi tulis dengan lock; API 01B/01C
  tetap sama, preview tetap read-only.
- BARU `app/repositories/scheduling_publication_repo.py`: lock input/penugasan,
  insert penugasan dan audit parameterized, notifikasi UI.
- BARU `app/services/scheduling_publication_service.py`: cek role Admin, persetujuan,
  snapshot ulang, perbandingan preview lengkap, H-8, insert atomik.
- BARU `tools/publish_scheduling_01d1.py`: preview default read-only dan
  konfirmasi SIMPAN hanya dengan `--publish`.
- BARU `tests/test_scheduling_publication_01d1.py`: 17 unit test.
- BARU dokumen ini.

## Instalasi
1. Periksa `git status -sb` dan commit saat ini. Jangan menimpa perubahan lokal
   yang belum ditinjau. Gunakan branch task jika anggota tim.
2. Ekstrak ZIP ke folder sementara, salin file sesuai path relatif ke root SIRASA.
   Hanya `scheduling_inputs_service.py` ditimpa; lainnya baru.
3. Aktifkan venv dan jalankan:

```powershell
python -m pytest -q tests/test_scheduling_rules_01a.py tests/test_scheduling_inputs_01b.py tests/test_scheduling_generator_01c.py tests/test_scheduling_publication_01d1.py
```

Target 99 passed. Pengujian terisolasi 99 lulus; tidak menguji PostgreSQL nyata.

## Uji read-only dan penolakan

```powershell
python -m tools.publish_scheduling_01d1 --week 2026-11-30
```

Login Admin. Lima slot Layanan Harian 00:00–23:59 seharusnya TERBLOKIR jika data
sama dengan backup; PUBLIKASI DITOLAK. Tidak ada data diubah.

```powershell
python -m tools.publish_scheduling_01d1 --week 2026-11-30 --publish
```

Jika data masih sama, langsung ditolak, tidak sampai prompt SIMPAN; exit code 1
adalah penolakan yang diharapkan. Jika data sudah berbeda dan muncul konfirmasi,
tekan Enter untuk batal. Jangan ketik SIMPAN untuk tes ini. Tidak perlu mengirim
password atau dump baru.

## Cara kerja transaksi publikasi (untuk slot valid pada tahap berikutnya)
Preview terpisah dari konfirmasi; tidak menahan lock sambil menunggu Admin.
Saat disetujui, buka koneksi baru READ COMMITTED, lock duty_assignments SHARE ROW
EXCLUSIVE, lock tabel input SHARE, reotorisasi, baca ulang, hitung ulang preview,
bandingkan seluruh hasil, cek H-8 lagi, INSERT duty_assignments + activity_logs,
NOTIFY, cek H-8 akhir, commit bersama. Bila exception, psycopg context manager
rollback; bila jaringan terputus saat commit, status dapat tidak diketahui,
periksa daftar/preview sebelum mengulang. Lock timeout 3 detik per lock; deadlock
atau timeout bukan alasan melewati lock. Lock tingkat tabel dapat menunda penulis
lain secara singkat; uji konkurensi nyata masih diperlukan. Tidak menggunakan
ON CONFLICT DO NOTHING karena perubahan data harus ditinjau ulang.

## Keputusan/batasan
- Seluruh slot bermasalah (TERBLOKIR, KURANG, REVIEW) memblokir batch; slot lampau,
  lewat H-8, tutup, atau sudah penuh dilewati tanpa perubahan. Tidak ada overwrite.
- Tidak menyimpan penugasan Dokter meski pemetaan eksternal diberikan; schema
  tidak memiliki kualifikasi dokter persisten. Tidak membuat clinic_sessions.
- Belum ada identitas/indeks shift harian, periode terbit, hari libur global
  persisten, shift tambahan/cadangan, manajemen perubahan penugasan, HSC, atau
  penegakan aturan baru pada flow Loket/Poli lama. Batas kumulatif belum disetujui.
- Penugasan yang betul-betul disimpan dapat dibaca oleh CLI legacy; jangan gunakan
  publikasi nyata untuk pelayanan sampai integrasi siap. Alur legacy tidak
  diubah, dan publikasi ini bukan bukti kesiapan pelayanan end-to-end.
- Uji nyata jalur commit, rollback DB, hak akses LOCK dan konkurensi belum
  dilakukan. Tahap 01D2 perlu kebutuhan/shift valid dan workspace Admin; perubahan
  schema untuk fitur yang belum tersedia memerlukan persetujuan terpisah.
- Tidak ada penghapusan data atau commit GitHub oleh patch ini.
