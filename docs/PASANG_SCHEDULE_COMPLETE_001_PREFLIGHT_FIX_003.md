# PREFLIGHT-FIX-003 — raw Git blob / Windows EOL

Baseline b38cfb8e184c1582119a02b37ca70b620e10be9c. Prasyarat: PREFLIGHT awal dan FIX-002 sudah diekstrak (manifest serta kandidat FIX002 tidak diubah). Ini perbaikan tool, bukan patch operasional atau izin migrasi.

## Cara menjalankan
Ekstrak ZIP ke root repo SIRASA. Jalankan `python tools/preflight_schedule_complete_001_fix003.py`. Pastikan banner REVISI PREFLIGHT-FIX-003 dan pesan jumlah file raw Git blob dengan hash cocok. Jika core lulus, jalankan `python tools/preflight_schedule_complete_001_fix003.py --profile all`. Kirim hasilnya. Tidak perlu mengubah konfigurasi core.autocrlf, checkout, source kerja, database, atau menjalankan SQL.

## Isi perubahan
- `tools/preflight_schedule_complete_001_fix003.py`: baca daftar file dari `git ls-tree` dan objek asli dengan `git cat-file --batch`, verifikasi SHA-1 Git setiap file sebelum menulis ke direktori sementara. Tidak menggunakan konversi EOL archive/checkout. Patch yang digunakan tetap FIX002 dan manifest FIX002. Tolak blob yang tidak cocok, file privat/link, dan konflik diff. `git apply` memakai konfigurasi EOL lokal untuk proses tersebut saja.
- `tests/test_schedule_complete_preflight_fix003.py`: regresi konfigurasi autocrlf, atribut EOL, byte biner, source kerja, apply, deteksi hash dan file privat.
- Dokumen ini.

## Diagnosis dan uji aktual
File service Poli utuh dengan hash a742f7c2734c813fef90930a5936eb2a72290390 memiliki 14921 byte LF. Konversi seluruh LF menjadi CRLF menghasilkan 15236 byte dan hash 122fddda570b47fb96ae9e4f23e47ff2ee673378, persis hash dari terminal pengguna. Kandidat FIX002 tetap hash 0de856eda27656ad97c5ed8ad0e13748a17428a3. 8 tes pytest baru lulus. Pengujian tambahan dengan file service asli yang hash-nya cocok dan repo fixture autocrlf=true serta eol=crlf: ekstraksi raw, apply service FIX002, compile dan reverse lulus. Tidak diuji pada checkout Windows penuh atau PostgreSQL. Preflight tetap audit source sementara; belum rilis 24 jam, belum ACC migrasi schema, dan tidak mengubah alur bisnis. Baseline konteks 00_KONTEKS_SIRASA.md tidak tersedia di runtime; diagnosis menggunakan source Git terverifikasi, log pengguna, dan tool FIX002 aktual.
