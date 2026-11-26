# CLI-VISUAL-001 — Perapian tampilan penjadwalan Admin

Baseline: UI-FLOW-002B + 003. Source modul penjadwalan berasal dari workspace baseline patch tersebut. Renderer `app/ui/admin_workspace.py` dipakai berdasarkan potongan aktual GitHub main (blob 7c7c6bd0aee5128a0dae7cb5d9676204e046bff9); file lengkap renderer tidak berada dalam workspace pengujian. Wajib `git apply --check` pada instalasi sendiri sebelum menerapkan.

## Pasang

Tutup aplikasi; backup source lokal. Ekstrak ZIP di folder utama SIRASA (berisi `patches/` dan `docs/`). Tidak perlu ubah .env, database, aset voice, maupun data.

```powershell
git apply --check patches/CLI_VISUAL_001.patch
git apply patches/CLI_VISUAL_001.patch
python -m pytest -q tests/test_schedule_visual_001.py tests/test_weekly_grid_002b.py tests/test_schedule_calendar_003.py tests/test_ui_flow_002.py
python -m app.launcher
```

Jalankan perintah kedua hanya bila check pertama berhasil. Bila konflik, hentikan dan kirim output `git apply --check`; jangan gunakan `--reject`, overwrite atau reset. Tes terfokus: 29 passed (8+7+6+8). Rollback source bila diperlukan: `git apply -R --check patches/CLI_VISUAL_001.patch` lalu `git apply -R patches/CLI_VISUAL_001.patch` hanya jika check berhasil; docs baru bisa tetap disimpan.

## File source baru/diubah (dalam diff)

- `app/ui/admin_schedule_layout.py` (baru): standar lebar dan label, opt-in Page.
- `app/ui/admin_workspace.py`: flag default false, lebar dan penomoran khusus Page penjadwalan. Renderer role/halaman lain tidak berubah secara desain.
- `app/ui/admin_schedule_flow_004.py`: label periode, kunci Minggu Depan, kalender, ringkasan rancangan dan akses rincian yang sudah ada.
- `app/ui/admin_scheduling_01d2.py`, `app/ui/admin_routine_policy_002b.py`: aktifkan standar visual.
- `app/ui/admin_weekly_grid.py`: ukuran dinamis, tinggi sesuai isi, petunjuk ringkas.
- `tests/test_schedule_visual_001.py` (baru): 8 tes termasuk ukuran 40/80/200 kolom dengan prompt_toolkit, keyboard, numbering, dan ringkasan vs detail.
- `docs/09_STANDAR_CLI_RINGKAS_V1.md`: aturan visual untuk build berikutnya.

## Hasil dan batasan

573 tes lulus (565 regresi + 8 baru) pada workspace terisolasi Python 3.13/prompt_toolkit 3.0.52. Tes renderer penomoran dilakukan pada helper murni; grid mingguan diuji dengan prompt_toolkit nyata dan output dummy pada tiga ukuran terminal. Kompilasi modul yang tersedia lulus. Patch gabungan dicek dan diterapkan pada salinan source 002B/003 dengan potongan renderer GitHub yang persis; bukan verifikasi full checkout Windows. Source lengkap renderer, integrasi AdminWorkspace aktual, tampilan Windows, resize live, PostgreSQL dan role lain belum diuji pada giliran ini. `00_KONTEKS_SIRASA.md` tidak ditemukan; gunakan standar V3.1 dan kontrak V1.0 yang tersedia.

Tidak ada perubahan database/aturan bisnis. Pembuatan jadwal dan semua pilihan navigasi tetap seperti sebelumnya; tampilan ringkasan menggunakan agregat, detail tetap memuat seluruh alasan. Fungsi tambah/ubah/tutup shift terbit masih belum tersedia. Patch ini khusus perapian visual; bukan UI-FLOW-004.
