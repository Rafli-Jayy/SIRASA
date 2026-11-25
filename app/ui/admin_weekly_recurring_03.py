"""SCHEDULE-WEEKLY-003: antarmuka pola berulang dan penerbitan jadwal.

Menggunakan workspace ADMIN yang ada; tidak memodifikasi UI Loket/Poli/Voice.
"""
from __future__ import annotations

import asyncio

from .admin_workspace import Field, Page
from .admin_schedule import BACK
from ..services import weekly_recurring_service_03 as recurring
from ..services.operational_demand_service import OperationalDemandError
from ..services.admin_service import AdminValidationError

_BREAD = 'Admin / Jadwal & Penugasan / Pola Mingguan'
_DAY_NAMES = ('', 'Senin', 'Selasa', 'Rabu', 'Kamis', 'Jumat', 'Sabtu', 'Minggu')
_ROLE_LOCATIONS = {'LOKET': ('counters', 'Loket'),
                   'POLI': ('clinics', 'Poli'), 'DOKTER': ('rooms', 'Ruang Dokter')}
_PRESETS = [('weekday', 'Senin–Jumat'), ('six', 'Senin–Sabtu'),
            ('daily', 'Setiap hari'), ('weekend', 'Sabtu–Minggu'),
            ('single', 'Satu hari tertentu')]


class WeeklyRecurringController:
    def __init__(self, parent):
        self.p = parent

    async def run(self):
        while True:
            selected = await self.p.view.menu(Page(
                'JADWAL MINGGUAN BERULANG',
                cards=[('CARA KERJA', [
                    '1. Atur pola operasional sekali: hari, shift, fasilitas, jumlah petugas.',
                    '2. Pola dipakai lagi setiap minggu sampai diubah melalui alur resmi.',
                    '3. Periksa calon petugas dan terbitkan jadwal minggu depan.',
                    'Tanggal dan jam shift tidak perlu diketik setiap minggu.',
                    'Tidak ada penugasan yang dibuat otomatis saat login/refresh.',
                ])],
                choices=[
                    ('patterns', '01  Lihat Pola Operasional Mingguan'),
                    ('create', '02  Tambah Pola Mingguan'),
                    ('next', '03  Preview & Terbitkan Minggu Depan'),
                    ('four', '04  Preview & Terbitkan 4 Minggu'),
                    BACK,
                ], breadcrumb=_BREAD, compact=True, pinned=True,
            ))
            if selected in (None, 'back'):
                return
            if selected == 'patterns':
                await self.patterns()
            elif selected == 'create':
                await self.create()
            elif selected in ('next', 'four'):
                await self.preview_and_publish(1 if selected == 'next' else 4)

    async def patterns(self):
        try:
            begin, end, records = await asyncio.to_thread(
                recurring.list_weekly_patterns, self.p.session)
        except (AdminValidationError, OperationalDemandError) as exc:
            await self.p.message('GAGAL MEMBACA POLA', str(exc), error=True)
            return
        # Nama fasilitas berasal dari master data, bukan ditebak dari ID.
        labels = {}
        for role, (kind, _) in _ROLE_LOCATIONS.items():
            try:
                choices = await self.p.options(kind)
            except AdminValidationError:
                choices = []
            labels[role] = {v: label for v, label in choices if v is not None}
        try:
            shifts = {v: label for v, label in await self.p.options('shifts') if v is not None}
        except AdminValidationError:
            shifts = {}
        rows = [
            f'{_DAY_NAMES[r["weekday"]]} · {r["duty_type"]} · '
            f'{labels[r["duty_type"]].get(r["location_id"], "Lokasi #" + str(r["location_id"]))} · '
            f'{shifts.get(r["shift_id"], "Shift #" + str(r["shift_id"]))} · '
            f'{r["needed"]} petugas · mulai {r["valid_from"]}'
            for r in records
        ]
        page = 0
        while True:
            pages = max(1, (len(rows) + 6) // 7)
            part = rows[page * 7:(page + 1) * 7]
            action = await self.p.view.menu(Page(
                'POLA OPERASIONAL TERSIMPAN',
                cards=[('POLA BERULANG', [
                    f'Berlaku untuk preview {begin} s.d. {end} · {len(rows)} aturan · Halaman {page + 1}/{pages}',
                    *(part or ['Belum ada pola. Gunakan Tambah Pola Mingguan.']),
                ])],
                choices=[
                    *([('prev', 'Halaman sebelumnya')] if page else []),
                    *([('next', 'Halaman berikutnya')] if page + 1 < pages else []),
                    BACK,
                ], breadcrumb=_BREAD, compact=True,
            ))
            if action == 'next':
                page += 1
            elif action == 'prev':
                page -= 1
            else:
                return

    async def create(self):
        role_data = await self.p.view.form('PILIH JENIS KEBUTUHAN', [
            Field('role', 'Jenis petugas', 'LOKET',
                  [(r, r) for r in _ROLE_LOCATIONS]),
        ], notice='Pengaturan ini untuk KEBUTUHAN operasional, bukan memilih nama petugas.')
        if role_data is None:
            return
        role = role_data['role']
        if role not in _ROLE_LOCATIONS:
            await self.p.message('ROLE TIDAK VALID', 'Pilih LOKET, POLI, atau DOKTER.', error=True)
            return
        kind, label = _ROLE_LOCATIONS[role]
        try:
            shifts = await self.p.options('shifts')
            facilities = await self.p.options(kind)
        except AdminValidationError as exc:
            await self.p.message('MASTER BELUM SIAP', str(exc), error=True)
            return
        values = await self.p.view.form('TAMBAH POLA MINGGUAN', [
            Field('days', 'Hari berulang', 'weekday', _PRESETS),
            Field('shift', 'Shift pelayanan (jam ikut master)', None, shifts),
            Field('location', label + ' yang membutuhkan petugas', None, facilities),
            Field('needed', 'Jumlah petugas', 1,
                  [(1, '1 petugas'), (2, '2 petugas'), (3, '3 petugas')]
                  if role == 'POLI' else [(1, '1 petugas')]),
        ], notice='Berlaku mulai Senin minggu depan dan berulang tanpa tanggal akhir.')
        if values is None:
            return
        single_day = None
        if values['days'] == 'single':
            day_form = await self.p.view.form('PILIH HARI BERULANG', [
                Field('day', 'Hari dalam seminggu', 1,
                      [(day, _DAY_NAMES[day]) for day in range(1, 8)]),
            ])
            if day_form is None:
                return
            single_day = day_form['day']
        try:
            if values['shift'] is None or values['location'] is None:
                raise OperationalDemandError('Shift dan fasilitas harus dipilih.')
            days = recurring.weekdays_for(values['days'], single_day)
        except (OperationalDemandError, AdminValidationError) as exc:
            await self.p.message('INPUT BELUM VALID', str(exc), error=True)
            return
        confirm = await self.p.view.menu(Page(
            'KONFIRMASI POLA MINGGUAN',
            cards=[('AKAN BERULANG SETIAP MINGGU', [
                'Hari: ' + ', '.join(_DAY_NAMES[d] for d in days),
                f'Role: {role} · {dict(shifts).get(values["shift"], "Shift")}',
                f'{label}: {dict(facilities).get(values["location"], "Lokasi")}',
                f'Kebutuhan: {values["needed"]} petugas per hari/shift',
                'Mulai Senin minggu depan (tanggal server database).',
                'Pola tidak menugaskan orang sampai jadwal diterbitkan.',
            ])],
            choices=[BACK, ('confirm', 'Ya, simpan pola berulang')],
            breadcrumb=_BREAD, compact=True,
        ))
        if confirm != 'confirm':
            return
        try:
            ids = await asyncio.to_thread(recurring.create_weekly_group,
                self.p.session, role=role, shift_id=values['shift'],
                location_id=values['location'], needed=values['needed'],
                preset=values['days'], single_day=single_day)
        except (OperationalDemandError, AdminValidationError) as exc:
            await self.p.message('POLA TIDAK DISIMPAN', str(exc), error=True)
            return
        await self.p.message('POLA TERSIMPAN',
                             f'{len(ids)} hari operasional tersimpan. Pola berlaku berulang.',
                             success=True)

    async def preview_and_publish(self, weeks):
        try:
            plan = await asyncio.to_thread(recurring.preview, self.p.session, weeks)
        except (OperationalDemandError, AdminValidationError) as exc:
            await self.p.message('PREVIEW GAGAL', str(exc), error=True)
            return
        while True:
            state = ('Semua slot terpenuhi; tidak ada penugasan baru.'
                     if plan.complete and not plan.safe_to_save else
                     'Masih ada konflik/slot kosong. Tidak dapat disimpan.'
                     if not plan.safe_to_save else
                     'Periksa rincian. Penyimpanan hanya setelah konfirmasi ADMIN.')
            action = await self.p.view.menu(Page(
                'PREVIEW JADWAL BERULANG',
                cards=[
                    ('PERIODE TANPA ISI TANGGAL', [f'{plan.begin} s.d. {plan.end}', *plan.demand]),
                    ('CAKUPAN', [
                        f'{plan.covered}/{plan.total} kebutuhan terisi',
                        *[f'{role}: {got}/{need} · {added} usulan baru'
                          for role, need, got, added in plan.by_role],
                        f'{len(plan.sessions)} sesi Poli baru',
                    ]),
                    *([('MASALAH', [*(plan.issues + plan.missing)[:5],
                           *(['Lihat semua masalah pada rincian.']
                             if len(plan.issues + plan.missing) > 5 else [])])]
                      if plan.issues or plan.missing else []),
                ],
                choices=[('details', 'Lihat penugasan yang akan diterbitkan'),
                         *([('save', 'Konfirmasi terbitkan jadwal')] if plan.safe_to_save else []),
                         BACK],
                breadcrumb=_BREAD, compact=True, pinned=True,
                notice=state, error=bool(plan.missing or plan.issues),
            ))
            if action == 'details':
                await self.details(plan)
            elif action == 'save' and plan.safe_to_save:
                approval = await self.p.view.menu(Page(
                    'PERSETUJUAN PENERBITAN',
                    cards=[('JADWAL BARU', [
                        f'Periode: {plan.begin} – {plan.end}',
                        f'{len(plan.new)} penugasan dan {len(plan.sessions)} sesi akan disimpan.',
                        'Jadwal lama dan histori tidak ditimpa.',
                        'Jika data berubah, transaksi dibatalkan dan perlu preview ulang.',
                    ])], choices=[BACK, ('yes', 'Ya, terbitkan jadwal')],
                    breadcrumb=_BREAD, compact=True,
                ))
                if approval != 'yes':
                    continue
                try:
                    result = await asyncio.to_thread(recurring.generate, self.p.session, plan)
                except (OperationalDemandError, AdminValidationError) as exc:
                    await self.p.message('PENERBITAN DIBATALKAN', str(exc), error=True)
                    return
                await self.p.message('JADWAL TERSIMPAN',
                                     f'{result.assignments} penugasan dan '
                                     f'{result.sessions} sesi baru.', success=True)
                return
            else:
                return

    async def details(self, plan):
        rows = [f'{day} · {role} · {staff} · {shift} · {place} · {status}'
                for day, role, staff, shift, place, status in plan.display_rows]
        rows += ['MASALAH: ' + problem for problem in (*plan.issues, *plan.missing)]
        page = 0
        while True:
            pages = max(1, (len(rows) + 5) // 6)
            choices = [*([('prev', 'Halaman sebelumnya')] if page else []),
                       *([('next', 'Halaman berikutnya')] if page + 1 < pages else []), BACK]
            action = await self.p.view.menu(Page(
                'RINCIAN JADWAL BERULANG',
                cards=[('TERJADWAL / USULAN BARU', [
                    f'{len(rows)} baris · Halaman {page + 1}/{pages}',
                    *(rows[page * 6:(page + 1) * 6] or ['Tidak ada penugasan.']),
                ])], choices=choices, breadcrumb=_BREAD, compact=True,
            ))
            if action == 'prev':
                page -= 1
            elif action == 'next':
                page += 1
            else:
                return
