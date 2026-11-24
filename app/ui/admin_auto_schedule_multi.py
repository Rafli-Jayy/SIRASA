"""AUTO-SCHEDULE-003: satu formulir -> preview 3 role -> satu konfirmasi."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import timedelta

from .admin_workspace import Page, Field
from .admin_schedule import BACK, BREAD, ScheduleController, today_wib
from ..services import auto_schedule_multi_service as multi
from ..services.admin_service import AdminValidationError


class MultiAutoScheduleController:
    def __init__(self, parent, single_controller=None):
        self.p = parent
        self.single_controller = single_controller

    async def run(self):
        while True:
            action = await self.p.view.menu(Page(
                'PENJADWALAN OTOMATIS TERPADU',
                cards=[('LOKET + POLI + DOKTER', [
                    'Satu periode, satu rencana, satu konfirmasi.',
                    'Sistem memilih petugas aktif dan memeriksa bentrok.',
                    'Kebijakan awal: 1 petugas/Loket, 1 petugas/Poli,',
                    '1 Dokter/Poli (menggunakan ruang aktif), per shift.',
                    'Jadwal lama tidak ditimpa. Tidak membuat kehadiran/tiket.',
                ])],
                choices=[('start', 'Buat jadwal tiga role (mode cepat)'),
                         ('advanced', 'Atur kebutuhan per unit (lanjutan)'),
                         ('single', 'Mode satu role (lama)'), BACK],
                breadcrumb=BREAD, compact=True,
            ))
            if action in (None, 'back'):
                return
            if action == 'single':
                if self.single_controller is None:
                    await self.p.message('MODE LANJUTAN',
                                         'Pengatur jadwal satu role tidak tersedia.', error=True)
                else:
                    await self.single_controller.run_single()
                continue
            if action == 'start':
                await self.form(detailed=False)
            elif action == 'advanced':
                await self.form(detailed=True)

    async def form(self, *, detailed=False):
        today = today_wib()
        # Satu set input untuk seluruh role; opsi "0" berarti semua cakupan.
        async def options_or_empty(kind):
            try:
                return [x for x in await self.p.options(kind) if x[0] is not None]
            except AdminValidationError:
                return []

        shifts = [(0, 'Otomatis: shift tanpa tumpang tindih')]
        shifts += await options_or_empty('shifts')
        fields = [
            Field('begin', 'Tanggal awal (YYYY-MM-DD)', today.isoformat()),
            Field('end', 'Tanggal akhir (YYYY-MM-DD)',
                  (today + timedelta(days=6)).isoformat()),
            Field('weekdays', 'Hari layanan (1=Senin ... 7=Minggu)', '1,2,3,4,5,6,7'),
            Field('shift_id', 'Shift operasional', 0, shifts),
        ]
        if detailed:
            counters = [(0, 'Semua Loket aktif')] + await options_or_empty('counters')
            clinics = [(0, 'Semua Poli aktif + ruang Dokternya')] + await options_or_empty('clinics')
            fields.extend([
                Field('counter_id', 'Cakupan Loket', 0, counters),
                Field('clinic_id', 'Cakupan Poli dan Dokter', 0, clinics),
                Field('poli_needed', 'Petugas per Poli per shift (1-3)', '1'),
                Field('max_days', 'Batas hari kerja / 7 hari (1-7)', '5'),
                Field('rest_hours', 'Jeda antarshift, jam (0-24)', '12'),
            ])
        notice = ('Mode cepat: semua Loket/Poli aktif, 1 petugas per unit, '
                  'maks 5 hari/7 hari dan jeda 12 jam. Cek preview.'
                  if not detailed else
                  'Pengaturan lanjutan: periksa seluruh cakupan pada preview.')
        while True:
            values = await self.p.view.form(
                'JADWAL TERPADU · ' + ('PENGATURAN LANJUTAN' if detailed else 'MODE CEPAT'),
                fields, notice=notice)
            if values is None:
                return
            try:
                plan = await asyncio.to_thread(
                    multi.preview, self.p.session,
                    values['begin'], values['end'],
                    values['shift_id'], values.get('counter_id', 0),
                    values.get('clinic_id', 0), values.get('poli_needed', 1),
                    values.get('max_days', 5), values.get('rest_hours', 12),
                    values['weekdays'],
                )
            except AdminValidationError as exc:
                # Pertahankan nilai formulir agar ADMIN tidak mengulang dari awal.
                fields = [replace(f, default=values[f.key]) for f in fields]
                notice = str(exc) + ' Periksa tanggal, kebutuhan dan shift; lalu coba lagi.'
                continue
            retry = await self.preview(plan)
            if retry:
                fields = [replace(f, default=values[f.key]) for f in fields]
                notice = 'Parameter sebelumnya dipertahankan. Ubah kebutuhan yang relevan, lalu preview ulang.'
                continue
            return

    async def preview(self, plan: multi.MultiPlan):
        while True:
            cards = [('RENCANA PELAYANAN', list(plan.demand)),
                     ('PEMENUHAN KEBUTUHAN', [
                         f'Slot total: {plan.total} | Terisi: {plan.covered} '
                         f'| Belum terisi: {plan.total - plan.covered}',
                         *[f'{r}: {c}/{t} terisi · {n} usulan baru'
                           for r, t, c, n in plan.by_role],
                         f'Sesi Poli baru: {len(plan.sessions)}',
                     ])]
            if plan.issues:
                cards.append(('PERLU DIPERBAIKI', [
                    *plan.issues[:4],
                    *([f'+ {len(plan.issues) - 4} masalah lain; lihat rincian.']
                      if len(plan.issues) > 4 else []),
                ]))
            if plan.missing:
                cards.append(('KEBUTUHAN BELUM TERPENUHI', [
                    *plan.missing[:3],
                    *([f'+ {len(plan.missing) - 3} slot lain; lihat rincian.']
                      if len(plan.missing) > 3 else []),
                ]))
            choices = [('all', 'Lihat SELURUH jadwal per tanggal'),
                       ('missing', 'Lihat seluruh masalah / slot kosong')]
            if plan.issues or plan.missing or plan.total == 0:
                choices.extend([
                    ('guide', 'Panduan perbaikan: penyebab dan tindakan'),
                    ('edit', 'Ubah kebutuhan dan preview ulang'),
                ])
            if plan.safe_to_save:
                choices.append(('save', 'Setujui dan simpan seluruh jadwal'))
            choices.append(BACK)
            state = ('Jadwal sudah lengkap; tidak ada penugasan/sesi baru.'
                     if plan.complete and not plan.safe_to_save else
                     'Belum lengkap: perbaiki masalah, lalu buat preview ulang.'
                     if not plan.safe_to_save else
                     'Semua kebutuhan terpenuhi. Simpan hanya setelah memeriksa rincian.')
            action = await self.p.view.menu(Page(
                'PREVIEW JADWAL TERPADU · TIGA ROLE', cards=cards,
                choices=choices, breadcrumb=BREAD, pinned=True, compact=True,
                notice=state, error=bool(plan.issues or plan.missing),
            ))
            if action in (None, 'back'):
                return
            if action == 'all':
                await self.details(plan)
            elif action == 'missing':
                await self.missing(plan)
            elif action == 'guide':
                if await self.guided_fix(plan):
                    return True
            elif action == 'edit':
                return True
            elif action == 'save' and plan.safe_to_save:
                check = await self.p.view.menu(Page(
                    'KONFIRMASI JADWAL TIGA ROLE',
                    cards=[('AKAN DISIMPAN DALAM SATU TRANSAKSI', [
                        *[f'{role}: {count} penugasan baru'
                          for role, _, _, count in plan.by_role],
                        f'{len(plan.sessions)} sesi Poli baru',
                        'Tidak mengubah jadwal lama atau kehadiran.',
                        'Jika data berubah, seluruh penyimpanan dibatalkan.',
                    ])],
                    choices=[BACK, ('confirm', 'Ya, simpan SEMUA penugasan')],
                    breadcrumb=BREAD, compact=True,
                ))
                if check != 'confirm':
                    continue
                try:
                    result = await asyncio.to_thread(
                        multi.generate, self.p.session, plan)
                except AdminValidationError as exc:
                    await self.p.message('PENYIMPANAN DIBATALKAN',
                                         str(exc) + ' Kembali dan buat preview baru.', error=True)
                    return True
                await self.p.message('JADWAL TERPADU TERSIMPAN',
                                     f'{result.assignments} penugasan baru dan '
                                     f'{result.sessions} sesi Poli baru.', success=True)
                return

    @staticmethod
    def _advice(message):
        """Panduan deterministik berdasarkan kode alasan dari service; tidak mengubah DB.

        Kalimat service bisa berisi tanggal/lokasi tertentu. Jangan menjanjikan
        perbaikan otomatis atau menganggap semua kasus bisa selesai dari UI ini.
        """
        low = message.casefold()
        if 'akun petugas' in low and 'aktif' in low:
            return ('Akun aktif untuk role tersebut tidak ditemukan.', [
                'Buka ADMIN > Manajemen Petugas > Lihat daftar.',
                'Periksa role dan status aktif akun yang dibutuhkan.',
                'Jika memang belum tersedia, tambah/aktifkan akun lewat menu petugas.',
                'Kembali ke generator dan buat preview baru.',
            ])
        if 'ruang dokter aktif' in low:
            return ('Poli yang dipilih belum memiliki ruang Dokter aktif yang sesuai.', [
                'Buka ADMIN > Manajemen Fasilitas > Kelola Ruang Dokter.',
                'Periksa hubungan ruang dengan Poli dan status aktifnya.',
                'Jika belum ada, tambah ruang sesuai fasilitas yang benar.',
                'Ulangi preview; jangan buat ruang fiktif hanya untuk meloloskan jadwal.',
            ])
        if 'loket aktif' in low:
            return ('Tidak ditemukan Loket aktif pada cakupan yang dipilih.', [
                'Periksa ADMIN > Manajemen Fasilitas > Kelola Loket.',
                'Jika unit yang dipilih salah, gunakan Pengaturan Lanjutan dan pilih Loket lain.',
                'Jika master tidak tersedia, perbaiki data fasilitas melalui prosedur ADMIN.',
                'Buat preview ulang.',
            ])
        if 'poli aktif' in low:
            return ('Tidak ditemukan Poli aktif pada cakupan yang dipilih.', [
                'Periksa ADMIN > Manajemen Fasilitas > Kelola Poli.',
                'Jika pilihan cakupan salah, pilih Poli lain di Pengaturan Lanjutan.',
                'Pastikan unit yang dijadwalkan memang beroperasi.',
                'Buat preview ulang.',
            ])
        if 'shift' in low and ('tidak aktif' in low or 'tidak tersedia' in low or 'jam tidak valid' in low or 'lintas tengah malam' in low):
            return ('Shift tidak tersedia atau jamnya belum didukung generator.', [
                'Buka ADMIN > Jadwal & Penugasan > Pengaturan Jadwal > Kelola Shift.',
                'Periksa jam mulai, jam selesai, dan status aktif.',
                'Gunakan shift valid tanpa jam lintas tengah malam.',
                'Pilih shift yang sesuai lalu buat preview ulang.',
            ])
        if 'penugasan lama tidak valid' in low:
            return ('Jadwal tersimpan memiliki petugas, shift, atau fasilitas yang tidak lagi valid.', [
                'Buka ADMIN > Jadwal & Penugasan > Kelola & Perbaiki Jadwal.',
                'Cari tanggal yang tercantum pada pesan masalah.',
                'Periksa status petugas, shift dan lokasi; jangan ubah yang sudah Check-in.',
                'Selesaikan lewat tindakan perbaikan yang diizinkan, kemudian preview ulang.',
            ])
        if 'pola mingguan lama' in low:
            return ('Ada pola mingguan, tetapi belum menjadi penugasan harian nyata.', [
                'Buka ADMIN > Jadwal & Penugasan > Pengaturan Jadwal.',
                'Tinjau Jadwal Mingguan dan generator mingguan lama; jangan anggap pola sebagai tugas tersimpan.',
                'Jika memang ingin menerapkannya, preview dan konfirmasi sesuai prosedur.',
                'Kembali dan buat preview terpadu baru.',
            ])
        if 'dibatalkan/diganti' in low:
            return ('Ada riwayat perubahan penugasan yang tidak boleh dihidupkan otomatis.', [
                'Buka ADMIN > Jadwal & Penugasan > Kelola & Perbaiki Jadwal.',
                'Buka Riwayat Perubahan, lalu cari tanggal, role, shift, dan lokasi terkait.',
                'Tentukan penugasan pengganti lewat tindakan yang diizinkan.',
                'Jangan hapus riwayat atau mengubah kehadiran untuk meloloskan generator.',
            ])
        if 'kekurangan petugas' in low or 'petugas/ruang yang memenuhi' in low or 'petugas aktif tidak tersedia' in low:
            return ('Belum ada kandidat yang memenuhi seluruh aturan pada slot itu.', [
                'Lihat tanggal, role, shift dan lokasi pada pesan masalah.',
                'Periksa jumlah akun aktif dan penugasan lain pada tanggal yang sama.',
                'Jika sesuai kebutuhan operasional, pilih cakupan atau shift lain lewat Pengaturan Lanjutan.',
                'Jangan mengabaikan bentrok, istirahat, atau batas hari kerja.',
                'Buat preview ulang setelah kondisi diperbaiki.',
            ])
        return ('Masalah ini perlu ditinjau sebelum jadwal dapat disimpan.', [
            'Catat tanggal, role, shift, lokasi, dan teks masalah yang tampil.',
            'Periksa data terkait di Manajemen Petugas, Fasilitas, atau Kelola Jadwal.',
            'Jika penyebab tidak jelas, simpan teks masalah untuk diagnosis tanpa mengubah database.',
            'Setelah tindakan yang aman, kembali dan buat preview ulang.',
        ])

    async def guided_fix(self, plan):
        """Menampilkan SATU masalah per halaman; tidak melakukan auto-fix."""
        problems = list(dict.fromkeys([*plan.issues, *plan.missing]))
        if not problems:
            problems = ['Tidak ada slot yang perlu dibuat pada periode/hari pilihan.']
        index = 0
        while True:
            message = problems[index]
            explanation, steps = self._advice(message)
            action = await self.p.view.menu(Page(
                'PANDUAN PERBAIKAN JADWAL',
                cards=[
                    (f'MASALAH {index + 1} DARI {len(problems)}', [message]),
                    ('ARTINYA', [explanation]),
                    ('APA YANG HARUS DILAKUKAN', [f'{i}. {step}' for i, step in enumerate(steps, 1)]),
                ],
                choices=[
                    *([('prev', 'Masalah sebelumnya')] if index else []),
                    *([('next', 'Masalah berikutnya')] if index + 1 < len(problems) else []),
                    ('edit', 'Ubah kebutuhan dan preview ulang'),
                    BACK,
                ],
                breadcrumb=BREAD, compact=True, pinned=True,
                notice='Panduan hanya memberi arahan. Tidak ada data yang diubah otomatis.',
            ))
            if action in (None, 'back'):
                return False
            if action == 'edit':
                return True
            if action == 'prev':
                index = max(0, index - 1)
            elif action == 'next':
                index = min(len(problems) - 1, index + 1)

    async def details(self, plan):
        rows = [(str(day), role, staff, shift, location, origin)
                for day, role, staff, shift, location, origin in plan.display_rows]
        await ScheduleController(self.p).paginated(
            'SEMUA JADWAL · SUDAH ADA + USULAN BARU', rows,
            [('date', 'Tanggal', 12, 10, False),
             ('role', 'Role', 9, 6, True),
             ('staff', 'Petugas', 23, 12, False),
             ('shift', 'Shift', 17, 8, True),
             ('location', 'Lokasi', 22, 10, True),
             ('origin', 'Asal', 14, 10, True)],
            notes=['SUDAH ADA = penugasan harian tersimpan.',
                   'USULAN BARU = belum tersimpan hingga ADMIN konfirmasi.',
                   'Belum termasuk slot kosong; lihat menu rincian masalah.'],
        )

    async def missing(self, plan):
        problems = [*plan.issues, *plan.missing]
        rows = [(text,) for text in problems]
        await ScheduleController(self.p).paginated(
            'RINCIAN MASALAH JADWAL', rows,
            [('message', 'Masalah / slot kosong', 75, 20, False)],
            notes=[f'{len(problems)} masalah/slot perlu diselesaikan.'
                   if problems else 'Tidak ada masalah atau kekurangan.'],
        )
