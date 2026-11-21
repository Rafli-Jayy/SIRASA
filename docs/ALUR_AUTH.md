# SIRASA — Peta Alur Autentikasi DEV-002A

Tujuan dokumen ini adalah memudahkan anggota tim menelusuri kode tanpa harus membaca seluruh repository.

## Login petugas

```text
[UI]       ui/router.py → ui/login.py
              | username + password (input password tersembunyi)
              v
[Service]  services/auth_service.py::login()
              | load_settings() + buka koneksi
              v
[Repo]     repositories/user_repo.py::find_by_username()
              | SELECT parameterized dari sirasa.users
              v
[Core]     core/security.py::verify_password()
              | bcrypt, cek is_active
              v
[Core]     core/session.py::UserSession
              | id, username, nama, role; TIDAK membawa password
              v
[UI]       ui/dashboard.py::run_dashboard()
              | Refresh / Logout
              v
[UI]       ui/router.py → menu utama
```

**Peringatan:** Session hanya hidup di proses terminal. Setelah logout atau aplikasi ditutup, pengguna harus login lagi. Tidak ada token atau tabel sesi.

## Setup Admin pertama

```text
app/bootstrap_admin.py
  → ui/bootstrap.py::ask_initial_admin()              # input tersembunyi
  → services/bootstrap_service.py::bootstrap_first_admin()
       ├─ validasi nama dan username
       ├─ core/security.py::hash_password()            # bcrypt
       └─ with db.open_connection() as connection       # 1 transaksi
            ├─ repositories/user_repo.py::lock_admin_bootstrap()
            ├─ repositories/user_repo.py::admin_exists()  # cek ALL Admin
            └─ repositories/user_repo.py::create_initial_admin()
                 └─ INSERT INTO sirasa.users (... role='ADMIN')
```

**Kenapa ada advisory lock?** Dua terminal mungkin sama-sama menjalankan setup Admin saat database kosong. Penguncian pada transaksi yang sama membuat proses kedua menunggu lalu menemukan bahwa Admin telah dibuat, sehingga proses kedua ditolak.

**Kenapa tidak ada password bawaan?** Setiap instalasi menggunakan password unik yang dipilih saat setup, disimpan sebagai hash dan tidak ditampilkan ulang.

## Tanggung jawab file

| File | Yang boleh dilakukan | Yang tidak boleh dilakukan |
|---|---|---|
| `ui/login.py` | Mengumpulkan username dan password tersembunyi | Query SQL, verifikasi bcrypt |
| `ui/bootstrap.py` | Mengumpulkan input setup dan konfirmasi | Insert SQL |
| `services/auth_service.py` | Menentukan kredensial valid dan membuat sesi | Print tampilan Rich |
| `services/bootstrap_service.py` | Validasi input & aturan bootstrap sekali | Berinteraksi langsung dengan terminal |
| `repositories/user_repo.py` | SELECT/INSERT dengan parameter `%s`, advisory lock | Menentukan menu/role UI |
| `core/security.py` | Hash/verifikasi bcrypt dan kebijakan password | Membuka koneksi DB |
| `core/session.py` | Objek sesi login kecil dan immutable | Menyimpan password atau global session persisten |
| `core/permissions.py` | Menguji role sesi untuk operasi yang ditentukan | Mengambil role dari input pengguna |

## Ketentuan DEV-003 nanti

- Memeriksa **role DAN penugasan yang aktif** (Loket atau Poli tertentu, shift, check-in).
- Menangani pergantian akun, reset password, dan deaktivasi akun di level Admin.
- Menambahkan pengujian otorisasi dan transaksi dengan PostgreSQL sungguhan.
- Jangan mengizinkan Petugas Poli mengakses pasien dari Poli lain hanya berdasarkan role `POLI`.
