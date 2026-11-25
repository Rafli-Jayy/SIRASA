"""Submenu Ketersediaan Petugas, mengikuti Page/Field workspace Admin V3.1."""
from __future__ import annotations

import asyncio
from datetime import timedelta

from .admin_workspace import Page, Field
from .admin_schedule import BACK, ScheduleController, today_wib
from ..services import staff_availability_store_02b as storage
from ..services import staff_availability_view_02c as listing
from ..services.staff_availability_rules_02a import AvailabilityRuleError

BREAD = 'Admin / Jadwal & Penugasan / Ketersediaan Petugas'


class StaffAvailabilityController:
    def __init__(self, parent):
        self.p = parent

    async def run(self):
        while True:
            choice = await self.p.view.menu(Page(
                'KETERSEDIAAN PETUGAS',
                cards=[('PENGECUALIAN PENJADWALAN', [
                    'Tanpa pengecualian: TERSEDIA untuk perencanaan.',
                    'Tidak Tersedia bukan status Check-in atau izin medis.',
                    'Jadwal terbit tidak dibatalkan otomatis.',
                ])],
                choices=[('list', 'Lihat Ketersediaan & Perlu Pengganti'),
                         ('create', 'Catat Tidak Tersedia'),
                         ('revoke', 'Cabut Catatan yang Belum Dimulai'), BACK],
                breadcrumb=BREAD, compact=True,
            ))
            if choice in (None, 'back'):
                return
            if choice == 'list':
                await self.show_list()
            elif choice == 'create':
                await self.create()
            elif choice == 'revoke':
                await self.revoke()

    async def _period_form(self, title):
        start = today_wib()
        values = await self.p.view.form(title, [
            Field('first', 'Tanggal awal (YYYY-MM-DD)', start.isoformat()),
            Field('last', 'Tanggal akhir (YYYY-MM-DD)',
                  (start + timedelta(days=6)).isoformat()),
        ])
        if values is None:
            return None
        try:
            return await asyncio.to_thread(
                listing.list_active, self.p.session, values['first'], values['last'])
        except AvailabilityRuleError as exc:
            await self.p.message('RENTANG TIDAK VALID', str(exc), error=True)
            return None

    async def show_list(self):
        result = await self._period_form('LIHAT KETERSEDIAAN PETUGAS')
        if result is None:
            return
        rows = [
            (str(r['id']), r['staff_name'], r['role'],
             r['starts_at'].strftime('%d/%m %H:%M'),
             r['ends_at'].strftime('%d/%m %H:%M'))
            for r in result.rows
        ]
        await ScheduleController(self.p).paginated(
            'DAFTAR TIDAK TERSEDIA', rows,
            [('id', 'ID', 6, 4, True),
             ('staff', 'Petugas', 24, 12, False),
             ('role', 'Role', 10, 7, True),
             ('start', 'Mulai (WIB)', 15, 10, False),
             ('end', 'Selesai (WIB)', 15, 10, False)],
            notes=[
                f'Periode: {result.first} – {result.last}',
                f'{len(result.rows)} catatan aktif, bukan data kehadiran.',
                f'{len(result.assignment_ids_needing_review)} penugasan PERLU PENGGANTI.',
                ('ID penugasan terdampak: ' + ', '.join(map(str, result.assignment_ids_needing_review[:8]))
                 if result.assignment_ids_needing_review else 'Tidak ada penugasan terdampak.'),
                'Penggantian dilakukan dari Kelola & Perbaiki Jadwal.',
            ], breadcrumb=BREAD,
        )

    async def create(self):
        users = await self.p.call('list_data', 'users')
        options = [(None, 'Pilih petugas ...')] + [
            (r['id'], f"{r['full_name']} · {r['role']}") for r in users
            if r.get('is_active') and r.get('role') in ('LOKET', 'POLI', 'DOKTER')
        ]
        if len(options) == 1:
            await self.p.message('BELUM ADA PETUGAS', 'Tidak ada petugas aktif.', error=True)
            return
        tomorrow = today_wib() + timedelta(days=1)
        values = await self.p.view.form('CATAT TIDAK TERSEDIA', [
            Field('staff', 'Petugas', None, options),
            Field('start', 'Mulai (YYYY-MM-DDTHH:MM WIB)', f'{tomorrow}T07:00'),
            Field('end', 'Selesai (YYYY-MM-DDTHH:MM WIB)', f'{tomorrow}T12:00'),
        ], notice='Maksimal 31 hari. Alasan medis tidak diminta.')
        if values is None:
            return
        staff_id = values['staff']
        if staff_id is None:
            await self.p.message('DATA TIDAK LENGKAP', 'Pilih petugas.', error=True)
            return
        name = next((label for key, label in options if key == staff_id), 'Petugas')
        action = await self.p.view.menu(Page(
            'KONFIRMASI TIDAK TERSEDIA',
            cards=[('PERIKSA PENGECUALIAN', [
                name, f"Mulai: {values['start']} WIB", f"Selesai: {values['end']} WIB",
                'Jadwal yang sudah terbit tidak dihapus otomatis.',
            ])],
            choices=[BACK, ('yes', 'Ya, catat Tidak Tersedia')],
            breadcrumb=BREAD, compact=True,
        ))
        if action != 'yes':
            return
        try:
            saved = await asyncio.to_thread(
                storage.register_unavailability, self.p.session, staff_id,
                values['start'], values['end'])
        except AvailabilityRuleError as exc:
            await self.p.message('GAGAL MENCATAT', str(exc), error=True)
            return
        await self.p.message('TIDAK TERSEDIA TERCATAT',
            f'ID catatan: {saved.record_id}. '
            f'{len(saved.assignments_needing_review)} penugasan perlu ditinjau.', success=True)

    async def revoke(self):
        result = await self._period_form('PILIH PERIODE CATATAN UNTUK DICABUT')
        if result is None:
            return
        if not result.rows:
            await self.p.message('TIDAK ADA CATATAN',
                                 'Tidak ada catatan aktif pada periode tersebut.')
            return
        choices = [
            (r['id'], f"#{r['id']} · {r['staff_name']} · {r['starts_at']:%d/%m %H:%M}")
            for r in result.rows
        ]
        choice = await self.p.view.menu(Page(
            'PILIH CATATAN',
            choices=choices + [BACK], breadcrumb=BREAD, compact=True,
            notice='Hanya catatan yang BELUM dimulai dapat dicabut.',
        ))
        if choice in (None, 'back'):
            return
        row = next((r for r in result.rows if r['id'] == choice), None)
        if row is None:
            return
        decision = await self.p.view.menu(Page(
            'KONFIRMASI PENCABUTAN',
            cards=[('CABUT CATATAN', [
                f"#{row['id']} · {row['staff_name']}",
                f"{row['starts_at']} sampai {row['ends_at']} WIB",
                'Riwayat tetap disimpan; jadwal tidak diubah.',
            ])],
            choices=[BACK, ('yes', 'Ya, cabut catatan')],
            breadcrumb=BREAD, compact=True,
        ))
        if decision != 'yes':
            return
        try:
            await asyncio.to_thread(storage.revoke_unavailability,
                                    self.p.session, choice)
        except AvailabilityRuleError as exc:
            await self.p.message('PENCABUTAN DITOLAK', str(exc), error=True)
            return
        await self.p.message('CATATAN DICABUT',
                             f'ID #{choice} berhasil dicabut. Riwayat tetap ada.', success=True)
