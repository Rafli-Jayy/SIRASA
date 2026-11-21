"""Halaman generator jadwal dengan renderer 020B, tanpa SQL di UI."""
from datetime import datetime, timedelta, timezone, time
from .admin_workspace import Page, Field
from .admin_dashboards import metrics, BLUE, GREEN, GRAY, bars
from collections import Counter
from ..utils.formatters import date_label

BACK=('back','Kembali')
BREAD='Admin / Jadwal & Penugasan'


def today_wib():
    return datetime.now(timezone(timedelta(hours=7))).date()


def result_text(result):
    p=result.plan
    if p.conflicts:
        return f'{p.conflicts} konflik ditemukan. Tidak ada data dibuat. Buka Generate Penugasan untuk rincian.'
    return f'{result.assignments} penugasan dan {result.sessions} sesi baru; {p.existing} sudah ada, {p.skipped} dilewati.'


def plan_page(plan):
    return Page('PREVIEW GENERATE PENUGASAN',cards=[('HASIL PEMERIKSAAN',[
        f'{date_label(plan.begin)} – {date_label(plan.end)}',
        f'Sesi Poli baru: {len(plan.sessions)}','Data lama tidak ditimpa.'])],
        card_metrics={0:[('Baru',plan.new,'class:number'),('Sudah ada',plan.existing,'class:success'),('Dilewati',plan.skipped,'class:muted'),('Konflik',plan.conflicts,'class:warning')]},
        choices=[('details','Lihat rincian penugasan'),('sessions','Lihat rencana sesi Poli')]+([] if plan.conflicts else [('confirm','Generate penugasan & sesi')])+[BACK],
        notice='Konflik harus diselesaikan terlebih dahulu. Tidak ada data ditulis.' if plan.conflicts else '',error=bool(plan.conflicts),breadcrumb=BREAD,compact=True,pinned=True)


class ScheduleController:
    def __init__(self, parent): self.p=parent

    async def auto(self):
        result=await self.p.call('schedule_generate')
        if result.plan.conflicts or result.assignments or result.sessions:
            await self.p.message('GENERATE JADWAL OTOMATIS',result_text(result),success=not result.plan.conflicts,error=bool(result.plan.conflicts))

    async def range_form(self,title):
        day=today_wib()
        return await self.p.view.form(title,[Field('begin','Tanggal awal (YYYY-MM-DD)',day.isoformat()),Field('end','Tanggal akhir (YYYY-MM-DD)',(day+timedelta(days=6)).isoformat())])

    async def generate(self):
        values=await self.range_form('GENERATE PENUGASAN')
        if values is None:return
        plan=await self.p.call('schedule_preview',values['begin'],values['end'])
        while True:
            action=await self.p.view.menu(plan_page(plan))
            if action in (None,'back'):return
            if action=='details':await self.details(plan)
            elif action=='sessions':
                await self.paginated('RENCANA SESI POLI',[(str(key[0]),*label) for key,label in zip(plan.sessions,plan.session_labels)], [('date','Tanggal',12,10,False),('clinic','Poli',24,10,False),('shift','Shift',22,8,False)])
            elif action=='confirm' and not plan.conflicts:
                check=await self.p.view.menu(Page('KONFIRMASI GENERATE',cards=[('SIMPAN PENUGASAN',[f'{plan.new} penugasan baru',f'{len(plan.sessions)} sesi Poli baru','Tidak membuat kehadiran atau tiket.'])],choices=[BACK,('yes','Ya, generate')],breadcrumb=BREAD))
                if check=='yes':
                    result=await self.p.call('schedule_generate',str(plan.begin),str(plan.end),plan)
                    await self.p.message('HASIL GENERATE',result_text(result),success=not result.plan.conflicts,error=bool(result.plan.conflicts))
                    return

    async def details(self,plan):
        rows=[(str(e.row['work_date']),e.row['staff'],e.row['shift'],e.row['location'],e.status,e.reason) for e in plan.entries]
        await self.paginated('RINCIAN RENCANA',rows,[('date','Tanggal',12,10,False),('staff','Petugas',23,13,False),('shift','Shift',14,8,True),('location','Lokasi',18,10,True),('status','Status',12,10,False),('reason','Keterangan',25,12,True)])

    async def sessions(self):
        values=await self.range_form('SESI PELAYANAN POLI')
        if values is None:return
        rows=await self.p.call('schedule_sessions',values['begin'],values['end'])
        active=sum(r['active'] for r in rows)
        now=datetime.now(timezone(timedelta(hours=7)))
        running=sum(r['active'] and r['service_date']==now.date() and time.fromisoformat(str(r['start_time']))<=now.time().replace(tzinfo=None)<time.fromisoformat(str(r['end_time'])) for r in rows)
        summary=metrics(('Total sesi',len(rows),BLUE),('Aktif',active,GREEN),('Nonaktif',len(rows)-active,GRAY),('Dalam jam sesi',running,BLUE))
        notes=['Rentang: '+values['begin']+' – '+values['end'],*bars(sorted(Counter(r['clinic_name'] for r in rows).items())[:6]), 'Aktif = master Poli dan shift aktif, bukan kesiapan dokter.']
        await self.paginated('SESI PELAYANAN POLI',[(str(r['service_date']),r['clinic_name'],r['shift'],str(r['start_time'])[:5],str(r['end_time'])[:5],'Aktif' if r['active'] else 'Nonaktif') for r in rows], [('date','Tanggal',12,10,False),('clinic','Poli',23,12,False),('shift','Shift',17,8,True),('start','Mulai',6,5,True),('end','Selesai',7,7,True),('status','Status',9,8,False)],summary=summary,notes=notes)

    async def paginated(self,title,rows,columns,summary=None,notes=None,breadcrumb=BREAD):
        page=0;size=6
        def make_page(start,stop,cap):
            chunk=rows[start:stop];values=[dict(zip([c[0] for c in columns],r)) for r in chunk]
            total=max(1,(len(rows)+cap-1)//cap)
            choices=[(i,'Rincian') for i in range(len(chunk))]
            if start:choices.append(('prev','Halaman sebelumnya'))
            if stop<len(rows):choices.append(('next','Halaman berikutnya'))
            return Page(title,cards=[('DAFTAR DATA',[f'{len(rows)} data · Halaman {start//cap+1}/{total}', 'Pilih baris untuk rincian.' if rows else 'Belum ada data.',*(notes or [])])],card_metrics={0:summary} if summary else {},choices=choices+[BACK],table_columns=columns,table_rows={i:(start+i+1,r) for i,r in enumerate(values)},empty=not rows,breadcrumb=breadcrumb,compact=True)
        while True:
            old_size=size
            if hasattr(self.p.view,'table_capacity'):size=self.p.view.table_capacity(make_page,len(rows))
            if size!=old_size:page=page*old_size//size
            total=max(1,(len(rows)+size-1)//size);page=min(page,total-1)
            chunk=rows[page*size:(page+1)*size]
            values=[dict(zip([c[0] for c in columns],r)) for r in chunk]
            show=getattr(self.p.view,'table_menu',self.p.view.menu)
            action=await show(make_page(page*size,page*size+len(chunk),size))
            if action in (None,'back'):return
            if action=='prev':page-=1
            elif action=='next':page+=1
            elif isinstance(action,int):
                await self.p.view.menu(Page('RINCIAN',cards=[('INFORMASI',[f'{label}: {values[action][key]}' for key,label,*_ in columns])],card_kinds={0:'info'},choices=[BACK],breadcrumb=breadcrumb))
