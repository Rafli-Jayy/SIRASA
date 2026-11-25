"""UI Admin penutupan tanggal lama; preview tidak melakukan mutasi."""
from .admin_workspace import Page, Field
from .admin_table_pages import AdminTablePages
from ..services.rollover_service import classify
from ..services.admin_service import AdminValidationError

BACK = ('back', 'Kembali')
BREAD = 'Admin / Penutupan Harian'


def plan_page(plan):
    choices = [('detail', 'Tinjau rincian tiket')]
    if plan.safe or plan.pending:
        choices.append(('close', 'Tutup antrean lama yang aman'))
    if plan.registrations:
        choices.append(('registration', 'Tinjau & tutup satu pendaftaran'))
    return Page(
        'PREVIEW PENUTUPAN HARIAN',
        cards=[('TANGGAL ' + str(plan.day), [
            f'Aman ditutup: {len(plan.safe)} tiket',
            f'Pendaftaran perlu konfirmasi: {len(plan.registrations)}',
            f'Kasus terlindungi: {len(plan.protected)}',
            f'TTS menunggu: {len(plan.pending)} · Diproses: {len(plan.audio)-len(plan.pending)}',
            'Pemeriksaan/pengalihan dan TTS sedang diproses tidak diubah.',
        ])],
        choices=choices + [BACK], breadcrumb=BREAD, compact=True, pinned=True,
    )


class RolloverController:
    def __init__(self, parent):
        self.p = parent

    async def choose(self):
        while True:
            dates = await self.p.call('rollover_dates')
            page = Page(
                'PENUTUPAN HARIAN',
                cards=[('PELAYANAN TANGGAL LAMA', [
                    f'{len(dates)} tanggal memerlukan tinjauan.',
                    'Tidak ada reset data. Pilih tanggal sebelum hari ini (WIB).',
                    'Pemeriksaan/pengalihan aktif memerlukan penanganan terpisah.',
                ])],
                choices=[('date', 'Tinjau tanggal'),
                         ('history', 'Riwayat penutupan'), BACK], breadcrumb=BREAD,
            )
            action = await self.p.view.menu(page)
            if action in (None, 'back'):
                return
            if action == 'history':
                rows = await self.p.call('rollover_history')
                await AdminTablePages(self.p).paginated(
                    'RIWAYAT PENUTUPAN (100 TERAKHIR)',
                    [(str(r['created_at']), r['actor'], r['reason']) for r in rows],
                    [('at', 'Waktu', 24, 16, False),
                     ('actor', 'Admin', 22, 10, True),
                     ('reason', 'Keterangan', 54, 20, False)],
                    breadcrumb=BREAD,
                )
            if action == 'date':
                if not dates:
                    await self.p.message('PENUTUPAN HARIAN',
                                         'Tidak ada tanggal lama yang perlu ditinjau.')
                    continue
                v = await self.p.view.form(
                    'PILIH TANGGAL',
                    [Field('day', 'Tanggal (YYYY-MM-DD)', str(dates[0]))],
                    notice='Tanggal terlama terdeteksi: ' + str(dates[0]),
                )
                if v is not None:
                    await self.inspect(v['day'])

    async def inspect(self, day):
        while True:
            plan = await self.p.call('rollover_preview', day)
            action = await self.p.view.menu(plan_page(plan))
            if action in (None, 'back'):
                return
            if action == 'detail':
                await AdminTablePages(self.p).paginated(
                    'RINCIAN TANGGAL ' + str(plan.day),
                    [(f'{r["daily_number"]:03d}',
                      r['counter_name'] or r['room_name'] or '—',
                      r['poli_status'] or r['loket_status'] or '—',
                      r['visit_status'] or r['service_result'] or '—',
                      classify(r)) for r in plan.rows],
                    [('num', 'Nomor', 6, 5, False),
                     ('loc', 'Lokasi', 19, 8, True),
                     ('queue', 'Antrean', 16, 10, True),
                     ('visit', 'Pelayanan', 22, 12, True),
                     ('action', 'Tindakan', 22, 12, False)],
                    breadcrumb=BREAD,
                )
            elif action == 'close':
                yes = await self.p.view.menu(Page(
                    'KONFIRMASI PENUTUPAN',
                    cards=[('BATALKAN TIKET LAMA', [
                        str(plan.day),
                        f'{len(plan.safe)} tiket dan {len(plan.pending)} event TTS menunggu.',
                        'Status diubah, histori tidak dihapus. Tidak menyentuh hari ini.',
                    ])], choices=[BACK, ('yes', 'Ya, tutup antrean lama')], breadcrumb=BREAD,
                ))
                if yes == 'yes':
                    n, a = await self.p.call('rollover_close', plan)
                    await self.p.message('PENUTUPAN HARIAN',
                                         f'{n} tiket dibatalkan, {a} event suara dilewati.',
                                         success=True)
            elif action == 'registration':
                v = await self.p.view.form(
                    'TINJAU PENDAFTARAN LAMA',
                    [Field('number', 'Nomor tiket lama (contoh 001)',
                           f'{plan.registrations[0]["daily_number"]:03d}')],
                    notice='Pastikan pasien tidak sedang dilayani; cek rincian terlebih dahulu.',
                )
                if v is None:
                    continue
                try:
                    number = int(v['number'])
                except ValueError:
                    raise AdminValidationError('Nomor tiket tidak valid.')
                row = next((r for r in plan.registrations
                            if r['daily_number'] == number), None)
                if row is None:
                    raise AdminValidationError('Nomor bukan pendaftaran lama yang dapat ditutup.')
                yes = await self.p.view.menu(Page(
                    'KONFIRMASI PENDAFTARAN',
                    cards=[('VERIFIKASI ADMIN', [
                        f'{plan.day} · nomor {number:03d} · {row["counter_name"] or "Loket"}',
                        'Saya memastikan pendaftaran sudah tidak berlangsung.',
                        'Pendaftaran DIBATALKAN, tiket GAGAL_DAFTAR. Tidak membuat kunjungan.',
                    ])],
                    choices=[BACK, ('yes', 'Ya, batalkan pendaftaran ini')],
                    breadcrumb=BREAD,
                ))
                if yes == 'yes':
                    await self.p.call('rollover_close', plan, number)
                    await self.p.message('PENUTUPAN PENDAFTARAN',
                                         'Pendaftaran lama ditutup dan klaim dilepas.',
                                         success=True)
