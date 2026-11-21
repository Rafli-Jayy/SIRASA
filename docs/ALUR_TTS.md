# SIRASA — DEV-VOICE-001 (Piper TTS Lokal)

## Pemisahan tanggung jawab

`Loket/Poli` -> `call_events` -> trigger `auto_tts_job` -> `tts_events`
-> `app.voice_worker` -> `tts_repo` -> `voice_worker_service` -> `voice_service`
-> `tts_engine` (Piper .exe + model ONNX -> WAV sementara -> winsound).

Layar pasien tetap berada pada menu Petugas Poli. Worker adalah **proses audio tanpa role atau dashboard tersendiri**, berjalan di satu terminal pada komputer yang mengeluarkan suara.

## Menjalankan

1. Pastikan patch DEV-004B, migrasi Loket, dan DEV-004C sudah terpasang.
2. Dari ZIP `VOICE TEST.zip`, salin seluruh `VOICE TEST/bin/*` ke `assets/tts/bin/`,
   dan `VOICE TEST/models/*` ke `assets/tts/models/`. Jangan copy file WAV pengujian.
3. Pastikan `.env` punya konfigurasi PostgreSQL yang benar. Opsi `TTS_*` pada `.env.example` boleh ditambahkan manual jika ingin mengganti default.
4. Periksa aset: `.\.venv\Scripts\python.exe -m app.voice_worker --check`
5. Coba suara tanpa database: `.\.venv\Scripts\python.exe -m app.voice_worker --test-voice` (hentikan worker aktif dulu).
6. Jalankan satu terminal worker audio: `.\.venv\Scripts\python.exe -m app.voice_worker`
7. Terminal lain tetap menjalankan `python -m app.main` untuk Loket, Poli, Admin.
8. Setelah panggilan baru, worker akan membaca `tts_events` dan memutarnya.
   Gunakan Ctrl+C untuk menghentikan worker.

`--once` memproses paling banyak satu event; berguna untuk tes satu panggilan.
`--recover` mengubah event tertahan `DIPROSES` menjadi `GAGAL` TANPA memutarnya.
`--retry ID` memasukkan kembali satu event `GAGAL` yang panggilannya masih aktif.
**Hindari retry sebelum memastikan suara belum diputar**; sesudah gangguan mendadak, database tidak selalu dapat mengetahui apakah speaker sudah mengeluarkan suara.

## Ketentuan integritas

- Worker memakai `pg_try_advisory_lock(2026,4101)` per koneksi aktif agar satu proses memegang speaker lintas terminal yang berbagi PostgreSQL.
- Hanya event terbaru yang masih `DIPANGGIL` pada tanggal layanan hari ini yang dibacakan; yang basi ditandai `DILEWATI`.
- Setelah diambil, `DIPROSES` dicatat/commit sebelum sintesis. Sukses -> `DIPUTAR`, gagal -> `GAGAL`; **tidak auto-retry** untuk mencegah pengulangan terus-menerus.
- Layar refresh tidak menghasilkan event suara. Panggilan ulang memang menghasilkan event baru.
- Audio hanya menyebut nomor dan lokasi; tidak pernah menyebut nama pasien.
- Pekerjaan audio dilakukan di terminal worker, sehingga CLI Loket/Poli tidak tertahan saat suara diputar.
- File WAV sementara disimpan di direktori temporer dan dibersihkan setelah pemutaran.
- Tidak ada SQL migration, perubahan 23 tabel, atau akun tambahan.

## Batasan uji

Unit test dapat dijalankan offline Linux dengan player/runner tiruan. Suara asli hanya bisa diverifikasi pada Windows yang memiliki `piper.exe`, model, dan speaker. Integration test PostgreSQL perlu dijalankan di lingkungan pengguna.
