"""Submenu kualifikasi: workspace Admin existing, tanpa SQL di UI."""
from __future__ import annotations
import asyncio
from .admin_workspace import Page, Field
from .admin_controller import ERRORS, error_message
from ..services import doctor_eligibility_service as service

BACK=('back','Kembali')
BREAD='Admin / Manajemen Petugas / Kualifikasi Dokter'


def effective(row):
    return row['is_active'] and row['doctor_active'] and row['clinic_active'] and row['doctor_role']=='DOKTER'


class DoctorEligibilityController:
    def __init__(self,parent):
        self.parent=parent; self.session=parent.session; self.view=parent.view

    async def call(self,fn,*args,**kwargs):
        return await asyncio.to_thread(fn,self.session,*args,**kwargs)

    async def choose(self):
        while True:
            try:
                data=await self.call(service.snapshot)
                count=sum(effective(r) for r in data['mappings'])
                action=await self.view.menu(Page('KUALIFIKASI DOKTER',cards=[('RINGKASAN',[
                    f"{len(data['doctors'])} dokter · {len(data['clinics'])} Poli",f'{count} relasi efektif · {len(data["mappings"])} tercatat',
                    'Kualifikasi bukan penugasan. Generator Dokter belum terintegrasi.'])],
                    choices=[('list','01  Daftar kualifikasi'),('clinic','02  Dokter berdasarkan Poli'),
                             ('add','03  Tambah / aktifkan kualifikasi'),('disable','04  Nonaktifkan kualifikasi'),BACK],breadcrumb=BREAD))
                if action in (None,'back'): return
                if action=='list': await self.records(data['mappings'])
                elif action=='clinic': await self.by_clinic(data)
                elif action=='add': await self.activate(data)
                elif action=='disable': await self.disable(data)
            except ERRORS+(service.EligibilityError,) as exc:
                await self.parent.message('KUALIFIKASI DOKTER',error_message(exc),error=True)
                # Return to parent on DB/schema errors rather than looping forever.
                return

    async def records(self,rows,title='DAFTAR KUALIFIKASI'):
        index=0; size=5
        while True:
            choices=[]
            if index: choices.append(('prev','Halaman sebelumnya'))
            if index+size<len(rows): choices.append(('next','Halaman berikutnya'))
            lines=[f"{r['doctor_name']} · {r['clinic_name']} · "+('EFEKTIF' if effective(r) else 'TIDAK EFEKTIF' if r['is_active'] else 'NONAKTIF') for r in rows[index:index+size]]
            action=await self.view.menu(Page(title,cards=[(f'DATA {index//size+1} / {max(1,(len(rows)+size-1)//size)}',lines or ['Belum ada kualifikasi.'])],choices=choices+[BACK],breadcrumb=BREAD))
            if action=='next': index+=size
            elif action=='prev': index-=size
            else: return

    async def by_clinic(self,data):
        choices=[(r['id'],r['name']) for r in data['clinics']]
        selected=await self.view.menu(Page('PILIH POLI',choices=choices+[BACK],breadcrumb=BREAD))
        if selected in (None,'back'): return
        await self.records([r for r in data['mappings'] if r['clinic_id']==selected], 'DOKTER BERDASARKAN POLI')

    async def activate(self,data):
        doctors=[(r['id'],r['full_name']) for r in data['doctors'] if r['is_active']]
        clinics=[(r['id'],r['name']) for r in data['clinics'] if r['is_active']]
        if not doctors or not clinics:
            await self.parent.message('KUALIFIKASI DOKTER','Tidak ada dokter atau Poli aktif.',error=True); return
        result=await self.view.form('TAMBAH / AKTIFKAN KUALIFIKASI',[
            Field('doctor','Dokter',None,[(None,'Pilih dokter ...')]+doctors),
            Field('clinic','Poli',None,[(None,'Pilih Poli ...')]+clinics)])
        if result is None: return
        d,c=result['doctor'],result['clinic']
        if d not in dict(doctors) or c not in dict(clinics):
            await self.parent.message('KUALIFIKASI DOKTER','Lengkapi dokter dan Poli.',error=True); return
        await self.confirm(data,d,c,True,dict(doctors)[d],dict(clinics)[c])

    async def disable(self,data):
        rows=[r for r in data['mappings'] if r['is_active']]
        if not rows:
            await self.parent.message('KUALIFIKASI DOKTER','Belum ada relasi aktif.'); return
        index=0; size=5
        while True:
            choices=[(i,f"{r['doctor_name']} · {r['clinic_name']}") for i,r in enumerate(rows[index:index+size],index)]
            if index: choices.append(('prev','Halaman sebelumnya'))
            if index+size<len(rows): choices.append(('next','Halaman berikutnya'))
            action=await self.view.menu(Page('PILIH KUALIFIKASI',choices=choices+[BACK],breadcrumb=BREAD))
            if action=='prev': index-=size
            elif action=='next': index+=size
            elif isinstance(action,int) and 0<=action<len(rows):
                r=rows[action]
                await self.confirm(data,r['doctor_user_id'],r['clinic_id'],False,r['doctor_name'],r['clinic_name']); return
            else: return

    async def confirm(self,data,d,c,active,doctor,clinic):
        old=service.find_mapping(data,d,c)
        if old is not None and old['is_active']==active:
            await self.parent.message('KUALIFIKASI DOKTER','Status kualifikasi sudah sama.'); return
        action=await self.view.menu(Page('KONFIRMASI KUALIFIKASI',cards=[('PERIKSA PERUBAHAN',[
            doctor,clinic,'Status baru: '+('AKTIF' if active else 'NONAKTIF'),
            'Tidak mengubah penugasan atau akun petugas.'])],choices=[BACK,('confirm','Ya, simpan kualifikasi')],breadcrumb=BREAD))
        if action!='confirm': return
        await self.call(service.change,d,c,active,expected=service.mapping_version(old),confirmed=True)
        await self.parent.message('KUALIFIKASI DOKTER','Kualifikasi berhasil disimpan.',success=True)
