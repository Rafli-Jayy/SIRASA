"""Paginasi tabel ADMIN generik; tidak bergantung pada fitur jadwal.

Dipakai untuk riwayat dan rincian penutupan harian (rollover).
"""
from .admin_workspace import Page

BACK = ('back', 'Kembali')


class AdminTablePages:
    def __init__(self, parent):
        self.p = parent

    async def paginated(self, title, rows, columns, summary=None, notes=None,
                        breadcrumb='Admin'):
        page = 0
        size = 6

        def make_page(start, stop, capacity):
            chunk = rows[start:stop]
            values = [dict(zip([c[0] for c in columns], item)) for item in chunk]
            total = max(1, (len(rows) + capacity - 1) // capacity)
            choices = [(i, 'Rincian') for i in range(len(chunk))]
            if start:
                choices.append(('prev', 'Halaman sebelumnya'))
            if stop < len(rows):
                choices.append(('next', 'Halaman berikutnya'))
            return Page(
                title,
                cards=[('DAFTAR DATA', [
                    f'{len(rows)} data · Halaman {start // capacity + 1}/{total}',
                    'Pilih baris untuk rincian.' if rows else 'Belum ada data.',
                    *(notes or []),
                ])],
                card_metrics={0: summary} if summary else {},
                choices=choices + [BACK],
                table_columns=columns,
                table_rows={i: (start + i + 1, item) for i, item in enumerate(values)},
                empty=not rows,
                breadcrumb=breadcrumb,
                compact=True,
            )

        while True:
            old_size = size
            if hasattr(self.p.view, 'table_capacity'):
                size = max(1, int(self.p.view.table_capacity(make_page, len(rows))))
            if size != old_size:
                page = page * old_size // size
            total = max(1, (len(rows) + size - 1) // size)
            page = max(0, min(page, total - 1))
            chunk = rows[page * size:(page + 1) * size]
            values = [dict(zip([c[0] for c in columns], item)) for item in chunk]
            show = getattr(self.p.view, 'table_menu', self.p.view.menu)
            action = await show(make_page(page * size, page * size + len(chunk), size))
            if action in (None, 'back'):
                return
            if action == 'prev':
                page = max(0, page - 1)
            elif action == 'next':
                page = min(total - 1, page + 1)
            elif type(action) is int and 0 <= action < len(values):
                await self.p.view.menu(Page(
                    'RINCIAN',
                    cards=[('INFORMASI', [
                        f'{label}: {values[action][key]}' for key, label, *_ in columns
                    ])],
                    card_kinds={0: 'info'},
                    choices=[BACK],
                    breadcrumb=breadcrumb,
                ))
