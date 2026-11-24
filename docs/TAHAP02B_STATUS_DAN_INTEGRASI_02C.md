# Status 02B dan Rencana 02C — Ketersediaan SIRASA

## Yang sudah bisa dilakukan setelah instalasi source DAN migrasi 02B

- ADMIN menyimpan periode TIDAK TERSEDIA untuk petugas aktif Loket/Poli/Dokter memakai service.
- Pencatatan baru menolak periode lalu, rentang tidak valid, dan tabrakan pengecualian aktif.
- ADMIN membaca pengecualian dan ID penugasan `TERJADWAL` yang membutuhkan review.
- ADMIN mencabut pengecualian yang belum mulai, bukan menghapus histori.

## Yang belum diintegrasikan

- Menu ADMIN “Ketersediaan Petugas” pada UI V3.1.
- Penyaringan pengecualian oleh generator aktual (termasuk generator multi-petugas yang dimodifikasi lokal).
- Notifikasi/daftar “Perlu Pengganti” sebagai bagian alur perbaikan jadwal dan konfirmasi pengganti.
- Perlindungan handover petugas yang tengah melayani jika pengecualian baru mulai pada jam berjalan.
- Proses CHECK-IN atau status SIAP Dokter; keduanya **bukan** turunan status ketersediaan.

## Untuk implementasi Tahap 02C berikutnya (tanpa menimpa pekerjaan lokal)

Periksa source laptop terbaru pada `app/ui/admin_controller.py`, `app/ui/admin_auto_schedule.py`, `app/ui/admin_auto_schedule_multi.py`, `app/services/auto_schedule_multi_service.py`, `app/repositories/auto_schedule_multi_repo.py`, dan dua modul `operational_demand_*`. Gunakan diff/ZIP sumber tanpa `.env` dan data rahasia. Baru susun patch UI→service→repo dengan recheck sebelum generate, role ADMIN, dan read-only refresh. UI-VISUAL-003 dan Loket AUTO-006 tidak boleh berubah.

Penting: Integrasi generator harus menampilkan kebutuhan tidak terpenuhi (bukan otomatis menganggap fasilitas tutup), mendeteksi kekurangan setelah ketersediaan, dan tidak pernah menerbitkan jadwal setengah lengkap tanpa konfirmasi.
