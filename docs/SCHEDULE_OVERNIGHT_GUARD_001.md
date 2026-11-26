# SCHEDULE-OVERNIGHT-GUARD-001 — perlindungan rollover lintas tanggal

Status: kandidat integrasi terbatas. Tidak mengaktifkan shift malam, tidak mengubah tanggal tiket, tidak mengubah UI, dan tidak mengubah schema atau data saat pemasangan. `00_KONTEKS_SIRASA.md` tidak tersedia; kontrak V1 dan migrasi 01G2A, patch 004B2/004B3 serta dump SQL diperiksa. Service rollover direkonstruksi dari file `app/services/rollover_service.py` yang dibaca di GitHub main; source Windows belum tersedia.

## Perubahan
- `app/repositories/rollover_shift_guard_repo.py` (baru): query parameterized untuk tanggal yang masih memiliki shift terbuka dan belum selesai berdasarkan jam snapshot; untuk penugasan lama tanpa snapshot, fallback jam master. Untuk snapshot ditutup tidak ada fallback. Jika tabel belum ada atau query gagal, proses gagal, bukan mengizinkan penutupan.
- `patches/SCHEDULE_OVERNIGHT_GUARD_001.patch`: perubahan `app/services/rollover_service.py` untuk menyaring daftar tanggal, menolak preview, dan memeriksa ulang ketika konfirmasi penutupan (termasuk pembatalan pendaftaran lama). Mengunci shifts, daily_shifts, duty_assignments dalam SHARE MODE NOWAIT sebelum penguncian antrean yang sudah ada. Tidak mengubah klasifikasi tiket/pendaftaran aktif yang sebelumnya terlindungi. Tanggal lama disembunyikan dari daftar jika shift belum berakhir; tidak ada submenu baru.
- `tests/test_rollover_shift_guard_001.py`: 14 uji dengan dependensi terisolasi dan DB mock.
- Panduan ini.

## Pemasangan hanya untuk checkout/database uji
1. Prasyarat schema: migrasi 01G2A sudah terpasang (`sirasa.daily_shifts` ada). Jangan gunakan database presentasi untuk menguji. Backup source/DB uji. Tidak perlu menjalankan migrasi baru atau mengubah `.env`. Jangan instal eksperimen SQL 24H untuk mengaktifkan overnight.
2. Ekstrak ZIP di root source SIRASA yang sesuai, tanpa menimpa file lokal lain. Jalankan `git apply --check patches/SCHEDULE_OVERNIGHT_GUARD_001.patch`. Jika gagal, berhenti: jangan paksa patch. Jika lolos, jalankan `git apply patches/SCHEDULE_OVERNIGHT_GUARD_001.patch`.
3. Jalankan `python -m pytest -q tests/test_rollover_shift_guard_001.py`. Target 14 passed. Untuk membatalkan perubahan source: `git apply -R --check patches/SCHEDULE_OVERNIGHT_GUARD_001.patch` lalu `git apply -R patches/SCHEDULE_OVERNIGHT_GUARD_001.patch`, jika tidak ada perubahan lain di hunks tersebut. File baru dapat dihapus manual setelah verifikasi. Tidak ada reset data.

## Uji penerimaan setelah integrasi 24H tersedia
- Shift tanggal D pukul 22:00–06:00. Pada D+1 00:01 dan 05:59, D tidak boleh muncul sebagai tanggal penutupan. Pemanggilan langsung preview/close D harus ditolak. Pada 06:00, guard jam tidak memblokir lagi; klasifikasi lama tetap memblokir kasus pemeriksaan aktif.
- Saat preview dibuat dan kemudian jadwal diperpanjang, konfirmasi harus membaca ulang dan menolak bila masih berlangsung; jika transaksi penjadwalan sedang menulis, NOWAIT harus menolak closure. Pastikan tidak ada perubahan tiket dan audio dalam transaksi gagal.
- Shift reguler yang sudah berakhir tetap dapat dipreview; tanggal hari ini tetap ditolak sebagaimana baseline. Uji fallback penugasan lama dan snapshot ditutup.
- Uji SQL nyata dan konkurensi belum dijalankan: lingkungan ini tidak memiliki PostgreSQL. Uji Python memeriksa parameter, cabang service, urutan penguncian, penolakan perubahan dan propagasi error, bukan kebenaran SQL runtime. `git apply --check` lulus terhadap rekonstruksi file GitHub, bukan checkout Windows.

## Kontrak integrasi berikutnya (disetujui untuk rancangan, belum aktif)
Tanggal pelayanan = tanggal mulai shift. Nomor baru pada shift 22:00–06:00 setelah tengah malam tetap menggunakan sequence tanggal D. Jangan reset sequence; identitas ticket yang sudah dibuat tidak berubah. Sesudah shift berakhir tetap gunakan perlindungan status pemeriksaan/transfer sebelumnya. Tidak ada perubahan fasilitas pelayanan.

## Audit blocker untuk rilis operasional penuh
Dari GitHub main yang diperiksa dan dump SQL:
- `loket_repo.py`: pemilihan tugas/in_shift, filter tiket/claim/antrean (termasuk outside_today), pencarian shift dokter, pembuatan/pencarian clinic_sessions, operasi lain yang memfilter service_date masih memakai tanggal kalender. Perlu membawa work_date dari assignment yang terotorisasi secara konsisten; pendaftaran memakai tanggal tiket, bukan tanggal wall clock. Pertahankan AUTO-006.
- `poli_repo.py`: pemilihan tugas, sesi, ruang dokter, antrean dan monitoring berbasis tanggal kalender. Gunakan tanggal assignment/tiket/sesi yang konsisten dan interval absolut. Jangan mengubah modul Poli langsung tanpa koordinasi pemilik modul.
- `sirasa.issue_counter_ticket`: `v_today = v_now::date`, validasi tugas, sequence dan ticket memakai tanggal kalender. Perlu derivasi dari assignment yang terkunci, pengecekan jendela efektif dan tanggal pelayanan.
- `sirasa.available_clinic_slots`: end timestamp memakai tanggal sesi tanpa offset untuk overnight. Perlu interval efektif dan guard status sesi/shift.
- Reader 004B3 dan eksperimen constraint 24H belum terverifikasi di DB; generator, izin, checkout, monitoring, voice, rollover, serta trigger dan query lain perlu uji integrasi. Jangan gunakan paket guard sebagai bukti bahwa antrean malam telah berfungsi.

**Gerbang rilis:** source aktual lengkap (tanpa rahasia), schema-only aktual dengan migrasi terpasang, PostgreSQL terisolasi, serta persetujuan/koordinasi perubahan modul bersama. Satukan kandidat lama dan baru dengan urutan migrasi yang teruji, bukan mengaktifkan satu per satu pada database produksi.
