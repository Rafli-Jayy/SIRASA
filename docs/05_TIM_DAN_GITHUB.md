# SIRASA — Panduan Tim, GitHub, dan ChatGPT Project

## Pembagian tanggung jawab
| ID | Penanggung jawab | Fokus tahap awal |
|---|---|---|
| TEAM-01 | Ketua | ADMIN, LOKET, arsitektur, schema, voice bersama, review/integrasi |
| TEAM-02 | Anggota Poli | `POLI-001`, review dan perapian alur Poli |
| TEAM-03 | Anggota Dokter | `DOKTER-001`, kehadiran/shift/kesiapan dokter setelah desain disetujui |

Identitas `TEAM-0x` hanya deklarasi agar AI menyesuaikan bantuan, **bukan** otorisasi mengubah kode. GitHub permissions dan review manusia tetap berlaku. Tidak perlu memberi akses DB utama atau `.env` ketua kepada anggota.

## Alur sinkronisasi yang benar
1. Ketua/anggota bekerja di **branch task** dari `main` yang sudah ditarik. Nama acuan: `feature/poli-flow-001`, `feature/dokter-attendance-001`, `feature/loket-validation-001`; nama lain diperbolehkan jika disepakati.
2. Tinjau diff dan jalankan tes. Commit dan push branch; buka Pull Request ke `main`.
3. Ketua review dampak kontrak, secrets, status, test; merge hanya setelah cocok. Anggota kemudian `git fetch`/`git pull --ff-only` pada `main` bersih dan sinkronkan branch dengan perubahan baru bila perlu.
4. ChatGPT di setiap akun **memeriksa** branch/commit GitHub yang disebut dalam task. Percakapan ChatGPT tidak mengganti operasi Git di VS Code.
5. Source lokal yang belum di-commit/push **tidak** dapat dibaca AI lewat GitHub. Untuk pekerjaan pada source lokal yang berbeda, kirim diff/file relevan tanpa rahasia.

## Perintah aman yang sering dipakai (PowerShell)
```powershell
git status -sb
git branch --show-current
git rev-parse --short HEAD
git fetch origin
# hanya jika working tree bersih dan berada pada main:
git switch main
git pull --ff-only origin main
# dari main yang sudah terbarui:
git switch -c feature/poli-flow-001
```
Jangan mengetik perintah branch baru jika branch itu sudah ada. Jangan gunakan `git add .` tanpa inspeksi, `git push --force`, `git reset --hard`, atau hapus `.git` untuk mengatasi masalah biasa.

## File ownership (dibaca, tidak mengunci akses baca)
- TEAM-01: `app/ui/menu_admin.py`, `admin_*`, `menu_loket.py`, `loket_workspace.py`, `admin_service.py`, `loket_service.py`, repository Admin/Loket, integrasi voice/schema.
- TEAM-02: `app/ui/menu_poli.py`, `app/services/poli_service.py`, `app/repositories/poli_repo.py`, tests Poli.
- TEAM-03: usulan file modul Dokter baru (`menu_dokter.py`, `dokter_service.py`, `dokter_repo.py`) sesudah rancang/review; jangan menganggap file sudah ada.
- Shared (perlu koordinasi): `menu_dashboard.py`, `main.py`, `launcher.py`, `db.py`, `config.py`, `ui_theme.py`, `animations.py`, `sql/`, `requirements.txt`, voice worker/engine, shared utilities.

## Cara ChatGPT Project dipakai tim
- Simpan satu set instruksi bersama V3 dan dokumen referensi, jangan berulang mengunggah source lama sebagai acuan implementasi.
- Masing-masing anggota butuh akses GitHub dan plugin/koneksi GitHub di **akun** yang mengerjakan chat. Berada di Project yang sama tidak otomatis memberi izin repo.
- Tiap awal task: `Saya TEAM-02, POLI-001, branch feature/poli-flow-001; cek commit main dan branch saya; lanjut tahap ...`.
- Chat anggota **tidak otomatis memiliki isi lengkap chat ketua**. Keputusan penting dibuat di dokumentasi/Issue/PR yang ter-push dan dapat dibaca tim.
- Status proyek dalam dokumen diperbarui hanya ketika ada keputusan/merge yang nyata. Jangan mengganti flag 'Done' hanya karena patch ZIP pernah dibuat.

## Onboarding anggota pemula
Ikuti urutan: cek Python/Git/VS Code/PostgreSQL → clone repo → `.venv` dan requirements → `.env` lokal → schema/DB **kosong dengan izin** atau DB demo masing-masing → jalankan `app.launcher --client` → login role → telusuri UI→service→repository → buat branch → task kecil → tes → PR.

## Template PR singkat
`[TASK-ID] Judul` + tujuan, branch, baseline commit, file/fungsi berubah, kontrak DB (tidak berubah/izin perubahan), tes otomatis & manual (hasil nyata), keterbatasan, risiko/rollback, reviewer yang diperlukan.
