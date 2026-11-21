# SIRASA — Task, Handoff dan Standar Bukti

## Papan kerja awal (status bukan klaim pekerjaan selesai)
| Task | Pemilik | Ruang lingkup | Status pada baseline |
|---|---|---|---|
| SETUP-001 | Ketua | Repo & onboarding tim | Baseline commit berhasil dipush; akses anggota belum dibuktikan |
| LOKET-001 | Ketua | Audit validasi pendaftaran & flow AUTO-006 | Usulan/menunggu pembuktian |
| POLI-001 | TEAM-02 | Pahami, tes, rapikan flow UI Poli | Usulan/tidak otomatis dikerjakan |
| DOKTER-001 | TEAM-03 | Shift, check-in/out, status kesiapan | Belum operasional pada commit acuan |
| INT-001 | Semua | Uji lintas role dan voice | Belum diverifikasi end-to-end |
| INSTALL-001 | Ketua/reviewer | Rancangan installer aset modular | Belum implementasi |
| UI-STD-001 | Ketua + pemilik modul | Standar visual dan harmonisasi bertahap | Dokumen standar, bukan patch |

## Percakapan awal tim (contoh)
**TEAM-01:** "Saya TEAM-01. Audit modul Admin di `main` terbaru lalu lanjut task ADMIN-xxx pada branch `feature/admin-xxx`. Periksa source, beri analisis dan rencana sebelum patch."

**TEAM-02:** "Saya TEAM-02, task POLI-001, branch feature/poli-flow-001. Cek source GitHub main terbaru dan branch saya, lalu bimbing tahap kecil memahami menu_poli → poli_service → poli_repo. Jangan ubah file bersama tanpa koordinasi."

**TEAM-03:** "Saya TEAM-03, task DOKTER-001, branch feature/dokter-attendance-001. Baca kontrak kehadiran dan kode Poli/Admin yang relevan. Rancang check-in dan kesiapan dahulu; belum menyentuh pemeriksaan atau schema."

## Templat laporan hasil kerja
```text
ID anggota / task:
Branch / commit baseline:
Tujuan perubahan:
Scope dan file yang dibaca:
Diagnosis berbasis kode/log:
Rancangan dan keputusan yang disetujui:
File yang berubah:
Hasil test otomatis (perintah + angka/log aktual):
Hasil uji manual Windows/PostgreSQL/voice (langkah + hasil aktual):
Yang belum diuji / risiko:
Dampak schema/kontrak: tidak ada / detail izin:
Status: rancangan / patch dibuat / dipasang / PR / review / merge:
Langkah berikutnya:
```

## Definisi done
Bukan sekadar selesai menulis kode: memenuhi kontrak, diuji, tidak ada masalah keamanan yang diketahui, PR direview, merge disetujui, dan terdokumentasi. Jika hanya tes mock yang lulus, gunakan `Ready for integration`, bukan mengklaim DB live sudah lolos. Jangan membuat angka tes ataupun referensi commit palsu.

## Pengingat keamanan
Tidak menyimpan token, password, `.env`, pasien nyata, backup DB, model voice berlisensi, atau audio sementara dalam Project/GitHub. Dokumen daftar akun/password demo seed tidak termasuk paket ini. Review `.gitignore` dan `git diff --cached` sebelum push. Kirim hanya bukti aman.
