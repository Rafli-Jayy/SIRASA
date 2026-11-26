"""Guided single-day scheduling using the existing workspace components."""
from datetime import date, timedelta
from .admin_workspace import Page, Field
from ..services import scheduling_management_service as management
from ..services import scheduling_wizard_service as wizard

BACK=('back','Kembali')
BREAD='Admin / Jadwal & Penugasan / Buat Jadwal'


class WizardController:
    def __init__(self, parent):
        self.parent=parent
        self.view=parent.view

    async def choose(self):
        data=await self.parent.call(management.snapshot)
        dates=await self.view.form('1/4 · PILIH TANGGAL',[Field('day','Tanggal pelayanan YYYY-MM-DD',str(data['today']+timedelta(days=1)))],notice='Pilih satu tanggal mendatang. Esc untuk batal tanpa menyimpan.')
        if dates is None: return
        day=date.fromisoformat(dates['day'].strip())
        if day<=data['today']:
            raise wizard.WizardError('Pilih tanggal mendatang.')
        from .admin_scheduling_01d2 import _normal_shifts
        shifts=_normal_shifts(data)
        if not shifts:
            raise wizard.WizardError('Belum ada master shift normal. Buka Pengaturan penjadwalan.')
        sid=await self.view.menu(Page('2/4 · PILIH SHIFT',cards=[('TANGGAL PELAYANAN',[str(day),'Pilih satu shift untuk seluruh fasilitas.'])],choices=shifts+[BACK],breadcrumb=BREAD))
        if sid in (None,'back'): return
        configured=await self.parent.call(wizard.configured_slots,day,sid)
        fixed={(s.duty_type,s.location_id):s for s in configured}
        selected={key:(wizard.Facility(s.duty_type,s.location_id,s.needed),s.location_name)
                  for key,s in fixed.items() if s.needed>0}
        while True:
            counts={role:sum(f.role==role for f,_ in selected.values()) for role in ('LOKET','POLI','DOKTER')}
            action=await self.view.menu(Page('3/4 · PILIH FASILITAS',cards=[('RINGKASAN',[f'{day} · {dict(shifts)[sid]}',f'{len(selected)} fasilitas dipilih · {sum(s.needed>0 for s in configured)} kebutuhan lama dipakai ulang.','Pilih fasilitas tambahan; pola lama tidak dihapus.'])],choices=[('LOKET',f"Loket ({counts['LOKET']} dipilih)"),('POLI',f"Poli ({counts['POLI']} dipilih)"),('DOKTER',f"Ruang Dokter ({counts['DOKTER']} dipilih)"),('preview','Buat preview jadwal'),BACK],breadcrumb=BREAD))
            if action in (None,'back'): return
            if action=='preview':
                if not selected:
                    await self.parent.parent.message('PILIH FASILITAS','Pilih minimal satu fasilitas.',error=True);continue
                try:
                    plan=await self.parent.call(wizard.preview,day,sid,tuple(f for f,_ in selected.values()))
                except ValueError as exc:
                    await self.parent.parent.message('PREVIEW DITOLAK',str(exc),error=True)
                    continue
                rows=[f'{p.slot.day} · {p.slot.shift_name} · {p.slot.duty_type} · {p.slot.location_name} · {p.state} | Terjadwal {list(p.existing_ids)} / Usulan {list(p.proposed_ids)}'+(' · '+'; '.join(p.reasons) if p.reasons else '') for p in plan.plan.slots]
                if not await self.parent.list_pages('4/4 · PREVIEW JADWAL',rows,review=True,review_label='Lihat masalah' if plan.blockers else 'Lanjut konfirmasi'): continue
                if plan.blockers:
                    await self.parent.list_pages('JADWAL BELUM DAPAT DISIMPAN',list(plan.blockers));continue
                count=sum(len(p.proposed_ids) for p in plan.plan.slots)
                if await self.parent.confirm('SIMPAN JADWAL',[f'{day} · {dict(shifts)[sid]}',f'{len(plan.new_patterns)} kebutuhan baru · {count} penugasan baru','Seluruh penugasan pada preview diproses sekaligus.','Belum publikasi periode resmi; tidak membuka sesi Poli.']):
                    result=await self.parent.call(wizard.publish,plan,confirmed=True)
                    await self.parent.parent.message('JADWAL TERSIMPAN',f'{len(result.assignment_ids)} penugasan baru berhasil disimpan.',success=True)
                    return
                continue
            await self.facilities(data,action,selected,fixed)

    async def facilities(self,data,role,selected,fixed):
        locations=[(l['id'],l['name']) for l in data['locations'] if l['duty_type']==role and l['is_active']]
        index=0
        while True:
            choices=[]
            for loc,name in locations[index:index+4]:
                key=(role,loc)
                if key in fixed:
                    n=fixed[key].needed
                    label=f'[Tetap] {name} · {n} petugas' if n else f'[Ditutup] {name}'
                elif key in selected:
                    label=f'[x] {name} · {selected[key][0].needed} petugas'
                else:
                    label=f'[ ] {name}'
                choices.append((loc,label))
            if index: choices.append(('prev','Halaman sebelumnya'))
            if index+4<len(locations): choices.append(('next','Halaman berikutnya'))
            loc=await self.view.menu(Page(f'PILIH FASILITAS {role}',cards=[('PETUNJUK',['Enter untuk pilih atau hapus pilihan baru.','[Tetap] kebutuhan lama; [Ditutup] tidak dapat dibuka melalui wizard.'])],choices=choices+[BACK],breadcrumb=BREAD))
            if loc in (None,'back'): return
            if loc=='prev': index-=4; continue
            if loc=='next': index+=4; continue
            key=(role,loc)
            if key in fixed: continue
            if key in selected:
                selected.pop(key);continue
            needed=1
            if role=='POLI':
                needed=await self.view.menu(Page('JUMLAH PETUGAS POLI',choices=[(n,f'{n} petugas') for n in (1,2,3)]+[BACK],breadcrumb=BREAD))
                if needed in (None,'back'): continue
            selected[key]=(wizard.Facility(role,loc,needed),dict(locations)[loc])
