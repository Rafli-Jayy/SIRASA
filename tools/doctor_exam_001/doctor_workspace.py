"""Doctor examination wizard inside the existing fullscreen workspace.
No SQL, voice playback, or transaction logic in render callbacks.
"""
import asyncio
from time import monotonic
from textwrap import wrap
from ..services import clinical_service as s, exam_service as exam
from ..services.exam_fields import STEPS, ALLERGY, OUTCOME, display, validate_step, RecordError
from .menu_clinical import Controller, summary, can_work, line, message, BACK, LOGOUT
from .loket_workspace import Choice, Page, Workspace, card_lines, metric_lines

FRAMES=(('⠁⠂⠄⡀','⠂⠄⡀⠁','⠄⡀⠁⠂','⡀⠁⠂⠄'),('◴','◷','◶','◵'),('· ◌ ·','◌ · ·','· · ◌'),('› · ·','· › ·','· · ›'),('» · ·','· » ·','· · »'))


def glyph(step,elapsed,enabled=True):
    frames=FRAMES[step-1]
    return frames[int(elapsed/.25)%len(frames)] if enabled else frames[0]


def patient_card(row, text=''):
    return card_lines('PASIEN AKTIF DI RUANG INI',[line(f"{row['daily_number']:03d}",'number'),line(row['category'],'title'),line(row['full_name']),line(f"ID simulasi: {row['simulated_nik']}"),line(row['room_name'] or 'Ruang pemeriksaan'),line(text,'success')] if text else [line(f"{row['daily_number']:03d}",'number'),line(row['category'],'title'),line(row['room_name'] or 'Ruang pemeriksaan')])


def dashboard(data,notice=''):
    d=data['duty'];rows=data['patients'];choices=[];lines=summary(data)
    if d['attendance_id'] is None and data['state'] in ('PREP','OPEN'):choices.append(Choice('Check-in','checkin'))
    if d['attendance_id'] is not None and d['checked_out_at'] is None and data['state'] in ('PREP','OPEN','SOFT') and d['availability'] not in ('SIAP','ISTIRAHAT') and not rows:
        choices.append(Choice('Nyatakan siap melayani','ready'))
    if len(rows)==1:
        p=rows[0];state='Sedang diperiksa' if p['examination_id'] is not None else 'Pasien diterima' if p['accepted'] else 'Menunggu penerimaan' if p['status']=='DILAYANI' else 'Dialokasikan · menunggu Poli'
        lines+=patient_card(p,state if p['status']=='DILAYANI' else '')
        if p['status']=='DILAYANI':
            if p['examination_id'] and p['examiner_id']==d['attendance_id'] and d['checked_out_at'] is None:
                choices.append(Choice('01  Lanjutkan pemeriksaan',('patient',p['queue_id'])))
            elif can_work(data) and not p['examination_id']:
                choices.append(Choice('01  Persiapan pemeriksaan' if p['accepted'] else '01  Terima pasien',('patient',p['queue_id'])))
        else:lines.append(line(state,'muted'))
    elif not rows:lines+=card_lines('PASIEN AKTIF DI RUANG INI',[line('— — —','number'),line('Menunggu alokasi Poli','muted')])
    else:lines.append(line('Lebih dari satu klaim pasien. Hubungi Admin.','warning'))
    choices += [Choice('02  Riwayat pemeriksaan saya','history'),Choice('03  Shift & Penugasan','shift'),BACK,LOGOUT]
    ctx=(d['assignment_id'],data['state'],d['availability'],tuple((r['queue_id'],r['status'],r['accepted'],r['examination_id']) for r in rows))
    return Page('Dashboard Dokter',lines,choices,ctx,data,notice)


def review_page(snapshot,notice=''):
    p=snapshot['patient'];rec=snapshot['record'];mask=rec['saved_mask'];lines=patient_card(p,'Review hasil pemeriksaan')
    lines+=metric_lines('PROGRES DRAFT',[line(f'Tahap tersimpan: {mask.bit_count()}','number'),line(f'Tahap belum lengkap: {5-mask.bit_count()}','warning')])
    choices=[]
    for i,(name,fields) in enumerate(STEPS,1):
        done=bool(mask&(1<<(i-1))); choices.append(Choice(f'{i:02d}  Lihat / edit {name}'+(' · ✓' if done else ' · Belum lengkap'),('edit',i)))
    if mask==31:
        choices.append(Choice('Finalisasi pemeriksaan','finish'))
        d=snapshot['duty']
        if s.window_state(d)=='OPEN' and not d['rest_used'] and (d['ends_at']-d['now']).total_seconds()-max(0,monotonic()-snapshot.get('clock_anchor',monotonic()))>=900:
            choices.append(Choice('Finalisasi & istirahat 15 menit','finish_rest'))
    return Page('06 / Review & Finalisasi',lines,choices+[Choice('Keluar · draft tetap tersimpan','back')],data=snapshot,notice=notice)


def section_pages(record,step):
    # Long notes remain readable: paginate the entire value, never silently truncate.
    name,fields=STEPS[step-1];lines=[]
    for key,label,_ in fields:
        text=display(key,record.get(key))
        lines.append(line(label.rstrip(' *'),'muted'))
        for paragraph in text.split('\n'):
            lines.extend(line(part) for part in (wrap(paragraph,width=36,replace_whitespace=False) or ['']))
    return [card_lines(name.upper(),lines[i:i+8]) for i in range(0,len(lines),8)]


class DoctorWorkspace(Workspace):
    """Extend only the Doctor workspace. Loket and Poli use their original class."""
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        from prompt_toolkit.filters import Condition
        self.exam_active=False;self.exam_capture=None
        kb=self.app.key_bindings
        for key,action in [('f2','history'),('f3','identity'),('f5','save')]:
            keys=key if isinstance(key,tuple) else (key,)
            def handler(event,action=action):self._finish(self.exam_capture(action))
            kb.add(*keys,filter=Condition(lambda:self.exam_active and self.mode=='form'),eager=True)(handler)

    def _finish(self,result):
        # Existing Esc/Ctrl-C returns None for forms. Preserve in-memory field values.
        if self.exam_active and self.mode=='form' and result is None and self.exam_capture:
            result=self.exam_capture('exit')
        return super()._finish(result)

    async def exam_form(self,snapshot,step,values,focus_index=0,notice=''):
        from prompt_toolkit.layout import HSplit,VSplit,Window,ScrollablePane,Dimension
        from prompt_toolkit.layout.controls import FormattedTextControl
        from prompt_toolkit.widgets import TextArea,RadioList,Frame
        from prompt_toolkit.filters import Condition
        from .ui_theme import ActionButton
        from .loket_workspace import info_rows,flatten,_fr_center,_wrap
        rec=snapshot['record'];p=snapshot['patient'];d=snapshot['duty'];name,fields=STEPS[step-1]
        self.title=f'{step:02d} / 06 · {name}'
        self.footer='Tab / Shift+Tab | Enter pilih | F2 Riwayat | F3 Identitas | F5 Draft | Esc'
        self.mode='form';self.exam_active=True;self.motion.announce('');self.motion.clear_metrics()
        self.future=asyncio.get_running_loop().create_future()
        started=monotonic();base=max(0,(d['now']-p['started_at']).total_seconds()) if p.get('started_at') else 0
        anchor=snapshot.get('clock_anchor',started)
        controls=[];items=[]
        def top():
            width=max(12,min(self._content_width()-6,66));elapsed=int(base+monotonic()-anchor)
            marks='  '.join(('✓' if rec['saved_mask']&(1<<i) else '›' if i==step-1 else '·')+str(i+1) for i in range(6))
            lines=[line(f"Nomor {p['daily_number']:03d} · {p['category']}",'number'),line(f"{glyph(step,monotonic()-started,self.motion.enabled)}  Pemeriksaan aktif · {elapsed//3600:02d}:{elapsed//60%60:02d}:{elapsed%60:02d}",'number'),line(marks,'muted'),line('Data simulasi · * wajib untuk finalisasi','muted')]
            if notice:lines.append(line(notice,'warning'))
            return flatten([_fr_center(row,width) for row in info_rows(lines,width)])
        items.append(Window(FormattedTextControl(top),dont_extend_height=True,wrap_lines=True))
        for key,label,kind in fields:
            items.append(Window(FormattedTextControl([('class:muted',label)]),height=1,wrap_lines=True))
            val=values.get(key)
            if kind in ('allergy','outcome'):
                options=ALLERGY if kind=='allergy' else OUTCOME
                radio=RadioList([('', 'Belum diisi'),*options.items()],default=str(val or ''),select_on_focus=True,open_character=' ',select_character='❯',close_character=' ',show_scrollbar=False)
                controls.append((key,radio,True));items.append(radio)
            else:
                area=TextArea(text='' if val is None else str(val),multiline=kind=='long',height=3 if kind=='long' else 1,style='class:field',prompt='  > ',read_only=Condition(lambda:self.mode!='form'))
                controls.append((key,area,False));items.append(area)
        def capture(action):
            values={key:(widget.current_value if radio else widget.text) for key,widget,radio in controls}
            focused=next((i for i,(_,widget,_) in enumerate(controls) if self.app.layout.has_focus(widget)),0)
            return action,values,focused
        self.exam_capture=capture
        def button(label,action):return ActionButton(label,handler=lambda:self._finish(capture(action)),width=31)
        items.extend([Window(height=1),button('Simpan & lanjutkan','next'),button('Simpan draft (F5)','save')])
        if step>1:items.append(button('Sebelumnya','prev'))
        items.extend([button('Riwayat (F2)','history'),button('Identitas (F3)','identity'),button('Keluar / lanjut nanti','exit')])
        def frame_width():return max(16,min(self._content_width(),72))
        pane=ScrollablePane(VSplit([Window(width=2),HSplit(items),Window(width=2)]),width=lambda:Dimension.exact(frame_width()-2),show_scrollbar=False,display_arrows=False)
        def form_height():
            natural=pane.preferred_height(frame_width()-2,pane.max_available_height).preferred+2
            return Dimension(min=0,preferred=natural,max=natural)
        self.body=HSplit([VSplit([Window(),Frame(pane,width=lambda:Dimension.exact(frame_width())),Window()],height=form_height),Window(height=Dimension(min=0,preferred=0))])
        self.app.layout.focus(controls[min(focus_index,len(controls)-1)][1]);self.app.invalidate()
        async def tick():
            while not self.future.done():
                await asyncio.sleep(.25 if self.motion.enabled else 1)
                self.app.invalidate()
        task=asyncio.create_task(tick())
        try:return await self.future
        finally:
            task.cancel();await asyncio.gather(task,return_exceptions=True)
            self.exam_active=False;self.exam_capture=None;self.mode='busy'


class DoctorController(Controller):
    async def run(self):
        while True:
            def load():
                duties=s.list_duties(self.session)
                return Page('Pilih Penugasan Dokter',[line('Pilih ruang sesuai penugasan.' if duties else 'Belum ada penugasan.')],[Choice(f"{d['work_date']:%d/%m} · {d['room_name']} · {d['shift_name']}",d['assignment_id']) for d in duties]+[LOGOUT],tuple(d['assignment_id'] for d in duties),duties,self.notice)
            action,rows=await self.live('Pilih Penugasan',load)
            if action in (None,'back','logout'):return
            d=next((r for r in rows if r['assignment_id']==action),None)
            if not d:continue
            self.view.location=d['room_name'] or d['clinic_name'];self.view.shift=d['shift_name']
            if await self.work(action)=='logout':return

    async def work(self,ident):
        while True:
            action,data=await self.live('Dashboard Dokter',lambda:dashboard(self.data(ident),self.notice))
            if action in (None,'back','logout'):return action
            if action=='checkin':
                if await self.confirm('Konfirmasi Check-in',summary(data)):await self.action(s.check_in,ident)
            elif action=='ready':await self.action(s.ready,ident)
            elif action=='shift':await self.shift(ident)
            elif action=='history':
                ok,rows=await self.action(exam.own_history)
                if ok:await self.history(rows)
            elif isinstance(action,tuple) and action[0]=='patient':
                row=next((r for r in data['patients'] if r['queue_id']==action[1]),None)
                if row:await self.examination(ident,row)

    async def history(self,rows):
        index=0
        while True:
            subset=rows[index:index+5]
            choices=[Choice(f"{r['started_at']:%d/%m/%Y} · {r['patient_name']} · {r['doctor_name']}",('detail',i+index)) for i,r in enumerate(subset)]
            if index:choices.append(Choice('Halaman sebelumnya','prev'))
            if index+5<len(rows):choices.append(Choice('Halaman berikutnya','next'))
            action,_=await self.view.menu(Page('Riwayat Pemeriksaan',[line('Maksimal 20 pemeriksaan terakhir. Data lama mungkin belum memiliki catatan.' if rows else 'Belum ada riwayat pemeriksaan.','muted')],choices+[BACK]))
            if action in (None,'back'):return
            if action in ('prev','next'):index+=5 if action=='next' else -5;continue
            if isinstance(action,tuple):
                r=rows[action[1]]
                while True:
                    choices=[Choice(name,i) for i,(name,_) in enumerate(STEPS,1)] if r.get('finalized_at') else []
                    a,_=await self.view.menu(Page('Detail Riwayat',card_lines('PEMERIKSAAN TERDAHULU',[line(r['patient_name']),line(r['doctor_name']),line(f"{r['started_at']:%d/%m/%Y %H:%M}"),line('Catatan tersedia' if r.get('finalized_at') else 'Catatan belum tersedia (legacy)','muted')]),choices+[BACK]))
                    if a in (None,'back'):break
                    await self.section_review(r,a,editable=False)

    async def section_review(self,record,step,*,editable):
        pages=section_pages(record,step);index=0
        while True:
            choices=[Choice('Edit bagian ini','edit')] if editable else []
            if index:choices.append(Choice('Halaman sebelumnya','prev'))
            if index+1<len(pages):choices.append(Choice('Halaman berikutnya','next'))
            action,_=await self.view.menu(Page(('Review · ' if editable else 'Riwayat · ')+STEPS[step-1][0],pages[index]+[line(f'Halaman {index+1}/{len(pages)}','muted')],choices+[Choice('Kembali ke review' if editable else 'Kembali ke riwayat','back')]))
            if action in (None,'back'):return False
            if action=='edit' and editable:return True
            if action=='next' and index+1<len(pages):index+=1
            elif action=='prev' and index:index-=1

    async def examination(self,ident,row):
        qid=row['queue_id'];cycle=row['call_cycles']
        if not row['accepted']:
            if not await self.confirm('Terima pasien dari Poli?',patient_card(row,'Identitas diverifikasi oleh Poli')):return
            ok,_=await self.action(s.accept,ident,qid,cycle)
            if not ok:return
        ok,snapshot=await self.action(exam.load,ident,qid,cycle)
        if not ok:return
        if snapshot['record'] is None:
            while True:
                action,_=await self.view.menu(Page('Persiapan Pemeriksaan',patient_card(snapshot['patient'],'Pasien diterima'),[Choice('Mulai pemeriksaan','start'),Choice('Riwayat pasien','history'),BACK]))
                if action in (None,'back'):return
                if action=='history':
                    ok,data=await self.action(exam.load,ident,qid,cycle,history=True)
                    if ok:await self.history(data['history'])
                    continue
                if action=='start':
                    ok,_=await self.action(s.start_exam,ident,qid,cycle)
                    if not ok:continue
                    ok,snapshot=await self.action(exam.load,ident,qid,cycle)
                    if not ok:return
                    break
        await self.wizard(ident,qid,cycle,snapshot)

    async def wizard(self,ident,qid,cycle,snapshot):
        snapshot=dict(snapshot,clock_anchor=monotonic())
        rec=snapshot['record'];eid=rec['examination_id'];step=rec['resume_step'];editing=False;values=None;focus=0;notice=''
        while True:
            if step==6:
                action,_=await self.view.menu(review_page(snapshot,notice));notice=''
                if action in (None,'back'):return
                if isinstance(action,tuple) and action[0]=='edit':
                    chosen=action[1]
                    if await self.section_review(rec,chosen,editable=True):step=chosen;editing=True;values=None;focus=0
                    continue
                if action in ('finish','finish_rest'):
                    label='Finalisasi & istirahat?' if action=='finish_rest' else 'Finalisasi pemeriksaan?'
                    if not await self.confirm(label,[line('Hasil menjadi final dan pelayanan ditutup. Catatan tidak dapat diedit lagi.')]):continue
                    ok,number=await self.action(s.finish_exam,ident,qid,cycle,take_rest=action=='finish_rest',record_version=rec['revision'])
                    if not ok:notice=self.notice;continue
                    await self.view.menu(Page('Pemeriksaan Berhasil',card_lines('PEMERIKSAAN SELESAI',[line(f'{number:03d}','number'),line('✓ Hasil final tersimpan · pelayanan ditutup','success')]),[Choice('Kembali ke Dashboard Dokter','back')],motion='success'))
                    return
                continue
            if values is None:values={k:rec.get(k) for k,_,_ in STEPS[step-1][1]}
            action,values,focus=await self.view.exam_form(snapshot,step,values,focus,notice);notice=''
            if action=='history':
                ok,data=await self.action(exam.load,ident,qid,cycle,history=True)
                if ok:await self.history(data['history'])
                else:notice=self.notice
                continue
            if action=='identity':
                await self.view.menu(Page('Identitas Pasien',patient_card(snapshot['patient'],'Identitas hasil Loket'),[BACK]));continue
            if action=='exit':
                answer,_=await self.view.menu(Page('Tinggalkan pemeriksaan?', [line('Pemeriksaan tetap aktif. Simpan draft sebelum kembali ke dashboard.')],[Choice('Lanjutkan pengisian','continue'),Choice('Simpan draft & keluar','save_exit'),Choice('Keluar tanpa menyimpan perubahan lokal','discard')]))
                if answer=='discard':
                    if await self.confirm('Buang perubahan lokal yang belum tersimpan?', [line('Draft terakhir di database tetap utuh.','warning')]):return
                    continue
                if answer!='save_exit':continue
                action='save_exit'
            if action=='prev' and step==1:continue
            # Save incomplete but format-valid drafts; keep completion only if valid.
            complete=action=='next'
            if not complete:
                try:validate_step(step,values);complete=True
                except RecordError:complete=False
            resume=(6 if editing and action=='next' else step+1) if action=='next' else step-1 if action=='prev' else step
            if resume==6 and not ((rec['saved_mask'] | (1<<(step-1)))==31):resume=step+1 if step<5 else step
            ok,revision=await self.action(exam.save,ident,qid,cycle,eid,rec['revision'],step,values,complete=complete,resume=resume)
            if not ok:
                notice=self.notice
                if 'Draft telah berubah' in notice or 'Pemeriksaan berubah' in notice:
                    a,_=await self.view.menu(Page('Konflik draft',[line('Perubahan lokal belum tersimpan. Muat ulang hanya jika siap membuang perubahan lokal.','warning')],[Choice('Pertahankan isian lokal','back'),Choice('Muat ulang draft dari database','reload')]))
                    if a=='reload' and await self.confirm('Muat ulang draft?', [line('Isian lokal yang belum tersimpan akan diganti.','warning')]):
                        loaded,fresh=await self.action(exam.load,ident,qid,cycle)
                        if loaded:
                            snapshot=dict(fresh,clock_anchor=monotonic());rec=snapshot['record'];eid=rec['examination_id'];step=rec['resume_step'];values=None;focus=0;editing=False;notice=''
                continue
            if action=='save_exit':self.notice='Draft tersimpan. Pemeriksaan dapat dilanjutkan.';return
            # Keep the exact acknowledged revision. Never silently adopt a conflicting update.
            cleaned=validate_step(step,values,complete=complete)
            rec=dict(rec,**cleaned,revision=revision,saved_mask=(rec['saved_mask'] & ~(1<<(step-1))) | ((1<<(step-1)) if complete else 0),resume_step=resume)
            snapshot=dict(snapshot,record=rec)
            if action=='save':notice='✓ Draft tersimpan';continue
            step=resume;values=None;focus=0;editing=False if step==6 or action=='prev' else editing
