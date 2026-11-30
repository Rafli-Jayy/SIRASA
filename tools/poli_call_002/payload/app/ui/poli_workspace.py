"""UI Poli berbasis Workspace Loket. Service tetap otoritas transaksi."""
from .loket_workspace import Choice, Page, card_lines, metric_lines
from .menu_clinical import (Controller, BACK, LOGOUT, can_work, summary, line,
                            clock, doctor_label, s, call_label, WIB)
from .poli_motion import ACTIVE, RECEIPT, ABSENCE, marker

BACK_DASH = Choice('Kembali ke Dashboard Poli','back')


def stamp(value):
    return value.astimezone(WIB).strftime('%H:%M:%S WIB') if value is not None else '—'


def upcoming(data, limit=3):
    """Read-only projection with the same priority selection as call_next."""
    if 'recent_categories' not in data:
        return []  # never invent priority history
    rows = list(data['patients']); recent = list(data['recent_categories']); result = []
    for _ in range(limit):
        row = s.select_patient(rows, recent, data['duty']['now'])
        if row is None:
            break
        result.append(row)
        rows = [r for r in rows if r['queue_id'] != row['queue_id']]
        recent = [row['category'], *recent[:1]]
    return result


def call_allowed(data):
    return can_work(data) and s.select_doctor(data['doctors']) is not None and bool(upcoming(data,1))


def reason(data):
    if not can_work(data):
        return 'Penugasan belum aktif untuk pelayanan.', 'warning', None
    if not upcoming(data,1):
        if any(r['status']=='DITANGGUHKAN' and r['call_cycles']<3 for r in data['patients']):
            return 'Ada pasien ditangguhkan; aktifkan kembali jika hadir.', 'muted', 'recall'
        if 'recent_categories' not in data:
            return 'Urutan belum dapat dipastikan.', 'warning', None
        return 'Tidak ada pasien siap dipanggil.', 'muted', 'empty'
    if s.select_doctor(data['doctors']) is None:
        return 'Menunggu dokter siap.', 'warning', 'doctor'
    return 'Siap memanggil pasien berikutnya.', 'success', 'ready'


def metrics(data):
    rows = data['patients']
    waiting = [r for r in rows if r['status']=='MENUNGGU']
    return metric_lines('ANTREAN POLI INI · SHIFT PENUGASAN',[
        line(f"Reguler menunggu: {sum(r['category']=='REGULER' for r in waiting)}",'number'),
        line(f"Prioritas menunggu: {sum(r['category']=='PRIORITAS' for r in waiting)}",'warning'),
        line(f"Ditangguhkan: {sum(r['status']=='DITANGGUHKAN' for r in rows)}",'number')])


def doctors_card(data, *, detailed=False):
    rows = data['doctors']
    ready = sum(s.select_doctor([r]) is not None for r in rows)
    labels = [doctor_label(r) for r in rows]
    if detailed:
        busy = [line(f"Dialokasikan: {labels.count('Dialokasikan')}",'number'),
                line(f"Memeriksa: {labels.count('Memeriksa')}",'number')]
    else:
        busy = [line(f"Sibuk: {labels.count('Dialokasikan')+labels.count('Memeriksa')}",'number')]
    return metric_lines('KESIAPAN DOKTER · SHIFT PENUGASAN',[
        line(f'Siap: {ready}','success'),*busy,
        line(f"Istirahat: {labels.count('Istirahat')}",'warning')])

def active_card(data, row=None, *, detail=False):
    calls = [r for r in data['patients'] if r['status']=='DIPANGGIL']
    if row is None and calls:
        row = calls[0]
    if row is None:
        label,style,kind = reason(data)
        return card_lines(ACTIVE,[line('— — —','number'),line('Belum ada pasien dipanggil','muted'),
                                  marker(kind,label) if kind else line(label,style)])
    status = 'DIPANGGIL' if row['status']=='DIPANGGIL' else ('SEDANG DIPERIKSA' if row['examination_id'] else 'DISERAHKAN KE DOKTER')
    lines = [line(f"{row['daily_number']:03d}",'number'),line(f"{row['category']} · {status}",'title'),
             line(row['room_name'] or data['duty']['clinic_name']),line(f"Siklus {row['call_cycles']}/3 · Panggilan {row.get('attempt_number') or 0}/3 · {stamp(row['called_at'])}",'muted')]
    if row['status']=='DIPANGGIL':
        lines.append(marker('waiting','Menunggu kehadiran'))
        if row.get('voice') is not None:
            color,label=call_label(row['voice']);lines.append(('voice:'+color,label))
    if not detail and len(calls)>1:
        lines.append(line(f'{len(calls)} panggilan aktif di Poli ini · lihat menu pelayanan','muted'))
    return card_lines(ACTIVE,lines)


def preview_card(data):
    rows = upcoming(data)
    lines = [line(f"{i}.  {r['daily_number']:03d}  ·  {r['category']}",
                  'warning' if r['category']=='PRIORITAS' else 'number') for i,r in enumerate(rows,1)]
    if not lines:
        lines = [line('Belum ada pasien siap dipanggil' if 'recent_categories' in data else 'Urutan belum dapat dipastikan','muted')]
    lines.append(line('Perkiraan · dapat berubah','muted'))
    return card_lines('ANTREAN SELANJUTNYA',lines)


def status_lines(data):
    d=data['duty'];state=data['state']; now=d['now']
    if state=='SOFT':label='SOFT CLOSING · selesaikan kewajiban shift asal';style='warning'
    elif d.get('checkout_seconds') is not None:label=f"Auto check-out: {d['checkout_seconds']} detik";style='warning'
    elif state=='PREP':label='Persiapan H-15 · belum boleh melayani';style='warning'
    elif d['checked_out_at'] is not None:label='Sudah check-out';style='warning'
    elif state=='OPEN' and d['attendance_id'] is None:label='Belum check-in';style='warning'
    elif state=='OPEN' and d['availability']=='ISTIRAHAT':
        remaining=max(0,int((d['rest_until']-now).total_seconds())) if d['rest_until'] else None
        label='Istirahat'+(f' · {remaining//60:02d}:{remaining%60:02d}' if remaining is not None else '');style='warning'
    elif can_work(data):label='Siap melayani · '+clock(d);style='success'
    else:label='Penugasan tidak tersedia untuk pelayanan';style='warning'
    return [line(label,style)]


def dashboard(data, notice=''):
    d=data['duty'];choices=[]
    if d['attendance_id'] is None and data['state'] in ('PREP','OPEN'):
        choices.append(Choice('Check-in','checkin'))
    choices += [Choice('01  Pemanggilan & Verifikasi Pasien','patients'),Choice('02  Monitoring Antrean Poli','queue'),
                Choice('03  Monitoring Dokter','monitor'),Choice('04  Shift & Penugasan Poli','shift'),Choice('05  Layar Antrean','public')]
    lines=status_lines(data)+metrics(data)+active_card(data)+preview_card(data)+doctors_card(data)+[line('MENU PELAYANAN','title')]
    return Page('Dashboard Poli',lines,choices+[BACK,LOGOUT],(d['assignment_id'],data['state'],d['availability'],d['checked_out_at']),data,notice,speaker=data.get('speaker'))


def patient_page(data, notice=''):
    choices=[]
    if call_allowed(data):choices.append(Choice('Panggil pasien berikutnya','next'))
    for r in data['patients']:
        if r['status'] in ('DIPANGGIL','DILAYANI'):
            choices.append(Choice(f"{r['daily_number']:03d} · {r['room_name'] or '—'} · {r['status']}",('patient',r['queue_id'])))
    if can_work(data) and any(r['status']=='DITANGGUHKAN' and 1<=r['call_cycles']<3 for r in data['patients']):
        choices.append(Choice('Antrean ditangguhkan · aktifkan kembali','suspended'))
    lines=status_lines(data)+metrics(data)+active_card(data)+[line('Panggil  ›  Hadir  ›  Verifikasi  ›  Serahkan','number')]
    if any(r['status']=='DIPANGGIL' for r in data['patients']):
        lines.append(line('Pilih nomor aktif untuk melanjutkan konfirmasi.','muted'))
    return Page('01 / Pemanggilan & Verifikasi',lines,choices+[BACK_DASH],data['duty']['assignment_id'],data,notice,speaker=data.get('speaker'))


def detail_page(data, qid, notice='', motion=''):
    row=next((r for r in data['patients'] if r['queue_id']==qid),None)
    if row is None:
        return Page('Pasien tidak aktif',[line('Data pasien berubah. Pilih kembali.','warning')],[BACK],None,None,notice)
    choices=[]
    if can_work(data) and row['status']=='DIPANGGIL':
        choices=[Choice('Pasien Hadir','arrive'),Choice('Pasien Belum Hadir','absent')]
    lines=status_lines(data)+active_card(data,row,detail=True)+[line('✓ Panggil  › Hadir  · Verifikasi  · Serahkan','number')]
    if not choices:lines.append(line('Tindakan tidak tersedia; periksa status penugasan/pasien.','muted'))
    return Page('Konfirmasi Kehadiran Pasien',lines,choices+[BACK],(qid,row['call_cycles'],row['status'],row['call_id']),row,notice,motion=motion,speaker=data.get('speaker'))


def absence_page(row):
    attempt=row.get('attempt_number')
    actions=[]
    voice=row.get('voice') or {}
    if attempt in (1,2,3) and row.get('call_id') is not None:
        label='Panggil ulang nomor ini' if attempt<3 else 'Tandai terlewat'
        action='recall' if attempt<3 else 'miss'
        actions.append(Choice(label,action))
        if voice.get('state')!='DIPUTAR':
            actions.append(Choice(label+' setelah konfirmasi suara manual','manual_'+action))
    lines=card_lines(ACTIVE,[line(f"{row['daily_number']:03d}",'number'),
                line(f"Siklus {row['call_cycles']}/3 · Panggilan {attempt or '—'}/3"),
                line('Panggilan ulang menggunakan nomor dan ruang yang sama.','muted')])
    return Page('Pasien Belum Hadir',lines,actions+[BACK])


def suspended_page(data,index=0):
    rows=[r for r in data['patients'] if r['status']=='DITANGGUHKAN' and 1<=r['call_cycles']<3]
    last=max(0,(len(rows)-1)//5);index=max(0,min(index,last)); visible=rows[index*5:index*5+5]
    lines=[line(f"{r['daily_number']:03d} · {r['category']} · Siklus {r['call_cycles']}/3",'number') for r in visible]
    choices=[Choice(f"Aktifkan {r['daily_number']:03d}",('activate',r['queue_id'],r['call_cycles'])) for r in visible] if can_work(data) else []
    if index:choices.append(Choice('Halaman sebelumnya','prev'))
    if index<last:choices.append(Choice('Halaman berikutnya','next'))
    return Page('Antrean Ditangguhkan',card_lines('PASIEN DITANGGUHKAN',lines or [line('Tidak ada antrean ditangguhkan.','muted')])+[line(f'Halaman {index+1}/{last+1}','muted')],choices+[BACK],index,index)


def verification(row):
    return Page('Verifikasi Identitas Pasien',card_lines(ACTIVE,[line(f"{row['daily_number']:03d}",'number'),
                line(row['room_name'] or '—'),marker('verify','Periksa identitas pasien')])+
                card_lines('IDENTITAS PASIEN',[line(f"ID simulasi: {row['simulated_nik']}"),line(f"Nama: {row['full_name']}")])+
                [line('✓ Panggil  ✓ Hadir  › Verifikasi  · Serahkan','number')],
                [Choice('Identitas sesuai · Serahkan pasien','yes'),Choice('Kembali ke konfirmasi kehadiran','back')])


def receipt(row, *, absent=None, motion='', data=None):
    if absent is None:
        title='Serah Terima Berhasil';heading=RECEIPT
        lines=[line(f"{row['daily_number']:03d}",'number'),line(row['room_name'] or '—'),marker('success','Identitas sesuai · serah terima tercatat'),line('Lanjutkan monitoring status dokter.','muted')]
    else:
        title='Hasil Konfirmasi Ketidakhadiran';heading=ABSENCE
        lines=[line(f"{row['daily_number']:03d}",'number'),marker('absent',str(absent))]
    choices=[Choice('Panggil pasien berikutnya','next')] if absent is None and data is not None and call_allowed(data) else []
    return Page(title,card_lines(heading,lines),choices+[Choice('Kembali ke halaman pemanggilan','back')],motion=motion)


def queue_page(data,index=0):
    rows=data['patients']  # urutan repository, bukan janji urutan panggilan
    last=max(0,(len(rows)-1)//5); index=min(index,last)
    lines=[]
    for r in rows[index*5:index*5+5]:
        state=r['status'].title()
        if r['status']=='DILAYANI':state='Memeriksa' if r['examination_id'] else 'Diserahkan'
        lines.append(line(f"{r['daily_number']:03d} · {r['category']} · {state}",'number'))
        if r['status']=='DITANGGUHKAN':
            lines.append(line('Aktifkan kembali setelah pasien hadir.','muted'))
    choices=([Choice('Halaman sebelumnya','prev')] if index else [])+([Choice('Halaman berikutnya','next')] if index<last else [])+[BACK_DASH]
    return Page('02 / Monitoring Antrean Poli',metrics(data)+card_lines('DAFTAR PASIEN AKTIF',lines or [line('Tidak ada pasien aktif','muted')])+[line(f'Halaman {index+1}/{last+1}','muted')],choices,index,index)


def monitor_page(data,index=0):
    rows=data['doctors'];last=max(0,(len(rows)-1)//4);index=min(index,last);lines=[]
    for r in rows[index*4:index*4+4]:
        state=doctor_label(r)
        lines += card_lines(r['room_name'],[line(r['doctor_name']),line(state,'success' if state=='Siap' else 'warning' if state in ('Istirahat','Belum siap','Belum check-in') else 'number')])
    choices=([Choice('Halaman sebelumnya','prev')] if index else [])+([Choice('Halaman berikutnya','next')] if index<last else [])+[BACK_DASH]
    return Page('03 / Monitoring Dokter',doctors_card(data,detailed=True)+(lines or [line('Belum ada penugasan dokter yang terlihat.','muted')])+[line(f'Halaman {index+1}/{last+1}','muted')],choices,index,index)


class PoliController(Controller):
    async def run(self):
        while True:
            def load():
                duties=s.list_duties(self.session)
                choices=[Choice(f"{d['work_date']:%d/%m} · {d['clinic_name']} · {d['shift_name']} · {clock(d)}",d['assignment_id']) for d in duties]
                return Page('Pilih Penugasan Poli',[line('Pilih penugasan sesuai jadwal.' if choices else 'Belum ada penugasan. Hubungi Admin.')],choices+[LOGOUT],tuple(d['assignment_id'] for d in duties),duties,self.notice)
            action,duties=await self.live('Pilih Penugasan Poli',load)
            if action in (None,'back','logout'):return
            selected=next((d for d in duties if d['assignment_id']==action),None)
            if selected is None:continue
            self.view.location=selected['clinic_name'];self.view.shift=selected['shift_name']
            if await self.work(action)=='logout':return

    async def work(self,ident):
        while True:
            def load():
                data=self.data(ident)
                return dashboard(data,self.notice)
            action,data=await self.live('Dashboard Poli',load)
            if action in (None,'back','logout'):return action
            d=data['duty'];self.view.location=d['clinic_name'];self.view.shift=d['shift_name']
            if action=='checkin':
                if await self.confirm('Konfirmasi Check-in',summary(data)):await self.action(s.check_in,ident)
            elif action=='patients':await self.patients(ident)
            elif action in ('monitor','queue'):await self.pages(ident,monitor_page if action=='monitor' else queue_page)
            elif action=='public':
                def public():
                    rows=s.public_screen(self.session,ident)
                    return Page('Layar Antrean Poli',card_lines('PANGGILAN TERAKHIR',[line(f"{r['ticket_number']} · {r['room_name']}",'number') for r in rows] or [line('Belum ada panggilan.')]),[BACK_DASH],ident)
                await self.live('Layar Antrean Poli',public)
            elif action=='shift':await self.shift(ident)

    async def pages(self,ident,build):
        index=0
        while True:
            action,current=await self.live('Monitoring Poli',lambda:build(self.data(ident),index))
            if action not in ('next','prev'):return
            index=max(0,current+(1 if action=='next' else -1))

    async def patients(self,ident):
        next_requested=False
        while True:
            if next_requested:
                action='next';next_requested=False
            else:
                action,data=await self.live('Pemanggilan Poli',lambda:patient_page(self.data(ident),self.notice))
            if action in (None,'back'):return
            if action=='next':
                ok,result=await self.action(s.call_next,ident)
                if ok:next_requested=(await self.detail(ident,result['queue_id'],called=True))=='next'
            elif action=='suspended':await self.suspended(ident)
            elif isinstance(action,tuple) and action[0]=='patient':
                next_requested=(await self.detail(ident,action[1]))=='next'

    async def suspended(self,ident):
        index=0
        while True:
            action,current=await self.live('Antrean Ditangguhkan',lambda:suspended_page(self.data(ident),index))
            if action in (None,'back'):return
            if action in ('next','prev'):
                index=max(0,current+(1 if action=='next' else -1));continue
            if isinstance(action,tuple) and action[0]=='activate':
                if await self.confirm('Aktifkan kembali pasien yang sudah hadir?',[line('Nomor tetap sama; posisi di akhir antrean sejenis.')]):
                    await self.action(s.reactivate,ident,action[1],action[2])

    async def detail(self,ident,qid,*,called=False):
        first=called
        while True:
            def load():return detail_page(self.data(ident),qid,self.notice,'call' if first else '')
            # Motion only for the first entry after a confirmed call, not polling.
            action,row=await self.live('Konfirmasi Kehadiran',load)
            first=False
            if action in (None,'back'):return
            cycle=row['call_cycles']
            if action=='arrive':
                answer,_=await self.view.menu(verification(row))
                if answer!='yes':continue
                ok,_=await self.action(s.confirm_arrival,ident,qid,cycle,(row['simulated_nik'],row['full_name']))
                if ok:
                    answer,_=await self.live('Serah Terima Berhasil',lambda:receipt(row,motion='success',data=self.data(ident)))
                    return answer
            elif action=='absent':
                decision,_=await self.view.menu(absence_page(row))
                if decision in (None,'back'):continue
                manual=decision.startswith('manual_')
                if manual and not await self.confirm('Konfirmasi panggilan manual?',[line('Pastikan nomor telah dipanggil secara manual.')]):continue
                if decision in ('recall','manual_recall'):
                    ok,_=await self.action(s.recall_current,ident,qid,cycle,row['call_id'],manual=manual)
                    first=ok
                elif decision in ('miss','manual_miss'):
                    if not await self.confirm('Konfirmasi pasien terlewat?',[line(f"Siklus {cycle}/3; alokasi Dokter dilepas.")]):continue
                    ok,result=await self.action(s.mark_absent,ident,qid,cycle,row['call_id'],manual=manual)
                    if ok:
                        self.notice=result
                        await self.view.menu(receipt(row,absent=result,motion='absent'));return
