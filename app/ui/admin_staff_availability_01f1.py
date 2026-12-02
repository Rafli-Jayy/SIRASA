"""Admin workspace: izin normal, preview dampak, pencabutan mendatang."""
import asyncio
from datetime import datetime,timedelta
from .admin_workspace import Page,Field
from .admin_controller import ERRORS,error_message
from ..services import staff_availability_service as service
from ..services import staff_replacement_service as replacement
from ..services import staff_multi_replacement_service as multi
from ..services import staff_emergency_service as emergency
from ..services import staff_emergency_impact_service as impact

BACK=('back','Kembali')
BREAD='Admin / Jadwal & Penugasan / Ketersediaan Petugas'


class StaffAvailabilityController:
    def __init__(self,parent):
        self.parent=parent; self.session=parent.session; self.view=parent.view

    async def call(self,fn,*args,**kw):
        return await asyncio.to_thread(fn,self.session,*args,**kw)

    async def choose(self):
        while True:
            try:
                data=await self.call(service.snapshot)
                action=await self.view.menu(Page('KETERSEDIAAN PETUGAS',cards=[('KETERSEDIAAN',['Izin normal: H-1 kalender WIB. Darurat: hari ini sebelum shift mulai.','Penugasan terdampak diperiksa sebelum penyimpanan.'])],choices=[('list','01  Daftar izin'),('add','02  Catat izin normal'),('revoke','03  Cabut izin mendatang'),('emergency','04  Ketidaktersediaan darurat'),('impact','05  Periksa darurat saat shift'),BACK],breadcrumb=BREAD))
                if action in (None,'back'): return
                if action=='add': await self.add(data)
                elif action=='emergency': await self.emergency()
                elif action=='impact': await self.inspect_emergency()
                elif action in ('list','revoke'): await self.records(data,action=='revoke')
            except ERRORS+(ValueError,) as exc:
                await self.parent.message('KETERSEDIAAN PETUGAS',error_message(exc),error=True)
                return

    async def add(self,data):
        staff=[(r['id'],f"{r['full_name']} · {r['role']}") for r in data['staff'] if r['is_active']]
        day=data['today']+timedelta(days=1)
        v=await self.view.form('CATAT IZIN NORMAL',[Field('staff','Petugas',None,[(None,'Pilih ...')]+staff),Field('start','Mulai YYYY-MM-DD HH:MM',f'{day} 07:00'),Field('end','Akhir YYYY-MM-DD HH:MM',f'{day} 12:00'),Field('reason','Alasan administrasi (tanpa detail medis)')])
        if v is None:return
        plan=await self.call(service.preview,v['staff'],datetime.fromisoformat(v['start']),datetime.fromisoformat(v['end']))
        if plan.affected and not plan.overlaps:
            await self.replace(plan,v['reason'])
            return
        lines=[f'{plan.staff_name} · {plan.role}',f'{plan.start} s.d. {plan.end} WIB',f"Alasan: {v['reason']}",*plan.blockers]
        action=await self.view.menu(Page('PREVIEW IZIN',cards=[('PERIKSA DAMPAK',lines)],choices=[BACK]+([] if plan.blockers else [('save','Ya, simpan izin')]),breadcrumb=BREAD))
        if action=='save' and not plan.blockers:
            pid=await self.call(service.record,plan,v['reason'],confirmed=True)
            await self.parent.message('KETERSEDIAAN PETUGAS',f'Izin #{pid} tersimpan.',success=True)

    async def replace(self,leave_plan,reason):
        if len(leave_plan.affected)>1:
            await self.replace_multiple(leave_plan,reason)
            return
        plan=await self.call(replacement.preview,leave_plan.staff_id,leave_plan.start,leave_plan.end)
        await self.resolve_single(plan,reason)

    async def emergency(self):
        options=await self.call(emergency.options)
        if not options:
            await self.view.menu(Page("KETIDAKTERSEDIAAN DARURAT",cards=[("TIDAK ADA PENUGASAN",["Tidak ada penugasan aktif hari ini yang belum mulai.","Tidak ada data diubah."])],choices=[BACK],breadcrumb=BREAD))
            return
        v=await self.view.form("CATAT DARURAT HARI INI",[Field("assignment","Penugasan belum mulai",None,[(None,"Pilih ...")]+list(options)),Field("reason","Alasan darurat (tanpa detail medis)")])
        if v is None:return
        plan=await self.call(emergency.preview,v["assignment"],v["reason"])
        await self.resolve_single(plan.resolution,plan.reason,emergency_plan=plan)

    async def inspect_emergency(self):
        options=await self.call(impact.options)
        if not options:
            await self.view.menu(Page('PEMERIKSAAN DARURAT SAAT SHIFT',cards=[('TIDAK ADA PENUGASAN',['Tidak ada penugasan hari ini yang sudah mulai atau kehadiran terbuka.','Tidak ada data diubah.'])],choices=[BACK],breadcrumb=BREAD))
            return
        v=await self.view.form('PILIH PENUGASAN DARURAT',[Field('assignment','Penugasan',None,[(None,'Pilih ...')]+list(options))])
        if v is None:return
        while True:
            p=await self.call(impact.inspect,v['assignment'])
            details=[f'#{p.assignment_id} · {p.staff_name} · {p.role}',
                     f'{p.starts_at:%Y-%m-%d} · {p.shift_name} · {p.location}',
                     f'{p.starts_at:%H:%M}–{p.ends_at:%H:%M} WIB · {p.phase}',
                     f'Penugasan: {p.assignment_status} · Akun: {"AKTIF" if p.staff_active else "NONAKTIF"}',
                     f'{p.attendance_status} · Kesiapan: {p.availability or "-"}']
            counts=[f'Pendaftaran aktif: {p.counter_active} · Pemeriksaan aktif: {p.exam_active}',
                    f'Panggilan/layanan terkait: {p.own_calls} · Klaim fasilitas: {p.facility_claims}',
                    f'Kunjungan Poli terbuka: {p.clinic_visits} · Sesi Poli: {p.sessions}']
            action=await self.view.menu(Page('DAMPAK DARURAT SAAT SHIFT',cards=[('PENUGASAN',details),('INDIKATOR DAMPAK',counts),('TINDAKAN DITAHAN',[p.decision,'Hanya baca; bukan persetujuan penggantian.',f'Snapshot {p.observed_at:%H:%M:%S} WIB.'])],choices=[BACK,('refresh','01  Periksa ulang')],breadcrumb=BREAD))
            if action!='refresh':return

    async def resolve_single(self,plan,reason,*,emergency_plan=None):
        s=plan.slot
        details=[f'{plan.leave.staff_name} · {plan.leave.role}',
                 f'{s.day} · {s.shift_name} · {s.location_name}',
                 f'Penugasan #{plan.assignment_id} · {plan.leave.start} s.d. {plan.leave.end} WIB',
                 f'Alasan: {reason}']
        if emergency_plan is not None:
            details.append('DARURAT HARI INI · H-1/3 jam sebelum shift dikecualikan; wajib sebelum shift.')
        choices=[BACK]
        if plan.candidates:
            best=plan.candidates[0]
            details.append(f'Rekomendasi: {best.name} · {best.planned_minutes} menit terencana')
            choices.append(('best','01  Gunakan rekomendasi pengganti'))
            if len(plan.candidates)>1: choices.append(('other','02  Lihat kandidat lainnya'))
        elif plan.can_close:
            details.append('Tidak ada kandidat memenuhi syarat. Hanya slot ini dapat ditutup.')
            choices.append(('close','01  Proses penutupan shift terkait'))
        details.extend(plan.blockers)
        action=await self.view.menu(Page('PREVIEW DARURAT' if emergency_plan is not None else 'PREVIEW DAMPAK IZIN',cards=[('PENUGASAN TERDAMPAK',details)],choices=choices,breadcrumb=BREAD))
        if action not in ('best','other','close'):return
        candidate=None
        if action=='best':candidate=plan.candidates[0]
        elif action=='other':
            v=await self.view.form('PILIH PENGGANTI',[Field('staff','Kandidat',None,[(None,'Pilih ...')]+[(c.user_id,f'{c.name} · {c.planned_minutes} menit') for c in plan.candidates])])
            if v is None:return
            candidate=next((c for c in plan.candidates if c.user_id==v['staff']),None)
            if candidate is None:return
        closing=action=='close'
        changes=['Penugasan lama: DIBATALKAN','Override kebutuhan: 0 (slot ini saja)'] if closing else ['Penugasan lama: DIGANTIKAN',f'Pengganti: {candidate.name} · TERJADWAL']
        confirm=await self.view.menu(Page('KONFIRMASI DARURAT' if emergency_plan is not None else 'KONFIRMASI PENYELESAIAN IZIN',cards=[('PERIKSA',details[:(5 if emergency_plan is not None else 4)]+changes+['Izin: AKTIF','Tidak menghapus akun/riwayat atau membuka sesi pelayanan.']+([] if closing else ['Admin wajib memastikan pengganti bersedia bertugas.']))],choices=[BACK,('save','Ya, simpan perubahan')],breadcrumb=BREAD))
        if confirm!='save':return
        if emergency_plan is None:
            result=await self.call(replacement.apply,plan,reason,replacement_id=None if closing else candidate.user_id,close=closing,confirmed=True)
        else:
            result=await self.call(emergency.apply,emergency_plan,replacement_id=None if closing else candidate.user_id,close=closing,confirmed=True)
        msg=f'Izin #{result.period_id}; penugasan #{result.old_assignment_id} '+(f'DIBATALKAN; override #{result.override_id}.' if closing else f'DIGANTIKAN oleh #{result.replacement_id}.')
        await self.parent.message('PENUTUPAN TERSIMPAN' if closing else 'PENGGANTIAN BERHASIL',msg,success=True)

    async def replace_multiple(self,leave_plan,reason):
        plan=await self.call(multi.preview,leave_plan.staff_id,leave_plan.start,leave_plan.end)
        assignments=plan.assignments
        blocked=[p for p in assignments if p.blockers]
        overview=[f'{plan.leave.staff_name} · {plan.leave.role}',
                  f'{plan.leave.start} s.d. {plan.leave.end} WIB',f'Alasan: {reason}',
                  f'{len(assignments)} terdampak · {sum(bool(p.candidates) for p in assignments)} penggantian · {sum(p.can_close for p in assignments)} penutupan',
                  f'{len(blocked)} terblokir · Semua perubahan dalam satu transaksi.']
        if blocked:
            p=blocked[0]
            await self.view.menu(Page('IZIN MULTI TERBLOKIR',cards=[('TIDAK ADA DATA DIUBAH',[f'{len(blocked)} penugasan terblokir; perbaiki sebelum mengulang.',f'#{p.assignment_id} · {p.slot.day} · {p.slot.location_name}',*p.blockers])],choices=[BACK],breadcrumb=BREAD))
            return
        action=await self.view.menu(Page('PREVIEW IZIN MULTI-PENUGASAN',cards=[('RINGKASAN',overview)],choices=[BACK,('review','01  Periksa tindakan per penugasan')],breadcrumb=BREAD))
        if action!='review':return
        selected=[]
        for i,p in enumerate(assignments,1):
            candidates=multi.ranked_candidates(plan,p,selected)
            details=[f'{i}/{len(assignments)} · Penugasan #{p.assignment_id}',f'{p.slot.day} · {p.slot.shift_name} · {p.slot.location_name}']
            choices=[BACK]
            if candidates:
                details.append(f'Rekomendasi: {candidates[0].name} · {candidates[0].planned_minutes} menit terencana (termasuk pilihan sebelumnya)')
                choices.append(('best','01  Gunakan rekomendasi pengganti'))
                if len(candidates)>1:choices.append(('other','02  Pilih kandidat lainnya'))
            elif p.can_close:
                details.append('Tidak ada kandidat; hanya slot ini dapat ditutup.')
                choices.append(('close','01  Setujui penutupan slot ini'))
            else:
                details.append('Tidak ada tindakan yang memenuhi syarat. Kembali dan periksa ulang rencana.')
            action=await self.view.menu(Page('PERIKSA PENUGASAN',cards=[('DAMPAK IZIN',details)],choices=choices,breadcrumb=BREAD))
            if action=='best' and candidates:
                selected.append(multi.Resolution(p.assignment_id,candidates[0].user_id))
            elif action=='other' and candidates:
                v=await self.view.form('PILIH PENGGANTI',[Field('staff','Kandidat',None,[(None,'Pilih ...')]+[(c.user_id,f'{c.name} · {c.planned_minutes} menit') for c in candidates])])
                if v is None or v['staff'] not in {c.user_id for c in candidates}:return
                selected.append(multi.Resolution(p.assignment_id,v['staff']))
            elif action=='close' and p.can_close:
                selected.append(multi.Resolution(p.assignment_id,close=True))
            else:return
        lines=[]
        for p,a in zip(assignments,selected):
            label='DIBATALKAN · override 0' if a.close else 'DIGANTIKAN → '+next(c.name for c in p.candidates if c.user_id==a.replacement_id)
            lines.append(f'#{p.assignment_id} · {p.slot.day} · {p.slot.shift_name} · {p.slot.location_name}: {label}')
        page=0; size=3
        while True:
            last=page+size>=len(lines)
            choices=[BACK]+([('prev','Halaman sebelumnya')] if page else [])+([('save','Ya, simpan seluruh perubahan')] if last else [('next','Halaman berikutnya')])
            action=await self.view.menu(Page('KONFIRMASI IZIN MULTI',cards=[('RENCANA AKHIR',lines[page:page+size]),('KONFIRMASI',[f'{page//size+1}/{(len(lines)+size-1)//size} · Izin dan seluruh tindakan disimpan bersamaan.','Admin wajib memastikan semua pengganti bersedia bertugas.'])],choices=choices,breadcrumb=BREAD))
            if action=='next' and not last:page+=size
            elif action=='prev' and page:page-=size
            elif action=='save' and last:break
            else:return
        result=await self.call(multi.apply,plan,reason,tuple(selected),confirmed=True)
        closed=sum(r.override_id is not None for r in result.assignments)
        await self.parent.message('IZIN MULTI TERSIMPAN',f'Izin #{result.period_id}; {len(result.assignments)-closed} penugasan DIGANTIKAN; {closed} DIBATALKAN. Detail penugasan tersedia melalui verifikasi SQL.',success=True)

    async def records(self,data,revoke):
        rows=[r for r in data['periods'] if not revoke or (r['revoked_at'] is None and r['starts_at'].date()>data['today'])]
        i=0; size=4
        while True:
            chunk=rows[i:i+size]
            lines=[f"#{r['id']} · {r['full_name']} · {r['starts_at']:%d/%m %H:%M}–{r['ends_at']:%d/%m %H:%M} · {'DICABUT' if r['revoked_at'] else 'AKTIF'}" for r in chunk]
            choices=[(r['id'],f"Cabut #{r['id']} · {r['full_name']}") for r in chunk] if revoke else []
            if i: choices.append(('prev','Halaman sebelumnya'))
            if i+size<len(rows): choices.append(('next','Halaman berikutnya'))
            action=await self.view.menu(Page('CABUT IZIN' if revoke else 'DAFTAR IZIN',cards=[('PERIODE HARI INI & MENDATANG',lines or ['Belum ada data.'])],choices=choices+[BACK],breadcrumb=BREAD))
            if action=='prev':i-=size
            elif action=='next':i+=size
            elif revoke and action in [r['id'] for r in chunk]:
                row=next(r for r in chunk if r['id']==action)
                v=await self.view.form('ALASAN PENCABUTAN',[Field('reason','Alasan administrasi')])
                if v is None:return
                selected=await self.view.menu(Page('KONFIRMASI PENCABUTAN',cards=[('PERIKSA',[f"#{row['id']} · {row['full_name']}",f"Alasan: {v['reason']}",'Tidak mengembalikan penugasan lama atau membuka slot yang ditutup.'])],choices=[BACK,('save','Ya, cabut izin')],breadcrumb=BREAD))
                if selected=='save':
                    await self.call(service.revoke,row,v['reason'],confirmed=True)
                    await self.parent.message('KETERSEDIAAN PETUGAS','Izin dicabut.',success=True)
                return
            else:return
