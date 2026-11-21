# SIRASA — Master Project dan Status Aktual

**Acuan statis:** GitHub `Rafli-Jayy/SIRASA`, branch `main`, commit `a2b3d26e2960c70359c981f64acea3d2c2e1d5e6` (diverifikasi 21 November 2026). Snapshot dapat berubah. Nama ZIP "22NOV" adalah label paket sumber, bukan jaminan tanggal commit.

## Tujuan
Proyek kuliah simulasi pelayanan rawat jalan. Python CLI memakai Rich, Questionary, workspace `prompt_toolkit`, psycopg/PostgreSQL `sirasa_db` schema `sirasa`, dan TTS lokal. Gunakan pasien **fiktif**, ID simulasi 6 digit, bukan data kesehatan sungguhan. Multi-terminal dapat berbagi satu DB; sinkronisasi kode memakai Git, bukan sinkronisasi DB.

## Role dan kepemilikan
- **ADMIN:** master akun/fasilitas, jadwal/penugasan, monitoring, status kehadiran, riwayat, voice settings, penutupan harian sesuai kode.
- **LOKET:** menerbitkan tiket, check-in, antrean, panggilan dan recall, status Hadir/Belum Hadir, formulir pendaftaran dan monitoring.
- **POLI:** check-in, lihat antrean Poli, panggil ke ruang dokter yang siap, recall, serah terima, status antrean/layar nomor.
- **DOKTER:** router masih placeholder pada baseline; tabel pemeriksaan bukan bukti UI pemeriksaan tersedia.

## Alur layanan disepakati
Admin menyiapkan jadwal/penugasan → Loket check-in → terbit tiket → panggil → Hadir/Belum Hadir → Hadir langsung form → validasi Poli dan kunjungan → DB memasukkan antrean Poli otomatis → Poli check-in/panggil ruang dokter siap → konfirmasi hadir/serah terima. Pemeriksaan dan penutupan dokter belum termasuk klaim implementasi operasional. Nomor global harian sama di sepanjang alur; **tanpa Kios** terpisah. Prioritas Loket 2:1; aturan recall/terlewat tetap mengikuti service; jangan membuat antrean Poli kedua di Python.

## Struktur kode aktual
```text
app/launcher.py              # entrypoint default + ManagedVoice
app/main.py                  # alur login/aplikasi
app/ui/                     # auth, admin, loket, poli, router, UI theme/motion
app/services/               # aturan bisnis dan orkestrasi transaksi
app/repositories/           # SQL parameterized
app/utils/                  # permission, security, engine/aset voice
app/db.py, app/config.py
app/voice_worker.py
sql/schema_reference_14nov.sql
sql/migrations/             # migrasi Loket dan voice
tests/                      # unit/regresi, sebagian historis
assets/tts/                 # README di Git; binary/model dipasang lokal
```

## Status yang bisa dibuktikan dari source
| Area | Keadaan di commit acuan | Yang belum boleh diklaim |
|---|---|---|
| Login/Admin | Ada implementasi dan workspace fullscreen | Belum otomatis berarti fungsi DB laptop berhasil |
| Loket | Ada workspace/flow otomatis | Belum berarti semua skenario PostgreSQL live lolos |
| Poli | Ada menu Rich/Questionary dan service | UI fullscreen card setara Admin belum ada |
| Dokter | Placeholder | Check-in/kesiapan/pemeriksaan UI tidak operasional |
| Voice | Launcher managed, Piper/Pocket/Sherpa, pengaturan Admin, fallback | Model & dependency speaker belum otomatis terpasang; audio live harus diuji |
| Database | Kontrak source mengharapkan 25 tabel, termasuk dua voice | Jumlah/migrasi aktual server pengguna belum diverifikasi |
| Installer | `installer.py` historis adalah installer patch refactor | Bukan installer onboarding multi-engine siap produksi |

## Hal penting untuk diluruskan
- `README.md` GitHub masih menjelaskan DEV-002A, sehingga **usang** untuk fitur sekarang. `docs/ALUR_KIOS.md` di laptop adalah arsip lama; bukan role/flow aktif.
- SQL `schema_reference_14nov.sql` bukan skrip yang boleh dieksekusi ulang pada DB berisi data. Migrasi harus diperiksa satu per satu, disetujui dan dibackup terlebih dahulu.
- File Project, source yang belum dipush, dan repo GitHub adalah hal berbeda. Commit tugas wajib disebut agar revisi bisa diaudit.
- Pengujian pada audit ZIP sebelumnya terbatas (saat itu `test_ui_compact004.py` gagal saat koleksi). Jangan gunakan angka lama sebagai bukti versi baru sudah lulus.

## Backlog yang belum otomatis disetujui
1. Dokumentasi instalasi yang sesuai launcher baru; asset checker/installer modular tanpa reset DB.
2. Review konsistensi UI Poli terhadap standar Admin/Loket dalam task terpisah.
3. Dokter shift/check-in/kesiapan (DOKTER-001), sebelum modul pemeriksaan.
4. Uji integrasi lintas role dan voice pada Windows/PostgreSQL nyata.
5. Template teks pengumuman bebas **hanya usulan**; baseline saat ini memakai variasi teks berdasarkan percobaan, tetap tanpa nama pasien publik.
