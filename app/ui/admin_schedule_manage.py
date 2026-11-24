"""UI AUTO-SCHEDULE-002: submenu perubahan penugasan, preview, konfirmasi.

Pola workspace Admin yang ada; tidak membuat UI terminal kedua / output menumpuk.
"""
from __future__ import annotations

import asyncio
from datetime import timedelta

from .admin_workspace import Page, Field
from .admin_schedule import BREAD, BACK, ScheduleController, today_wib
from .admin_auto_schedule import AutoScheduleController
from ..services import schedule_manage_service as manager
from ..services.admin_service import AdminValidationError


_ACTIONS = (
    ('GANTI_PETUGAS', 'Ganti Petugas (otomatis/manual)'),
    ('UBAH_SHIFT', 'Ubah Shift'),
    ('PINDAH_LOKASI', 'Pindah Lokasi'),
    ('BATALKAN', 'Batalkan Penugasan'),
)
_LOCATION_LIST = {'LOKET': 'counters', 'POLI': 'clinics', 'DOKTER': 'rooms'}


class ScheduleManageController:
    def __init__(self, parent):
        self.p = parent

    async def run(self):
        while True:
            action = await self.p.view.menu(Page(
                'KELOLA & PERBAIKI JADWAL',
                cards=[('PENGELOLAAN AMAN', [
                    'Pilih jadwal, lihat preview, lalu konfirmasi.',
                    'Penugasan dengan check-in/kehadiran tidak diubah.',
                    'Riwayat penugasan lama tetap tersimpan.',
                ])],
                choices=[('list', 'Lihat jadwal yang dapat dipilih'),
                         *_ACTIONS,
                         ('fill','Isi Slot Kosong (generator otomatis)'),
                         ('history','Riwayat Perubahan Jadwal'), BACK],
                breadcrumb=BREAD,compact=True,
            ))
            if action in (None,'back'):
                return
            if action=='list':
                selected=await self.choose_assignment()
                if selected is not None:
                    await self.p.view.menu(Page('RINCIAN PENUGASAN',
                        cards=[('INFORMASI',[
                            'Tanggal: '+str(selected['work_date']),
                            'Petugas: '+selected['staff'],
                            'Role: '+selected['duty_type'],
                            'Shift: '+selected['shift'],
                            'Lokasi: '+selected['location'],
                            'Status: '+selected['status'],
                        ])],choices=[BACK],breadcrumb=BREAD))
            elif action=='fill':
                await AutoScheduleController(self.p).run()
            elif action=='history':
                await self.history()
            elif action in manager.ACTIONS:
                source=await self.choose_assignment()
                if source is not None:
                    await self.change(source,action)

    async def choose_assignment(self):
        today=today_wib()
        values=await self.p.view.form('CARI PENUGASAN',[
            Field('begin','Tanggal awal (YYYY-MM-DD)',today.isoformat()),
            Field('end','Tanggal akhir (YYYY-MM-DD)',(today+timedelta(days=6)).isoformat()),
        ],notice='Tampilkan penugasan aktif maksimal 31 hari.')
        if values is None:
            return None
        try:
            records=await asyncio.to_thread(manager.list_assignments,self.p.session,
                                             values['begin'],values['end'])
        except AdminValidationError as exc:
            await self.p.message('FILTER JADWAL',str(exc),error=True)
            return None
        if not records:
            await self.p.message('BELUM ADA PENUGASAN',
                'Tidak ada penugasan aktif pada periode tersebut.',error=True)
            return None
        page=0
        columns=[('day','Tanggal',12,10,False),('role','Role',9,7,True),
                 ('staff','Petugas',20,12,False),('shift','Shift',15,8,True),
                 ('place','Lokasi',19,10,True)]
        while True:
            size=6
            pages=max(1,(len(records)+size-1)//size)
            page=max(0,min(page,pages-1))
            chunk=records[page*size:(page+1)*size]
            table={i:(page*size+i+1,{
                'day':str(rec['work_date']),
                'role':rec['duty_type'],
                'staff':rec['staff'],
                'shift':rec['shift'],
                'place':rec['location'],
            }) for i,rec in enumerate(chunk)}
            choices=[(i,'Pilih penugasan') for i in range(len(chunk))]
            if page:
                choices.append(('prev','Halaman sebelumnya'))
            if page+1<pages:
                choices.append(('next','Halaman berikutnya'))
            show=getattr(self.p.view,'table_menu',self.p.view.menu)
            selected=await show(Page('DAFTAR PENUGASAN AKTIF',
                cards=[('PILIH JADWAL',[f'{len(records)} penugasan · Halaman {page+1}/{pages}',
                                       'Pilih baris untuk tindakan selanjutnya.'])],
                choices=choices+[BACK],table_columns=columns,table_rows=table,
                breadcrumb=BREAD,compact=True,pinned=True,
            ))
            if selected in (None,'back'):
                return None
            if selected=='next':
                page+=1
            elif selected=='prev':
                page-=1
            elif type(selected) is int and 0<=selected<len(chunk):
                return chunk[selected]

    async def change(self,source,action):
        role=source['duty_type']
        if role=='DOKTER' and action in ('UBAH_SHIFT','PINDAH_LOKASI'):
            await self.p.message('JADWAL DOKTER',
                'Shift dan ruang Dokter terkait sesi Poli. Untuk tahap ini, gunakan Ganti Petugas pada shift/ruang yang sama.',
                error=True)
            return
        if action=='GANTI_PETUGAS':
            options=[(0,'Cari pengganti otomatis')]
            options += [(key,label) for key,label in await self.p.options('users',role=role)
                        if key is not None and key!=source['user_id']]
            fields=[Field('choice','Petugas pengganti',0,options)]
        elif action=='UBAH_SHIFT':
            options=[(key,label) for key,label in await self.p.options('shifts')
                     if key is not None and key!=source['shift_id']]
            if not options:
                await self.p.message('SHIFT', 'Tidak ada shift alternatif yang aktif.',error=True)
                return
            fields=[Field('choice','Shift baru',None,[(None,'Pilih shift ...'),*options])]
        elif action=='PINDAH_LOKASI':
            options=[(key,label) for key,label in await self.p.options(_LOCATION_LIST[role])
                     if key is not None and key!=source.get({
                         'LOKET':'counter_id','POLI':'clinic_id','DOKTER':'room_id'}[role])]
            if not options:
                await self.p.message('LOKASI', 'Tidak ada lokasi alternatif yang aktif.',error=True)
                return
            fields=[Field('choice','Lokasi baru',None,[(None,'Pilih lokasi ...'),*options])]
        else:
            fields=[]
        fields.append(Field('reason','Alasan perubahan (wajib)','Penyesuaian jadwal'))
        values=await self.p.view.form(action.replace('_',' '),fields,
            notice='Tidak ada perubahan sampai kamu menyetujui preview.')
        if values is None:
            return
        try:
            plan=await asyncio.to_thread(manager.preview,self.p.session,source['id'],
                                         action,values.get('choice') or 0,values['reason'])
        except AdminValidationError as exc:
            await self.p.message('PERUBAHAN DITOLAK',str(exc),error=True)
            return
        lines=['Sebelum: '+plan.old_summary,
               'Sesudah: '+plan.new_summary,
               'Alasan: '+plan.reason]
        cards=[('RENCANA PERUBAHAN',lines)]
        if plan.issues:
            cards.append(('TIDAK DAPAT DILANJUTKAN',list(plan.issues)))
        choices=[BACK]
        if plan.safe_to_save:
            choices.append(('confirm','Setujui dan simpan perubahan'))
        answer=await self.p.view.menu(Page('PREVIEW PERUBAHAN JADWAL',
            cards=cards,choices=choices,breadcrumb=BREAD,
            error=bool(plan.issues),compact=True,pinned=True,
            notice='Check-in dan data pasien tidak akan diubah.',
        ))
        if answer!='confirm' or not plan.safe_to_save:
            return
        answer=await self.p.view.menu(Page('KONFIRMASI PERUBAHAN',
            cards=[('PASTIKAN SUDAH BENAR',lines+[
                'Jadwal lama tetap ada sebagai riwayat; tindakan ini tidak menghapus data.'])],
            choices=[BACK,('yes','Ya, simpan perubahan')],breadcrumb=BREAD,
        ))
        if answer!='yes':
            return
        try:
            saved_id=await asyncio.to_thread(manager.apply,self.p.session,plan)
        except AdminValidationError as exc:
            await self.p.message('BELUM TERSIMPAN',str(exc),error=True)
            return
        await self.p.message('PERUBAHAN TERSIMPAN',
            ('Penugasan #%s dibatalkan.' if action=='BATALKAN'
             else 'Penugasan pengganti #%s berhasil dibuat.') % saved_id,success=True)

    async def history(self):
        records=await asyncio.to_thread(manager.history,self.p.session)
        rows=[(str(r['created_at'])[:19],r['actor'],r['action'],
               f"#{r['entity_id']}",r['reason']) for r in records]
        await ScheduleController(self.p).paginated(
            'RIWAYAT PERUBAHAN JADWAL', rows,
            [('when','Waktu',19,12,False),('actor','ADMIN',20,12,False),
             ('action','Aksi',10,7,True),('id','ID',9,5,True),
             ('reason','Keterangan',40,14,True)],
            notes=['Riwayat AUTO-SCHEDULE-002; audit log tidak dihapus.'],
        )
