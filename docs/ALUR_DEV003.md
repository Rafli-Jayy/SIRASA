# SIRASA DEV-003 — Alur Manajemen Admin

**Versi acuan:** DEV-002A_AUTH_CLEAN_CODE + SIRASA schema 14 November 2026 (23 tabel).

## Alur sistem

```text
Login Admin
  -> ui/dashboard.py (route role ADMIN)
  -> ui/admin.py (menu + input; tidak ada query SQL)
  -> services/admin_service.py (validasi, otorisasi ulang, transaksi)
  -> repositories/admin_repo.py (query parameterized)
  -> PostgreSQL sirasa_db schema sirasa
```

## Tanggung jawab file

- `ui/admin.py` hanya menyusun form, memilih data dari daftar, menampilkan hasil, dan menangani error yang dikenal.
- `services/admin_service.py` memeriksa input, mengotorisasi Admin dari tabel `sirasa.users` **pada setiap tindakan**, dan mengelola satu transaksi per aksi.
- `repositories/admin_repo.py` berisi query SQL, tidak berurusan dengan navigasi terminal dan password asli.
- `core/security.py`, `core/permissions.py`, `core/session.py` tetap digunakan dari DEV-002A.
- Penolakan constraint database ditampilkan sebagai pesan umum, tanpa membocorkan koneksi/password.

## Alur contoh: Admin menambahkan petugas Poli

1. Login Admin -> menu `Akun Petugas` -> `Tambah`.
2. UI meminta username, nama, role `POLI` dan password dua kali.
3. Service memvalidasi username/role lalu melakukan bcrypt hash (sebelum transaksi).
4. Service membuka koneksi, mengecek Admin aktif pada `sirasa.users`.
5. Repository `INSERT sirasa.users` dan `INSERT sirasa.activity_logs` dalam transaksi yang sama.
6. Keduanya commit bersama; jika audit gagal, akun juga rollback.
7. UI menampilkan ID petugas tanpa menampilkan password.

## Alur contoh: penugasan per Poli

- Akun role `POLI` dapat dijadwalkan ke `clinic_id` tertentu pada `duty_assignments`.
- Akun role `DOKTER` menggunakan `room_id`. Ruangan sudah mengacu ke Poli tertentu.
- Akun role `LOKET` bertugas di `counter_id` atau, jika `PENERBIT_TIKET`, di `station_id`.
- Trigger schema memeriksa kecocokan `duty_type` terhadap role.
- **Jadwal mingguan adalah template** (`weekly_schedules`); versi ini belum otomatis membangkitkan `duty_assignments` harian.
- Penerbitan tiket dan absensi check-in belum tersedia pada DEV-003. Tidak dibuat data demo otomatis.

## Urutan pengisian lewat CLI

1. Buat Poli, kemudian Ruangan.
2. Buat Loket, Kios dan Shift.
3. Buat akun petugas.
4. Tambahkan jadwal mingguan (opsional sebagai template).
5. Buat penugasan harian untuk tanggal operasional.

## Keamanan dan keterbatasan

- Tidak ada perubahan schema atau `.env`.
- Perubahan status akun Admin tidak boleh menonaktifkan dirinya sendiri atau Admin terakhir.
- Tindakan tulis menggunakan transaksi atomik bersama log audit.
- Hak akses Admin diperiksa ulang dari database saat tiap operasi, sehingga sesi yang nonaktif tidak boleh lanjut mengelola data.
- Menu ini mencakup **lihat/tambah**, dan khusus akun **aktifkan/nonaktifkan**. Fitur ubah/hapus master, edit jadwal, check-in, penutupan/penugasan ulang dijadwalkan pada tahap selanjutnya untuk menghindari perubahan historis berbahaya.
- Uji multi-terminal dan integrasi langsung PostgreSQL harus dilakukan pada lingkungan pengguna; unit test menggunakan fake connection.
