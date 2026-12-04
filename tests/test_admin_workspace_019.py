import asyncio
from threading import Event, Thread
import time
from datetime import date
import pytest
from prompt_toolkit.input import create_pipe_input
from app.session import UserSession
from app.ui.admin_controller import AdminController, dashboard_page
from app.ui.admin_workspace import AdminWorkspace, Field, Page
from app.ui.admin_preview import PreviewService
from app.services.admin_service import AdminValidationError
from test_loket_workspace_009 import ScreenOutput, snapshot

SESSION=UserSession(1,'demo','Admin Fiktif','ADMIN')

class View:
    def __init__(self,menus=(),forms=()):
        self.menus=iter(menus);self.forms=iter(forms);self.pages=[];self.fields=[]
    async def menu(self,page,load=None):
        self.pages.append(page); action=next(self.menus)
        assert action is None or action in [k for k,_ in page.choices]
        return action
    async def form(self,title,fields,notice=''):
        self.fields.append((title,fields,notice));return next(self.forms)


def test_dashboard_no_false_attendance():
    s=PreviewService();p=dashboard_page(s.dashboard_overview(SESSION))
    assert p.metrics=={'LOKET':0,'POLI':0,'DOKTER':0}
    assert 'bukan kehadiran' in str(p.cards)
    assert [k for k,_ in p.choices]==['users','facilities','logout']
    live=AdminController(SESSION,View(),s).dashboard()
    assert [k for k,_ in live.choices]==['monitor','users','facilities','schedules','attendance','history','voice','rollover','hsc','logout']

@pytest.mark.parametrize('kind,values', [
    ('users',dict(name='Petugas',username='test',role='LOKET',password='example-test12',confirm='example-test12')),
    ('clinics',dict(code='MATA',name='Poli Mata',exam='15',buffer='10')),
    ('rooms',dict(clinic=1,code='U2',name='Ruang U2')),
    ('counters',dict(code='L2',name='Loket 2')),
    ('shifts',dict(name='Siang',start='12:00',end='17:00')),
    ('weekly',dict(staff=2,shift=1,location=1,day=1,start='2026-11-23',end='')),
    ('daily',dict(staff=2,shift=1,location=1,date='2026-11-23')),
])
def test_create_all_existing_services(kind,values):
    s=PreviewService();n=len(s.rows[kind]);v=View((['LOKET'] if kind in ('weekly','daily') else [])+['back'],[values])
    if kind in ('shifts','weekly','daily'):
        with pytest.raises(AdminValidationError):
            asyncio.run(AdminController(SESSION,v,s).create(kind))
        assert len(s.rows[kind])==n and not v.pages and not v.fields
        return
    asyncio.run(AdminController(SESSION,v,s).create(kind))
    assert len(s.rows[kind])==n+1
    assert v.pages[-1].success
    if kind=='users': assert not values['password'] and 'password' not in s.rows['users'][-1]


def test_retry_preserves_nonsecret_fields():
    s=PreviewService();n=len(s.rows['users'])
    a=dict(name='Petugas',username='test',role='LOKET',password='bad',confirm='different')
    b=dict(a,password='example-test12',confirm='example-test12')
    v=View(['back'],[a,b]);asyncio.run(AdminController(SESSION,v,s).create('users'))
    assert len(s.rows['users'])==n+1
    f={x.key:x for x in v.fields[1][1]};assert f['name'].default=='Petugas' and f['password'].default==''
    assert 'tidak cocok' in v.fields[1][2]

@pytest.mark.parametrize('confirm', ['back','confirm'])
def test_status_confirmation(confirm):
    s=PreviewService();v=View([confirm]+(['back'] if confirm=='confirm' else []),[dict(staff=2,active=False)])
    asyncio.run(AdminController(SESSION,v,s).status())
    assert s.rows['users'][1]['is_active']==(confirm!='confirm')


def test_filter_and_detail():
    s=PreviewService();v=View(['filter',0,'back','back'],[dict(query='',role='DOKTER')]);asyncio.run(AdminController(SESSION,v,s).records('users'))
    assert '1 data' in str(v.pages[1].cards)
    assert 'Bima Saputra' in str(v.pages[2].cards)
    assert 'Username: Bima' in str(v.pages[2].cards)


@pytest.mark.parametrize('size',[(34,100),(24,80)])
def test_real_renderer_form_masking_dynamic_height(size):
    output=ScreenOutput(*size);frames=[];ready=Event();done=Event();result=[];errors=[]
    with create_pipe_input() as pipe:
        v=AdminWorkspace('Admin Simulasi',input=pipe,output=output)
        def render(_):
            f=snapshot(v,output.size);frames.append(f)
            if 'Username' in f and v.mode=='form': ready.set()
            if 'DATA TERSIMPAN' in f: done.set()
        v.app.after_render+=render
        async def controller():
            result.append(await v.form('Tambah akun',[Field('u','Username'),Field('p','Password',secret=True)]))
            await v.menu(Page('Berhasil',choices=[('back','Kembali')],notice='Data berhasil disimpan.',success=True))
        def send():
            if not ready.wait(3): errors.append('form');return
            pipe.send_text('demo\tsecret-test\t\r')
            if not done.wait(3): errors.append('success');return
            pipe.send_text('\r')
        def bounded():
            try:send()
            finally:
                time.sleep(.4)
                if v.app.is_running:v.app.loop.call_soon_threadsafe(v.app.exit)
        t=Thread(target=bounded,daemon=True);t.start();v.run(controller);t.join(4)
    assert not errors
    assert result==[dict(u='demo',p='secret-test')]
    assert all('secret-test' not in f for f in frames)
    f=next(f for f in frames if 'Username' in f); lines=f.splitlines()
    top=next(i for i,l in enumerate(lines) if '┌' in l);bottom=next(i for i,l in enumerate(lines) if '└' in l)
    assert bottom-top<15 and bottom<len(lines)-2
    assert output.entered==output.exited==1


def test_real_render_success_animation_has_multiple_frames():
    output=ScreenOutput(34,100);frames=[];ready=Event()
    with create_pipe_input() as pipe:
        v=AdminWorkspace('Admin',input=pipe,output=output)
        def render(_):
            f=snapshot(v,output.size);frames.append(f)
            if 'DATA TERSIMPAN' in f:ready.set()
        v.app.after_render+=render
        async def controller(): await v.menu(Page('Berhasil',choices=[('back','Kembali')],notice='Tersimpan',success=True))
        def send():
            ready.wait(2);time.sleep(1.1);pipe.send_text('\r')
        t=Thread(target=send,daemon=True);t.start();v.run(controller);t.join(2)
    assert len(set(frames))>=3
    assert any('·  ✓  ·' in f for f in frames)


def test_poll_updates_metrics_and_keeps_selected_action():
    output=ScreenOutput(34,100);shown=Event();updated=Event();frames=[];actions=[];calls=[]
    with create_pipe_input() as pipe:
        v=AdminWorkspace('Admin',input=pipe,output=output,interval=.35)
        def page(n):return Page('Dashboard',cards=[('Penugasan',[str(n)])],choices=[('a','Petugas'),('b','Fasilitas')],metrics={'LOKET':n})
        def load():calls.append(1);return page(2)
        def render(_):
            f=snapshot(v,output.size);frames.append(f)
            if 'Petugas' in f:shown.set()
            if 'LOKET +1' in f and v.index==1:updated.set()
        v.app.after_render+=render
        async def controller():actions.append(await v.menu(page(1),load=load))
        def send():
            if shown.wait(2):pipe.send_text('\x1b[B')
            if updated.wait(3):pipe.send_text('\r')
            else:pipe.send_text('\x03')
        t=Thread(target=send,daemon=True);t.start();v.run(controller);t.join(4)
    assert actions==['b'] and calls
    assert any('LOKET +1' in f for f in frames)


def test_real_renderer_radio_scroll_and_submit():
    output=ScreenOutput(24,80);shown=Event();last=Event();result=[];frames=[]
    with create_pipe_input() as pipe:
        v=AdminWorkspace('Admin',input=pipe,output=output,motion_enabled=False)
        def render(_):
            f=snapshot(v,output.size);frames.append(f)
            if 'Pilih lokasi' in f:shown.set()
            if 'Ruang 35' in f:last.set()
        v.app.after_render+=render
        async def controller():result.append(await v.form('Penugasan',[Field('location','Pilih lokasi',None,[(None,'Pilih ...')]+[(i,f'Ruang {i:02d}') for i in range(1,36)])]))
        def send():
            if shown.wait(2):pipe.send_text('\x1b[B'*35)
            if last.wait(2):pipe.send_text('\t\r')
            time.sleep(.6)
            if v.app.is_running:v.app.loop.call_soon_threadsafe(v.app.exit)
        t=Thread(target=send,daemon=True);t.start();v.run(controller);t.join(3)
    assert result==[{'location':35}]
    assert any('Ruang 35' in f for f in frames)
