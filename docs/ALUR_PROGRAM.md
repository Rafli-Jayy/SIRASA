# SIRASA — Peta Alur Program DEV-002A

Aplikasi memakai satu repository Python untuk beberapa terminal, masing-masing proses terhubung ke PostgreSQL `sirasa_db` yang sama.

## Startup

```text
python -m app.main
 └─ app/main.py::main()
     └─ ui/router.py::run()                    [navigasi]
         ├─ services/system_service.py::check_database()
         │   ├─ config.py::load_settings()     [baca .env]
         │   ├─ db.py::open_connection()       [buka psycopg]
         │   └─ repositories/system_repo.py::inspect_database()
         │        └─ SELECT katalog Postgres [read-only]
         └─ ui/home.py::show_home() + ui/common.py::choose_menu()
             ├─ Login petugas → docs/ALUR_AUTH.md
             ├─ Pemeriksaan database
             ├─ Informasi proyek
             └─ Keluar
```

## Batas antar layer

- **UI**: input, navigasi, output Rich+Questionary, pesan kepada pengguna.
- **Service**: aturan bisnis dan pemilihan repository.
- **Repository**: SQL terparameterisasi, tidak memanggil UI.
- **Core**: keamanan, izin akses, session; transaksi bersama akan berkembang sesuai kebutuhan.
- **DB/Config**: koneksi dan konfigurasi terpusat.

Tidak boleh ada SQL di UI, logika pemanggilan di Repository, atau komponen Rich di Service. Ini menjaga kode agar dapat dipelajari dan diuji secara terpisah.

## Batas pengujian

- 23 tabel, 4 view, 12 function, dan 11 trigger merupakan *kontrak metadata*, bukan bukti bahwa seluruh alur bisnis sudah berjalan.
- Pengujian unit DEV-002A menggunakan mock/fake saat berinteraksi dengan database. Integrasi langsung PostgreSQL belum dilakukan di lingkungan pembuatan.
- Tidak ada aksi DDL otomatis di startup atau login. Satu-satunya penulisan data di DEV-002A adalah **insert Admin pertama** ketika perintah setup eksplisit dijalankan.
