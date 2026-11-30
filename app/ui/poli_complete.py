"""Poli V4 adaptive UI; existing clinical service remains transaction authority."""
import asyncio
from datetime import timedelta
from time import monotonic
from .loket_workspace import Workspace, Choice, _wrap, _width, _fr_center
from .menu_clinical import BACK, LOGOUT, can_work, clock, doctor_label, s, call_label, WIB
from .poli_workspace import PoliController as BaseController, upcoming, reason, call_allowed, status_lines, stamp
from .poli_layout import PoliPage, render, rows_for, pad, line, clean
from .poli_motion_complete import FRAMES, INTERVAL
from ..services.checkout_rules import clinical_checkout_block

BACK_DASH = Choice('Kembali ke Dashboard Poli','back')
QUEUE_FILTERS = ('Semua','Menunggu','Dipanggil','Ditangguhkan','Diserahkan','Memeriksa')
DOCTOR_FILTERS = ('Semua','Siap','Dialokasikan','Memeriksa','Istirahat','Belum siap','Belum check-in','Check-out','Di luar shift / tidak tersedia','Tidak tersedia')


def status(r):
    return {'MENUNGGU':'Menunggu','DIPANGGIL':'Dipanggil','DITANGGUHKAN':'Ditangguhkan','DILAYANI':'Memeriksa' if r.get('examination_id') is not None else 'Diserahkan'}.get(r['status'],r['status'])


def patient(r):
    voice=r.get('voice')
    return dict(number=f"{r['daily_number']:03d}",category=r['category'],room=r.get('room_name') or '—',cycle=r['call_cycles'],attempt=r.get('attempt_number'),called_at=stamp(r.get('called_at')),status=status(r),deferred=r['status']=='DITANGGUHKAN',playing=bool(voice and voice.get('state')=='DIPROSES' and voice.get('phase')=='PLAYING'),voice_label=call_label(voice) if voice else ('muted','Status panggilan belum diketahui') if r['status']=='DIPANGGIL' else None)


def make_page(title,kind,payload,choices,*,context=None,data=None,notice='',error=False,speaker=None,event='',event_key=None):
    # A stable visible signature also lets the inherited poll detect changes in
    # custom payload. The voice labels retain fast polling semantics.
    voices=[]
    for r in [*payload.get('active',[]),payload.get('patient',{})]:
        if r.get('voice_label'):
            color,label=r['voice_label'];voices.append(('voice:'+color,label))
    return PoliPage(title=title,lines=voices,choices=choices,context=context,data=data,notice=notice,speaker=speaker,kind=kind,payload=payload,notice_error=error,event=event,event_key=event_key)


def ready_metrics(data):
    doctors=data['doctors']; labels=[doctor_label(r) for r in doctors]
    ready=sum(s.select_doctor([r]) is not None for r in doctors)
    busy=labels.count('Dialokasikan')+labels.count('Memeriksa'); rest=labels.count('Istirahat')
    return [('Siap',ready,'success'),('Sibuk',busy,'number'),('Istirahat',rest,'warning'),('Lainnya',max(0,len(doctors)-ready-busy-rest),'muted')]


def dashboard(data,notice='',error=False,event=''):
    d=data['duty']; rows=data['patients']; waiting=[r for r in rows if r['status']=='MENUNGGU']
    active=[patient(r) for r in rows if r['status']=='DIPANGGIL']; selected=upcoming(data)
    payload=dict(status=status_lines(data)[0],metric_title='ANTREAN POLI INI · SHIFT PENUGASAN',metrics=[('Reguler menunggu',sum(r['category']=='REGULER' for r in waiting),'number'),('Prioritas menunggu',sum(r['category']=='PRIORITAS' for r in waiting),'warning'),('Ditangguhkan',sum(r['status']=='DITANGGUHKAN' for r in rows),'number')],active=active,upcoming=[patient(r) for r in selected],reason=reason(data),doctor_metrics=ready_metrics(data))
    choices=[]
    if d['attendance_id'] is None and data['state'] in ('PREP','OPEN'):choices.append(Choice('Check-in','checkin'))
    choices += [Choice('01  Pemanggilan & Verifikasi Pasien','patients'),Choice('02  Monitoring Antrean Poli','queue'),Choice('03  Monitoring Dokter','monitor'),Choice('04  Shift & Penugasan Poli','shift'),Choice('05  Layar Antrean','public'),BACK,LOGOUT]
    return make_page('Dashboard Poli','dashboard',payload,choices,context=(d['assignment_id'],data['state'],d['availability'],d['checked_out_at']),data=data,notice=notice,error=error,speaker=data.get('speaker'),event=event)


def paginate(rows,index,size):
    last=max(0,(len(rows)-1)//size); index=max(0,min(index,last))
    return rows[index*size:(index+1)*size],index,last


def page_choices(index,last):
    return ([Choice('Halaman sebelumnya','prev')] if index else [])+([Choice('Halaman berikutnya','page_next')] if index<last else [])


def calling(data,index=0,notice='',error=False,*,size=4):
    d=data['duty'];rows=data['patients'];active=[r for r in rows if r['status'] in ('DIPANGGIL','DILAYANI')];shown,index,last=paginate(active,index,size)
    choices=[Choice('Panggil pasien berikutnya','next')] if call_allowed(data) else []
    choices.extend(Choice(f"{r['daily_number']:03d} · {r.get('room_name') or '—'} · {status(r)}",('patient',r['queue_id'])) for r in shown)
    if can_work(data) and any(r['status']=='DITANGGUHKAN' and 1<=r['call_cycles']<3 for r in rows):
        choices.append(Choice('Antrean ditangguhkan · aktifkan kembali','suspended'))
    doctor=s.select_doctor(data['doctors']); payload=dict(status=status_lines(data)[0],metrics=[('Menunggu',sum(r['status']=='MENUNGGU' for r in rows),'number'),('Dipanggil',sum(r['status']=='DIPANGGIL' for r in rows),'number'),('Dokter siap',ready_metrics(data)[0][1],'success')],active=[patient(r) for r in shown],upcoming=[patient(r) for r in upcoming(data,1)],reason=reason(data),doctor=doctor['room_name'] if doctor and call_allowed(data) else None,page_label=f'Pasien aktif · Halaman {index+1}/{last+1}')
    return make_page('01 / Pemanggilan & Verifikasi','calling',payload,choices+page_choices(index,last)+[BACK_DASH],context=(d['assignment_id'],index,size),data=(data,index),notice=notice,error=error,speaker=data.get('speaker'))


def detail(data,qid,notice='',error=False,event=''):
    r=next((r for r in data['patients'] if r['queue_id']==qid),None)
    if r is None:return make_page('Pasien tidak aktif','',{},[BACK],notice='Data pasien berubah. Pilih kembali.',error=True)
    choices=[]; kind='patient_status'
    if r['status']=='DIPANGGIL':
        kind='attendance'
        if can_work(data):
            choices=[Choice('Pasien Hadir','arrive'),Choice('Pasien Belum Hadir','absent')]
    return make_page('Konfirmasi Kehadiran Pasien' if kind=='attendance' else 'Status Pasien',''+kind,dict(patient=patient(r)),choices+[BACK],context=(qid,r['call_cycles'],r.get('attempt_number'),r['status'],r['call_id']),data=r,notice=notice or ('Tindakan tidak tersedia.' if not choices and kind=='attendance' else ''),error=error,speaker=data.get('speaker'),event=event,event_key=r['call_id'])


def verification(r):
    return make_page('Verifikasi Identitas Pasien','verify',dict(patient=dict(patient(r),name=r['full_name'],nik=r['simulated_nik'])),[Choice('Identitas sesuai · Serahkan pasien','yes'),Choice('Kembali ke konfirmasi kehadiran','back')])


def absence_page(r):
    attempt=r.get('attempt_number'); choices=[]
    if attempt in (1,2,3) and r.get('call_id') is not None:
        label='Panggil ulang nomor ini' if attempt<3 else 'Tandai terlewat'
        action='recall' if attempt<3 else 'miss'
        choices.append(Choice(label,action))
        if (r.get('voice') or {}).get('state')!='DIPUTAR':
            choices.append(Choice(label+' setelah konfirmasi suara manual','manual_'+action))
    msg='Panggilan ulang menggunakan nomor dan ruang yang sama.' if attempt in (1,2) else 'Tandai terlewat hanya setelah percobaan ketiga.' if attempt==3 else 'Percobaan panggilan belum dapat dipastikan.'
    return make_page('Pasien Belum Hadir','absence_confirm',dict(patient=patient(r),message=msg),choices+[BACK])


def receipt(r,absent=None,data=None):
    key='success' if absent is None else {1:'requeue',2:'defer',3:'absent'}[r['call_cycles']]
    details=['Identitas sesuai · Serah terima tercatat','Pantau penerimaan dan pemeriksaan Dokter melalui monitoring.'] if key=='success' else [str(absent),'Alokasi dokter dilepas']
    if key=='defer':details.append('Aktifkan kembali melalui submenu antrean ditangguhkan jika pasien sudah hadir.')
    choices=[Choice('Panggil pasien berikutnya','next')] if key=='success' and data is not None and call_allowed(data) else []
    return make_page('Serah Terima Berhasil' if key=='success' else 'Hasil Ketidakhadiran','receipt',dict(patient=patient(r),outcome=key,details=details),choices+[Choice('Kembali ke pemanggilan','back')],context=(r['queue_id'],r['call_cycles'],key),event='defer' if key=='requeue' else key,event_key=r['call_id'])


def shift_clock(d):
    start=d['starts_at'].astimezone(WIB);end=d['ends_at'].astimezone(WIB)
    return f'{start:%H:%M}–{end:%H:%M} WIB' if start.date()==end.date() else f'{start:%d/%m %H:%M}–{end:%d/%m %H:%M} WIB'


def seconds_label(value):
    n=max(0,int(value));return f'{n//3600:02d}:{n//60%60:02d}:{n%60:02d}'


def queue_page(data,index=0,filter='Semua',*,size=5):
    rows=data['patients'];selected=[r for r in rows if filter=='Semua' or status(r)==filter];shown,index,last=paginate(selected,index,size)
    records=[]; activation=[]
    for r in shown:
        t='—'
        if r['status']=='DITANGGUHKAN':
            t='Aktivasi manual'
            activation.append(f"{r['daily_number']:03d}: aktifkan kembali jika hadir")
        records.append((f"{r['daily_number']:03d}",r['category'],status(r),r.get('room_name') or '—',t))
    metrics=[(name,sum(status(r)==name for r in rows),'warning' if name=='Ditangguhkan' else 'number') for name in QUEUE_FILTERS[1:]]
    return make_page('02 / Monitoring Antrean Poli','queue',dict(metrics=metrics,filter=filter,page_label=f'Halaman {index+1}/{last+1}',records=records,activation=' · '.join(activation)),[Choice('Filter status antrean','filter'),*page_choices(index,last),BACK_DASH],context=(data['duty']['assignment_id'],filter,index,size),data=index)


def suspended_page(data,index=0,*,size=5,notice='',error=False):
    rows=[r for r in data['patients'] if r['status']=='DITANGGUHKAN' and 1<=r['call_cycles']<3]
    shown,index,last=paginate(rows,index,size)
    choices=[Choice(f"Aktifkan {r['daily_number']:03d}",('activate',r['queue_id'],r['call_cycles'])) for r in shown] if can_work(data) else []
    return make_page('Antrean Ditangguhkan','suspended',dict(records=[(f"{r['daily_number']:03d}",r['category'],f"{r['call_cycles']}/3") for r in shown],page_label=f'Halaman {index+1}/{last+1}',allowed=can_work(data)),choices+page_choices(index,last)+[BACK],context=(data['duty']['assignment_id'],index,size,data['state'],data['duty']['availability']),data=index,notice=notice,error=error)


def doctor_key(row):
    return ('attendance',row['attendance_id']) if row['attendance_id'] is not None else ('room',row['room_id'],row['doctor_name'])


def doctor_card(data,r):
    label=doctor_label(r)
    matches=[p for p in data['patients'] if p.get('room_id') is not None and p['room_id']==r.get('room_id') and p['status'] in ('DIPANGGIL','DILAYANI')]
    unique_room=sum(d.get('room_id')==r.get('room_id') for d in data['doctors'])==1
    number=f"{matches[0]['daily_number']:03d}" if len(matches)==1 and unique_room else 'Tidak pasti' if matches else '—'
    return dict(key=doctor_key(r),room=r['room_name'],name=r['doctor_name'],status=label,number=number,color='success' if label=='Siap' else 'number' if label in ('Dialokasikan','Memeriksa') else 'warning')


def monitor_page(data,index=0,filter='Semua',*,size=6):
    doctors=data['doctors']; selected=[r for r in doctors if filter=='Semua' or doctor_label(r)==filter];shown,index,last=paginate(selected,index,size)
    cards=[doctor_card(data,r) for r in shown]
    metrics=[(name,sum(doctor_label(r)==name for r in doctors),'success' if name=='Siap' else 'number') for name in DOCTOR_FILTERS[1:] if name in ('Siap','Dialokasikan','Memeriksa','Istirahat','Belum siap','Belum check-in') or any(doctor_label(r)==name for r in doctors)]
    return make_page('03 / Monitoring Dokter','doctor',dict(metrics=metrics,filter=filter,page_label=f'Halaman {index+1}/{last+1}',doctors=cards),[Choice('Filter status dokter','filter'),*[Choice('Lihat '+r['room']+' · '+r['name'],('room',r['key'])) for r in cards if sum(x['key']==r['key'] for x in cards)==1],*page_choices(index,last),BACK_DASH],context=(data['duty']['assignment_id'],filter,index,size),data=index)


def doctor_detail(data,key):
    matches=[r for r in data['doctors'] if doctor_key(r)==key]
    if len(matches)!=1:return make_page('Detail Dokter','',{},[BACK],notice='Data ruang berubah atau tidak unik.',error=True)
    # Reuse the same room mapping; no transaction or medical record access.
    card=doctor_card(data,matches[0])
    return make_page('Detail Ruang Dokter','doctor_detail',dict(doctor=card),[BACK],context=key)

def shift_page(data,notice='',error=False,event=''):
    d=data['duty']; now=d['now']; state=data['state']; choices=[]; active=can_work(data)
    calls=any(r['status']=='DIPANGGIL' for r in data['patients']); checked=d['attendance_id'] is not None and d['checked_out_at'] is None
    if state=='OPEN' and active and not d['rest_used'] and (d['ends_at']-now).total_seconds()>=900 and not calls:choices.append(Choice('Istirahat 15 menit','rest'))
    checkout_reason=clinical_checkout_block(d) if checked else ''
    if checked and checkout_reason is None:choices.append(Choice('Check-out final','checkout'))
    if state in ('EARLY','PREP'):
        until=d['starts_at']-(timedelta(minutes=15) if state=='EARLY' else timedelta()); label='Menuju waktu check-in' if state=='EARLY' else 'Menuju jam pelayanan'; motion='notready'; color='warning'
    elif state=='OPEN' and d['availability']=='ISTIRAHAT' and d.get('rest_until'):
        until=d['rest_until'];label='Sisa istirahat';motion='rest';color='warning'
    elif d.get('checkout_seconds') is not None:
        until=now+timedelta(seconds=d['checkout_seconds']);label='Auto check-out (menunggu validasi)';motion='closing';color='warning'
    else:
        until=d['ends_at'];label='Sisa waktu shift' if state=='OPEN' else 'Waktu shift';motion='active' if active else 'closing' if state=='SOFT' else 'offline';color='success' if active else 'warning'
    text=status_lines(data)[0][1]; countdown=seconds_label((until-now).total_seconds()) if state!='BLOCKED' else '—'
    payload=dict(countdown_title=label,countdown=countdown,label=text,motion=motion,color=color,assignment=[line(d['clinic_name']),line(d['shift_name']),line(shift_clock(d)),line(d['work_date'])],attendance=[line('Check-in: '+stamp(d.get('checked_in_at'))),line('Check-out: '+stamp(d.get('checked_out_at'))),line('Status: '+str(d['availability']) if checked else 'Belum check-in' if d['attendance_id'] is None else 'Sudah check-out')],rest='Sedang digunakan' if d['availability']=='ISTIRAHAT' else 'Sudah digunakan' if d['rest_used'] else 'Belum digunakan',pending=d.get('pending') if state=='SOFT' else None,rest_block='Selesaikan konfirmasi panggilan sebelum istirahat.' if calls else '')
    payload['checkout_block']=checkout_reason
    return make_page('04 / Shift & Penugasan Poli','shift',payload,choices+[BACK_DASH],context=(d['assignment_id'],state,d['availability'],d['checked_out_at']),data=data,notice=notice,error=error,event=event)


def public_page(rows,ident):
    # Source is ACTIVE calls, not a historical event log. Never expose identity.
    calls=[dict(number=str(r['ticket_number']),room=r['room_name'],at=r['called_at']) for r in rows[:4]]
    return make_page('Layar Antrean Poli','public',dict(calls=calls),[BACK_DASH],context=ident)


class PoliWorkspace(Workspace):
    """Only Poli uses this renderer. Base Workspace owns keyboard and polling."""
    def __init__(self,*args,**kwargs):
        self._poli_enter=monotonic();self._poli_public=False;self._poli_previous=None;self._poli_once='';self._poli_once_at=0.;self._poli_seen=set()
        super().__init__(*args,**kwargs)

    def _content_width(self):
        return super()._content_width()

    def _header(self):
        if not self._poli_public:return super()._header()
        w=self._content_width()
        return [('class:brand','S I R A S A\n'),('class:muted',rows_for(self.location,'class:muted',w)[0][0][1]+'\n'),('class:rule','─'*w+'\n'),('class:title','Layar Antrean Poli')]

    def _footer(self):
        if self._poli_public:return [('class:muted','Esc Kembali')]
        return super()._footer()

    def _observe(self,page,now):
        prior=self._poli_previous; kind=page.kind
        if prior is page:return
        if prior is not None and (prior.kind!=kind or prior.context!=page.context):
            self._poli_once=''
        self._poli_previous=page
        token=(page.event,page.event_key)
        if page.event and token not in self._poli_seen:
            self._poli_seen.add(token);self._poli_once=page.event;self._poli_once_at=now
        elif prior is not None and prior.kind==kind=='public':
            before=prior.payload['calls'];after=page.payload['calls']
            if after and after[0] not in before and (not before or after[0]['at'] is not None and before[0]['at'] is not None and after[0]['at']>before[0]['at']):
                self._poli_once='public';self._poli_once_at=now
        elif prior is not None and prior.kind==kind and kind in ('queue','doctor') and page.context==prior.context:
            key='records' if kind=='queue' else 'doctors'
            if prior.payload[key]!=page.payload[key] or prior.payload['metrics']!=page.payload['metrics']:
                self._poli_once='sync';self._poli_once_at=now

    def _menu_rows(self):
        if self.state is None or not isinstance(self.state.page,PoliPage):
            # Poll error clears old snapshot, never replay an event on recovery.
            self._poli_previous=None;self._poli_once=''
            return super()._menu_rows()
        page=self.state.page;now=monotonic();w=self._content_width();columns=self._columns();height=self.app.output.get_size().rows
        self._observe(page,now)
        elapsed=max(0,now-self._poli_once_at);one=self._poli_once
        if one and elapsed>=len(FRAMES[one])*INTERVAL:one=''
        focus=page.choices[self.state.index].value if self.state.index is not None else None
        def draw(**options):
            return render(page,w,height,now-self._poli_enter,self.motion.enabled,one,elapsed,focus,**options)
        body=draw()
        if page.kind=='public':
            if page.notice:body.extend(rows_for(page.notice,'class:error' if page.notice_error else 'class:muted',w))
            return [pad(row,columns,True) for row in body],0
        # Sama seperti Loket: pusatkan BLOK menu, bukan setiap opsi.
        group_width=min(w,max([_width(c.title)+2 for c in page.choices] or [1]))
        indent=' '*max(0,(columns-group_width)//2)
        menu_rows=[];menu_cursor=0
        for i,c in enumerate(page.choices):
            selected=i==self.state.index
            if selected:menu_cursor=len(menu_rows)
            for j,part in enumerate(_wrap(clean(c.title),max(1,group_width-2))):
                menu_rows.append([('',indent),('class:selected' if selected else '',('❯ ' if selected and j==0 else '  ')+part)])
        extra=[]
        if self.processing and self.motion.spinner():
            extra.append([('class:number',self.motion.spinner()+'  '+self.busy_label)])
        if page.notice:extra.extend(rows_for(page.notice,'class:error' if page.notice_error else 'class:muted',w))
        # Prioritaskan agar tindakan terlihat. Art dekoratif pertama dikurangi,
        # baru ringkas metrik; fakta pasien dan menu tidak dihilangkan.
        budget=max(1,height-5)-len(menu_rows)-len(extra)-1
        if len(body)>budget:
            body=draw(allow_art=False)
        if len(body)>budget and page.payload.get('metrics'):
            body=draw(allow_art=False,compact_metrics=True)
        rows=[_fr_center(row,columns) for row in [*body,*extra]]
        if rows:rows.append([])
        cursor=len(rows)+menu_cursor
        rows.extend(menu_rows)
        if len(rows)+1<=height-5:
            rows.insert(0,[]);cursor+=1
        return rows,cursor

    async def menu(self,page,load=None):
        self._poli_enter=monotonic();self._poli_previous=None;self._poli_once='';self._poli_seen.clear();self._poli_public=isinstance(page,PoliPage) and page.kind=='public' or page.title=='Layar Antrean Poli'
        # Inherited menu performs actual read-only polling. This refresh only
        # redraws the latest snapshot (including when motion is disabled).
        async def redraw():
            while True:
                await asyncio.sleep(INTERVAL if self.motion.enabled else .5)
                self.app.invalidate()
        task=asyncio.create_task(redraw())
        try:return await super().menu(page,load)
        finally:
            task.cancel();await asyncio.gather(task,return_exceptions=True)
            self._poli_public=False


class PoliController(BaseController):
    """Preserve original actions, confirmation and service signatures."""
    def __init__(self,session,view):
        super().__init__(session,view);self.notice_error=False

    async def action(self,fn,*args,**kw):
        ok,result=await super().action(fn,*args,**kw);self.notice_error=not ok;return ok,result

    async def work(self,ident):
        event=''
        while True:
            action,data=await self.live('Dashboard Poli',lambda:dashboard(self.data(ident),self.notice,self.notice_error,event))
            event=''
            if action in (None,'back','logout'):return action
            if action=='checkin':
                if await self.confirm('Konfirmasi Check-in', [line(data['duty']['clinic_name']),line(clock(data['duty']))]):
                    ok,_=await self.action(s.check_in,ident)
                    if ok:event='checkin'
            elif action=='patients':await self.patients(ident)
            elif action in ('queue','monitor'):await self.pages(ident,queue_page if action=='queue' else monitor_page)
            elif action=='public':await self.live('Layar Antrean Poli',lambda:public_page(s.public_screen(self.session,ident),ident))
            elif action=='shift':await self.shift(ident)

    def page_size(self,kind):
        size=self.view.app.output.get_size()
        if kind=='doctor':
            return 6 if size.columns>=100 and size.rows>=30 else 4 if size.rows>=25 else 2
        if kind=='calling':
            return 4 if size.rows>=25 else 2
        return 5 if size.rows>=25 else 3

    async def pages(self,ident,build):
        index=0;filter='Semua';options=QUEUE_FILTERS if build is queue_page else DOCTOR_FILTERS
        while True:
            action,current=await self.live('Monitoring Poli',lambda:build(self.data(ident),index,filter,size=self.page_size('queue' if build is queue_page else 'doctor')))
            if action=='filter':
                answer,_=await self.view.menu(PoliPage('Filter monitoring',[],[Choice(v,v) for v in options]+[BACK]))
                if answer in options:filter=answer;index=0
            elif action in ('prev','page_next'):index=max(0,current+(-1 if action=='prev' else 1))
            elif build is monitor_page and isinstance(action,tuple) and action[0]=='room':
                index=current
                await self.live('Detail Ruang Dokter',lambda:doctor_detail(self.data(ident),action[1]))
            else:return

    async def patients(self,ident):
        index=0;next_requested=False
        while True:
            if next_requested:action='next';next_requested=False
            else:
                action,payload=await self.live('Pemanggilan Poli',lambda:calling(self.data(ident),index,self.notice,self.notice_error,size=self.page_size('calling')))
                if action in (None,'back'):return
                _,index=payload
            if action=='next':
                ok,result=await self.action(s.call_next,ident)
                if ok:next_requested=(await self.detail(ident,result['queue_id'],called=True))=='next'
            elif action=='suspended':await self.suspended(ident)
            elif action in ('prev','page_next'):index=max(0,index+(-1 if action=='prev' else 1))
            elif isinstance(action,tuple) and action[0]=='patient':next_requested=(await self.detail(ident,action[1]))=='next'

    async def suspended(self,ident):
        index=0
        while True:
            action,current=await self.live('Antrean Ditangguhkan',lambda:suspended_page(self.data(ident),index,size=self.page_size('queue'),notice=self.notice,error=self.notice_error))
            if action in (None,'back'):return
            if action in ('prev','page_next'):
                index=max(0,current+(-1 if action=='prev' else 1));continue
            if isinstance(action,tuple) and action[0]=='activate':
                index=current
                if await self.confirm('Aktifkan kembali pasien yang sudah hadir?',[line('Nomor tetap sama; posisi di akhir antrean sejenis.')]):
                    await self.action(s.reactivate,ident,action[1],action[2])


    async def detail(self,ident,qid,*,called=False):
        first=called
        while True:
            action,r=await self.live('Konfirmasi Kehadiran',lambda:detail(self.data(ident),qid,self.notice,self.notice_error,'call' if first else ''))
            first=False
            if action in (None,'back'):return
            cycle=r['call_cycles']
            if action=='arrive':
                answer,_=await self.view.menu(verification(r))
                if answer!='yes':continue
                ok,_=await self.action(s.confirm_arrival,ident,qid,cycle,(r['simulated_nik'],r['full_name']))
                if ok:
                    # Never replace a committed receipt with a speculative failure.
                    def load_receipt():
                        from .menu_clinical import ERRORS, message, AccessDenied
                        try:return receipt(r,data=self.data(ident))
                        except AccessDenied:raise
                        except ERRORS as exc:
                            page=receipt(r)
                            page.notice='Serah terima tercatat; data berikutnya belum tersedia: '+message(exc)
                            page.notice_error=True
                            return page
                    answer,_=await self.live('Serah Terima Berhasil',load_receipt)
                    return answer
            elif action=='absent':
                decision,_=await self.view.menu(absence_page(r))
                if decision in (None,'back'):continue
                manual=decision.startswith('manual_')
                if manual and not await self.confirm('Konfirmasi panggilan manual?',[line('Pastikan nomor telah dipanggil secara manual.')]):continue
                if decision in ('recall','manual_recall'):
                    ok,_=await self.action(s.recall_current,ident,qid,cycle,r['call_id'],manual=manual)
                    first=ok
                elif decision in ('miss','manual_miss'):
                    consequence={1:'Pindah setelah maksimal lima antrean sejenis.',2:'Ditangguhkan hingga aktivasi manual.',3:'Tidak hadir final; tiket ditutup.'}.get(cycle,'')
                    if not await self.confirm('Konfirmasi pasien terlewat?',[line(f'Siklus {cycle}/3; alokasi Dokter dilepas.'),line(consequence)]):continue
                    ok,result=await self.action(s.mark_absent,ident,qid,cycle,r['call_id'],manual=manual)
                    if ok:self.notice=result;await self.view.menu(receipt(r,absent=result));return

    async def shift(self,ident):
        event=''
        while True:
            action,data=await self.live('Shift & Penugasan',lambda:shift_page(self.data(ident),self.notice,self.notice_error,event));event=''
            if action in (None,'back'):return
            if await self.confirm('Konfirmasi '+('Istirahat 15 menit' if action=='rest' else 'Check-out final'),[line(data['duty']['clinic_name']),line('Service memeriksa kembali persyaratan tindakan.')]):
                ok,_=await self.action(s.rest if action=='rest' else s.check_out,ident)
                if ok and action=='checkout':event='checkout'
