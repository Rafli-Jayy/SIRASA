"""Routine settings on the existing Admin workspace. No writes on render."""
from ..services.scheduling_rules import format_shift_clock
from datetime import date, timedelta
from .admin_workspace import Field
from .admin_schedule_layout import schedule_page as Page
from ..services import routine_policy_service as policy
from ..services.routine_schedule_service import DAYS, build_routine
from ..utils.permissions import AccessDenied

BACK = ('back', 'Kembali')
BREAD = 'Admin / Pengaturan Jam Pelayanan / Pelayanan Rutin'


def shift_label(row):
    return f"{row['name']} · {row['start_time']:%H:%M}–{format_shift_clock(row['end_time'], end=True)}"


def day_lines(rows):
    return [f'{name}: ' + (', '.join(f'{r.name} {r.start:%H:%M}–{format_shift_clock(r.end, end=True)}' for r in rows if r.weekday == i)
                           or 'Tidak ada shift rutin') for i, name in enumerate(DAYS, 1)]


class RoutinePolicyController:
    def __init__(self, parent):
        self.parent = parent
        self.view = parent.view

    async def message(self, title, text, **kwargs):
        await self.parent.parent.message(title, text, **kwargs)

    async def choose(self):
        try:
            await self.home()
        except AccessDenied as exc:
            await self.message('AKSES DITOLAK', str(exc), error=True)

    async def home(self):
        while True:
            data = await self.parent.call(policy.snapshot)
            current, upcoming = data['current'], data['upcoming']
            lines = [f"Berlaku sejak {current['effective_from']}" if current else 'Belum ada pengaturan yang berlaku.',
                     f"Versi berikutnya mulai {upcoming['effective_from']}" if upcoming else 'Belum ada versi mendatang.',
                     'Pengaturan opsional untuk pembuatan jadwal berikutnya.']
            choices = [('add', 'Atur hari dan shift pelayanan')]
            if current: choices.append(('current', 'Lihat pengaturan yang berlaku'))
            if data['versions']: choices.append(('history', 'Riwayat & versi mendatang'))
            action = await self.view.menu(Page('PELAYANAN RUTIN', cards=[('STATUS KONFIGURASI', lines)],
                                               choices=choices+[BACK], breadcrumb=BREAD))
            if action in (None, 'back'): return
            if action == 'add': await self.edit(data)
            elif action == 'current': await self.show_version(current['id'])
            elif action == 'history': await self.history(data)

    async def show_version(self, policy_id):
        version, rows = await self.parent.call(policy.detail, policy_id)
        await self.parent.list_pages(f"VERSI #{policy_id} · {version['effective_from']}", day_lines(rows))

    async def history(self, data):
        index = 0
        versions = data['versions']
        while True:
            choices = [(v['id'], f"#{v['id']} · Mulai {v['effective_from']}") for v in versions[index:index+4]]
            if index: choices.append(('prev', 'Halaman sebelumnya'))
            if index+4 < len(versions): choices.append(('next', 'Halaman berikutnya'))
            action = await self.view.menu(Page('RIWAYAT PENGATURAN', choices=choices+[BACK], breadcrumb=BREAD))
            if action in (None, 'back'): return
            if action == 'prev': index -= 4
            elif action == 'next': index += 4
            else: await self.show_version(action)

    async def select_shifts(self, masters, initial, title):
        chosen = set(initial)
        index = 0
        while True:
            choices = [(r['id'], f"[{'x' if r['id'] in chosen else ' '}] {shift_label(r)}") for r in masters[index:index+4]]
            if index: choices.append(('prev', 'Halaman sebelumnya'))
            if index+4 < len(masters): choices.append(('next', 'Halaman berikutnya'))
            action = await self.view.menu(Page(title, cards=[('PILIH JAM', [f'{len(chosen)} shift dipilih. Enter untuk centang/hapus.', 'Tanpa pilihan berarti tidak ada shift rutin.'])],
                choices=choices+[('done', 'Gunakan pilihan ini'),BACK], breadcrumb=BREAD))
            if action in (None, 'back'): return None
            if action == 'prev': index -= 4
            elif action == 'next': index += 4
            elif action == 'done':
                if chosen:
                    try: build_routine({1: chosen}, masters)
                    except ValueError as exc:
                        await self.message('JAM TIDAK VALID', str(exc), error=True)
                        continue
                return chosen
            else:
                if action in chosen: chosen.remove(action)
                else: chosen.add(action)

    async def prepare(self, data, *, batch=(), previous=None, breadcrumb=BREAD, embedded=False):
        from .admin_weekly_grid import weekly_grid
        usable=data['masters']
        usable_ids={r['id'] for r in usable}
        # Preserve the usable order; show excluded masters afterwards, read-only.
        masters=(*usable, *(r for r in data.get('all_masters', usable)
                            if r['id'] not in usable_ids))
        if not masters:
            await self.message('MASTER SHIFT','Belum ada pilihan jam shift aktif.',error=True)
            return None
        earliest=data['today']+timedelta(days=1)
        selection={i:set() for i in range(1,8)}
        rows=()
        if data['versions']:
            latest=data['versions'][0]
            earliest=max(earliest,latest['effective_from']+timedelta(days=1))
            if previous is None:
                _,rows=await self.parent.call(policy.detail,latest['id'])
        if previous is not None:rows=previous.rows
        for row in rows:selection[row.weekday].add(row.shift_id)
        unavailable=set().union(*selection.values())-{r['id'] for r in masters}
        if unavailable:
            await self.message('PENGATURAN MINGGUAN','Pengaturan lama merujuk master yang tidak ditemukan. Periksa data master sebelum mengedit.',error=True)
            return None
        effective=max(earliest,previous.effective_from) if previous else earliest
        notice=''
        while True:
            value=await weekly_grid(self.view,masters=masters,selection=selection,
                batch=batch or set().union(*selection.values()),effective=effective,earliest=earliest,
                breadcrumb=breadcrumb,notice=notice,
                submit_label='Gunakan pengaturan mingguan' if embedded else 'Periksa & simpan pengaturan')
            if value is None:return None
            effective,selection=value
            try:return await self.parent.call(policy.preview,effective,selection)
            except ValueError as exc:notice=str(exc)

    async def edit(self, data):
        plan=await self.prepare(data)
        if plan is None:return
        if await self.parent.confirm('SIMPAN PELAYANAN RUTIN', [f'Mulai berlaku {plan.effective_from}',
                *day_lines(plan.rows),'Hanya menyimpan konfigurasi. Tidak mengubah jadwal tersimpan.']):
            pid=await self.parent.call(policy.save,plan,confirmed=True)
            await self.message('PENGATURAN TERSIMPAN',f'Versi #{pid} berhasil disimpan.',success=True)
