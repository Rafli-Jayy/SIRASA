# SIRASA — Kontrak Teknis dan Integrasi Lintas Modul

**Status:** kontrak bisnis dari standar tim 19 November diperbarui dengan temuan source `main` commit `a2b3d26`. Semua SQL/DDL wajib dicek terhadap file versi tugas dan database aktual. Dokumen ini bukan izin migrasi.

## Kontrak A: identitas, jadwal, kehadiran
Role `ADMIN`, `LOKET`, `POLI`, `DOKTER`; petugas harus aktif, penugasan tanggal/shift/lokasi cocok, check-in dan belum checkout. `duty_assignments` terkait akun, shift, lokasi; `attendances` satu per penugasan. Jangan menggunakan ID petugas lain. Zona waktu layanan Asia/Jakarta. Non-dokter: ketersediaan AKTIF/ISTIRAHAT. Dokter: BELUM_SIAP/SIAP/ISTIRAHAT menurut constraint/trigger aktual.

## Kontrak B: tiket dan Loket
Tiket diterbitkan Loket memakai fungsi DB `sirasa.issue_counter_ticket` (DEV-004B), bukan Kios. Nomor tiga digit harian bersifat global, tidak direset oleh shift dan **tidak berubah** ketika pindah Poli/Dokter. Loket bersama dengan prioritas 2:1 dan FIFO kategori. Setelah `call_next`, UI langsung meminta Hadir/Belum Hadir; Hadir memanggil `begin_registration` tepat sekali dan membuka form. Panggilan ulang dan terlewat menggunakan status/siklus yang sudah ada. Jangan mengubah algoritma tanpa task dan persetujuan.

## Kontrak C: Loket → Poli
Pendaftaran sukses menghubungkan `visits.ticket_id` dengan tiket yang sama, `clinic_session_id` sah dan status awal kunjungan sesuai trigger (`MENUNGGU_POLI`). `validate_visit_before_insert` membatasi kapasitas via `available_clinic_slots`; `auto_enter_clinic_queue` membentuk satu antrean Poli otomatis. UI/Service tidak boleh mengINSERT antrean Poli kedua, menonaktifkan trigger, meloloskan kapasitas nol, atau membuat tiket baru untuk pendaftaran yang sama. Jika validasi gagal, transaksi rollback dan petugas dapat melanjutkan nomor aktif menurut service.

## Kontrak D: Poli → Dokter
Hanya dokter dengan kehadiran/penugasan dan availability SIAP dapat dipilih sebagai ruang panggilan, tunduk pada klaim/pemeriksaan aktif dan shift. Poli `call_next` mengklaim antrean/ruang dan membuat event panggilan; `confirm_arrival` mengubah entri Poli menjadi DILAYANI sebagai **serah terima**, bukan pemeriksaan dimulai. Dokter harus memvalidasi entri stage POLI yang DILAYANI dan `claimed_room_id` sesuai penugasan sebelum pemeriksaan; tahap Dokter belum tersedia di baseline UI.

## Kontrak E: event dan suara
Panggilan tercatat pada `call_events`, trigger `auto_tts_job` menghasilkan `tts_events`, Voice Worker memproses satu job sesuai mekanisme locking/claim. Refresh, preview layar atau login tidak boleh menciptakan panggilan/TTS baru. Pengumuman publik hanya **nomor dan lokasi**, tanpa nama atau data pasien. Panggilan percobaan 1/2/3 menggunakan frasa berbeda dari `voice_service.announcement_for`, bukan template arbitrer yang sudah terpasang.

## Kontrak F: DB versi dan migrasi
Acuan dasar 14 November memiliki 23 tabel. `app/services/schema_contract.py` terbaru mengharapkan 25 tabel: tambahan `voice_settings` dan `voice_test_requests`; view tetap empat dalam kontrak source. File migrasi versi source:
- `20261115_loket_tiket.sql` — tiket oleh Loket.
- `20261120_dev023_voice.sql` — pengaturan/permintaan tes suara.
- `20261121_dev023b02_multi_engine.sql` — metadata engine tambahan.
- `20261121_dev023e_sherpa.sql` — engine Sherpa.

Jumlah 25 **hanya ekspektasi kode**, bukan hasil query pada `sirasa_db` laptop. Sebelum menjalankan SQL: verifikasi status read-only, backup database demo, tinjau dependensi/rollback, lalu minta persetujuan ketua. Jangan reset data atau menjalankan ulang schema dasar.

## Kontrak G: lapisan, keamanan, integritas
UI → controller jika tersedia → service → repository → `db.py`/PostgreSQL. SQL parameterized (`%s` + tuple), validasi role/shift, transaksi atomik, locking untuk multi-terminal, audit append-only. Tidak ada SQL langsung dari UI; jangan menyisipkan status tabel yang tidak tercantum pada DDL. Penghapusan pasien/demo tidak dilakukan tanpa permintaan reset eksplisit.

## Perubahan kontrak
Buat usulan `CHANGE-xxx`: alasan, perilaku lama/baru, tabel/status/API terdampak, seluruh modul yang terkena, migrasi bila perlu, dampak data lama, uji, rollback. Perlu persetujuan ketua dan pemilik modul sebelum coding. Jangan menganggap dokumen usulan atau pesan anggota sebagai bukti approval.
