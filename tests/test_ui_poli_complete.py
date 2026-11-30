"""Offline UI/flow regression. No actual database, voice, or patient identities."""
import asyncio
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
import pytest
from prompt_toolkit.utils import get_cwidth
from app.ui import poli_complete as ui
from app.ui.poli_layout import render, width, mode
from app.ui.poli_motion_complete import FRAMES, ONCE, STATIC, glyph
from app.ui.loket_workspace import MenuState

NOW=datetime(2026,11,26,14,tzinfo=timezone(timedelta(hours=7)))


def duty(**kw):
    return dict(dict(assignment_id=7,role='POLI',work_date=NOW.date(),clinic_name='Poli Umum',shift_name='Siang',room_name=None,starts_at=NOW-timedelta(hours=1),ends_at=NOW+timedelta(hours=3),now=NOW,attendance_id=9,checked_in_at=NOW-timedelta(hours=1),checked_out_at=None,availability='AKTIF',rest_until=None,rest_used=False,pending=0),**kw)


def doc(**kw):
    return dict(dict(allowed=True,availability='SIAP',raw='SIAP',claimed=False,examining=False,ready_since=NOW,attendance_id=9,room_id=5,room_name='Ruang U1',doctor_name='Dokter Demo',checked_out_at=None),**kw)


def pat(**kw):
    return dict(dict(queue_id=11,daily_number=8,queue_order=1024,category='REGULER',status='MENUNGGU',visit_status='MENUNGGU_POLI',call_cycles=0,called_at=None,call_id=None,room_id=None,room_name=None,accepted=False,examination_id=None,simulated_nik='0000000000000008',full_name='Pasien Fiktif'),**kw)


def called(**kw):
    return pat(**dict(dict(status='DIPANGGIL',call_cycles=1,attempt_number=1,called_at=NOW-timedelta(minutes=2),call_id=23,room_id=5,room_name='Ruang U1',voice={'state':'DIPUTAR'}),**kw))


def snap(**kw):
    return dict(dict(duty=duty(),state='OPEN',patients=[pat(),called(queue_id=12,daily_number=7)],doctors=[doc()],speaker=None,recent_categories=[]),**kw)


def actions(page):return [c.value for c in page.choices]


def plain(page,w=90,h=32):return '\n'.join(''.join(t for _,t in r) for r in render(page,w,h,0,False))


def test_dashboard_and_priority_projection():
    data=snap(patients=[pat(),pat(queue_id=12,daily_number=9,category='PRIORITAS')],recent_categories=['PRIORITAS','PRIORITAS'])
    assert ui.dashboard(data).payload['upcoming'][0]['number']=='008'
    assert 'next' in actions(ui.calling(data))
    assert 'next' not in actions(ui.calling(dict(data,doctors=[doc(claimed=True)])))
    assert 'next' not in actions(ui.calling(dict(data,state='PREP')))


def test_calling_pagination_preserves_all_active():
    data=snap(patients=[called(queue_id=i,daily_number=i,call_id=i) for i in range(1,10)])
    assert [p['number'] for p in ui.calling(data,0).payload['active']]==['001','002','003','004']
    assert [p['number'] for p in ui.calling(data,2).payload['active']]==['009']
    assert ui.calling(data,99).data[1]==2


@pytest.mark.parametrize('voice,manual,playing', [({'state':'DIPUTAR'},False,False),({'state':'DIPROSES','phase':'PLAYING'},True,True),({'state':'GAGAL'},True,False),(None,False,False)])
def test_voice_truth(voice,manual,playing):
    page=ui.detail(snap(patients=[called(voice=voice)]),11)
    assert 'manual_absent' not in actions(page)
    assert ('manual_recall' in actions(ui.absence_page(page.data)))==(voice is None or manual)
    assert page.payload['patient']['playing']==playing
    assert ('Pengumuman sedang diputar' in plain(page))==playing


def test_read_only_delivered_patient():
    page=ui.detail(snap(patients=[called(status='DILAYANI',examination_id=31)]),11)
    assert actions(page)==['back'];assert page.kind=='patient_status'
    assert 'Memeriksa' in plain(page)


def test_identity_visible_only_verification():
    row=called();data=snap(patients=[row])
    for p in [ui.dashboard(data),ui.calling(data),ui.detail(data,11),ui.queue_page(data),ui.monitor_page(data),ui.receipt(row,data=data)]:
        assert row['simulated_nik'] not in plain(p) and row['full_name'] not in plain(p)
    text=plain(ui.verification(row),38,16).replace('\n','')
    assert row['simulated_nik'] in text


@pytest.mark.parametrize('cycle,expected',[(1,'requeue'),(2,'defer'),(3,'absent')])
def test_absence_cycle(cycle,expected):
    row=called(call_cycles=cycle,attempt_number=3); page=ui.receipt(row,absent='Hasil service')
    assert page.payload['outcome']==expected
    assert ('Aktifkan kembali' in plain(page))==(cycle==2)
    assert actions(ui.absence_page(row))==['miss','back']
    assert 'next' not in actions(page)


def test_queue_filter_and_recall():
    data=snap(patients=[pat(),called(queue_id=12,daily_number=5,status='DITANGGUHKAN')])
    page=ui.queue_page(data,99,'Ditangguhkan')
    assert page.data==0 and len(page.payload['records'])==1
    assert 'aktifkan kembali jika hadir' in page.payload['activation']
    assert page.payload['records'][0][-1]=='Aktivasi manual'
    assert not ui.upcoming(dict(data,patients=[data['patients'][1]]))
    assert 'suspended' in actions(ui.calling(data))
    assert not ui.queue_page(data,0,'Memeriksa').payload['records']


def test_monitor_room_id_ambiguous():
    data=snap(patients=[called()],doctors=[doc(claimed=True)])
    assert ui.monitor_page(data).payload['doctors'][0]['number']=='008'
    assert ui.monitor_page(dict(data,patients=[called(),called(queue_id=12,daily_number=7)])).payload['doctors'][0]['number']=='Tidak pasti'
    assert ui.monitor_page(dict(data,doctors=[doc(claimed=True),doc(attendance_id=10,claimed=True)])).payload['doctors'][0]['number']=='Tidak pasti'
    assert not ui.monitor_page(data,0,'Siap').payload['doctors']


@pytest.mark.parametrize('state,changes,expected', [('OPEN',{},'Sisa waktu shift'),('PREP',{'starts_at':NOW+timedelta(minutes=10)},'Menuju jam pelayanan'),('EARLY',{'starts_at':NOW+timedelta(minutes=30)},'Menuju waktu check-in'),('OPEN',{'availability':'ISTIRAHAT','rest_until':NOW+timedelta(minutes=9)},'Sisa istirahat'),('SOFT',{'pending':2,'checkout_seconds':50},'Auto check-out (menunggu validasi)'),('BLOCKED',{},'Waktu shift')])
def test_shift_states(state,changes,expected):
    page=ui.shift_page(snap(state=state,duty=duty(**changes),patients=[]))
    assert page.payload['countdown_title']==expected
    assert ('rest' in actions(page))==(state=='OPEN' and not changes)
    assert 'checkout' not in actions(page)
    assert 'Check-out belum tersedia' in plain(page)


def test_rest_denied_with_unanswered_call():
    assert 'rest' not in actions(ui.shift_page(snap()))
    assert 'Selesaikan konfirmasi' in plain(ui.shift_page(snap()))


def test_public_snapshot_only_and_privacy():
    rows=[dict(ticket_number=f'{i:03d}',room_name='Ruang U1',called_at=NOW-timedelta(minutes=i),full_name='SECRET') for i in range(1,8)]
    page=ui.public_page(rows,7)
    assert len(page.payload['calls'])==4
    assert 'SECRET' not in repr(page.payload)
    assert 'PANGGILAN AKTIF LAINNYA' in plain(page)
    assert 'Belum ada panggilan' in plain(ui.public_page([],7))


def test_event_observation_no_replay_or_disappearing_call():
    view=object.__new__(ui.PoliWorkspace)
    view._poli_previous=None;view._poli_once='';view._poli_once_at=0;view._poli_seen=set()
    first=dict(ticket_number='008',room_name='U1',called_at=NOW)
    older=dict(ticket_number='007',room_name='U2',called_at=NOW-timedelta(minutes=1))
    view._observe(ui.public_page([first,older],7),1);assert view._poli_once==''
    view._observe(ui.public_page([older],7),2);assert view._poli_once==''
    again=dict(first,called_at=NOW+timedelta(minutes=5))
    view._observe(ui.public_page([again,older],7),3);assert view._poli_once=='public' and view._poli_once_at==3
    view._observe(ui.public_page([again,older],7),4);assert view._poli_once_at==3
    page=ui.detail(snap(patients=[called()]),11,event='call')
    view._observe(page,5);view._observe(ui.detail(snap(patients=[called()]),11,event='call'),6);assert view._poli_once_at==5


def test_focus_does_not_switch_on_removed_action():
    state=MenuState(ui.calling(snap(patients=[pat()])))
    assert state.selection()[0]=='next'
    state.update(ui.calling(snap(patients=[pat()],doctors=[])))
    assert state.selection() is None


@pytest.mark.parametrize('w,h',[(38,16),(70,25),(98,30),(118,45)])
def test_all_layout_widths(w,h):
    data=snap(patients=[called(full_name='Nama panjang '+('界'*60)),pat(queue_id=12)],doctors=[doc(room_name='Ruang '+('界'*30),doctor_name='Nama '+('界'*30))]);row=data['patients'][0]
    pages=[ui.dashboard(data),ui.calling(data),ui.detail(data,11),ui.verification(row),ui.receipt(row,data=data),ui.receipt(row,absent='Ditangguhkan'),ui.absence_page(row),ui.queue_page(data),ui.monitor_page(data),ui.shift_page(data),ui.public_page([dict(ticket_number='008',room_name='Ruang U1',called_at=NOW)],7)]
    for page in pages:
        rows=render(page,w,h,0,True,page.event,0)
        assert rows and max(map(width,rows))<=w,(page.kind,w,max(map(width,rows)))


def test_motion_22_fixed_width_and_static():
    assert len(FRAMES)==22
    for k in FRAMES:
        frames=[glyph(k,i*.2,True) for i in range(25)]
        assert len(set(map(get_cwidth,frames)))==1
        assert glyph(k,0,False)==glyph(k,30,False)
        if k in ONCE:assert glyph(k,30,True).strip()==STATIC[k].strip()


def test_controller_calls_one_service_and_preserves_flow():
    row=called();data=snap(patients=[row]);events=[]
    class View:
        async def menu(self,page,*args):
            events.append(page.title)
            return ('yes',None) if page.kind=='verify' else ('back',None)
    c=ui.PoliController(SimpleNamespace(role='POLI',user_id=3),View());c.data=lambda ident:data
    async def live(title,load):
        page=load();events.append(page.title)
        return ('arrive',page.data) if page.kind=='attendance' else ('back',page.data)
    async def action(fn,*a,**k):events.append((fn.__name__,a,k));return True,8
    c.live=live;c.action=action
    asyncio.run(c.detail(7,11,called=True))
    calls=[x for x in events if isinstance(x,tuple)]
    assert calls==[('confirm_arrival',(7,11,1,(row['simulated_nik'],row['full_name'])),{})]
    assert events[-1]=='Serah Terima Berhasil'


def test_doctor_detail_read_only_and_stale():
    data=snap(patients=[called()],doctors=[doc(claimed=True)])
    page=ui.monitor_page(data)
    room=next(c.value for c in page.choices if isinstance(c.value,tuple))
    detail=ui.doctor_detail(data,room[1]);assert actions(detail)==['back']
    assert '008' in plain(detail) and 'Dialokasikan' in plain(detail)
    assert ui.doctor_detail(dict(data,doctors=[]),room[1]).notice_error


def test_actual_keyboard_and_private_header():
    """Uses the real Workspace/Application on the installed project."""
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput
    async def scenario(pipe):
        view=ui.PoliWorkspace('Operator Demo',input=pipe,output=DummyOutput(),role_label='Poli',motion_enabled=False)
        view.location='Poli Umum';view.shift='Siang'
        async def flow():
            try:
                task=asyncio.create_task(view.menu(ui.detail(snap(patients=[called()]),11)))
                await asyncio.sleep(.05);pipe.send_text('\x1b[B\r')
                result=await asyncio.wait_for(task,2);assert result[0]=='absent'
                public=asyncio.create_task(view.menu(ui.public_page([dict(ticket_number='008',room_name='U1',called_at=NOW)],7)))
                await asyncio.sleep(.05)
                header=''.join(t for _,t in view._header())
                assert 'Operator Demo' not in header and 'Siang' not in header
                pipe.send_text('\x1b');result=await asyncio.wait_for(public,2);assert result[0] is None
                view.app.exit(result=True)
            except BaseException as exc:view.app.exit(exception=exc)
        assert await asyncio.wait_for(view.app.run_async(pre_run=lambda:view.app.create_background_task(flow())),5)
    with create_pipe_input() as pipe:asyncio.run(scenario(pipe))


def test_adaptive_page_sizes_and_context():
    data=snap(patients=[called(queue_id=i,daily_number=i,call_id=i) for i in range(1,10)])
    assert len(ui.calling(data,size=2).payload['active'])==2
    assert ui.calling(data,size=2).context!=ui.calling(data,size=4).context
    assert len(ui.queue_page(data,size=3).payload['records'])==3
    c=ui.PoliController(SimpleNamespace(role='POLI'),SimpleNamespace(app=SimpleNamespace(output=SimpleNamespace(get_size=lambda:SimpleNamespace(columns=40,rows=16)))))
    assert c.page_size('doctor')==2 and c.page_size('queue')==3


@pytest.mark.parametrize('attempt,expected',[(1,'recall'),(2,'recall'),(3,'miss')])
def test_attempt_actions_latest_flow(attempt,expected):
    row=called(attempt_number=attempt,voice={'state':'GAGAL'})
    page=ui.absence_page(row)
    assert actions(page)==[expected,'manual_'+expected,'back']
    assert f'Panggilan {attempt}/3' in plain(page)
    assert actions(ui.absence_page(dict(row,call_id=None)))==['back']


def test_latest_flow_recall_no_duplicate():
    from test_poli_ui_001 import FakeView
    row=called();v=FakeView(['absent','recall','back']);c=ui.PoliController(SimpleNamespace(role='POLI'),v)
    c.data=lambda ident:snap(patients=[row]);calls=[]
    async def action(fn,*args,**kwargs):
        calls.append((fn,args,kwargs));row.update(attempt_number=2,call_id=24);return True,{}
    c.action=action
    asyncio.run(c.detail(7,11))
    assert calls==[(ui.s.recall_current,(7,11,1,23),{'manual':False})]
    assert v.pages[-1].payload['patient']['attempt']==2


@pytest.mark.parametrize('cycle,outcome',[(1,'requeue'),(2,'defer'),(3,'absent')])
def test_latest_flow_miss_once(cycle,outcome):
    from test_poli_ui_001 import FakeView
    row=called(call_cycles=cycle,attempt_number=3);v=FakeView(['absent','miss','yes','back']);c=ui.PoliController(SimpleNamespace(role='POLI'),v)
    c.data=lambda ident:snap(patients=[row]);calls=[]
    async def action(fn,*args,**kwargs):calls.append((fn,args,kwargs));return True,'Hasil service'
    c.action=action
    asyncio.run(c.detail(7,11))
    assert calls==[(ui.s.mark_absent,(7,11,cycle,23),{'manual':False})]
    assert v.pages[-1].payload['outcome']==outcome


def test_reactivation_confirm_and_cancel():
    from test_poli_ui_001 import FakeView
    row=pat(status='DITANGGUHKAN',call_cycles=2)
    for answer in ('no','yes'):
        v=FakeView([('activate',11,2),answer,'back'])
        v.app=SimpleNamespace(output=SimpleNamespace(get_size=lambda:SimpleNamespace(columns=80,rows=25)))
        c=ui.PoliController(SimpleNamespace(role='POLI'),v);c.data=lambda ident:snap(patients=[row]);calls=[]
        async def action(fn,*args,**kwargs):calls.append((fn,args,kwargs));return True,8
        c.action=action
        asyncio.run(c.suspended(7))
        assert calls==([(ui.s.reactivate,(7,11,2),{})] if answer=='yes' else [])
    assert ('activate',11,2) not in actions(ui.suspended_page(snap(state='PREP',patients=[row])))
    assert 'Aktifkan kembali' in plain(ui.suspended_page(snap(patients=[row])))


def test_router_selects_new_workspace(monkeypatch):
    from app.ui import menu_clinical
    calls=[]
    class View:
        def __init__(self,name,**kwargs):calls.append((name,kwargs))
        def run(self,fn,**kwargs):calls.append((fn.__self__.__class__,kwargs))
    monkeypatch.setattr(ui,'PoliWorkspace',View)
    menu_clinical.run_clinical_dashboard(SimpleNamespace(role='POLI',full_name='Demo'),show_opening=False)
    assert calls==[('Demo',{'role_label':'Poli'}),(ui.PoliController,{'show_opening':False})]


def rendered_menu(page, columns=100, height=32):
    """Render via real PoliWorkspace method, not an independent mockup."""
    view=object.__new__(ui.PoliWorkspace)
    view.app=SimpleNamespace(output=SimpleNamespace(get_size=lambda:SimpleNamespace(columns=columns,rows=height)))
    view._poli_previous=None;view._poli_once='';view._poli_once_at=0
    view._poli_seen=set();view._poli_enter=0
    view.processing=False;view.motion=SimpleNamespace(enabled=False)
    view.state=MenuState(page)
    return view,view._menu_rows()


@pytest.mark.parametrize('columns,height',[(40,20),(80,25),(100,32),(140,45)])
def test_loket_menu_block_left_alignment(columns,height):
    page=ui.dashboard(snap())
    view,(rows,cursor)=rendered_menu(page,columns,height)
    assert view._content_width()==max(8,min(columns-2,90))
    indent=rows[cursor][0][1]
    assert rows[cursor][1][1].startswith('❯ ')
    titles=[c.title for c in page.choices]
    from app.ui.loket_workspace import _wrap,_width
    group=min(view._content_width(),max(_width(t)+2 for t in titles))
    expected=sum(len(_wrap(t,max(1,group-2))) for t in titles)
    assert len(rows[cursor:])==expected
    assert all(r[0][1]==indent for r in rows[cursor:])
    assert all(width(r)<=columns for r in rows)


def test_loket_card_renderer_and_paired_borders():
    from app.ui.loket_workspace import _card_rows
    from app.ui.poli_layout import card,group_cards,line
    items=[line('1.  008  ·  PRIORITAS','warning'),line('2.  009  ·  REGULER','number')]
    assert card('ANTREAN SELANJUTNYA',items,44)==_card_rows('ANTREAN SELANJUTNYA',items,44,'class:rule')
    rows=group_cards([('A',[line('001'),line('Detail'),line('Ruang 1')],False),('B',[line('002')],False)],90,2)
    last=''.join(t for _,t in rows[-1]);assert last.count('└')==2 and last.count('┘')==2
    assert not any('└' in ''.join(t for _,t in r) for r in rows[:-1])


def test_dashboard_actual_render_preserves_facts_and_menu_budget():
    data=snap(doctors=[doc(claimed=True),doc(attendance_id=10,room_id=6,room_name='Ruang U2'),doc(attendance_id=None,allowed=False,room_id=7)],patients=[called(queue_id=12,daily_number=7),pat(),pat(queue_id=13,daily_number=9,category='PRIORITAS'),pat(queue_id=14,daily_number=10)])
    page=ui.dashboard(data);view,(rows,cursor)=rendered_menu(page,100,32)
    text='\n'.join(''.join(t for _,t in r) for r in rows)
    assert len(rows)<=27
    for label in ('Reguler menunggu','Prioritas menunggu','Ditangguhkan','007','Ruang U1','Dipanggil: 13:58:00 WIB','Panggilan suara selesai','1.  009  ·  PRIORITAS','KESIAPAN DOKTER','Siap: 1','Sibuk: 1','Lainnya: 1','MENU PELAYANAN','Logout'):
        assert label in text
    assert '█' not in text  # decorative art yields to information and navigation
    _,(tall,_)=rendered_menu(page,120,45)
    assert '█' in '\n'.join(''.join(t for _,t in r) for r in tall)


def test_dashboard_shows_call_blocker_even_with_active_call():
    data=snap(doctors=[doc(claimed=True)])
    assert 'Menunggu dokter siap.' in plain(ui.dashboard(data))
    assert 'next' not in actions(ui.calling(data))
    unknown=dict(data);unknown.pop('recent_categories')
    assert 'Urutan belum dapat dipastikan' in plain(ui.dashboard(unknown))
