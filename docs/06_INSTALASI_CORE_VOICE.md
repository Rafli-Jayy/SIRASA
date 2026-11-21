# SIRASA — Rencana Instalasi Modular Core + Voice

**Status:** panduan/manual & rancangan instalasi. BUKAN installer otomatis yang sudah dibuat. Referensi source GitHub `main` commit `a2b3d26`.

## Pemisahan paket
| Paket | Isi / lokasi | GitHub? |
|---|---|---|
| CORE | `app/`, `tests/`, SQL versioned, docs, `.env.example`, `requirements.txt` | Ya, sesudah review |
| KONFIGURASI | `.env`, password DB, konfigurasi terminal, backup | **Tidak** |
| PIPER | `assets/tts/bin/piper.exe` + DLL/data; `assets/tts/models/*.onnx` + `.onnx.json` | **Tidak** |
| SHERPA | `assets/tts/sherpa/<bundle>/` model Supertonic 3 yang cocok source | **Tidak** |
| POCKET | `voice_benchmark_cache/hf` untuk bobot/voice HF runtime saat ini; `assets/tts/pocket/voices/` untuk voice lokal | **Tidak** |
| CACHE/LOG | `_voice_tmp`, `.venv`, log, WAV/temp | **Tidak** |

**Catatan:** `assets/tts/pocket_onnx/` pada arsip mencakup aset benchmark Pocket ONNX; runtime `app/utils/pocket_assets.py` yang diperiksa masih membaca cache HF di `voice_benchmark_cache/hf`. Jangan mengasumsikan model ONNX itu langsung dipakai runtime Pocket.

## Mode menjalankan aplikasi
```powershell
# Dari root SIRASA, bukan terminal di folder app
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }

# Komputer yang mengeluarkan suara (Piper dasar/fallback harus siap):
.\.venv\Scripts\python.exe -m app.launcher

# Laptop petugas yang tidak perlu worker suara lokal:
.\.venv\Scripts\python.exe -m app.launcher --client
```
`python -m app.main` bukan entrypoint terkelola voice utama. `app.voice_worker` dipakai pemeriksaan/diagnostik atau proses worker; jangan menjalankan worker manual kedua bersama launcher default pada speaker sama.

## Aset voice dan cek awal
Root default `TTS_ASSETS_DIR=assets/tts` dari `.env`, bisa diarahkan ke lokasi absolut untuk Piper/Sherpa. Aset speaker **tidak** diletakkan di GitHub. Install dari paket tepercaya dengan lisensi sesuai ketentuan masing-masing; verifikasi hash, jumlah file, versi Python/dependency, folder dan hak akses lokal.

```text
assets/tts/
  bin/piper.exe + DLL/data runtime
  models/id_ID-news_tts-medium.onnx
  models/id_ID-news_tts-medium.onnx.json
  sherpa/sherpa-onnx-supertonic-3-tts-int8-2026-05-11/
    duration_predictor.int8.onnx
    text_encoder.int8.onnx
    vector_estimator.int8.onnx
    vocoder.int8.onnx
    tts.json
    unicode_indexer.bin
    voice.bin
  pocket/voices/                       # opsional untuk file local:*.wav
voice_benchmark_cache/hf/              # cache Pocket HF saat ini, hardcoded
```
Piper adalah fallback/basis yang dicek oleh `voice_worker` untuk worker normal. Tes lokal tanpa mengubah DB:
```powershell
.\.venv\Scripts\python.exe -m app.voice_worker --check
.\.venv\Scripts\python.exe -m app.voice_worker --test-voice
```
`--check` saat ini memeriksa Piper, **bukan** kelengkapan semua model Pocket/Sherpa. `--test-voice` bisa memutar audio sehingga hanya gunakan pada komputer speaker ketika sesuai.

## Dependensi dan batasan yang ditemukan
`requirements.txt` commit acuan berisi Rich, Questionary, psycopg, dotenv, bcrypt, pytest; `prompt_toolkit` digunakan UI tetapi belum tercantum sebagai dependensi eksplisit. Sherpa memerlukan `sherpa_onnx` & `numpy`; Pocket memerlukan `torch`, `pocket_tts`, `huggingface_hub`, `numpy` pada engine runtime, versi dan kompatibilitas Windows harus ditetapkan melalui tes. Jangan otomatis meng-install semua engine atau mengubah requirements pada task dokumentasi ini.

## Desain installer berikutnya (perlu persetujuan)
- Buat skrip installer **baru** untuk `core/client` atau `speaker`, jangan salah memakai `installer.py` di root karena itu installer patch refactor lama.
- `--check`/`--dry-run` wajib menunjukkan kekurangan paket tanpa mengunduh atau menulis DB.
- Pisahkan dependensi core, dev dan tiap engine dalam file opsional setelah tes versi Windows.
- Asset checker offline mengecek path, ukuran, konfigurasi ONNX JSON, bundle Sherpa, hash dari manifest asset, dan memberi pesan perbaikan.
- Jangan menimpa `.env`, folder model yang ada, cache HF, atau melakukan download tersembunyi saat operator bekerja.
- Perubahan cache Pocket menuju path variabel perlu desain serta unit + uji Windows tersendiri.

## Database bukan bagian instalasi aset voice
Baseline 23 tabel + migrasi voice sampai 25 menurut kode. Status database laptop belum diperiksa. Tidak ada automatic migrate, seed, reset, drop schema, atau sinkronisasi database melalui Git. Untuk mesin baru siapkan DB demo kosong dengan schema/migrasi setelah review urutan, backup/izin pemilik dan pengujian terpisah. File SQL referensi bukan instruksi run ulang pada DB yang sudah digunakan.
