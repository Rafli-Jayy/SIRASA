"""UI-FLOW-002: one task, direct selection, optional detail, explicit save."""
from ..services.scheduling_rules import format_shift_clock
from datetime import date,timedelta
from .admin_workspace import Field
from .admin_schedule_layout import (schedule_page as Page, WEEK_COLUMNS, DAY_COLUMNS,
                                    week_table, day_table)
from .admin_routine_policy_002b import RoutinePolicyController, shift_label, day_lines
from .admin_routine_allocation_003 import detail_lines
from ..services import routine_publish_service as flow
from ..services import routine_policy_service as policy
from ..services.routine_schedule_service import DAYS, build_routine
from ..services.scheduling_rules import week_bounds

BACK=('back','Kembali')
BREAD='Admin / Jadwal & Penugasan / Buat Jadwal Pelayanan'


def period_label(days):
    return str(days[0]) if len(days)==1 else f'{days[0]} s.d. {days[-1]}'


def proposal_summary(plan):
    """One short summary per shift; complete reasons remain in the detail view."""
    rows=[]
    labels={'LIBUR':'Hari libur','DIPERTAHANKAN':'Jadwal lama tetap','BELUM DIATUR':'Jam belum dipilih',
            'TIDAK ADA SHIFT RUTIN':'Tidak ada pelayanan','LEWAT':'Tanggal lewat',
            'PERLU DIKELOLA':'Tidak dapat ditambah','PERLU DIPERIKSA':'Jam perlu diperiksa',
            'BELUM ADA USULAN':'Tidak ada usulan','ADA USULAN':'Usulan baru'}
    for d in plan.days:
        status=labels.get(d.state,d.state)
        notes=f' · {len(d.notes)} catatan' if d.notes else ''
        rows.append(f'{d.day:%d/%m}  {DAYS[d.day.weekday()]} · {status}{notes}')
        for s in d.shifts:
            counts=[sum(f.user_id is not None and f.role==r for f in s.facilities) for r in ('LOKET','POLI','DOKTER')]
            missing=sum(f.user_id is None for f in s.facilities)
            outcome=(f'L {counts[0]} / P {counts[1]} / D {counts[2]}')
            if missing: outcome+=f' · {missing} tidak terisi'
            if s.reason: outcome+=' · tidak ada usulan' if not any(counts) else ' · ada catatan'
            rows.append(f'  {s.shift.name} {s.shift.start:%H:%M}–{format_shift_clock(s.shift.end, end=True)} | {outcome}')
    return rows


class ScheduleFlowController:
    def __init__(self,parent, *, return_to_day=False):
        self.parent=parent;self.view=parent.view;self.return_to_day=return_to_day;self.last_result=None

    async def message(self,title,message,**kw):
        await self.parent.parent.message(title,message,**kw)

    async def choose(self):
        while True:
            today=(await self.parent.call(policy.snapshot))['today']
            _, sunday=week_bounds(today)
            action=await self.view.menu(Page('BUAT JADWAL PELAYANAN',cards=[('KAPAN PELAYANAN AKAN DILAKSANAKAN?',[
                'Pilih periode. Fasilitas dan petugas ditentukan otomatis.'])],choices=[
                    ('current',f'Sisa Minggu Ini · {today:%d/%m}–{sunday:%d/%m/%Y}'),
                    ('period_next',f'Minggu Depan · {sunday+timedelta(days=1):%d/%m}–{sunday+timedelta(days=7):%d/%m/%Y}'),
                    ('both',f'Minggu Ini & Minggu Depan · {today:%d/%m}–{sunday+timedelta(days=7):%d/%m/%Y}'),
                    ('special','Tanggal Tertentu'),BACK],breadcrumb=BREAD))
            if action in (None,'back'): return
            day=None
            if action=='special':
                val=await self.view.form('TANGGAL PELAYANAN',[Field('day','Tanggal YYYY-MM-DD',str(today+timedelta(days=1)))])
                if val is None: continue
                try:
                    day=date.fromisoformat(val['day'].strip())
                except ValueError:
                    await self.message('TANGGAL TIDAK VALID','Gunakan tanggal YYYY-MM-DD yang valid.',error=True)
                    continue
            try:
                days=await self.parent.call(flow.dates,'next' if action=='period_next' else action,day)
            except ValueError as exc:
                await self.message('TANGGAL TIDAK VALID',str(exc),error=True)
                continue
            await self.work(flow.Request(days),special=action=='special')

    async def adjust_days(self,targets,selected):
        selected=set(selected)
        while True:
            action=await self.view.menu(Page('SESUAIKAN HARI PELAYANAN',cards=[('HARI PELAYANAN',['Enter untuk memilih atau mengecualikan hari.'])],choices=[(d,f"[{'x' if d in selected else ' '}] {DAYS[d.weekday()]}, {d}") for d in targets]+[('all','Pilih semua hari'),('done','Gunakan pilihan ini'),BACK],breadcrumb=BREAD))
            if action in (None,'back'):return None
            if action=='done':return selected
            if action=='all':selected=set(targets)
            elif action in selected:selected.remove(action)
            elif action in targets:selected.add(action)

    async def weekly_choice(self,data,masters,chosen,previous):
        editor=RoutinePolicyController(self.parent)
        return await editor.prepare(data, batch=chosen, previous=previous,
                                    breadcrumb=BREAD, embedded=True)

    async def configure(self,request,targets,*,initial_plan=None):
        data=await self.parent.call(policy.snapshot);masters=data['masters']
        if not masters:
            # No unsafe early master creation. Inline template creation requires
            # integration of its persistence with the final confirmation.
            await self.message('JAM PELAYANAN BELUM TERSEDIA','Belum ada pilihan jam kerja aktif. Pembuatan jam baru di dalam alur ini belum tersedia.',error=True)
            return None
        targets=tuple(targets);previous=dict(request.temporary)
        old={d:previous[d] for d in targets if d in previous}
        if initial_plan:
            for d in initial_plan.days:
                if d.day in targets and d.day not in old and d.state != 'BELUM DIATUR':
                    old[d.day]=tuple(s.shift.shift_id for s in d.shifts)
        # Existing different daily choices are preserved until the user explicitly
        # changes the batch selection. No mandatory day-by-day review.
        selected={d for d in targets if d not in old or old[d]}
        chosen=set().union(*(old.values())) if old else set()
        edited=False;weekly=request.policy is not None;prepared=request.policy;notice=''
        while True:
            choices=[(r['id'],f"[{'x' if r['id'] in chosen else ' '}] {shift_label(r)}") for r in masters]
            choices += [('weekly',f"[{'x' if weekly else ' '}] Gunakan juga sebagai pengaturan mingguan"),('done','Susun jadwal pelayanan'),('days','Sesuaikan hari pelayanan'),BACK]
            lines=[period_label(targets),f'{len(selected)} dari {len(targets)} tanggal dipilih.', 'Enter untuk centang/hapus shift.',
                   'Pengaturan mingguan opsional.' if weekly else 'Pilihan hanya berlaku untuk periode ini.']
            if old and len(set(old.values()))>1 and not edited:lines.append('Pilihan berbeda per tanggal tetap dipertahankan sampai kamu mengubah shift bersama.')
            action=await self.view.menu(Page('TENTUKAN HARI & JAM PELAYANAN',cards=[('HARI DAN SHIFT PELAYANAN',lines)],choices=choices,notice=notice,error=bool(notice),breadcrumb=BREAD))
            notice=''
            if action in (None,'back'):return None
            if action=='days':
                value=await self.adjust_days(targets,selected)
                if value is not None:selected=value
            elif action=='weekly':
                weekly=not weekly
                if not weekly:prepared=None
            elif action=='done':
                if not selected or not chosen:
                    notice='Pilih minimal satu hari dan satu shift pelayanan.';continue
                batch={d:(tuple(sorted(chosen)) if edited or not old.get(d) else old[d]) if d in selected else () for d in targets}
                try:
                    for d,ids in batch.items():
                        if ids:build_routine({d.isoweekday():ids},masters)
                except ValueError as exc:notice=str(exc);continue
                if weekly:
                    prepared=await self.weekly_choice(data,masters,chosen,prepared)
                    if prepared is None:continue
                previous.update(batch)
                return flow.Request(request.days,tuple(sorted(previous.items())),prepared)
            elif action in {r['id'] for r in masters}:
                edited=True
                if action in chosen:chosen.remove(action)
                else:chosen.add(action)

    async def work(self,request,*,special=False):
        if special:
            initial=await self.parent.call(flow.preview,request)
            if initial.days[0].state in ('DIPERTAHANKAN','LIBUR'):
                await self.show_existing(initial.days[0]);return
            request=await self.configure(request,request.days,initial_plan=initial)
            if request is None:return
        while True:
            plan=await self.parent.call(flow.preview,request)
            missing=tuple(d.day for d in plan.days if d.state=='BELUM DIATUR')
            if missing:
                changed=await self.configure(request,missing)
                if changed is None:return
                request=changed;continue
            outcome=await self.show(plan)
            if outcome is None:return
            if outcome=='refresh':continue
            request=outcome

    async def show_existing(self,d):
        await ScheduleCalendarController(self.parent).day(d.day)

    async def show(self,plan):
        usable=flow.saveable(plan);names=dict(plan.names)
        targets=tuple(d.day for d in plan.days if d.state not in ('DIPERTAHANKAN','LIBUR','LEWAT','PERLU DIKELOLA'))
        rows=proposal_summary(plan)
        unallocated=sum(f.user_id is None for d in usable for s in d.shifts for f in s.facilities)
        unavailable_shifts=sum(not any(f.user_id is not None for f in s.facilities) for d in plan.days for s in d.shifts)
        count=sum(len(flow.proposed(d)) for d in usable)
        shifts=sum(any(f.user_id is not None for f in s.facilities) for d in usable for s in d.shifts)
        while True:
            choices=([('save','Simpan jadwal pelayanan')] if usable else [])+[('detail','Lihat rincian petugas')]+([('edit','Sesuaikan hari & shift')] if targets else [])+[('back','Batal')]
            summary=[period_label(plan.request.days),f'{len(usable)} hari · {shifts} shift · {count} penugasan baru',
                     f'{len(plan.days)-len(usable)} tanggal lain tidak disimpan.',
                     'Jadwal lama tetap dipertahankan.']
            if unallocated:summary.append(f'{unallocated} fasilitas pada hari yang diusulkan tidak terisi.')
            if unavailable_shifts:summary.append(f'{unavailable_shifts} shift tanpa penugasan tidak disimpan.')
            if plan.request.policy:summary.append(f'Jam mingguan baru mulai {plan.request.policy.effective_from}.')
            action=await self.view.menu(Page('PERIKSA JADWAL PELAYANAN',cards=[('RINGKASAN',summary),('RANCANGAN PER TANGGAL',rows)],
                choices=choices,breadcrumb=BREAD,compact=True,pinned=True,card_kinds={1:'info'},
                summary='L = Loket · P = Poli · D = Dokter. Rincian memuat nama fasilitas, petugas dan alasan.'))
            if action in (None,'back'):return None
            if action=='detail':
                # Optional, not a prerequisite of save.
                day=await self.view.menu(Page('RINCIAN PETUGAS',choices=[(d.day,str(d.day)) for d in plan.days]+[BACK],breadcrumb=BREAD))
                d=next((d for d in plan.days if d.day==day),None)
                if d:await self.parent.list_pages(f'RINCIAN · {d.day}',detail_lines(d,names))
            elif action=='edit':
                changed=await self.configure(plan.request,targets,initial_plan=plan)
                if changed is not None:return changed
            elif action=='save' and usable:
                confirm_lines=[f'{len(usable)} hari · {shifts} shift · {count} penugasan baru.',f'{len(plan.days)-len(usable)} tanggal lain tidak disimpan.', 'Jadwal lama tetap dipertahankan.']
                # Full reasons remain accessible in the optional detail; retain the
                # aggregate consequences at the final confirmation.
                if unallocated:confirm_lines.append(f'{unallocated} fasilitas pada shift yang diusulkan tidak dialokasikan; tidak dibuka.')
                if unavailable_shifts:confirm_lines.append(f'{unavailable_shifts} shift tanpa penugasan tidak disimpan.')
                if plan.request.policy:
                    confirm_lines.append(f'Pengaturan mingguan baru mulai {plan.request.policy.effective_from}.')
                    confirm_lines.extend(day_lines(plan.request.policy.rows))
                else:confirm_lines.append('Pengaturan mingguan tidak berubah.')
                confirmed=await self.view.menu(Page('KONFIRMASI JADWAL PELAYANAN',cards=[('PERIKSA PERUBAHAN',confirm_lines)],choices=[('confirm','Simpan jadwal'),('back','Kembali ke rancangan')],breadcrumb=BREAD))
                if confirmed!='confirm':continue
                try:result=await self.parent.call(flow.publish,plan,confirmed=True)
                except ValueError as exc:
                    await self.message('BELUM TERSIMPAN',str(exc),error=True)
                    # A changed policy cannot be silently discarded or saved.
                    if plan.request.policy:
                        try:await self.parent.call(flow.preview,plan.request)
                        except ValueError:
                            return await self.configure(plan.request,targets,initial_plan=plan)
                    return 'refresh'
                await self.show_saved(plan,result);return None

    async def show_saved(self,plan,result):
        self.last_result=result
        if not self.return_to_day:
            await ScheduleCalendarController(self.parent).choose(plan.request.days[0],saved=result)


CAL_BREAD='Admin / Jadwal & Penugasan / Lihat & Ubah Jadwal'


class ScheduleCalendarController:
    """One stored calendar for viewing, result of save, and contextual creation."""
    def __init__(self,parent):self.parent=parent;self.view=parent.view

    @staticmethod
    def day_status(report,day):
        if day in dict(report.holidays):return 'Hari libur'
        rows=report.on(day)
        n=sum(s.status!='DITUTUP' and bool(s.active) for s in rows)
        if n:return f'{n} shift terjadwal'
        if rows and all(s.status=='DITUTUP' for s in rows):return 'Shift ditutup'
        if rows:return 'Riwayat / belum ada petugas'
        if day<report.observed_at.date():return 'Lewat · tanpa jadwal'
        if day in report.protected:return 'Perlu pemeriksaan jadwal'
        return 'Belum terjadwal'

    async def choose(self,day=None,*,saved=None):
        from ..services import schedule_calendar_service as calendar
        while True:
            report=await self.parent.call(calendar.read_week,day)
            day=report.begin
            table_rows, metrics = week_table(report, self.day_status, DAYS)
            cards = []
            if saved is not None:
                cards.append(('JADWAL BERHASIL DISIMPAN',[f'{len(saved.dates)} hari · {len(saved.daily_ids)} shift · {len(saved.assignment_ids)} penugasan baru','Penugasan tersimpan; bukan tanda petugas sudah hadir.']))
            metric_index = len(cards)
            cards.append((f'{report.begin:%d/%m/%Y} – {report.end:%d/%m/%Y}', []))
            action=await self.view.menu(Page('JADWAL PELAYANAN',cards=cards,
                card_metrics={metric_index: metrics}, table_columns=WEEK_COLUMNS,
                table_rows=table_rows, choices=[(d, f'{DAYS[d.weekday()]}, {d:%d/%m}') for d in report.days]+[
                ('prev','Minggu sebelumnya'),('next','Minggu berikutnya'),('date','Lompat ke tanggal tertentu'),BACK],breadcrumb=CAL_BREAD))
            saved = None
            if action in (None,'back'):return
            if action=='prev':day-=timedelta(days=7)
            elif action=='next':day+=timedelta(days=7)
            elif action=='date':
                v=await self.view.form('PILIH TANGGAL',[Field('day','Tanggal YYYY-MM-DD',str(day))])
                if v is not None:
                    try:
                        target=date.fromisoformat(v['day'].strip())
                        week_bounds(target)
                    except (ValueError, OverflowError):
                        await self.view.menu(Page('TANGGAL TIDAK VALID',notice='Gunakan tanggal YYYY-MM-DD dalam rentang kalender.',error=True,choices=[BACK],breadcrumb=CAL_BREAD))
                        continue
                    day=target
                    await self.day(day)
            elif action in report.days:await self.day(action)

    async def day(self,day):
        from ..services import schedule_calendar_service as calendar
        saved=None
        closed=None
        while True:
            report=await self.parent.call(calendar.read_week,day)
            shifts=report.on(day)
            holiday=day in dict(report.holidays)
            cards=[]
            if saved:cards.append(('JADWAL BERHASIL DISIMPAN',[f'{len(saved.assignment_ids)} penugasan baru.']))
            if closed:cards.append(('SHIFT DITUTUP',[f'{closed[0]} shift · {closed[1]} penugasan dibatalkan.']))
            table_rows, metrics = day_table(shifts)
            metric_index = len(cards)
            cards.append((f'{DAYS[day.weekday()]}, {day:%d/%m/%Y}', [] if shifts else [self.day_status(report,day)]))
            choices=[(('shift',s.shift_id),f'Kelola {s.label}') for s in shifts]
            if holiday:notice='Hari libur resmi; jadwal lama tidak diaktifkan.'
            elif day<report.observed_at.date():notice='Tanggal sudah berlalu; hanya dapat dilihat.'
            elif shifts:
                if all(s.daily_id is not None for s in shifts) and any(s.status=='TERBUKA' and s.active for s in shifts):
                    choices.append(('append','Tambah shift'))
                    notice='Ubah jam melalui detail shift.'
                else:notice='Penambahan shift belum tersedia untuk jadwal lama atau hari yang ditutup.'
            elif day in report.protected:notice='Jadwal perlu pemeriksaan sebelum dibuat.'
            else:
                choices.append(('create','Buat jadwal tanggal ini'));notice=''
            opened=[s for s in shifts if s.status=='TERBUKA']
            if (not holiday and day>=report.observed_at.date() and len(opened)>1
                and all(s.daily_id is not None and s.status in ('TERBUKA','DITUTUP') for s in shifts)
                and all(report.observed_at<=s.deadline for s in opened)):
                choices.append(('close_day','Tutup semua shift'))
            if day>=report.observed_at.date():
                if holiday:
                    choices.append(('replan_holiday','Susun ulang & batalkan libur') if shifts else ('cancel_holiday','Batalkan hari libur'))
                elif all(s.daily_id is not None for s in shifts):choices.append(('holiday','Tetapkan hari libur'))
            action=await self.view.menu(Page('JADWAL HARIAN',cards=cards,card_metrics={metric_index:metrics},
                table_columns=DAY_COLUMNS if shifts else [],table_rows=table_rows,
                choices=choices+[BACK],notice=notice,breadcrumb=CAL_BREAD))
            if action in (None,'back'):return
            closed=None
            if action=='close_day':
                closed=await self.close_day(day)
                if closed is not None:saved=None
            elif action=='holiday':
                if await self.set_holiday(day):saved=None
            elif action=='replan_holiday':
                if await self.replan_holiday(day):saved=None
            elif action=='cancel_holiday':
                if await self.cancel_holiday(day):saved=None
            elif action=='create':
                creator=ScheduleFlowController(self.parent,return_to_day=True)
                await creator.work(flow.Request((day,)),special=True)
                saved=creator.last_result
            elif action=='append':
                result=await self.append(day)
                if result is not None:saved=result
            elif isinstance(action,tuple) and action[0]=='shift':await self.shift(day,action[1])

    async def set_holiday(self,day):
        from ..services import holiday_service as holidays
        value=await self.view.form('TETAPKAN HARI LIBUR',[Field('reason','Alasan hari libur','')])
        if value is None:return False
        try:
            plan=await self.parent.call(holidays.preview,day,value['reason'])
            lines=[f'{day:%d/%m/%Y}',f'{len(plan.closures)} shift ditutup.',
                f'{plan.assignment_count} penugasan dibatalkan.',f'Alasan: {plan.reason}',
                f'Batas: {plan.deadline:%d/%m/%Y %H:%M} WIB',
                'Riwayat tetap ada. Generator melewati tanggal ini.']
            action=await self.view.menu(Page('KONFIRMASI HARI LIBUR',cards=[('DAMPAK',lines)],choices=[('confirm','Tetapkan hari libur'),BACK],breadcrumb=CAL_BREAD))
            if action!='confirm':return False
            await self.parent.call(holidays.save,plan,confirmed=True)
        except ValueError as exc:
            await self.view.menu(Page('HARI LIBUR BELUM DITETAPKAN',notice=str(exc),choices=[BACK],breadcrumb=CAL_BREAD));return False
        return True

    async def cancel_holiday(self,day):
        from ..services import holiday_service as holidays
        value=await self.view.form('BATALKAN HARI LIBUR',[Field('reason','Alasan pembatalan','')])
        if value is None:return False
        try:
            plan=await self.parent.call(holidays.preview_cancel,day,value['reason'])
            lines=[f'{day:%d/%m/%Y}',f'Libur awal: {plan.original_reason}',f'Alasan: {plan.reason}',
                f'Batas: {plan.deadline:%d/%m/%Y %H:%M} WIB',
                'Tidak membuat jadwal otomatis. Susun dan validasi jadwal baru secara eksplisit.']
            action=await self.view.menu(Page('KONFIRMASI PEMBATALAN LIBUR',cards=[('DAMPAK',lines)],choices=[('confirm','Batalkan hari libur'),BACK],breadcrumb=CAL_BREAD))
            if action!='confirm':return False
            await self.parent.call(holidays.save_cancel,plan,confirmed=True)
        except ValueError as exc:
            await self.view.menu(Page('LIBUR BELUM DIBATALKAN',notice=str(exc),choices=[BACK],breadcrumb=CAL_BREAD));return False
        return True

    async def replan_holiday(self,day):
        from ..services import holiday_replan_service as replan
        value=await self.view.form('SUSUN ULANG HARI LIBUR',[Field('reason','Alasan pembatalan','')])
        if value is None:return False
        try:
            plan=await self.parent.call(replan.preview,day,value['reason'])
            action=await self.view.menu(Page('KONFIRMASI ATOMIC REPLAN',cards=[('RENCANA PEMBUKAAN',plan.lines())],choices=[('confirm','Simpan dan batalkan libur'),BACK],breadcrumb=CAL_BREAD))
            if action!='confirm':return False
            await self.parent.call(replan.save,plan,confirmed=True)
        except ValueError as exc:
            await self.view.menu(Page('HARI TETAP LIBUR',notice=str(exc),choices=[BACK],breadcrumb=CAL_BREAD));return False
        return True

    async def close_day(self,day):
        from ..services import day_closure_service as closure
        result=await self.view.form('TUTUP SEMUA SHIFT',[Field('reason','Alasan penutupan','')])
        if result is None:return None
        try:
            plan=await self.parent.call(closure.preview,day,result['reason'])
        except ValueError as exc:
            await self.view.menu(Page('JADWAL BELUM DITUTUP',notice=str(exc),choices=[BACK],breadcrumb=CAL_BREAD));return None
        lines=[f'{day:%d/%m/%Y}',*[f'{p.shift.label} · {p.shift.start:%H:%M}–{format_shift_clock(p.shift.end, end=True)}' for p in plan.plans],
               f'{len(plan.assignment_ids)} penugasan akan dibatalkan.',
               f'{plan.changed_slots} kebutuhan fasilitas menjadi nol.',f'Alasan: {plan.reason}',
               'Riwayat tetap ada. Ini penutupan normal, bukan hari libur resmi.']
        action=await self.view.menu(Page('KONFIRMASI TUTUP SEMUA SHIFT',cards=[('DAMPAK PENUTUPAN',lines)],choices=[('confirm','Tutup semua shift'),BACK],breadcrumb=CAL_BREAD))
        if action!='confirm':return None
        try:return await self.parent.call(closure.save,plan,confirmed=True)
        except ValueError as exc:
            await self.view.menu(Page('JADWAL BELUM DITUTUP',notice=str(exc),choices=[BACK],breadcrumb=CAL_BREAD));return None

    async def append(self,day):
        from ..services import shift_append_service as addition
        notice=''
        while True:
            try:opt=await self.parent.call(addition.options,day)
            except ValueError as exc:
                await self.view.menu(Page('TAMBAH SHIFT PELAYANAN',notice=str(exc),choices=[BACK],breadcrumb=CAL_BREAD));return None
            old=[f'{s.label} | {s.start:%H:%M}–{format_shift_clock(s.end, end=True)} | {s.display_status}' for s in opt.existing]
            blocked=[f'{c.shift.name}: {c.reason}' for c in opt.candidates if c.reason and not any(s.shift_id==c.shift.shift_id for s in opt.existing)]
            choices=[(c.shift.shift_id,f'{c.shift.name} | {c.shift.start:%H:%M}–{format_shift_clock(c.shift.end, end=True)}') for c in opt.candidates if not c.reason]
            # Tuple keys keep renderer numbering and action semantics consistent.
            choices=[(('add',sid),label) for sid,label in choices]
            cards=[('SHIFT YANG SUDAH ADA',[str(day),*old])]
            if blocked:cards.append(('JAM YANG TIDAK TERSEDIA',blocked))
            action=await self.view.menu(Page('TAMBAH SHIFT PELAYANAN',cards=cards,choices=choices+[BACK],notice=notice or ('Tidak ada pilihan jam yang memenuhi aturan.' if not choices else ''),breadcrumb=CAL_BREAD,pinned=True))
            if action in (None,'back'):return None
            try:plan=await self.parent.call(addition.preview,day,action[1])
            except ValueError as exc:notice=str(exc);continue
            d=plan.proposal;names=dict(plan.names)
            selected=flow.proposed(d);missing=sum(f.user_id is None for s in d.shifts for f in s.facilities)
            counts=[sum(f.role==r for _,f in selected) for r in ('LOKET','POLI','DOKTER')]
            lines=[str(day),f'{d.shifts[0].shift.name} | {d.shifts[0].shift.start:%H:%M}–{format_shift_clock(d.shifts[0].shift.end, end=True)}' if d.shifts else d.state,
                   f'{counts[0]} Loket · {counts[1]} Poli · {counts[2]} Dokter',f'{missing} fasilitas tidak terisi.',*d.notes,*(s.reason for s in d.shifts if s.reason),
                   'Jadwal lama tidak berubah.']
            if plan.options.index is not None:lines.append(f'Nomor shift baru: {plan.options.index:02d}.')
            while True:
                choices=([('save','Simpan jadwal pelayanan')] if addition.saveable(plan) else [])+[('detail','Lihat rincian petugas'),BACK]
                action=await self.view.menu(Page('PERIKSA JADWAL PELAYANAN',cards=[('SHIFT TAMBAHAN',lines)],choices=choices,breadcrumb=CAL_BREAD))
                if action in (None,'back'):break
                if action=='detail':
                    await self.parent.list_pages(f'RINCIAN · {day}',detail_lines(d,names));continue
                if action=='save' and addition.saveable(plan):
                    confirm=await self.view.menu(Page('KONFIRMASI JADWAL PELAYANAN',cards=[('PERIKSA PERUBAHAN',lines)],choices=[('confirm','Simpan jadwal'),('back','Kembali ke rancangan')],breadcrumb=CAL_BREAD))
                    if confirm!='confirm':continue
                    try:return await self.parent.call(addition.save,plan,confirmed=True)
                    except ValueError as exc:notice=str(exc);break

    async def shift(self,day,shift_id):
        from ..services import schedule_calendar_service as calendar
        while True:
            report=await self.parent.call(calendar.read_week,day)
            s=next((s for s in report.on(day) if s.shift_id==shift_id),None)
            if s is None:return
            l,p,d=s.counts
            lines=[str(day),f'{s.start:%H:%M}–{format_shift_clock(s.end, end=True)} WIB · {s.display_status}',f'Loket: {l} petugas · Poli: {p} petugas · Dokter: {d} petugas',f'Batas perubahan normal: {s.deadline:%d/%m/%Y %H:%M} WIB']
            if s.index is None:lines.append('Nomor shift harian belum ditetapkan.')
            if s.period_status=='DRAFT':lines.append('Penugasan tersimpan; periode belum terbit resmi.')
            choices=[('staff','Lihat penugasan petugas')]
            if day not in dict(report.holidays) and s.daily_id is not None and s.status=='TERBUKA' and report.observed_at<=s.deadline:
                choices.append(('edit_time','Ubah jam shift'))
                choices.append(('close','Tutup shift'))
            action=await self.view.menu(Page(f'KELOLA {s.label.upper()}',cards=[('DETAIL SHIFT',lines)],choices=choices+[BACK],breadcrumb=CAL_BREAD))
            if action in (None,'back'):return
            if action=='staff':
                details=[f"{a['full_name']} · {a['duty_type']} · {a['location']} · {a['status']}" for a in s.assignments]
                await self.view.menu(Page('PENUGASAN PETUGAS',cards=[(s.label,details or ['Belum ada petugas.'])],choices=[BACK],breadcrumb=CAL_BREAD))
            elif action=='edit_time':
                from .admin_shift_time_edit import edit
                await edit(self,s,CAL_BREAD)
            elif action=='close':
                await self.close_shift(s)

    async def close_shift(self,shift):
        from ..services import shift_closure_service as closure
        result=await self.view.form('TUTUP SHIFT',[Field('reason','Alasan penutupan','')])
        if result is None:return
        try:
            plan=await self.parent.call(closure.preview,shift.day,shift.daily_id,result['reason'])
        except ValueError as exc:
            await self.view.menu(Page('SHIFT BELUM DITUTUP',notice=str(exc),choices=[BACK],breadcrumb=CAL_BREAD));return
        lines=[f'{shift.day:%d/%m/%Y} · {shift.label}',f'{shift.start:%H:%M}–{format_shift_clock(shift.end, end=True)} WIB',
               f'{len(plan.assignment_ids)} penugasan akan dibatalkan (riwayat tetap ada).',
               f'{sum(x.old_needed!=0 for x in plan.slots)} kebutuhan fasilitas menjadi nol.',
               f'Alasan: {plan.reason}', 'Master, pengaturan rutin, tanggal lain dan data pasien tidak diubah.']
        action=await self.view.menu(Page('KONFIRMASI TUTUP SHIFT',cards=[('DAMPAK PENUTUPAN',lines)],choices=[('confirm','Tutup shift'),BACK],breadcrumb=CAL_BREAD))
        if action!='confirm':return
        try:
            await self.parent.call(closure.save,plan,confirmed=True)
        except ValueError as exc:
            await self.view.menu(Page('SHIFT BELUM DITUTUP',notice=str(exc),choices=[BACK],breadcrumb=CAL_BREAD))
