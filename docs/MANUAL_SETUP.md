# Manual Setup Aplikasi SIRASA

SIRASA (*Sistem Informasi Pelayanan Rawat Jalan*) adalah aplikasi simulasi manajemen antrean, penjadwalan petugas, dan pemeriksaan rawat jalan berbasis CLI interaktif dengan PostgreSQL (schema `sirasa`). Dokumen ini memandu instalasi dari nol di lingkungan baru hingga aplikasi siap dijalankan dan diuji.

## 1. Prasyarat Perangkat Lunak

| Komponen | Versi / Catatan | 
| ----- | ----- | 
| Sistem Operasi | Windows 10/11 (PowerShell), Linux, atau macOS | 
| Python | 3.11+ (teruji pada Python 3.14.7) dengan `venv` dan `pip` | 
| PostgreSQL | PostgreSQL 18.x (dump `sql/SIRASA_SCHEMA_FINAL.sql` berasal dari PostgreSQL 18.6) beserta `psql` | 
| Ekstensi PostgreSQL | `plpgsql` (`1.0`), `pgcrypto` (`1.4`), `btree_gist` (`1.8`) | 
| Git | 2.30+ untuk mengambil source code dan pembaruan dari GitHub | 
| Terminal | Mendukung UTF-8 dan box-drawing (Windows Terminal, PowerShell, atau terminal modern) | 
| Audio TTS offline *(opsional)* | Piper / Sherpa-ONNX / PocketTTS bila ingin memutar panggilan suara lokal | 

Zona waktu operasional penjadwalan menggunakan **WIB (`Asia/Jakarta`, UTC+7)**.

## 2. Mengambil File Proyek lewat Git

Pastikan perubahan final di komputer asal sudah di-push ke repositori GitHub [Rafli-Jayy/SIRASA](https://github.com/Rafli-Jayy/SIRASA), lalu clone di komputer baru:

```
git clone https://github.com/Rafli-Jayy/SIRASA.git
cd SIRASA

```

Kalau repositori bersifat privat, login dulu lewat GitHub CLI (`gh auth login`) atau pakai Personal Access Token saat diminta password.

Cek posisi branch, commit terakhir, dan isi folder root:

```
git status
git log -n 1 --oneline

```

Pastikan `app`, `sql`, `tests`, `.env.example`, dan `requirements.txt` berada langsung di folder `SIRASA`. Nanti saat ada pembaruan di GitHub, cukup tarik dari folder proyek:

```
git pull origin main

```

## 3. Konfigurasi Environment

Salin `.env.example` menjadi `.env` di folder root proyek.

**Windows PowerShell:**

```
Copy-Item .env.example .env
notepad .env


```

**Linux / macOS:**

```
cp .env.example .env


```

Isi parameter di `.env` sesuai server PostgreSQL lokal:

```
DB_HOST=localhost
DB_PORT=5432
DB_NAME=sirasa_db
DB_USER=postgres
DB_PASSWORD=isi_password_postgres
DB_CONNECT_TIMEOUT=5
APP_NAME=SIRASA

# Opsional: worker pengumuman suara offline
TTS_ASSETS_DIR=assets/tts
TTS_LENGTH_SCALE=1.1
TTS_TIMEOUT_SECONDS=45
TTS_POLL_SECONDS=0.3

# Opsional: set 1 untuk mematikan animasi terminal
SIRASA_NO_MOTION=0


```

Aturan validasi di `app/config.py`:

* `DB_HOST`, `DB_NAME`, dan `DB_USER` tidak boleh kosong.

* `DB_PORT` berupa bilangan bulat `1–65535`.

* `DB_CONNECT_TIMEOUT` berupa bilangan bulat `> 0`.

* `DB_PASSWORD` boleh kosong hanya jika PostgreSQL memakai autentikasi *trust* lokal.

* Jangan mengunggah `.env` ke Git (sudah terdaftar di `.gitignore`).

## 4. Instalasi Dependency

Buat *virtual environment* di root proyek lalu pasang paket dari `requirements.txt`.

**Windows PowerShell:**

```
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt


```

**Linux / macOS:**

```
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt


```

Paket utama yang dipasang: `rich` (`>=13.9,<15`), `questionary` (`>=2.0,<3`), `psycopg[binary]` (`>=3.2,<4`), `python-dotenv` (`>=1.0,<2`), `bcrypt` (`>=4.2,<5`), dan `pytest` (`>=8,<10`).

### 4.1 Instalasi TTS Piper offline *(opsional)*

Piper tidak ikut dipasang lewat `requirements.txt` dan asetnya tidak di-commit ke Git. `app/services/voice_service.py` mencari path berikut (berdasarkan `TTS_ASSETS_DIR`, default `assets/tts`):

```text
assets/tts/
├── bin/
│   ├── piper.exe
│   ├── *.dll
│   └── espeak-ng-data/
└── models/
    ├── id_ID-news_tts-medium.onnx
    └── id_ID-news_tts-medium.onnx.json
```

Langkah pemasangan di Windows PowerShell:

```powershell
mkdir assets/tts/bin, assets/tts/models -Force
```

1. Salin `piper.exe`, seluruh file `.dll`, dan folder `espeak-ng-data` dari rilis Piper Windows ke `assets/tts/bin/`. Jangan hanya menyalin `piper.exe` sendirian.
2. Salin `id_ID-news_tts-medium.onnx` dan `id_ID-news_tts-medium.onnx.json` ke `assets/tts/models/`. Nama file `.onnx.json` harus persis sama dengan `.onnx` ditambah `.json`.
3. Pastikan `.env` memuat `TTS_ASSETS_DIR=assets/tts`, `TTS_LENGTH_SCALE=1.1`, `TTS_TIMEOUT_SECONDS=45`, dan `TTS_POLL_SECONDS=0.3`.
4. Verifikasi konfigurasi lalu uji audio tanpa database:

```powershell
python -m app.voice_worker --check
python -m app.voice_worker --test-voice
```

Path default `piper.exe` menargetkan Windows. Jika TTS belum dipasang, aplikasi tetap berjalan normal lewat `python -m app.launcher --client` atau `python -m app.main`.

## 5. Inisialisasi Database dan Data Awal

### 5.1 Membuat database dan memasang schema final (40 tabel)

Buat database `sirasa_db` lalu impor `sql/SIRASA_SCHEMA_FINAL.sql` menggunakan `psql`:

```
psql -U postgres -h localhost -p 5432 -c "CREATE DATABASE sirasa_db;"
psql -U postgres -h localhost -p 5432 -d sirasa_db -v ON_ERROR_STOP=1 -f sql/SIRASA_SCHEMA_FINAL.sql


```

Catatan penting:

* Jalankan lewat `psql`, bukan Query Tool pgAdmin, karena file dump memuat direktif `\restrict` milik `psql`.

* Bagian awal skrip memeriksa versi ekstensi secara ketat (`plpgsql 1.0`, `pgcrypto 1.4`, `btree_gist 1.8`). Jika dijalankan pada versi PostgreSQL selain 18.x dan pemeriksaan itu gagal, sesuaikan versi ekstensi di blok `DO $sirasa_extension_check$` terlebih dahulu.

* Jangan menjalankan ulang `sql/SIRASA_SCHEMA_FINAL.sql` pada database yang sudah berisi schema `sirasa`.

* `sql/SIRASA_RESET_SEED_TANPA_ANTRIAN.sql` dibuat untuk checkpoint lama **23 tabel** dan akan membatalkan transaksi pada schema final **40 tabel**. Gunakan alur bootstrap di bawah untuk database baru.

Verifikasi jumlah tabel di schema `sirasa`:

```
psql -U postgres -h localhost -p 5432 -d sirasa_db -c "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'sirasa' AND table_type = 'BASE TABLE';"


```

Hasil yang diharapkan adalah `40`.

### 5.2 Membuat akun Admin pertama

SIRASA tidak menyertakan password Admin bawaan. Jalankan bootstrap satu kali:

```
python -m app.bootstrap_admin


```

Ketentuan input:

* Username: 3–50 karakter, hanya huruf, angka, dan underscore (`^[A-Za-z0-9_]{3,50}$`).

* Nama lengkap: maksimal 120 karakter.

* Password: minimal 12 karakter, maksimal 72 byte UTF-8 (disimpan sebagai hash `bcrypt`).

Skrip memakai `pg_advisory_xact_lock` dan menolak pembuatan ulang jika sudah ada akun ber-role `ADMIN` (aktif maupun nonaktif).

### 5.3 Menyiapkan master data awal lewat menu Admin

Setelah login sebagai `ADMIN`, siapkan data awal secara berurutan agar penjadwalan otomatis berjalan penuh:

1. `03  Manajemen Fasilitas`: buat minimal 1 Loket (`counters`), 1 Poli (`clinics`), dan 1 Ruang Dokter (`rooms`) yang terhubung ke Poli tersebut.

2. `02  Manajemen Petugas`: tambah minimal 1 akun untuk setiap role (`LOKET`, `POLI`, `DOKTER`), lalu atur `Kualifikasi Dokter` agar Dokter terpetakan ke ruang praktiknya.

3. `04  Jadwal & Penugasan` → `04  Pengaturan Hari & Jam Buka`: cek Master Shift (edit template yang belum terpakai wajib jeda minimal 30 menit dari shift aktif lain) dan atur hari/shift rutin Senin–Minggu.

4. `04  Jadwal & Penugasan` → `01  Buat Jadwal Pelayanan`: buat pratinjau lalu simpan jadwal. Penyimpanan menolak shift yang belum memenuhi rantai lengkap minimal 1 `LOKET`, 1 `POLI`, dan 1 `DOKTER`.

## 6. Cara Menjalankan Aplikasi

| Perintah | Kegunaan | 
| ----- | ----- | 
| `python -m app.launcher` | Mode utama satu terminal (UI + worker suara lokal) | 
| `python -m app.launcher --client` | Terminal klien tambahan tanpa worker suara lokal | 
| `python -m app.main` | Menjalankan UI utama langsung tanpa `ManagedVoice` | 
| `python -m app.voice_worker --check` | Cek kesiapan engine/aset TTS lokal | 
| `python -m app.voice_worker --once` | Proses maksimal satu antrean pengumuman suara lalu keluar | 
| `python -m app.voice_worker --recover` | Tandai proses suara yang terputus menjadi `GAGAL` | 
| `python -m app.voice_worker --retry ID` | Antrekan ulang event suara `GAGAL` berdasarkan ID | 

Pada Windows PowerShell, `python` bisa diganti `py` jika virtual environment belum aktif. Untuk simulasi multi-peran, buka beberapa terminal terpisah: sesi login disimpan di memori masing-masing proses, dan pembaruan UI tersinkronisasi lewat PostgreSQL `LISTEN/NOTIFY` pada kanal `sirasa_ui_v1`.

## 7. Akun Pengujian per Role

Role login resmi di `app/utils/permissions.py` ada empat: `ADMIN`, `LOKET`, `POLI`, dan `DOKTER`. Tidak ada role login terpisah untuk Kios (penerbitan nomor ditangani alur `LOKET`).

| Role | Cara Membuat di Schema Final (40 Tabel) | Ruang Uji Utama | 
| ----- | ----- | ----- | 
| `ADMIN` | `python -m app.bootstrap_admin` | Manajemen petugas/fasilitas, kualifikasi dokter, jadwal, Master Shift, monitoring, `09  Kendali khusus` | 
| `LOKET` | Login `ADMIN` → `02  Manajemen Petugas` → `Tambah Petugas` | Check-in shift, penerbitan dan pemanggilan antrean loket | 
| `POLI` | Login `ADMIN` → `02  Manajemen Petugas` → `Tambah Petugas` | Sesi poli, pemanggilan ke ruang pemeriksaan | 
| `DOKTER` | Login `ADMIN` → `02  Manajemen Petugas` → `Tambah Petugas` + `Kualifikasi Dokter` | Pencatatan pemeriksaan klinis dan penyelesaian kunjungan | 

Aturan akun petugas baru: password minimal 12 karakter, disimpan sebagai hash `bcrypt`. Catat kredensial uji di pengelola password lokal, bukan di repositori.

Khusus bila menguji checkpoint lama **23 tabel** memakai `sql/SIRASA_RESET_SEED_TANPA_ANTRIAN.sql` (jangan dijalankan di schema final 40 tabel), skrip tersebut membuat akun demo lokal: `admin1` / `admin1_2026` (`ADMIN`), `Jaya` / `Jaya_2026` (`LOKET`), `Nadya` / `Nadya_2026` (`POLI`), dan `Bima` / `Bima_2026` (`DOKTER`).

## 8. Verifikasi Pengujian

Jalankan seluruh unit test (tanpa mengarah ke folder `tools/` yang berisi salinan tes patch):

```
python -m pytest tests -m "not integration"


```

Jalankan pengujian integrasi terhadap PostgreSQL lokal yang sudah terpasang:

**Windows PowerShell:**

```
$env:SIRASA_RUN_PG_TESTS="1"
python -m pytest tests/test_weekly_even_complete_001.py tests/test_hsc_priority_001.py -v
Remove-Item Env:SIRASA_RUN_PG_TESTS


```

**Linux / macOS:**

```
SIRASA_RUN_PG_TESTS=1 python -m pytest tests/test_weekly_even_complete_001.py tests/test_hsc_priority_001.py -v


```

## 9. Kendala Umum

* **`import file mismatch` saat menjalankan `python -m pytest` tanpa argumen:** arahkan ke folder `tests` (`python -m pytest tests -m "not integration"`), karena `tools/` menyimpan salinan file tes patch.

* **`DatabaseConnectionError` saat start:** periksa layanan PostgreSQL, `DB_HOST`/`DB_PORT`/`DB_NAME`/`DB_USER`/`DB_PASSWORD` di `.env`, dan pastikan schema `sirasa` sudah diimpor.

* **Jadwal berstatus `Belum lengkap`:** minimal satu peran (`LOKET`, `POLI`, atau `DOKTER`) berjumlah `0` pada shift tersebut. Buka `09  Kendali khusus` → `01  Prioritas · Perbaikan Masalah` untuk melengkapi petugas atau menutup shift.

* **Edit Master Shift ditolak:** shift sudah direferensikan jadwal/data lama atau jaraknya kurang dari 30 menit dari shift aktif lain. Buat shift baru lewat `Tambah shift` lalu pilih di pengaturan rutin.