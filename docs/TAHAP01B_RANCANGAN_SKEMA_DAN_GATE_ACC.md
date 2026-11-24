# SIRASA — TAHAP 01B: Rancangan Penyimpanan Kebutuhan Operasional

**ID:** SCHEDULE-DEMAND-001B (pra-migrasi)  
**Acuan source:** `Rafli-Jayy/SIRASA`, `main` `abbb8d81721f1a545a4332475ed56c548914d6e0` (diperiksa 24 Nov 2026).  
**Status:** usulan **BELUM ACC perubahan skema**, **BELUM migration SQL**, belum menyentuh DB.  
**Prasyarat:** mesin domain Tahap 01A berupa `app/services/operational_demand_service.py`. Patch 01A **belum terbukti terpasang pada laptop pengguna**.

## 1. Temuan source, bukan asumsi kondisi lokal

- `sql/schema_current.sql`: `sirasa.weekly_schedules` mengikat `user_id` dan pola hari/shift/lokasi; `duty_assignments` memuat penugasan aktual beserta status `TERJADWAL`, `DIGANTIKAN`, `DIBATALKAN`.
- `app/services/auto_schedule_service.py`: menggabungkan hari terpilih dengan semua shift/lokasi aktif yang dipilih. Tidak ada masukan kebutuhan pelayanan independen dari nama petugas.
- `app/services/schedule_service.py` dan `app/ui/admin_controller.py`: generator berbasis pola petugas lama masih ada, termasuk pemanggilan dari jalur login ADMIN. Tahap ini **tidak mengubahnya**.
- Tidak ditemukan tabel demand terpisah dalam `sql/schema_current.sql`. **Belum terbukti** apakah DB PostgreSQL lokal pengguna mempunyai tabel tambahan; jalankan audit metadata read-only dahulu.

## 2. Rancangan data baru (untuk dimintakan ACC)

### A. `sirasa.operational_weekly_demands`

Satu baris adalah **kebutuhan unit per hari ISO dan shift**; bukan jadwal nama petugas.

| Kolom yang diusulkan | Fungsi |
|---|---|
| `id` BIGINT PK | Identitas pola |
| `weekday` SMALLINT | Hari ISO, 1 Senin sampai 7 Minggu |
| `duty_type` VARCHAR | `LOKET`, `POLI`, `DOKTER` (tidak memakai kios/penerbit tiket terpisah) |
| `shift_id` BIGINT FK → `sirasa.shifts` | Slot shift dari master |
| `counter_id` BIGINT FK nullable → `sirasa.counters` | Diisi hanya untuk LOKET |
| `clinic_id` BIGINT FK nullable → `sirasa.clinics` | Diisi hanya untuk POLI |
| `room_id` BIGINT FK nullable → `sirasa.rooms` | Diisi hanya untuk DOKTER |
| `needed` SMALLINT | 1 untuk LOKET/DOKTER; 1–3 untuk POLI (batas konsep tahap 01A) |
| `valid_from`, `valid_until` DATE | Periode pola berlaku; `valid_until` nullable |
| `is_active` BOOLEAN | Pola dapat dinonaktifkan tanpa menghapus histori |
| `created_by` BIGINT FK → `sirasa.users`, `created_at` TIMESTAMPTZ | Jejak pengaturan |

**Integritas wajib saat migrasi nanti:** tepat satu ID lokasi sesuai role; tanggal akhir tidak lebih kecil dari tanggal mulai; referensi fasilitas/shift valid; tidak boleh ada dua pola aktif efektif untuk kombinasi `weekday + role + shift + lokasi + rentang tanggal` yang beririsan. Efektivitas jadwal diselesaikan berdasarkan tanggal yang diminta (tidak semua master fasilitas aktif harus beroperasi).

**Catatan desain konkurensi:** indeks UNIQUE biasa hanya memeriksa kesamaan key, belum otomatis mencegah dua rentang `valid_from`–`valid_until` saling beririsan. Sebelum migrasi, putuskan pendekatan PostgreSQL yang mengunci/menolak overlap secara atomik (misalnya exclusion constraint dengan dependensi `btree_gist`, atau prosedur terserialisasi yang tervalidasi), setelah memeriksa dukungan DB lokal. Jangan mengandalkan validasi UI saja.

### B. `sirasa.operational_day_overrides`

Satu baris mengganti kebutuhan pada tanggal tertentu untuk satu `role + shift + fasilitas`.

| Kolom yang diusulkan | Fungsi |
|---|---|
| `id` BIGINT PK | Identitas pengecualian |
| `service_date` DATE | Tanggal yang terkena pengecualian |
| `duty_type`, `shift_id`, lokasi FK bertipe | Slot fasilitas/role yang dituju |
| `needed` SMALLINT | **0 berarti fasilitas tidak beroperasi pada slot tersebut**; 1–3 sesuai role berarti kebutuhan khusus |
| `created_by`, `created_at` | Jejak input ADMIN |
| `change_note` VARCHAR(200) | Ringkasan perubahan operasional, **bukan** alasan kesehatan pribadi petugas |

**Integritas wajib:** satu override efektif per tanggal/role/shift/lokasi. Override bersifat **menggantikan**, bukan menambah jumlah kebutuhan mingguan. Override boleh membuka slot pada hari ketika pola mingguan tidak berlaku. Perubahan harus punya audit dan tidak menimpa data penugasan/kunjungan yang sudah berlangsung.

### C. Algoritme aturan efektif (Tahap 03 setelah ACC)

1. Ambil pola mingguan aktif pada tanggal terkait.
2. Terapkan override tanggal per slot; bila override ada, gunakan `needed` override.
3. `needed=0` → tampilkan **Tidak beroperasi**; `needed>0` dengan penugasan kurang → **Belum terisi**.
4. Generator memilih staf **setelah** mendapatkan slot kebutuhan efektif, bukan untuk semua shift/lokasi aktif.
5. Jadwal petugas terbit tetap disimpan di `sirasa.duty_assignments`; pola **tidak otomatis membuat kehadiran/check-in, sesi, pasien, tiket, atau suara**.

Contoh: Jumat Loket 2 biasanya dibuka pagi, tetapi satu Jumat ditutup. `operational_day_overrides` untuk tanggal itu `needed=0`. Jumat berikutnya kembali mengikuti pola mingguan. Tidak menghapus jadwal lama; bila ada penugasan terbit pada tanggal pengecualian, UI harus memperlihatkan konflik sebelum diubah.

## 3. Dampak DB yang diminta persetujuannya

**Usulan minimal:** `CREATE TABLE` dua tabel di atas beserta PK, FK, CHECK, indeks/constraint antiduplikat, dan audit pembuatan. **Tidak** ada `DROP`, `TRUNCATE`, reset seed, pemindahan tiket, atau perubahan data pasien. **Tidak** mengubah `weekly_schedules`, `duty_assignments`, `attendances`, `clinic_sessions`, atau trigger pelayanan di Tahap 01B.

**Belum termasuk tahap ini:** `Tersedia/Tidak Tersedia` per petugas (Tahap 02), generator dan UI ADMIN (Tahap 03), serah-terima (Tahap 05–07), simulasi waktu (Tahap 08). Tidak ada perubahan ke Loket AUTO-006.

**Kebutuhan tindak lanjut:** setelah ACC, rancangan migration SQL yang aman perlu memeriksa keberadaan tabel/kolom, menolak skema tak dikenal (fail closed), dilakukan dalam transaksi, dicadangkan lebih dulu, dan menyertakan verifikasi serta rollback yang tidak menghapus data secara otomatis.

## 4. Cara audit tanpa perubahan data

1. Buka pgAdmin dan pilih **database SIRASA yang ingin diaudit**, bukan Query Tool pada database sembarang.
2. Buka file `sql/diagnostics/audit_kebutuhan_operasional_01b_readonly.sql`, jalankan seluruh perintah `SELECT`.
3. Pastikan hasil pertama menunjukkan nama database yang memang dipilih. Hasil berikutnya menampilkan keberadaan tabel, nama kolom, constraints, indeks, trigger, fungsi pendukung.
4. Bagikan **hanya hasil metadata**; jangan unggah `.env`, password, backup, dump, atau data identitas pasien.
5. Jika hasil schema berbeda dari `sql/schema_current.sql`, **utamakan DB aktual** dan revisi migrasi, jangan langsung paksa skema referensi.

## 5. Gate ACC sebelum menulis migrasi

Persetujuan spesifik diperlukan atas **penambahan dua tabel baru** (`sirasa.operational_weekly_demands` dan `sirasa.operational_day_overrides`) berikut aturan dasar yang dijelaskan di atas. ACC ini **bukan** izin langsung menjalankan migrasi pada `sirasa_db`, bukan izin reset/seed, dan bukan izin mengubah jadwal/pasien existing. Setelah metadata lokal diverifikasi, buat patch ZIP migrasi + repository, panduan backup, tes dan rollback; **jangan langsung pasang** sebelum review.

## 6. Bukti dan batasan

- **Dilakukan:** audit statis GitHub dan review kebutuhan 01A; paket diagnosis disiapkan.
- **Belum dilakukan:** eksekusi SQL di pgAdmin, perbandingan dengan DB lokal, pembuatan migration, instalasi patch, uji Windows/PostgreSQL nyata.
- **Batas source:** GitHub commit `abbb8d8` adalah keadaan remote yang terbaca; source lokal/diff pengguna bisa berbeda.
