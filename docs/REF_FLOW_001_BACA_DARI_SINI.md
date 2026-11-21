# SIRASA — Peta Flow Kode seperti SIBIMA

> Refactor Flow 001 | Python CLI + PostgreSQL, baseline terakhir DEV-004C + DEV-VOICE-001.

**Mulai baca dari `app/main.py`, bukan dari `app/repositories`.**

## 1. Urutan fungsi dari aplikasi dijalankan

```text
python -m app.main
  └── app/main.py                         main()
      └── app/ui/menu_utama.py           jalankan()
          ├── app/ui/home.py             show_home()
          ├── app/services/system_service.py check_database()
          └── app/ui/menu_utama.py       proses_login()
              └── app/ui/menu_auth.py    ask_credentials()
                  └── app/services/auth_service.py login()
                      └── app/repositories/user_repo.py find_by_username()
                          └── PostgreSQL (sirasa.users)
              └── app/ui/menu_dashboard.py run_dashboard(session)
                  ├── ADMIN  → app/ui/menu_admin.py  run_admin_dashboard()
                  ├── LOKET  → app/ui/menu_loket.py  run_loket_dashboard()
                  ├── POLI   → app/ui/menu_poli.py   run_poli_dashboard()
                  └── DOKTER → layar informasi (modul Dokter belum diimplementasikan)
```

**Aturan membaca:**
1. Cari aksi pada fungsi `run_...dashboard()` di **bagian bawah** file `menu_*.py`.
2. Cari handler aksi tersebut dalam **file menu yang sama**.
3. Lihat **satu fungsi di service** yang dipanggil handler itu.
4. Lihat nama `repo.*` yang dipanggil service; di situlah SQL berada.
5. Setelah aksi sukses, kembali ke menu; refresh tidak membuat panggilan suara ulang.

## 2. Struktur folder aktif

```text
SIRASA/
├── app/
│   ├── main.py                   # titik masuk program
│   ├── config.py                 # baca konfigurasi .env
│   ├── db.py                     # koneksi dan transaksi PostgreSQL
│   ├── session.py                # identitas sesi login per terminal
│   ├── repositories/             # SQL dan penguncian data
│   │   ├── user_repo.py
│   │   ├── admin_repo.py
│   │   ├── loket_repo.py
│   │   ├── poli_repo.py
│   │   ├── tts_repo.py
│   │   └── system_repo.py
│   ├── services/                 # aturan dan proses bisnis
│   │   ├── auth_service.py
│   │   ├── admin_service.py
│   │   ├── loket_service.py
│   │   ├── poli_service.py
│   │   ├── queue_order.py
│   │   ├── voice_service.py
│   │   ├── voice_worker_service.py
│   │   └── ...
│   ├── ui/                       # input/menu/tampilan terminal
│   │   ├── menu_utama.py
│   │   ├── menu_auth.py
│   │   ├── menu_dashboard.py
│   │   ├── menu_admin.py
│   │   ├── menu_loket.py
│   │   ├── menu_poli.py
│   │   ├── home.py
│   │   ├── console.py
│   │   └── tabel.py
│   └── utils/                    # utilitas bersama tanpa aturan bisnis
│       ├── security.py
│       ├── permissions.py
│       ├── formatters.py
│       └── tts_engine.py
├── tests/
├── docs/
└── assets/tts/                  # Piper lokal; tidak disentuh refactor
```

**File kompatibilitas:** `app/ui/loket.py`, `app/ui/admin.py`, `app/ui/poli.py`, `app/ui/router.py`, `app/core/*`, dan `app/ui/components/*` hanya mengarahkan impor lama ke modul baru. Ini mencegah dua implementasi berbeda dan menjaga tes/modul lama. Buka `menu_*.py`, bukan file kompatibilitas tersebut, saat belajar.

**Kios lama:** `app/ui/kiosk.py`, `app/services/kiosk_service.py`, dan `app/repositories/kiosk_repo.py` sudah tidak ada dalam versi refactor. Penghapusan lewat installer hanya setelah cek SHA dan backup. Tabel database terkait sejarah Kios **tidak dihapus**.

## 3. Flow Loket: menerbitkan nomor

```text
app/ui/menu_loket.py
  run_loket_dashboard()
    -> _terbitkan_tiket(session, duty)
       -> app/services/loket_service.py issue_ticket(session, assignment_id, category)
          -> _pastikan_loket_siap(...)
             -> app/repositories/loket_repo.py lock_duty / lock_attendance
          -> app/repositories/loket_repo.py issue_ticket(...)
             -> PostgreSQL function sirasa.issue_counter_ticket(...)
          -> app/repositories/loket_repo.py log_action(...)
       -> app/ui/menu_loket.py _show_ticket(ticket)
```

Jangan cari pembuatan nomor di UI: nomor harian dibuat PostgreSQL agar multi-terminal tidak bertabrakan. `issue_ticket()` di **service** tetap melakukan pemeriksaan peran/penugasan.

## 4. Flow Loket: memanggil pasien (2 Prioritas : 1 Reguler)

```text
menu_loket.py _queue_page()
  -> _jalankan_aksi_antrian("next", ...)
     -> _panggil_berikutnya()
        -> loket_service.call_next()
           -> _pastikan_loket_siap()
           -> loket_repo.queue_control_for_update() # lock global antrean Loket
           -> _pilih_nomor_menunggu()              # rasio 2P : 1R
              -> loket_repo.next_waiting()
           -> _hitung_jatah_prioritas()
           -> loket_repo.advance_call()            # status + call_event
           -> loket_repo.log_action()
        -> UI menampilkan nomor panggilan
```

Satu panggilan = satu transaksi. Kalau transaksi gagal, nomor lain tidak boleh terambil sebagian. Panggilan ulang (`recall_current()`) **tidak** menambah jatah rasio.

## 5. Flow Loket: mendaftarkan pasien ke Poli

```text
menu_loket.py _queue_page()
  -> _mulai_pendaftaran() -> loket_service.begin_registration()
  -> _registration_page()
     -> loket_service.list_clinics()
     -> loket_service.complete_registration(...)
        -> _validasi_data_pasien_demo()       # contoh sekarang 6 digit simulasi
        -> _pastikan_loket_siap()
        -> _periksa_pendaftaran_berjalan()   # status DILAYANI
           -> loket_repo.current_entry()
           -> loket_repo.service_for_update()
        -> _daftarkan_pasien_ke_poli()
           -> loket_repo.current_doctor_shift()
           -> loket_repo.upsert_patient()
           -> loket_repo.get_or_create_clinic_session()
           -> loket_repo.enter_clinic()      # trigger antrean Poli
        -> loket_repo.log_action()
     -> UI menampilkan pesan berhasil
```

**Catatan:** Identitas 6 digit adalah batasan yang sudah ada pada modul demo Loket, **bukan NIK asli**. Refactor ini sengaja tidak mengubah kontrak dan aturan pendaftaran.

## 6. Flow Petugas Poli

```text
menu_poli.py run_poli_dashboard()
  -> _pilih_penugasan()
  -> _menu()
     -> _call_next() -> poli_service.ready_rooms()
                     -> poli_service.call_next()
                        -> _pastikan_poli_siap()
                        -> _kunci_antrian_poli()
                        -> poli_repo.available_rooms()
                        -> _cari_ruangan_siap()
                        -> poli_repo.next_waiting()
                        -> poli_repo.create_call()
                        -> poli_repo.log_action()
     -> _panggil_ulang() -> poli_service.recall()
     -> _konfirmasi_hadir() -> poli_service.confirm_arrival()
     -> _tandai_terlewat() -> poli_service.mark_missed()
     -> _suspended() -> poli_service.reactivate()
     -> _public_screen() -> poli_service.public_screen()
```

Satu Poli memiliki antrean sendiri, tidak mencampur nomor Loket dan Poli. Dashboard publik hanya menampilkan nomor dan ruangan; tidak menampilkan nama pasien.

## 7. Flow Admin

```text
menu_admin.py run_admin_dashboard()
  -> _manage(kind)
     -> _jalankan_aksi_admin(kind, action)
        -> _show_records()                  # baca data
           -> admin_service.list_data()
              -> admin_repo.list_records()
        -> _buat_data_admin()               # tambah data
           -> _create_user()                # akun
           -> _create_clinic()              # Poli
           -> _create_room()                # Ruangan
           -> _create_location()            # Loket
           -> _create_shift()               # Shift
           -> _create_schedule()            # Jadwal / penugasan
              -> _pilih_data_penugasan()
              -> _buat_jadwal_mingguan() / _buat_penugasan_harian()
              -> admin_service.create_weekly_schedule() / create_daily_assignment()
                 -> admin_repo.create_weekly_schedule() / create_daily_assignment()
```

## 8. Flow suara Piper TTS

```text
service Loket/Poli -> repo.create_call / advance_call
                  -> PostgreSQL call_events
                  -> trigger menghasilkan tts_events

TERMINAL WORKER:
python -m app.voice_worker
  -> app/voice_worker.py run()
     -> app/services/voice_worker_service.py process_one()
        -> app/repositories/tts_repo.py oldest_pending()
        -> app/services/voice_service.py announcement_for()
        -> app/utils/tts_engine.py PiperVoiceEngine.speak()
        -> app/repositories/tts_repo.py mark_finished()
```

**Jangan panggil `PiperVoiceEngine.speak()` dari menu UI.** Audio tetap ditangani worker sendiri supaya tidak membuat CLI macet dan refresh dashboard tidak membuat suara rangkap.

## 9. Batas refactor dan uji praktik

- Database SIRASA **tetap 23 tabel** berdasarkan baseline 14 November 2026; tidak ada SQL migrasi di patch ini.
- Tidak mengubah `.env`, akun, password, penugasan, atau data pasien.
- Aturan antrean dan bisnis sengaja dipertahankan; tidak mengubah nomor harian, rasio 2:1, atau trigger.
- Modul Dokter masih belum ada. Layar Dokter masih informasi placeholder.
- Tes unit/regresi dapat dijalankan dengan `python -m pytest -q`; tes yang butuh PostgreSQL real masih perlu dijalankan pada komputer pengguna.
- Uji manual yang disarankan: login Admin, lihat master, login Loket, check-in, terbitkan 2 tiket, panggil nomor, tes TTS, pendaftaran, dan lanjut Poli ketika Dokter SIAP.

### Cara belajar satu fungsi seperti SIBIMA

Misal ingin tahu **kenapa nomor tertentu dipanggil**:

1. Buka `app/ui/menu_loket.py`, cari `_panggil_berikutnya()`.
2. Lihat `loket.call_next(...)`.
3. Buka `app/services/loket_service.py`, cari `def call_next`.
4. Baca hanya `_pilih_nomor_menunggu()` dan `_hitung_jatah_prioritas()`.
5. Buka `app/repositories/loket_repo.py`, cari `def next_waiting` untuk memahami `SELECT ... ORDER BY ... FOR UPDATE`.
6. Jalankan `python -m pytest tests/test_loket_service.py -q` untuk melihat contoh kondisi input dan hasilnya.

Tidak perlu membaca 30 file sekaligus untuk memahami satu menu.
