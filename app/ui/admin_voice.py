"""Workspace suara: UI saja, menggunakan renderer Admin 021C yang sama."""
from .admin_workspace import Page, Field
from ..services.admin_service import AdminValidationError

from ..utils.sherpa_assets import DEFAULTS as SHERPA_DEFAULTS

BACK=('back','Kembali')
ENGINE_LABELS={'piper':'Piper TTS','pocket':'Pocket TTS','sherpa':'Sherpa-ONNX'}
PATH='Admin / Pengaturan Suara'
CHOICES=[('model','Pilih jenis suara'),('speed','Atur parameter suara'),('volume','Atur volume pengumuman'),
         ('test','Uji coba suara'),('monitor','Monitoring Voice Worker'),('reset','Kembalikan pengaturan default'),BACK]
PHASES={'READY':'Siap sintesis','READY_FALLBACK':'Siap (fallback)','WARMING':'Menyiapkan model',
        'SYNTHESIZING':'Sintesis','PLAYING':'Memutar audio','OFFLINE':'Berhenti','EVENT_FAILED':'Event terakhir gagal'}


def describe(p):
    if len(p)==5 and p[3]=='sherpa':
        o=p[4]
        return ['Engine : Sherpa-ONNX', 'Model : Supertonic 3 INT8', f'Speaker : SID {o["sid"]}',
                f'Speed : {o["speed"]:g}x | Steps : {o["steps"]} | Thread : {o["threads"]}', f'Volume : {p[2]}%']
    if len(p)==5:
        o=p[4]
        return ['Engine : Pocket TTS',f'Model : {p[0]}', f'Profil : {o["voice"]}',f'Thread : {o["threads"]} | EOS : {o["eos"]:g} | Tail : {o["tail"]}',f'Volume : {p[2]}%']
    return [f'Model : {p[0]} (Piper)' , f'Kecepatan : {1/float(p[1]):.2f}x (length scale {float(p[1]):g})', f'Volume : {p[2]}%']


def desired(data):
    row=data['settings']
    if not row: raise AdminValidationError('Belum ada konfigurasi. Jalankan worker pusat suara.')
    from ..services.voice_config_service import row_profile
    return row_profile(row)


def dashboard(data,detail=False):
    terminal=data.get('terminal') or {}; rt=terminal.get('voice_runtime') or {}; row=data.get('settings'); test=data.get('test')
    fresh=data.get('fresh',False)
    phase=PHASES.get(rt.get('phase'),'Belum diketahui') if fresh else 'Status belum mutakhir / worker tidak aktif'
    cards=[('VOICE WORKER',[f'Status : {phase}',f'Terminal : {terminal.get("name","—")}',
                          f'Heartbeat : {int(terminal["age"])} detik lalu' if terminal.get("age") is not None else 'Heartbeat : —']),
           ('KONFIGURASI DIMINTA',describe(desired(data))+[f'Versi : {row["version"]}'] if row else ['Belum diinisialisasi worker.']),
           ('TERAKHIR DITERAPKAN',describe(rt['active'])+[f'Versi : {rt.get("applied_version") or "—"}'] if rt.get('active') else ['Belum ada laporan worker.'])]
    if detail:
        cards.append(('UJI SUARA TERAKHIR',[f'Status : {test["state"]}',f'Model : {test["model_name"]} ({test.get("engine_name","piper")})',f'Catatan : {test.get("failure_note") or "—"}'] if test else ['Belum ada uji suara.']))
    note=rt.get('error') or ''
    if not terminal: note='Terminal suara belum terdaftar. Jalankan launcher pusat suara dan periksa log.'
    elif rt.get('phase') == 'OFFLINE': note='Worker terakhir melaporkan berhenti. Jalankan launcher pusat suara.'
    elif not fresh: note='Heartbeat tidak mutakhir; konfigurasi runtime belum dapat dipastikan.'
    elif rt.get('engine_fallback') and not note: note='Engine alternatif gagal sintesis. Piper aktif sebagai cadangan; simpan ulang profil untuk mencoba lagi.'
    elif row and row['version']!=rt.get('applied_version') and not note: note='Konfigurasi menunggu penerapan worker.'
    if detail and rt.get('event_engine'): cards[0][1].append('Engine panggilan terakhir/aktif : '+rt['event_engine'])
    if not detail and test: note=(' · '.join(x for x in [note,'Uji terakhir: '+test['state']] if x))
    return Page('MONITORING VOICE WORKER' if detail else 'PENGATURAN SUARA & PENGUMUMAN',cards=cards,
                card_bands=[(0,),(1,2)],card_kinds={i:'info' for i in range(len(cards))},
                choices=[BACK] if detail else CHOICES,notice=note,compact=True,pinned=True,breadcrumb=PATH)


class VoiceController:
    def __init__(self,owner): self.owner,self.view=owner,owner.view

    async def snapshot(self): return await self.owner.call('voice_snapshot')

    def live(self,detail=False):
        from .admin_controller import ERRORS,error_message
        try: return dashboard(self.owner.service.voice_snapshot(self.owner.session),detail)
        except ERRORS as exc:
            return Page('PENGATURAN SUARA',choices=[BACK],notice=error_message(exc),error=True,breadcrumb=PATH)

    async def choose(self):
        while True:
            import asyncio
            page=await asyncio.to_thread(self.live)
            action=await self.view.menu(page,load=self.live if not page.error else None)
            if action in (None,'back'): return
            if action=='monitor':
                await self.view.menu(await asyncio.to_thread(self.live,True),load=lambda:self.live(True)); continue
            data=await self.snapshot(); p=desired(data)
            if action=='model': await self.model(data,p)
            elif action=='speed':
                if len(p)==5 and p[3]=='sherpa':
                    o=p[4]
                    value=await self.view.form('PARAMETER SUPERTONIC',[Field('threads','CPU threads (1–8)',str(o['threads'])),Field('speed','Kecepatan (0.5–2.0)',str(o['speed'])),Field('steps','Generation steps (1–16)',str(o['steps']))])
                    if value is not None:
                        try: opts=dict(o,threads=int(value['threads']),speed=float(value['speed']),steps=int(value['steps']))
                        except (ValueError,TypeError) as exc: raise AdminValidationError('Parameter Supertonic tidak valid.') from exc
                        await self.commit(data,(*p[:4],opts))
                elif len(p)==5:
                    o=p[4]
                    value=await self.view.form('PARAMETER POCKET',[Field('threads','CPU threads (1–8)',str(o['threads'])),Field('eos','EOS (-6,-5.5,-5,-4.5,-4)',str(o['eos'])),Field('tail','Tail frames (1–16)',str(o['tail']))])
                    if value is not None:
                        try: opts=dict(o,threads=int(value['threads']),eos=float(value['eos']),tail=int(value['tail']))
                        except (ValueError,TypeError) as exc: raise AdminValidationError('Parameter Pocket tidak valid.') from exc
                        await self.commit(data,(*p[:4],opts))
                else:
                    value=await self.view.form('ATUR KECEPATAN SUARA',[Field('scale','Length scale (0.5–2.0; lebih kecil = lebih cepat)',str(p[1]))])
                    if value is not None: await self.commit(data,(p[0],value['scale'],p[2]))
            elif action=='volume':
                value=await self.view.form('ATUR VOLUME SUARA',[Field('volume','Volume WAV SIRASA (0–100%)',str(p[2]))])
                if value is not None: await self.commit(data,(p[0],p[1],value['volume'],*p[3:]))
            elif action=='test': await self.test(p)
            elif action=='reset':
                default=((data.get('terminal') or {}).get('voice_runtime') or {}).get('default')
                if not default or not data.get('fresh'): raise AdminValidationError('Default speaker belum tersedia.')
                await self.commit(data,tuple(default))

    async def model(self,data,p):
        rt=(data.get('terminal') or {}).get('voice_runtime') or {}
        models=rt.get('models',[])
        if not data.get('fresh') or not models: raise AdminValidationError('Daftar model speaker belum tersedia.')
        engines=list(dict.fromkeys(m.get('engine','piper') for m in models))
        engine=await self.view.menu(Page('PILIH ENGINE SUARA',choices=[(e,ENGINE_LABELS.get(e,e)) for e in engines]+[BACK],
            notice='Hanya engine yang terdeteksi pada speaker.',breadcrumb=PATH))
        if engine in (None,'back'): return
        models=[m for m in models if m.get('engine','piper')==engine]
        action=await self.view.menu(Page('PILIH MODEL SUARA',choices=[(m['name'],'Supertonic 3 INT8' if engine=='sherpa' else m['name']) for m in models]+[BACK],breadcrumb=PATH))
        if action in (None,'back'): return
        m=next(m for m in models if m['name']==action)
        if engine=='pocket':
            voice=await self.view.menu(Page('PILIH PROFIL POCKET',choices=[(v,v) for v in m['voices']]+[BACK],breadcrumb=PATH))
            if voice in (None,'back'): return
            options=dict(p[4],voice=voice) if len(p)==5 and p[3]=='pocket' else dict(voice=voice,threads=2,eos=-5.,tail=8)
            candidate=(action,1.,p[2],'pocket',options)
        elif engine=='sherpa':
            sid=await self.view.menu(Page('PILIH SPEAKER SUPERTONIC',choices=[(str(n),f'Speaker {n}') for n in m['speaker_ids']]+[BACK],breadcrumb=PATH))
            if sid in (None,'back'): return
            options=dict(p[4],sid=int(sid)) if len(p)==5 and p[3]=='sherpa' else dict(SHERPA_DEFAULTS,sid=int(sid))
            candidate=(action,1.,p[2],'sherpa',options)
        else:
            candidate=(action,p[1] if len(p)==3 else 1.1,p[2])
        while True:
            choice=await self.view.menu(Page('RINCIAN PROFIL SUARA',cards=[('MODEL',describe(candidate)+[f'Sample rate : {m.get("sample_rate","—")}'])],
                card_kinds={0:'info'},choices=[('test','Dengarkan contoh suara'),('save','Terapkan profil suara'),BACK],breadcrumb=PATH))
            if choice in (None,'back'): return
            if choice=='test': await self.test(candidate)
            if choice=='save': await self.commit(data,candidate); return

    async def commit(self,data,p):
        from ..services.voice_config_service import profile
        candidate=profile(*p)
        note='Volume 0% akan membisukan panggilan pasien.' if candidate[2]==0 else 'Worker menerapkan setelah audio aktif selesai.'
        answer=await self.view.menu(Page('KONFIRMASI KONFIGURASI',cards=[('PENGATURAN BARU',describe(candidate))],card_kinds={0:'info'},
             choices=[('no','Batal'),('yes','Simpan konfigurasi')],notice=note,breadcrumb=PATH))
        if answer=='yes':
            await self.owner.call('voice_save',*candidate[:3],data['settings']['version'],*candidate[3:])
            await self.owner.message('KONFIGURASI SUARA','Permintaan tersimpan. Periksa versi yang diterapkan worker.',success=True)

    async def test(self,p):
        answer=await self.view.menu(Page('UJI COBA SUARA',cards=[('PROFIL UJI',describe(p)),('CONTOH PENGUMUMAN',[
            'Nomor antrean, nol nol satu. Silakan menuju Loket satu. Ini pengujian suara SIRASA.'])],
            card_kinds={0:'info'},choices=[('no','Batal'),('yes','Kirim permintaan uji suara')],notice='Volume 0%; uji tidak terdengar.' if p[2]==0 else 'Diputar pada speaker pusat; bukan panggilan pasien.',breadcrumb=PATH))
        if answer=='yes':
            await self.owner.call('voice_request_test',*p)
            import asyncio
            await self.view.menu(await asyncio.to_thread(self.live,True),load=lambda:self.live(True))
