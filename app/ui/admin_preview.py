"""Preview UI Admin tanpa koneksi database. Semua perubahan hanya dalam memori."""
from datetime import date, datetime, time, timezone, timedelta
from ..services.admin_monitor_service import summarize_attendance
from ..services.scheduling_rules import parse_shift_clock
from ..services.loket_service import project_waiting
from ..session import UserSession
from ..utils.sherpa_assets import SAMPLE_RATE
from .admin_workspace import AdminWorkspace
from .admin_controller import AdminController


class PreviewService:
    def __init__(self):
        self.monitor_reads={}
        self.voice = dict(model_name='id_ID-news_tts-medium.onnx',length_scale=1.1,volume=100,version=1)
        self.voice_test = None
        self.rollover_open = True
        self.rollover_logs = []

        self.rows = {
            'users': [dict(id=i,full_name=n,username=u,role=r,is_active=True) for i,(n,u,r) in enumerate([
                ('Admin Simulasi','demo','ADMIN'),('Rafli Wijaya','Jaya','LOKET'),('Nadya Lestari','Nadya','POLI'),('Bima Saputra','Bima','DOKTER')],1)],
            'clinics':[dict(id=1,code='UMUM',name='Poli Umum',estimated_exam_minutes=15,buffer_minutes=15,is_active=True)],
            'rooms':[dict(id=1,code='U1',name='Ruang U1',clinic='Poli Umum',is_active=True)],
            'counters':[dict(id=1,code='L1',name='Loket 1',is_active=True),dict(id=2,code='L2',name='Loket 2',is_active=True)],
            'shifts':[dict(id=1,name='Pagi',start_time='07:00',end_time='12:00',is_active=True)],
            'weekly':[], 'daily':[], 'sessions':[],
        }

    def voice_snapshot(self,session):
        p=self.voice
        return dict(settings=dict(p),fresh=True,test=self.voice_test,terminal=dict(name='Speaker SIMULASI',age=0,
                    last_heartbeat_at='Simulasi (tanpa audio)',voice_runtime=dict(phase='READY',
                    models=[dict(name='id_ID-news_tts-medium.onnx',quality='medium',sample_rate=22050),dict(name='indonesian-6l',engine='pocket',quality='6L',sample_rate=24000,voices=['casual','announcer']),dict(name='sherpa-onnx-supertonic-3-tts-int8-2026-05-11',engine='sherpa',quality='INT8',sample_rate=SAMPLE_RATE,speaker_ids=list(range(10)))],
                    default=['id_ID-news_tts-medium.onnx',1.1,100],active=[p['model_name'],p['length_scale'],p['volume']]+([p['engine_name'],p['engine_options']] if p.get('engine_name') in ('pocket','sherpa') else []),applied_version=p['version'])))

    def voice_save(self,session,model,scale,volume,expected,engine="piper",options=None):
        from ..services.voice_config_service import profile
        p=profile(model,scale,volume,engine,options)
        self.voice.update(model_name=p[0],length_scale=p[1],volume=p[2],version=expected+1,engine_name=engine,engine_options=options or {})
        return expected+1

    def voice_request_test(self,session,model,scale,volume,engine="piper",options=None):
        self.voice_test=dict(engine_name=engine,model_name=model,length_scale=scale,volume=volume,state='DILEWATI',failure_note='Preview simulasi; tidak memutar audio.')
        return 1

    def rollover_dates(self,session):
        day=datetime.now(timezone(timedelta(hours=7))).date()-timedelta(days=1)
        return [day] if self.rollover_open else []

    def rollover_preview(self,session,day):
        from ..services.rollover_service import Plan, _day
        parsed=_day(day,datetime.now(timezone(timedelta(hours=7))).date())
        rows=(dict(ticket_id=100,service_date=parsed,daily_number=1,final_status='AKTIF',
            loket_id=100,loket_status='DIPANGGIL',claimed_counter_id=1,counter_name='Loket 1',
            poli_id=None,poli_status=None,claimed_room_id=None,room_name=None,service_id=None,
            service_result=None,visit_id=None,visit_status=None,active_exam=False,active_transfer=False,
            has_exam=False,service_matches=True,visit_matches=True),) if parsed in self.rollover_dates(session) else ()
        return Plan(parsed,rows,((100,'MENUNGGU'),) if rows else ())

    def rollover_close(self,session,plan,registration_number=None):
        from ..services.admin_service import AdminValidationError
        if plan!=self.rollover_preview(session,plan.day) or registration_number is not None:
            raise AdminValidationError('Data simulasi berubah.')
        self.rollover_open=False
        self.rollover_logs.append(dict(created_at=datetime.now(),actor='Admin Simulasi',reason=f'{plan.day} · Simulasi penutupan'))
        return len(plan.safe),len(plan.pending)

    def rollover_history(self,session): return list(self.rollover_logs)

    def list_data(self,session,kind): return [dict(r) for r in self.rows[kind]]
    def dashboard_overview(self,session):
        return dict(today_date=date.today(),assignment_by_role={r:sum(x['duty_type']==r for x in self.rows['daily'] if x['work_date']==date.today().isoformat()) for r in ('LOKET','POLI','DOKTER')},active_counters=len(self.rows['counters']),active_clinics=len(self.rows['clinics']),active_rooms=len(self.rows['rooms']),active_shifts=len(self.rows['shifts']),active_staff=sum(r['is_active'] for r in self.rows['users']),total_staff=len(self.rows['users']))
    def monitoring_snapshot(self,session,kind):
        # Jam dan angka simulasi tetap jelas terpisah dari database asli.
        day=datetime.now(timezone(timedelta(hours=7))).date()
        now=datetime.combine(day,time(9,30))
        self.monitor_reads[kind]=self.monitor_reads.get(kind,0)+1
        changed=self.monitor_reads[kind]>=2
        common=dict(assignment_status='TERJADWAL',account_active=True,shift_active=True,location_active=True,
                    shift='Pagi',start_time=time(7),end_time=time(12),shift_id=1,check_out=None,
                    check_in=datetime.combine(day,time(7)),availability='AKTIF')
        rows=summarize_attendance([
            dict(common,id=1,role='LOKET',staff='Rafli Wijaya',location='Loket 1',counter_id=1,clinic_id=None,room_id=None),
            dict(common,id=2,role='POLI',staff='Nadya Lestari',location='Poli Umum',counter_id=None,clinic_id=1,room_id=None,check_in=None,availability=None),
            dict(common,id=3,role='DOKTER',staff='Bima Saputra',location='Ruang U1',counter_id=None,clinic_id=1,room_id=1,availability='SIAP'),
        ],now)
        data=dict(day=day,now=now,attendance=rows)
        t=dict(issued=8,completed=1,registered=5 if changed else 4,loket_waiting=2 if changed else 3,poli_waiting=3 if changed else 2,counters=len(self.rows['counters']),clinics=len(self.rows['clinics']),rooms=len(self.rows['rooms']),shifts=len(self.rows['shifts']),active_staff=sum(r['is_active'] for r in self.rows['users']),total_staff=len(self.rows['users']))
        if kind=='dashboard':data['totals']=dict(t,old_claims=int(self.rollover_open))
        elif kind=='loket':
            waiting=[dict(daily_number=n,category=c,call_cycles=0) for n,c in [(6,'REGULER'),(7,'PRIORITAS'),(8,'PRIORITAS')]]
            if changed: waiting=[r for r in waiting if r['daily_number']!=7]
            upcoming,blocked=project_waiting(waiting,1 if changed else 0)
            data.update(counters=[dict(id=1,name='Loket 1',is_active=True,status='DIPANGGIL',daily_number=7 if changed else 5,category='PRIORITAS' if changed else 'REGULER',service_date=day),
                                       dict(id=2,name='Loket 2',is_active=True,status=None,daily_number=None,category=None,service_date=None)],
                        groups=[dict(category='REGULER',status='MENUNGGU',count=1),dict(category='PRIORITAS',status='MENUNGGU',count=1 if changed else 2)],upcoming=upcoming,blocked=blocked)
        elif kind=='poli':
            data.update(clinics=[dict(id=1,name='Poli Umum',is_active=True,waiting=3 if changed else 2,called=0,serving=1,suspended=0)],
                        sessions=[dict(id=1,clinic_id=1,shift='Pagi',start_time=time(7),end_time=time(12),slots=4 if changed else 5)],
                        rooms=[dict(id=1,clinic_id=1,name='Ruang U1',is_active=True,status=None,daily_number=None,service_date=None,exam_active=False)])
        return data

    def monitoring_history(self,session,kind,day=None):
        today=datetime.now(timezone(timedelta(hours=7))).date()
        from ..services.admin_service import _date
        day=_date(day,'Tanggal riwayat') if day is not None else today
        row=dict(id=1,at=datetime.combine(day,time(9,10)))
        common=dict(daily_number=5,service_date=day,category='REGULER',stage='LOKET',location='Loket 1')
        extra={'calls':dict(common,call_type='AWAL',cycle_number=1,attempt_number=1,staff='Rafli Wijaya'),
               'tts':dict(common,state='DIPUTAR',call_type='AWAL',cycle_number=1,attempt_number=1,has_failure_note=False,claimed_at=row['at'],finished_at=row['at']),
               'service':dict(common,result='BERHASIL',clinic='Poli Umum',visit_status='MENUNGGU_POLI',finished_at=row['at']),
               'activity':dict(action='CREATE_ASSIGNMENT',entity_name='duty_assignments',staff='Admin Simulasi'),
               'attendance':dict(work_date=day,staff='Rafli Wijaya',role='LOKET',shift='Pagi',start_time=time(7),end_time=time(12),location='Loket 1',assignment_status='TERJADWAL',check_in=row['at'],check_out=None,availability='AKTIF')}[kind]
        rows=[dict(row,**extra)]
        # Preview alignment across short/long names, mixed roles, empty check-in.
        if kind=='attendance':
            rows=[dict(rows[0],id=i,staff=name,role=role,shift='Layanan Harian' if i%2 else 'Pagi',check_in=row['at'] if i%2 else None) for i,(name,role) in enumerate([('Nadya Lestari','POLI'),('Dina Maharani','POLI'),('Alya Putri','POLI'),('Salsa Permata','DOKTER'),('Nisa Kirana','LOKET'),('Arif Pratama','DOKTER'),('Petugas Simulasi Nama Panjang','LOKET')],1)]
        return dict(day=day,rows=rows if day==today else [],truncated=False)

    def contextual_dashboard(self,session,kind):
        day=datetime.now(timezone(timedelta(hours=7))).date()
        data=dict(day=day,now=datetime.combine(day,time(9,30)))
        if kind in ('users','counters','clinics','rooms','shifts','weekly'):
            data['rows']=self.list_data(session,kind)
        elif kind=='daily':data['rows']=[r for r in self.rows['daily'] if str(r['work_date'])==str(day)]
        elif kind=='facilities':data['groups']={k:self.list_data(session,k) for k in ('counters','clinics','rooms')}
        elif kind=='schedules':
            data['rows']=[r for r in self.rows['daily'] if str(r['work_date'])==str(day)]
            data['plan']=self.schedule_preview(session)
        elif kind=='monitor':
            data.update(self.monitoring_snapshot(session,'dashboard'))
            data['queue']=[dict(stage=stage,status='MENUNGGU',count=data['totals'][stage.lower()+'_waiting']) for stage in ('LOKET','POLI')]
            data['old_claims']=0
        elif kind=='history':
            data['counts']={k:self.contextual_history(session,k,day)['counts'] for k in ('service','calls','tts','activity','attendance')}
            data['recent']={k:self.monitoring_history(session,k,day)['rows'][:1] for k in ('service','calls','tts','activity')}
        return data

    def contextual_history(self,session,kind,day=None):
        from .admin_dashboards import group_counts
        data=self.monitoring_history(session,kind,day)
        fields={'service':('result',),'calls':('call_type','stage'),'tts':('state',),'activity':('entity_name',),'attendance':('assignment_status','presence')}[kind]
        rows=[dict(r,presence='CHECK-OUT' if r.get('check_out') else 'CHECK-IN' if r.get('check_in') else 'BELUM CHECK-IN') for r in data['rows']]
        return dict(data,counts=group_counts(rows,*fields))

    def add(self,kind,**fields):
        id=max([r['id'] for r in self.rows[kind]] or [0])+1
        self.rows[kind].append(dict(id=id,is_active=True,**fields));return id
    def get(self,kind,id):return next(r for r in self.rows[kind] if r['id']==id)
    def create_staff(self,s,u,n,p,r):return self.add('users',username=u,full_name=n,role=r)
    def set_staff_active(self,s,id,active):self.get('users',id)['is_active']=active
    def create_clinic(self,s,c,n,e,b):return self.add('clinics',code=c,name=n,estimated_exam_minutes=e,buffer_minutes=b)
    def create_room(self,s,id,c,n):return self.add('rooms',code=c,name=n,clinic=self.get('clinics',id)['name'])
    def create_counter(self,s,c,n):return self.add('counters',code=c,name=n)
    def create_shift(self,s,n,b,e):return self.add('shifts',name=n,start_time=b,end_time=e)
    def assignment(self,user,shift,duty,loc):
        staff=self.get('users',user)
        return dict(user_id=user,shift_id=shift,location_id=loc,staff_name=staff['full_name'],username=staff['username'],shift=self.get('shifts',shift)['name'],duty_type=duty,location_name=self.get({'LOKET':'counters','POLI':'clinics','DOKTER':'rooms'}[duty],loc)['name'])
    def create_weekly_schedule(self,s,u,d,sh,r,l,b,e):return self.add('weekly',**self.assignment(u,sh,r,l),weekday=d,valid_from=b,valid_until=e)
    def create_daily_assignment(self,s,u,d,sh,r,l):return self.add('daily',**self.assignment(u,sh,r,l),work_date=d,status='TERJADWAL')


    def _schedule_rows(self,kind):
        from ..services.admin_service import _date
        result=[]
        for r in self.rows[kind]:
            if kind=='weekly' and not r['is_active']:continue
            user=self.get('users',r['user_id']);shift=self.get('shifts',r['shift_id']);duty=r['duty_type']
            location=self.get({'LOKET':'counters','POLI':'clinics','DOKTER':'rooms'}[duty],r['location_id'])
            clinic=location if duty=='POLI' else next((c for c in self.rows['clinics'] if c['name']==location.get('clinic')),None) if duty=='DOKTER' else None
            row=dict(r,staff=user['full_name'],role=user['role'],account_active=user['is_active'],shift_active=shift['is_active'],location_active=location['is_active'] and (clinic is None or clinic['is_active']),location=location['name'],start_time=parse_shift_clock(str(shift['start_time'])),end_time=parse_shift_clock(str(shift['end_time']), end=True),counter_id=location['id'] if duty=='LOKET' else None,clinic_id=location['id'] if duty=='POLI' else None,room_id=location['id'] if duty=='DOKTER' else None,station_id=None,target_clinic=clinic['id'] if clinic else None,clinic_name=clinic['name'] if clinic else None)
            if kind=='weekly':row.update(valid_from=_date(r['valid_from'],'Mulai'),valid_until=_date(r['valid_until'],'Akhir') if r['valid_until'] else None)
            else:row.update(work_date=_date(r['work_date'],'Tanggal'),weekly_schedule_id=r.get('weekly_schedule_id'))
            result.append(row)
        return result

    def schedule_preview(self,session,begin=None,end=None):
        from ..services.schedule_service import bounds,make_plan
        from .admin_schedule import today_wib
        a,b=bounds(today_wib(),begin,end)
        return make_plan(a,b,self._schedule_rows('weekly'),[r for r in self._schedule_rows('daily') if a<=r['work_date']<=b],self.rows['sessions'])

    def schedule_generate(self,session,begin=None,end=None,expected=None):
        from ..services.schedule_service import Result,AdminValidationError
        plan=self.schedule_preview(session,begin,end)
        if expected is not None and plan!=expected:raise AdminValidationError('Jadwal berubah sejak preview.')
        if plan.conflicts:return Result(plan)
        for entry in plan.entries:
            if entry.status!='BARU':continue
            r=entry.row
            self.create_daily_assignment(session,r['user_id'],str(r['work_date']),r['shift_id'],r['duty_type'],r['location_id'])
            self.rows['daily'][-1]['weekly_schedule_id']=r['id']
        for day,clinic,shift in plan.sessions:
            c=self.get('clinics',clinic);s=self.get('shifts',shift)
            self.add('sessions',service_date=day,clinic_id=clinic,shift_id=shift,clinic_name=c['name'],shift=s['name'],start_time=s['start_time'],end_time=s['end_time'],active=c['is_active'] and s['is_active'])
        return Result(plan,plan.new,len(plan.sessions))

    def schedule_sessions(self,session,begin,end):
        from ..services.schedule_service import bounds
        from .admin_schedule import today_wib
        a,b=bounds(today_wib(),begin,end)
        return [r for r in self.rows['sessions'] if a<=r['service_date']<=b]


def main():
    session=UserSession(1,'demo','PREVIEW · DATA FIKTIF','ADMIN')
    view=AdminWorkspace(session.full_name)
    view.run(AdminController(session,view,PreviewService()).run)


if __name__=='__main__': main()
