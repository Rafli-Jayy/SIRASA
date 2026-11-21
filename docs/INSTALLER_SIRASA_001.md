# INSTALL-001 — Installer SIRASA Core & Voice (prototipe aman)

Acuan kode yang diverifikasi: `Rafli-Jayy/SIRASA`, `main`, commit `a2b3d26e2960c70359c981f64acea3d2c2e1d5e6` (21 November 2026). Ini **bukan** installer produksi dan **belum diuji langsung pada Windows/DB/audio**.

## Tujuan dan ruang lingkup

- Memberi menu instalasi Windows untuk anggota pemula; tidak perlu mengetik perintah `venv` dan `pip` berulang.
- Menyiapkan **Core/Client** dengan `.venv`, instalasi `requirements.txt`, dan menyalin `.env.example` menjadi `.env` **hanya jika belum ada**.
- Menyiapkan **Core/Speaker** dengan komponen inti yang sama; tidak menganggap model sudah terpasang.
- Menyalin berkas Piper atau Sherpa **dari folder lokal tepercaya yang dipilih pengguna**; file tujuan yang sudah ada akan dilewati tanpa ditimpa.
- Melakukan diagnostik ringan tanpa koneksi database, perubahan schema, unduhan model, atau pemutaran audio.

**Bukan cakupan**: pemasangan PostgreSQL server, pembuatan DB/schema, menjalankan migrasi atau seed, pembuatan akun pengguna, mengunduh model secara otomatis, install Pocket cache, install dependensi opsional Sherpa/Pocket, atau menerapkan konfigurasi suara secara live. Hal-hal itu memerlukan pekerjaan dan tes terpisah.

## Struktur file patch

```
SIRASA/
├── SETUP_SIRASA.bat               # file BARU
├── setup_sirasa.py                # file BARU
├── docs/INSTALLER_SIRASA_001.md   # file BARU
└── tests/test_setup_sirasa_001.py # file BARU
```

Tidak mengubah `.env`, source `app/`, `requirements.txt`, SQL, file suara lokal, maupun `installer.py` patch historis yang mungkin ada di laptop.

## Memulai di Windows (Python 3.11+ terpasang)

1. Salin file patch ke root proyek SIRASA pada struktur di atas. Jangan menjalankan `installer.py` lama.
2. **Untuk melihat kondisi tanpa perubahan**:
   ```powershell
   py setup_sirasa.py --check
   ```
3. **Untuk simulasi langkah instalasi Client**:
   ```powershell
   py setup_sirasa.py --mode client --dry-run
   ```
4. **Untuk membuka menu installer**: klik dua kali `SETUP_SIRASA.bat`, atau jalankan `py setup_sirasa.py`. Menu 1 melakukan instalasi Core/Client; menu 2 instalasi Core/Speaker. Tindakan instalasi dari menu perlu konfirmasi `YA`.
5. **Untuk instalasi Client melalui terminal**, setelah review:
   ```powershell
   py setup_sirasa.py --mode client
   ```
   Installer membuat `.venv` jika belum ada, memanggil pip untuk memasang dependensi inti, lalu menyalin `.env.example` jika `.env` belum ada. **Pip dapat menggunakan internet dan mengubah paket yang ada di `.venv`** sesuai `requirements.txt`.
6. Edit `.env` sendiri secara lokal (`DB_HOST`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`) sesuai PostgreSQL yang **sudah disiapkan dan disetujui**. Jangan membagikan isi file ini.
7. Setelah DB yang cocok tersedia, jalankan client:
   ```powershell
   .\.venv\Scripts\python.exe -m app.launcher --client
   ```

Mode speaker melakukan instalasi inti **tanpa** mengunduh model/engine. Pasang aset dari sumber resmi/tepercaya dan sesuai lisensi, kemudian cek perangkat speaker sebelum menggunakan:

```powershell
py setup_sirasa.py --mode speaker --dry-run
py setup_sirasa.py --mode speaker
# Sesudah aset Piper dipasang:
.\.venv\Scripts\python.exe -m app.voice_worker --check
.\.venv\Scripts\python.exe -m app.launcher
```

Jangan menjalankan worker manual paralel dengan `app.launcher` pada komputer speaker yang sama.

## Instalasi model dan engine opsional

### Piper

Buat folder paket lokal seperti:

```
C:\PaketVoice\Piper\
├── bin\
│   ├── piper.exe
│   ├── [DLL runtime dan data espeak-ng yang diperlukan]
│   └── espeak-ng-data\...
└── models\
    ├── id_ID-news_tts-medium.onnx
    └── id_ID-news_tts-medium.onnx.json
```

Di menu pilih **3**, lalu masukkan lokasi folder paket. Atau jalankan:

```powershell
py setup_sirasa.py --mode piper --source "C:\PaketVoice\Piper" --dry-run
py setup_sirasa.py --mode piper --source "C:\PaketVoice\Piper"
```

Installer memeriksa tiga berkas utama dan minimal satu DLL sebelum menyalin isi folder `bin/` dan dua file model utama. **Tidak menguji apakah engine bisa melakukan sintesis suara**; uji lewat perintah `--check` dan uji perangkat nyata setelahnya.

### Sherpa-ONNX Supertonic

Folder sumber menunjuk langsung ke folder model (berisi `duration_predictor.int8.onnx`, `text_encoder.int8.onnx`, `vector_estimator.int8.onnx`, `vocoder.int8.onnx`, `tts.json`, `unicode_indexer.bin`, `voice.bin`).

```powershell
py setup_sirasa.py --mode sherpa --source "C:\PaketVoice\Sherpa\sherpa-onnx-supertonic-3-tts-int8-2026-05-11" --dry-run
py setup_sirasa.py --mode sherpa --source "C:\PaketVoice\Sherpa\sherpa-onnx-supertonic-3-tts-int8-2026-05-11"
```

Installer menyalin 7 berkas wajib ke `assets/tts/sherpa/sherpa-onnx-supertonic-3-tts-int8-2026-05-11/`. Runtime `sherpa_onnx` dan `numpy` **tidak otomatis diinstal** oleh prototipe; perlu prosedur yang diuji versi/kompatibilitasnya terlebih dahulu.

### Pocket TTS

Belum diotomatisasi. Source sekarang membaca cache model di `voice_benchmark_cache/hf` dan voice lokal tertentu melalui `app/utils/pocket_assets.py`. Dokumentasi `assets/tts/pocket_onnx/README.md` tidak membuktikan bobot ONNX tersebut adalah model yang dipakai runtime Pocket saat ini. Jangan memindah cache atau mengunduh model tanpa validasi.

## Perilaku keamanan

- `.env` **tidak pernah ditimpa**; jika sudah ada, dibiarkan.
- `.venv` yang sudah ada dipakai; installer **tidak menghapusnya**, tetapi pemasangan dependensi melalui pip dapat memperbarui paketnya.
- Model/engine tujuan **tidak ditimpa**, dan tidak dihapus. Berkas baru disalin dari paket lokal yang dipilih pengguna.
- Direktori aset mengikuti `TTS_ASSETS_DIR` di `.env` jika tersedia. Verifikasi path itu sebelum memilih instalasi, terutama jika menggunakan path absolut.
- Tidak ada akses database, reset data, migrasi otomatis, download model tanpa izin, atau tindakan Git/GitHub.
- `--check` dan `--dry-run` tidak mengubah file, melakukan pip, mengunduh, atau mengakses database.
- **Keterbatasan:** installer tidak memeriksa hash/lisensi berkas sumber; periksa paket dari sumber tepercaya. Instalasi yang terputus bisa meninggalkan file baru yang belum lengkap. Periksa ulang sebelum memakai speaker. Tidak ada pemeriksaan Windows nyata pada paket ini.

## Pengujian terbatas

Di lingkungan Python 3.13/Linux, pengujian berikut telah dijalankan:

```bash
python -m unittest discover -s tests -p 'test_setup_sirasa_001.py' -v
```

Hasil: **8/8 lulus** untuk operasi offline (dry-run, proteksi `.env`, salin aset baru, skip aset eksisting, dan pemeriksaan read-only). Pemasangan paket pip, Windows PowerShell/BAT, PostgreSQL, engine asli, serta suara speaker belum diuji. Sebelum membuat rilis final: lakukan smoke test pada Windows dengan source aktif, pasang paket terverifikasi, dan uji `app.launcher` pada mode client dan speaker.
