"""Approved master-shift navigation; CLI-VISUAL-002 table layout."""
from datetime import date
from .shift_clock import parse_form_clock
from ..services.scheduling_rules import ShiftWindow, validate_normal_shift, format_shift_clock
from .admin_schedule_layout import schedule_page as Page
from .admin_workspace import Field
from ..services import master_shift_service as master
from ..services import scheduling_management_service as management

BACK = ('back', 'Kembali')
BREAD = 'Admin / Jadwal & Penugasan / Master Shift'
COLUMNS = [('name','Nama shift',30,10,False), ('start','Mulai',8,5,False),
           ('end','Selesai',10,7,False), ('status','Status',13,8,False)]


def master_page(shifts, notice=''):
    shifts = sorted(shifts, key=lambda s: (s['start_time'], s['id']))
    rows = {s['id']: (i, dict(name=s['name'], start=f"{s['start_time']:%H:%M}",
        end=format_shift_clock(s['end_time'],end=True), status='Aktif' if s['is_active'] else 'Nonaktif'))
        for i, s in enumerate(shifts, 1)}
    metrics = [('Pilihan shift', len(shifts), 'class:number'),
               ('Aktif', sum(s['is_active'] for s in shifts), 'class:success')]
    return Page('MASTER SHIFT', cards=[('PILIHAN JAM', [])], card_metrics={0:metrics},
                table_columns=COLUMNS if rows else [], table_rows=rows,
                choices=[(s['id'], s['name']) for s in shifts]+[('add','Tambah shift'),BACK],
                breadcrumb=BREAD, summary=notice)


class MasterShiftController:
    def __init__(self, parent):
        self.parent, self.view = parent, parent.view

    async def choose(self):
        notice = ''
        while True:
            data = await self.parent.call(management.snapshot)
            action = await self.view.menu(master_page(data['shifts'], notice))
            notice = ''
            if action in (None, 'back'):
                return
            if action == 'add':
                notice = await self.form(None)
            else:
                await self.detail(action)

    async def detail(self, shift_id):
        notice = ''
        while True:
            data = await self.parent.call(master.detail, shift_id)
            s = data.shift
            lines = [f"Nama: {s['name']}", f"Mulai: {s['start_time']:%H:%M}",
                     f"Selesai: {format_shift_clock(s['end_time'],end=True)}",
                     'Status: '+('Aktif' if s['is_active'] else 'Nonaktif')]
            choices = []
            if data.editable and s['is_active']:
                choices.extend([('edit','Edit master shift'),('disable','Nonaktifkan shift')])
            elif not data.editable:
                lines.append('Sudah digunakan. Edit dan nonaktifkan menunggu dukungan versi agar jadwal lama tetap aman.')
            choices.extend([('usage','Lihat penggunaan shift'), BACK])
            action = await self.view.menu(Page('KELOLA MASTER SHIFT', cards=[('DETAIL SHIFT',lines)],
                card_kinds={0:'info'}, choices=choices, breadcrumb=BREAD, summary=notice))
            notice = ''
            if action in (None,'back'):
                return
            if action == 'usage':
                await self.view.menu(Page('PENGGUNAAN SHIFT', cards=[('JUMLAH REFERENSI',
                    [f'{label}: {count}' for label,count in data.usage])], card_kinds={0:'info'},
                    choices=[BACK], breadcrumb=BREAD))
            elif action == 'edit':
                notice = await self.form(s)
            elif action == 'disable':
                if await self.parent.confirm('NONAKTIFKAN SHIFT',[s['name'],'Tidak menghapus data. Hanya master tanpa penggunaan yang dapat dinonaktifkan.']):
                    await self.parent.call(master.change,s,s['name'],s['start_time'],s['end_time'],deactivate=True,confirmed=True)
                    notice = 'Master shift berhasil dinonaktifkan.'

    async def form(self, old):
        fields = [Field('name','Nama shift',old['name'] if old else ''),
                  Field('start','Jam mulai HH:MM',f"{old['start_time']:%H:%M}" if old else '07:00'),
                  Field('end','Jam selesai HH:MM',format_shift_clock(old['end_time'],end=True) if old else '12:00')]
        v = await self.view.form('EDIT MASTER SHIFT' if old else 'TAMBAH SHIFT',fields)
        if v is None:
            return ''
        start,end = parse_form_clock(v['start']),parse_form_clock(v['end'],end=True)
        validate_normal_shift(ShiftWindow(date(2000,1,1),start,end))
        if old:
            snapshot = await self.parent.call(management.snapshot)
            if isinstance(snapshot, dict) and 'shifts' in snapshot:
                master.validate_master_shift_gap(snapshot['shifts'], current_id=old['id'], start=start, end=end)
        lines = [v['name'], f'{start:%H:%M}–{format_shift_clock(end,end=True)} WIB',
                 'Rentang 00:00–24:00; jeda minimal 30 menit dari shift aktif lain.' if old else 'Rentang 00:00–24:00; shift tidak boleh melewati batas tanggal.',
                 'Tidak mengubah jadwal yang sudah tersimpan.']
        if old:
            lines.insert(0,f"Sebelumnya: {old['name']} · {old['start_time']:%H:%M}–{format_shift_clock(old['end_time'],end=True)}")
        if not await self.parent.confirm('KONFIRMASI SHIFT',lines):
            return ''
        if old:
            changed = await self.parent.call(master.change,old,v['name'],start,end,confirmed=True)
            return 'Master shift berhasil diperbarui.' if changed else 'Tidak ada perubahan.'
        await self.parent.call(management.create_shift,v['name'],start,end,confirmed=True)
        return 'Master shift berhasil dibuat.'
