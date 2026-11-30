# SCHEDULE-OVERNIGHT-MONITOR-001 — checkout dan monitoring lintas tengah malam

**DRAFT, bukan rilis operasional.** Jangan apply pada aplikasi presentasi atau database aktif. Baseline GitHub `Rafli-Jayy/SIRASA` commit `b38cfb8e184c1582119a02b37ca70b620e10be9c` branch `feature/schedule-complete`. Enam file diperiksa melalui konektor GitHub, kemudian diff dibuat dari isi file tersebut dengan perubahan JOIN 004B3 sebagai prasyarat. `00_KONTEKS_SIRASA.md` belum ditemukan; acuan pendukung status V3.1, kontrak penjadwalan V1, patch 004B3 dan kandidat Loket/Poli sebelumnya. Fitur Ubah Fasilitas tetap di luar scope.

## Perubahan
- `app/repositories/checkout_repo.py`: hasil `pending()` menambahkan `old_pending`, true jika penugasan berawal sebelum tanggal kalender dan interval efektif berakhir atau snapshot ditutup. Tidak mengubah transaksi checkout manual, pemeriksaan tanggung jawab pasien, ataupun akses role.
- `app/ui/menu_loket.py`, `app/ui/menu_poli.py`: pengingat penugasan lama memakai flag dari DB, bukan tanggal laptop. Progress waktu shift Loket menghitung akhir pada tanggal berikutnya jika jam akhir lebih kecil. Tidak mengubah flow AUTO-006 atau desain menu. Tidak menambahkan auto-checkout.
- `app/repositories/admin_monitor_repo.py`: tanggal aktif berdasarkan penugasan TERJADWAL pada hari ini/kemarin, dengan snapshot efektif dan fallback master untuk legacy. Shift kosong tanpa penugasan tidak dianggap operasional. Kapasitas sesi hanya ditampilkan selama interval efektif dan jika sesi/shift aktif; fungsi DB kapasitas tetap prasyarat integrasi.
- `app/services/admin_monitor_service.py`, `app/services/admin_dashboard_service.py`: monitoring live memilih tanggal pelayanan yang sedang aktif; bila tidak ada, gunakan tanggal kalender WIB. Dua tanggal aktif sekaligus ditolak agar angka tidak tercampur. Status kehadiran menggunakan tanggal penugasan dan interval lengkap. Riwayat historis dan dashboard master tetap memakai tanggal kalender, bukan tanggal pelayanan. Kompatibilitas fixture lama tanpa `work_date` memakai tanggal `now`; query produksi memasukkan `work_date` secara eksplisit.

## Asumsi yang perlu diperiksa
Satu tanggal pelayanan global pada suatu waktu mengikuti rancangan shift yang tidak tumpang-tindih (termasuk lintas hari). Monitoring tidak menggabungkan dua hari. Riwayat aktivitas/audit tetap menurut waktu kejadian. Tanggal pada laporan operasional mengikuti tanggal awal shift. Tidak mengubah definisi nomor antrean, generator, shift, atau data. Master dashboard bukan indikator jam operasional yang otoritatif. Tidak mengubah UI Dokter atau penjadwalan petugas.

## Isi ZIP dan cara uji
Hanya tiga file baru: dokumen ini, `patches/candidates/SCHEDULE_OVERNIGHT_MONITOR_001.patch`, dan `tests/test_overnight_monitor_candidate_001.py`. Ekstrak ke root repo untuk checkpoint, jangan apply kandidat.

```powershell
python -m pytest -q tests/test_overnight_monitor_candidate_001.py
```

Tes exact-baseline memakai `git show` terhadap commit acuan, menerapkan tiga perubahan JOIN 004B3 pada monitoring dan satu pada checkout di folder sementara, apply-check, apply, dan kompilasi. Tidak mengubah worktree atau DB. Jika objek Git tidak ada, tes ini dilewati. Jangan paksa diff yang gagal. Hanya setelah review, tiga file kandidat ini dapat di-commit ke branch feature, tidak ke main.

## Bukti pengujian
31 tes lulus, 1 dilewati di container. Termasuk cek sintaks diff dan apply/reverse pada fixture konteks hunk (bukan checkout penuh), 7 batas waktu shift, status kehadiran, pemilihan tanggal, dan parameter SQL dengan koneksi tiruan. Tes exact-baseline dilewati karena objek Git tidak tersedia lokal. Tidak ada klaim PostgreSQL/Windows atau regresi penuh berhasil.

## Gate sebelum rilis
004B3 SQL/diff, constraint 24 jam, penerbitan tiket, kandidat Loket/Poli, rollover guard, kompatibilitas generator/izin/penutupan, serta audit view DB `v_public_active_calls`, trigger/kapasitas, voice worker dan seluruh pemanggil API perlu disatukan dan diuji pada salinan DB. `old_pending` baru harus diuji terhadap seluruh pemanggil `checkout.pending`. Uji pergantian hari, akhir shift tepat 06:00, tunggakan saat shift aktif dan selesai, status closed, dua tanggal bertumpuk, riwayat, kapasitas, kondisi race dan rollback. Uji demo fiktif normal serta AUTO-006. Tidak ada migrasi baru atau reset data pada paket ini. Jangan deploy SQL draft otomatis.
