# SIRASA — Sistem Informasi Antrean Rumah Sakit

**SIRASA** adalah aplikasi simulasi manajemen antrean rawat jalan rumah sakit berbasis **Python CLI** dengan basis data **PostgreSQL** (`schema sirasa`, zona waktu `Asia/Jakarta` UTC+7), pembaruan antrean *real-time* (`LISTEN/NOTIFY`), serta pengumuman panggilan suara otomatis berbasis **Text-to-Speech (TTS) offline** (Piper TTS).

> Proyek ini dikembangkan sebagai sistem simulasi/akademik untuk alur layanan rawat jalan, bukan perangkat lunak medis produksi.

---

## Fitur Utama

### 1. Autentikasi & Hak Akses Berbasis Peran (RBAC)
- Login menggunakan `username` (*case-insensitive*) dan verifikasi password **bcrypt** (minimal 12 karakter, maksimal 72 byte UTF-8).
- Pembatasan akses per peran (`ADMIN`, `LOKET`, `POLI`, `DOKTER`) dengan pesan kegagalan login seragam.
- Mendukung multi-terminal independen (satu terminal satu sesi).

### 2. Administrator IT / Manajemen (`ADMIN`)
- **Manajemen Petugas**: kelola akun pengguna, reset password, aktivasi akun, dan kualifikasi Poli khusus `DOKTER` (`doctor_clinic_eligibility`).
- **Manajemen Fasilitas**: kelola data Poli, Ruang pemeriksaan, dan Loket pendaftaran.
- **Jadwal & Penugasan**: atur template shift, jadwal mingguan rutin, penugasan harian, hari libur operasional, serta penggantian petugas darurat.
- **Monitoring Pelayanan & Kesiapan**: pantau antrean berjalan, status kehadiran/kesiapan petugas, serta log aktivitas sistem.
- **Pengaturan Suara & Pengumuman**: konfigurasi engine TTS lokal dan pengujian suara (*test voice*).
- **Penutupan Harian & Kendali Khusus**: tinjau dan tutup transaksi hari layanan sebelumnya tanpa menghapus riwayat, serta intervensi kendali khusus (*HSC*).

### 3. Petugas Loket (`LOKET`)
- Penerbitan nomor antrean harian dan pemanggilan antrean Loket secara otomatis maupun manual.
- Pendaftaran pasien dan penentuan Poli tujuan sesuai ketersediaan sesi/kapasitas.

### 4. Petugas Poli (`POLI`)
- Pemantauan antrean pasien yang sudah terdaftar ke Poli terkait.
- Pemanggilan pasien dengan pengumuman suara TTS (termasuk nama pasien) dan serah terima ke Dokter.

### 5. Dokter (`DOKTER`)
- Check-in kesiapan (`SIAP`) dengan pemilihan ruang/jadwal otomatis.
- Alur pemeriksaan pasien terstruktur dalam **6 langkah**: *Anamnesis → Vital → Fisik → Diagnosis → Tindakan → Review*, termasuk pencatatan rekam pemeriksaan dan transfer/rujukan.

### 6. Sinkronisasi Real-Time & Worker Suara
- Menggunakan `LISTEN/NOTIFY` PostgreSQL (kanal `sirasa_ui_v1`) agar perubahan antrean langsung terlihat antar-terminal tanpa polling berlebih.
- **Voice Worker** memutar panggilan suara antrean secara lokal dan mencatat event ke `tts_events`.

---

## Arsitektur & Teknologi

| Komponen | Teknologi / Keterangan |
| :--- | :--- |
| Bahasa & Runtime | Python 3.11+ |
| Antarmuka Terminal (CLI) | `rich`, `questionary`, `prompt_toolkit` |
| Basis Data | PostgreSQL 14+ (`schema sirasa`: 40 tabel, 4 view, 66 function, 47 trigger) |
| Driver Database | `psycopg[binary]` v3 (termasuk `LISTEN/NOTIFY`) |
| Keamanan Password | `bcrypt` & `pgcrypto` |
| Konfigurasi Environment | `python-dotenv` (`.env`) |
| Text-to-Speech (TTS) | Piper TTS lokal (`assets/tts`) |
| Pengujian | `pytest` |

---

## Struktur Direktori Utama

```text
SIRASA/
├── app/
│   ├── core/            # Keamanan, permissions, session, dan engine TTS
│   ├── repositories/    # Akses data PostgreSQL (SQL terparameterisasi)
│   ├── services/        # Logika bisnis per modul & penjadwalan
│   ├── ui/              # Tampilan CLI interaktif per role
│   ├── utils/           # Helper formatting, security, dan engine suara
│   ├── bootstrap_admin.py
│   ├── config.py
│   ├── db.py            # Koneksi database & pemeriksaan schema
│   ├── launcher.py      # Launcher utama (UI + Voice Worker)
│   ├── main.py          # Entry point aplikasi tanpa managed worker
│   ├── realtime.py      # Listener LISTEN/NOTIFY PostgreSQL
│   └── voice_worker.py  # Worker pemutar pengumuman suara
├── sql/
│   ├── SIRASA_SCHEMA_FINAL.sql  # Skema database final (40 tabel)
│   ├── migrations/              # Riwayat migrasi SQL
│   └── diagnostics/             # Skrip audit & verifikasi read-only
├── tests/               # Unit & integration test suite
├── docs/                # Dokumentasi teknis & alur program
├── .env.example         # Template konfigurasi environment
└── requirements.txt     # Daftar dependensi Python
```

---

## Instalasi & Menjalankan Aplikasi (Windows PowerShell)

### 1. Clone Repositori & Siapkan Virtual Environment
```powershell
git clone https://github.com/Rafli-Jayy/SIRASA.git
cd SIRASA
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 2. Konfigurasi Database PostgreSQL
1. Buat database baru bernama `sirasa_db` di PostgreSQL / pgAdmin 4.
2. Impor dan jalankan `sql/SIRASA_SCHEMA_FINAL.sql` pada `sirasa_db` untuk membuat schema `sirasa` beserta seluruh tabel, view, fungsi, dan trigger.
3. Jika memerlukan data akun awal, jalankan skrip seed akun (`SEED_AKUN_SIRASA.sql`) atau buat Admin pertama lewat CLI pada langkah 4.

### 3. Konfigurasi `.env`
```powershell
Copy-Item .env.example .env
notepad .env
```

Sesuaikan parameter koneksi database dan TTS lokal:
```env
DB_HOST=localhost
DB_PORT=5432
DB_NAME=sirasa_db
DB_USER=postgres
DB_PASSWORD=password_postgres_anda
DB_CONNECT_TIMEOUT=5
APP_NAME=SIRASA

TTS_ASSETS_DIR=assets/tts
TTS_LENGTH_SCALE=1.1
TTS_TIMEOUT_SECONDS=45
TTS_POLL_SECONDS=0.3
SIRASA_NO_MOTION=0
```

### 4. Verifikasi Database & Buat Admin Pertama (Jika Belum Ada)
Cek koneksi dan kesiapan schema:
```powershell
.\.venv\Scripts\python.exe -m app.db
```

Jika database belum memiliki akun `ADMIN` sama sekali, jalankan satu kali:
```powershell
.\.venv\Scripts\python.exe -m app.bootstrap_admin
```
*(Lewati langkah ini jika akun Admin sudah dimasukkan melalui skrip seed SQL.)*

### 5. Jalankan Aplikasi SIRASA
- **Mode Lengkap (UI + Voice Worker lokal):**
  ```powershell
  .\.venv\Scripts\python.exe -m app.launcher
  ```
- **Mode Klien (tanpa Voice Worker lokal, cocok untuk terminal kedua/petugas lain):**
  ```powershell
  .\.venv\Scripts\python.exe -m app.launcher --client
  ```
- **Menjalankan UI saja secara langsung:**
  ```powershell
  .\.venv\Scripts\python.exe -m app.main
  ```

---

## Catatan Keamanan
- Jangan pernah mengunggah file `.env` atau kredensial database ke repositori Git.
- Password pengguna disimpan menggunakan hash `bcrypt` (`password_hash`), tidak pernah dalam teks biasa.
- Seluruh query SQL menggunakan parameter binding untuk mencegah SQL injection.
