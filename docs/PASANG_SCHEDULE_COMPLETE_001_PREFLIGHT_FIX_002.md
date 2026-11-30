# PREFLIGHT-FIX-002 — audit source saja

Gunakan setelah paket PREFLIGHT sebelumnya sudah diekstrak ke root SIRASA. FIX-002 menambahkan nama script, manifest dan kandidat Poli baru; tidak mengganti file app atau paket lama. Kandidat Poli adalah isi FIX-001 yang sudah dibuktikan dapat diterapkan pada file service asli lengkap, bukan perubahan aturan bisnis baru.

## Jalankan satu perintah baru

```powershell
python tools/preflight_schedule_complete_001_fix002.py
```

Output awal wajib `REVISI PREFLIGHT-FIX-002`, `BLOB BASELINE POLI a742f7c2734c813fef90930a5936eb2a72290390` dan `BLOB PATCH POLI 0de856eda27656ad97c5ed8ad0e13748a17428a3`. Jika gagal, kirim seluruh output, termasuk versi Git dan konteks verbose. Jangan paksa apply atau gunakan script lama. Bila core lolos, `python tools/preflight_schedule_complete_001_fix002.py --profile all`. Profil all bukan ACC perubahan skema.

## Bukti pengujian

File lengkap app/services/poli_service.py diambil dari source GitHub commit b38cfb8e184c1582119a02b37ca70b620e10be9c; diverifikasi blob SHA-1 a742f7c2734c813fef90930a5936eb2a72290390. Pada file tersebut, diff asli menghasilkan `patch failed: app/services/poli_service.py:297`; diff FIX-001 lulus git apply --check, apply, kompilasi dan reverse (hash asli kembali identik). FIX-002 menggunakan byte kandidat FIX-001 yang sama, dengan nama dan manifest baru untuk menghilangkan kemungkinan membaca paket lama. Penyebab spesifik pengulangan error di Windows belum terbukti. Script mencetak hash source sebelum penerapan, memeriksa hash kandidat, dan menggunakan --verbose untuk diagnosis. Tidak menonaktifkan validasi hash atau memaksa penerapan.

Tes tool: 13 lulus, 1 dilewati (objek Git utuh tidak ada di container); uji file service lengkap dilakukan terpisah sebagaimana di atas. Preflight penuh di Windows dan PostgreSQL belum teruji. Tidak ada perubahan database, schema, UI, atau file app aktif. Paket sebelumnya tetap dibutuhkan, termasuk kandidat monitoring dan patch yang tersimpan pada commit baseline. 00_KONTEKS_SIRASA.md tidak ditemukan; acuan commit dan output pengguna.
