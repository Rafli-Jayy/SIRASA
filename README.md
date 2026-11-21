# SIRASA — DEV-002A (Bootstrap Admin & Login)

Fondasi Python **SIRASA versi 14 November 2026 (23 tabel)**, dilanjutkan dengan autentikasi sederhana yang terpisah per lapisan. Proyek untuk simulasi antrean rawat jalan berbasis CLI, **bukan perangkat lunak rumah sakit produksi**.

## Fitur yang tersedia

- Pemeriksaan kesiapan schema `sirasa` (23 tabel, 4 view, 12 function, 11 trigger).
- **Bootstrap Admin pertama** melalui perintah khusus, **tanpa password bawaan**.
- Login menggunakan username (case-insensitive) dan bcrypt.
- Akun nonaktif ditolak dengan pesan login umum.
- Session di memori masing-masing terminal, tidak tersimpan di database.
- Dashboard sementara menampilkan identitas dan role, dengan pilihan Refresh / Logout.
- `permissions.require_role()` untuk batas akses berdasarkan role (fitur operasional menyusul).

**Belum tersedia:** pengelolaan akun petugas, jadwal dan check-in, pemeriksaan penugasan aktif per Poli, antrean Kios/Loket/Poli, pemeriksaan dokter, TTS, serta pembatasan percobaan login. Saat ini belum bisa dipakai untuk layanan nyata.

## Instalasi di Windows PowerShell

1. Ekstrak ZIP ke folder yang baru, misalnya `SIRASA_DEV002A_AUTH`, dan buka PowerShell di folder tersebut.
2. Siapkan Python 3.11+ dan buat virtual environment:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

3. Buat file `.env` lalu sesuaikan parameter PostgreSQL di komputer sendiri:

   ```powershell
   Copy-Item .env.example .env
   notepad .env
   ```

   Parameter penting: `DB_HOST=localhost`, `DB_PORT=5432`, `DB_NAME=sirasa_db`, `DB_USER=postgres`, `DB_PASSWORD` (password lokal). Pastikan schema `sirasa` dari file tanggal **14 November** sudah terpasang. **Jangan impor SQL lagi.**

4. **Jika belum ada Admin**, jalankan satu kali di komputer yang tepercaya:

   ```powershell
   .\.venv\Scripts\python.exe -m app.bootstrap_admin
   ```

   Isi nama lengkap, username (3–50 karakter: huruf, angka, underscore), password unik (minimal 12 karakter dan maks. 72 byte UTF-8), dan konfirmasi. Input password tersembunyi. Skrip memeriksa bahwa **belum ada pengguna ber-role `ADMIN`**, termasuk Admin yang nonaktif. Jika sudah ada, skrip menolak pembuatan ulang. Bila sebelumnya pernah menambahkan Admin lewat pgAdmin, **jangan jalankan bootstrap**; gunakan akun yang sudah ada.

5. Jalankan SIRASA:

   ```powershell
   .\.venv\Scripts\python.exe -m app.main
   ```

   Pilih **Login petugas** → masukkan username dan password. Setelah login, dashboard sementara menampilkan role; pilih **Logout** untuk kembali ke menu awal.

## Alur kode yang dipakai

```text
app.main
 └─ ui.router
     ├─ ui.login.ask_credentials()           # Form input saja
     ├─ services.auth_service.login()       # Aturan autentikasi
     │   ├─ repositories.user_repo          # SELECT sirasa.users
     │   └─ core.security.verify_password() # bcrypt
     └─ ui.dashboard.run_dashboard()         # Tampilkan role / logout

app.bootstrap_admin
 └─ ui.bootstrap.ask_initial_admin()          # Input setup awal
     └─ services.bootstrap_service.bootstrap_first_admin()
         ├─ core.security.hash_password()    # bcrypt
         └─ repositories.user_repo           # advisory transaction lock,
                                             # cek Admin, INSERT Admin
```

Petugas Kios menggunakan role database `LOKET` dengan penugasan `PENERBIT_TIKET` (akan diimplementasikan DEV-003). Dashboard antrean publik direncanakan menjadi fungsi modul Petugas Poli, bukan role login tambahan.

Lebih rinci: `docs/ALUR_PROGRAM.md` dan `docs/ALUR_AUTH.md`.

## Keamanan dan batasan

- **Password Admin tidak ditulis ke file**, disimpan sebagai hash bcrypt di database. `.env` harus tetap pribadi dan tercantum di `.gitignore`.
- SQL menggunakan parameter `%s`, bukan menyusun query dari input pengguna.
- Dua terminal dapat login terpisah; logout pada satu proses tidak mengakhiri sesi terminal lain.
- Bootstrap diatur *sekali* secara transaksional, menggunakan PostgreSQL `pg_advisory_xact_lock` agar dua proses tidak sama-sama membuat Admin.
- Akun PostgreSQL yang dapat menjalankan bootstrap harus dikelola dengan aman. Setup awal hanya untuk lingkungan lokal yang tepercaya; bukan proses pendaftaran publik.
- Pengecekan izin berbasis role sudah disiapkan, tetapi **belum mencakup pemeriksaan penugasan aktif**. Role saja tidak cukup untuk mengizinkan tindakan pelayanan.
- Tidak ada lockout/rate limit login pada versi ini; tambah sebelum deployment non-demo.
- Kegagalan login tidak membocorkan apakah username, password, atau status akun yang salah.

## Pengujian

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Pengujian unit tidak menulis ke database. Pengujian integrasi opsional **read-only** terhadap PostgreSQL lokal:

```powershell
$env:SIRASA_RUN_PG_TESTS = '1'
.\.venv\Scripts\python.exe -m pytest -q -m integration
Remove-Item Env:SIRASA_RUN_PG_TESTS
```

Di lingkungan pembuatan paket, **61 test lulus, 2 dilewati** karena tidak ada server PostgreSQL lokal maupun paket bcrypt. Tes unit keamanan menggunakan *fake backend* untuk mengecek perilaku dan alur program; **hashing bcrypt asli dan setup/login langsung ke PostgreSQL belum diuji di sana**. Jalankan tes dan lakukan bootstrap/login pada database milikmu untuk validasi akhir.

## File SQL referensi

`sql/schema_reference_14nov.sql` hanya untuk referensi. **Jangan jalankan ulang** pada database yang tabelnya sudah terpasang. DEV-002A tidak mengubah DDL, tidak membuat data demo, dan tidak menghapus data SIRASA yang ada.
