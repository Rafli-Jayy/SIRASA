"""UI-JADWAL-003: navigasi jadwal Admin yang ringkas.

Murni UI: mengambil penugasan tersimpan lewat admin_service.list_data('daily').
Tidak mengubah generator, query SQL, schema, atau alur role lain.
"""
from __future__ import annotations

from datetime import date, timedelta

from .admin_workspace import Page, Field
from .admin_auto_schedule import AutoScheduleController
from .admin_schedule import BACK, BREAD, ScheduleController, today_wib


ROLES = ('Semua', 'LOKET', 'POLI', 'DOKTER')
COLUMNS = [
    ('date', 'Tanggal', 12, 10, False),
    ('role', 'Role', 9, 7, True),
    ('staff', 'Petugas', 22, 12, False),
    ('shift', 'Shift', 17, 9, True),
    ('location', 'Lokasi', 20, 10, True),
    ('status', 'Status', 13, 10, True),
]


def _as_date(value):
    """Tanggal dari psycopg adalah date; terima string untuk pengujian."""
    return value if isinstance(value, date) else date.fromisoformat(str(value))


def _visible_records(records, start, role='Semua', include_history=False):
    """Hanya penugasan tersimpan dalam tujuh hari yang dipilih (tanpa SQL)."""
    finish = start + timedelta(days=6)
    result = [
        record for record in records
        if start <= _as_date(record['work_date']) <= finish
        and (role == 'Semua' or record['duty_type'] == role)
        and (include_history or record['status'] == 'TERJADWAL')
    ]
    return sorted(result, key=lambda r: (
        _as_date(r['work_date']), r['duty_type'], r['shift'], r['staff_name'], r['id']))


def _overview(records, today):
    """Ringkasan penugasan harian: jangan pakai preview generator mingguan."""
    today_rows = [r for r in records
                  if _as_date(r['work_date']) == today and r['status'] == 'TERJADWAL']
    tomorrow_rows = [r for r in records
                     if _as_date(r['work_date']) == today + timedelta(days=1)
                     and r['status'] == 'TERJADWAL']

    def summary(rows):
        return ' · '.join(f'{role} {sum(r["duty_type"] == role for r in rows)}'
                          for role in ('LOKET', 'POLI', 'DOKTER'))

    return [
        ('JADWAL YANG SUDAH TERSIMPAN', [
            f'Hari ini ({today:%d/%m/%Y}): {summary(today_rows)}',
            f'Besok ({today + timedelta(days=1):%d/%m/%Y}): {summary(tomorrow_rows)}',
            'Hanya penugasan TERJADWAL. Bukan data check-in/kehadiran.',
        ]),
        ('ALUR SINGKAT', [
            'Buat Otomatis → Preview → Setujui dan Simpan.',
            'Lihat Jadwal untuk memastikan tanggal, petugas, dan shift.',
            'Perbaiki Jadwal jika perlu perubahan; pengaturan lanjutan terpisah.',
        ]),
    ]


class ScheduleHubController:
    def __init__(self, parent):
        self.p = parent

    async def run(self):
        while True:
            # Setiap kembali ke halaman utama jadwal, baca ulang dari service.
            records = await self.p.call('list_data', 'daily')
            selected = await self.p.view.menu(Page(
                'JADWAL & PENUGASAN',
                cards=_overview(records, today_wib()),
                choices=[
                    ('auto', '01  Buat Jadwal Otomatis'),
                    ('list', '02  Lihat Jadwal Petugas'),
                    ('manage', '03  Kelola & Perbaiki Jadwal'),
                    ('settings', '04  Pengaturan Jadwal'),
                    BACK,
                ],
                breadcrumb=BREAD,
                compact=True,
                pinned=True,
            ))
            if selected in (None, 'back'):
                return
            if selected == 'auto':
                await AutoScheduleController(self.p).run()
            elif selected == 'list':
                await self.list_saved()
            elif selected == 'manage':
                try:
                    from .admin_schedule_manage import ScheduleManageController
                except ModuleNotFoundError as exc:
                    if exc.name != __package__ + '.admin_schedule_manage':
                        raise
                    await self.p.message(
                        'PATCH 002 BELUM TERPASANG',
                        'Menu perbaikan memerlukan AUTO-SCHEDULE-002. '
                        'Pasang patch sebelumnya tanpa mengubah database.', error=True)
                else:
                    await ScheduleManageController(self.p).run()
            elif selected == 'settings':
                await self.settings()

    async def settings(self):
        """Fitur jadwal lama dipindah ke submenu, tidak dihapus."""
        while True:
            action = await self.p.view.menu(Page(
                'PENGATURAN JADWAL',
                cards=[('LANJUTAN', [
                    'Gunakan menu ini jika perlu membuat penugasan manual atau pola mingguan.',
                    'Generator otomatis baru tidak membutuhkan pola mingguan.',
                ])],
                choices=[
                    ('shifts', '01  Kelola Shift'),
                    ('weekly', '02  Jadwal Mingguan (manual)'),
                    ('daily', '03  Penugasan Harian (manual)'),
                    ('generate', '04  Generate dari Jadwal Mingguan (lama)'),
                    ('sessions', '05  Sesi Pelayanan Poli'),
                    BACK,
                ],
                breadcrumb=BREAD,
                compact=True,
            ))
            if action in (None, 'back'):
                return
            if action in ('shifts', 'weekly', 'daily'):
                await self.p.manage(action)
            elif action == 'generate':
                await ScheduleController(self.p).generate()
            elif action == 'sessions':
                await ScheduleController(self.p).sessions()

    async def list_saved(self):
        """Lihat data tersimpan untuk tujuh hari, tanpa membuat jadwal baru."""
        start = today_wib()
        role = 'Semua'
        include_history = False
        page = 0
        records = await self.p.call('list_data', 'daily')
        while True:
            visible = _visible_records(records, start, role, include_history)
            per_page = 6
            pages = max(1, (len(visible) + per_page - 1) // per_page)
            page = min(page, pages - 1)
            chunk = visible[page * per_page:(page + 1) * per_page]
            table_rows = {
                index: (page * per_page + index + 1, {
                    'date': str(rec['work_date']),
                    'role': rec['duty_type'],
                    'staff': rec['staff_name'],
                    'shift': rec['shift'],
                    'location': rec['location_name'] or '—',
                    'status': rec['status'],
                }) for index, rec in enumerate(chunk)
            }
            choices = [(i, 'Lihat rincian') for i in range(len(chunk))]
            if page > 0:
                choices.append(('prev', 'Halaman sebelumnya'))
            if page + 1 < pages:
                choices.append(('next', 'Halaman berikutnya'))
            choices.extend([
                ('date', 'Ganti tanggal awal'),
                ('role', 'Filter role'),
                ('status', 'Lihat semua status' if not include_history
                 else 'Hanya penugasan aktif'),
                ('refresh', 'Muat ulang data'),
                BACK,
            ])
            show = getattr(self.p.view, 'table_menu', self.p.view.menu)
            action = await show(Page(
                'JADWAL PETUGAS TERSIMPAN',
                cards=[('PERIODE & FILTER', [
                    f'{start:%d/%m/%Y} – {start + timedelta(days=6):%d/%m/%Y}',
                    f'Role: {role} · Status: {"Semua" if include_history else "TERJADWAL"}',
                    f'{len(visible)} penugasan ditemukan · Halaman {page + 1}/{pages}',
                    'Daftar ini berasal dari penugasan harian yang tersimpan, bukan preview.',
                    'Jadwal besok belum bisa check-in hari ini.',
                    *(['Belum ada penugasan cocok. Coba filter lain atau Buat Jadwal Otomatis.']
                      if not visible else []),
                ])],
                choices=choices,
                table_columns=COLUMNS,
                table_rows=table_rows,
                empty=not visible,
                breadcrumb=BREAD,
                compact=True,
                pinned=True,
            ))
            if action in (None, 'back'):
                return
            if action == 'prev':
                page -= 1
            elif action == 'next':
                page += 1
            elif action == 'date':
                result = await self.p.view.form('PILIH AWAL PERIODE', [
                    Field('begin', 'Tanggal awal (YYYY-MM-DD)', start.isoformat()),
                ])
                if result is not None:
                    try:
                        start = date.fromisoformat(str(result['begin']))
                    except ValueError:
                        await self.p.message('TANGGAL TIDAK VALID',
                                             'Gunakan format YYYY-MM-DD, misalnya 2026-11-24.',
                                             error=True)
                    else:
                        page = 0
            elif action == 'role':
                result = await self.p.view.form('FILTER ROLE', [
                    Field('role', 'Jenis petugas', role, [(r, r) for r in ROLES]),
                ])
                if result is not None:
                    role = result['role']
                    page = 0
            elif action == 'status':
                include_history = not include_history
                page = 0
            elif action == 'refresh':
                records = await self.p.call('list_data', 'daily')
                page = 0
            elif type(action) is int and 0 <= action < len(chunk):
                rec = chunk[action]
                await self.p.view.menu(Page(
                    'RINCIAN JADWAL PETUGAS',
                    cards=[('PENUGASAN TERSIMPAN', [
                        'Tanggal: ' + str(rec['work_date']),
                        'Petugas: ' + rec['staff_name'],
                        'Username: ' + rec['username'],
                        'Role: ' + rec['duty_type'],
                        'Shift: ' + rec['shift'],
                        'Lokasi: ' + (rec['location_name'] or '—'),
                        'Status: ' + rec['status'],
                    ])],
                    choices=[BACK],
                    breadcrumb=BREAD,
                    compact=True,
                ))
