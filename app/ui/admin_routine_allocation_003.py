"""Goal-oriented scheduling navigation. New automatic paths are preview-only."""
from ..services.scheduling_rules import format_shift_clock
from datetime import date, timedelta
from .admin_workspace import Page, Field
from ..services import routine_allocation_service as auto
from ..services import scheduling_management_service as management
from ..services import routine_policy_service as policy
from ..utils.permissions import AccessDenied

BACK=('back','Kembali')
BREAD='Admin / Jadwal & Penugasan / Buat Jadwal Pelayanan'


def detail_lines(day, names):
    rows=list(day.notes)
    for s in day.shifts:
        rows.append(f'{s.shift.name} · {s.shift.start:%H:%M}–{format_shift_clock(s.shift.end, end=True)} WIB')
        if s.reason: rows.append(s.reason)
        for f in s.facilities:
            if f.user_id is not None:
                person=names.get(f.user_id,f'ID {f.user_id}')
                rows.append(f'{f.role} · {f.name} → {person} (usulan)')
            else: rows.append(f'{f.role} · {f.name} → Belum dialokasikan: {f.reason}')
    return rows or ['Tidak ada usulan shift pada hari ini. Bukan status libur global.']


class RoutineAllocationController:
    def __init__(self,parent): self.parent=parent; self.view=parent.view

    async def choose(self):
        try: await self.home()
        except AccessDenied as exc: await self.parent.parent.message('AKSES DITOLAK',str(exc),error=True)

    async def home(self):
        while True:
            data=await self.parent.call(policy.snapshot)
            current,upcoming=data['current'],data['upcoming']
            status=(f"Rutin berlaku sejak {current['effective_from']}" if current else 'Belum ada pengaturan rutin yang berlaku.')
            if upcoming: status+=f" Versi berikutnya: {upcoming['effective_from']}."
            action=await self.view.menu(Page('BUAT JADWAL PELAYANAN',cards=[('KAPAN PELAYANAN DILAKSANAKAN?',[status,'01–04: lihat rancangan otomatis, belum menyimpan penugasan.','Untuk menyimpan jadwal presentasi sekarang, gunakan jalur lama di bawah.'])],choices=[
                ('current','01  Sisa Minggu Ini'),('next','02  Minggu Depan'),('both','03  Minggu Ini & Minggu Depan'),('special','04  Tanggal Tertentu'),('manual','Buat jadwal tanggal tertentu (manual, bisa simpan)'),('routine','Atur hari & shift rutin'),BACK],breadcrumb=BREAD))
            if action in (None,'back'): return
            if action=='manual':
                from .admin_scheduling_wizard_001 import WizardController
                await WizardController(self.parent).choose();continue
            if action=='routine':
                from .admin_routine_policy_002b import RoutinePolicyController
                await RoutinePolicyController(self.parent).choose();continue
            if action not in ('current','next','both','special'): continue
            day=sid=None
            if action=='special':
                from .admin_scheduling_01d2 import _normal_shifts
                snap=await self.parent.call(management.snapshot)
                value=await self.view.form('PILIH TANGGAL PELAYANAN',[Field('day','Tanggal YYYY-MM-DD',str(snap['today']+timedelta(days=1)))],notice='Rancangan satu hari; tidak mengubah pola rutin.')
                if value is None: continue
                day=date.fromisoformat(value['day'].strip())
                shifts=_normal_shifts(snap)
                if not shifts:
                    await self.parent.parent.message('BELUM ADA SHIFT','Buat master shift melalui Pengaturan Jam Pelayanan.',error=True);continue
                sid=await self.view.menu(Page('PILIH SHIFT PELAYANAN',choices=shifts+[BACK],breadcrumb=BREAD))
                if sid in (None,'back'): continue
            plan,names=await self.parent.call(auto.preview,action,day,sid)
            await self.show(plan,names)

    async def show(self,plan,names):
        index=0
        while True:
            page=plan[index:index+4]
            options=[(d.day,f'{d.day} · {d.state}') for d in page]
            if index: options.append(('prev','Halaman sebelumnya'))
            if index+4<len(plan): options.append(('next','Halaman berikutnya'))
            action=await self.view.menu(Page('PERIKSA RANCANGAN JADWAL',cards=[('BELUM DISIMPAN',[
                f'{plan[0].day} s.d. {plan[-1].day}', 'Pilih tanggal untuk melihat usulan fasilitas dan petugas.', 'Jadwal lama tidak diubah; belum ada publikasi otomatis.'])],choices=options+[BACK],breadcrumb=BREAD))
            if action in (None,'back'): return
            if action=='prev': index-=4
            elif action=='next': index+=4
            else:
                d=next((d for d in page if d.day==action),None)
                if d: await self.parent.list_pages(f'RANCANGAN · {d.day}',detail_lines(d,names))
