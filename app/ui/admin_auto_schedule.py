"""Form dan preview AUTO-SCHEDULE-001 dalam workspace Admin yang sudah ada."""
from __future__ import annotations

import asyncio
from datetime import timedelta

from .admin_workspace import Page, Field
from .admin_schedule import BACK, BREAD, ScheduleController, today_wib
from ..services import auto_schedule_service as autosched
from ..services.admin_service import AdminValidationError


class AutoScheduleController:
    def __init__(self, parent):
        self.p = parent

    async def run(self):
        """Entrypoint utama: tiga role dalam satu rencana dan satu konfirmasi."""
        from .admin_auto_schedule_multi import MultiAutoScheduleController
        await MultiAutoScheduleController(self.p, single_controller=self).run()

    async def run_single(self):
        """Mode lanjutan untuk kebutuhan satu role; perilaku lama dipertahankan."""
        role = await self.p.view.menu(Page(
            'PILIH JENIS PENUGASAN',
            cards=[('GENERATE OTOMATIS', [
                'Pilih kelompok petugas; sistem yang akan memilih nama petugas.',
                'Penugasan tidak langsung tersimpan sebelum konfirmasi.',
            ])],
            choices=[('LOKET','Petugas Loket'),('POLI','Petugas Poli'),
                     ('DOKTER','Dokter'),BACK],breadcrumb=BREAD,
        ))
        if role not in autosched.ROLES:
            return
        today = today_wib()
        kind = {'LOKET':'counters','POLI':'clinics','DOKTER':'rooms'}[role]
        shifts = [(0,'Semua shift aktif')]+[x for x in await self.p.options('shifts') if x[0] is not None]
        locations = [(0,'Semua lokasi aktif')]+[x for x in await self.p.options(kind) if x[0] is not None]
        fields = [
            Field('shift_id', 'Shift', 0, shifts),
            Field('location_id', 'Lokasi', 0, locations),
            Field('begin', 'Tanggal awal (YYYY-MM-DD)', today.isoformat()),
            Field('end', 'Tanggal akhir (YYYY-MM-DD)', (today+timedelta(days=6)).isoformat()),
            Field('weekdays', 'Hari layanan (1=Senin, 7=Minggu, pisah koma)', '1,2,3,4,5'),
            Field('needed', 'Jumlah petugas per lokasi/shift (1–3)', '1'),
            Field('max_days', 'Maksimal hari kerja per 7 hari (1–7)', '5'),
            Field('rest_hours', 'Jeda minimal antarshift, jam (0–24)', '12'),
        ]
        while True:
            values = await self.p.view.form('BUAT JADWAL OTOMATIS · '+role, fields,
                notice='Sistem memilih petugas aktif. Jadwal lama tidak ditimpa.')
            if values is None:
                return
            try:
                plan = await asyncio.to_thread(
                    autosched.preview, self.p.session, role,
                    values['begin'],values['end'],values['needed'],
                    values['max_days'],values['rest_hours'],values['shift_id'],
                    values['location_id'],values['weekdays'],
                )
            except AdminValidationError as exc:
                await self.p.message('PARAMETER JADWAL', str(exc), error=True)
                continue
            await self.preview(plan)
            return

    async def preview(self, plan):
        while True:
            issues = list(plan.issues)
            missing = list(plan.missing)
            cards = [('KEBUTUHAN JADWAL', [
                f'Periode: {plan.params.begin} sampai {plan.params.end}',
                f'Role: {plan.params.role} | Per lokasi/shift: {plan.params.needed}',
                f'Hari layanan: {",".join(map(str,plan.params.weekdays))} | Shift ID: {plan.params.shift_id or "semua"} | Lokasi ID: {plan.params.location_id or "semua"}',
                f'Maks. {plan.params.max_days} hari kerja/7 hari | Jeda: {plan.params.rest_hours} jam',
                f'Slot diperlukan: {plan.total_slots} | Sudah terisi: {plan.covered}',
                f'Usulan baru: {len(plan.new)} | Belum terisi: {len(missing)}',
                'Data/penugasan yang sudah tersimpan tidak ditimpa.',
            ])]
            if issues:
                cards.append(('PERLU DIPERBAIKI', issues[:4]+([f'+{len(issues)-4} masalah lain'] if len(issues)>4 else [])))
            if missing:
                cards.append(('SLOT BELUM TERISI', missing[:4]+([f'+{len(missing)-4} slot lain'] if len(missing)>4 else [])))
            if plan.workloads:
                cards.append(('DISTRIBUSI BEBAN', [f'{name}: {count} tugas' for name,count in plan.workloads[:6]]))
            choices=[('details','Lihat rincian usulan jadwal')]
            if plan.safe_to_save:
                choices.append(('save','Setujui dan simpan penugasan'))
            choices.append(BACK)
            action = await self.p.view.menu(Page(
                'PREVIEW JADWAL OTOMATIS', cards=cards, choices=choices,
                breadcrumb=BREAD, compact=True, pinned=True,
                notice=('Jadwal belum lengkap atau ada masalah. Tidak dapat disimpan.'
                        if not plan.safe_to_save else 'Periksa hasil sebelum menyetujui.'),
                error=bool(issues or missing),
            ))
            if action in (None, 'back'):
                return
            if action=='details':
                await self.details(plan)
            elif action=='save' and plan.safe_to_save:
                check = await self.p.view.menu(Page(
                    'KONFIRMASI PENUGASAN OTOMATIS',
                    cards=[('SIMPAN JADWAL', [
                        f'{len(plan.new)} penugasan baru',
                        f'{len(plan.sessions)} sesi Poli dari penugasan Dokter',
                        'Tidak mengubah jadwal lama, check-in, antrean, atau tiket.',
                    ])], choices=[BACK,('yes','Ya, simpan penugasan')], breadcrumb=BREAD,
                ))
                if check!='yes':
                    continue
                try:
                    result=await asyncio.to_thread(autosched.generate,self.p.session,plan)
                except AdminValidationError as exc:
                    await self.p.message('JADWAL BELUM TERSIMPAN',str(exc),error=True)
                    return
                await self.p.message('JADWAL OTOMATIS TERSIMPAN',
                    f'{result.assignments} penugasan baru; {result.sessions} sesi Poli baru.',success=True)
                return

    async def details(self, plan):
        rows=[(str(a.day),a.staff,a.shift,a.location,a.role,'BARU') for a in plan.new]
        await ScheduleController(self.p).paginated(
            'RINCIAN JADWAL OTOMATIS',rows,
            [('date','Tanggal',12,10,False),('staff','Petugas',22,12,False),
             ('shift','Shift',16,8,True),('location','Lokasi',22,10,True),
             ('role','Role',9,7,True),('status','Status',9,7,False)],
            notes=['Hanya usulan baru; penugasan lama tetap tersimpan.'],
        )
