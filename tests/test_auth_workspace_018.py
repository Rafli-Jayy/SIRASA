"""Uji full-screen asli, input pipe, output tiruan; tanpa DB nyata."""
import asyncio
from threading import Event, Thread
import time

import pytest
from prompt_toolkit.input import create_pipe_input

from app.session import UserSession
from app.services.auth_service import InvalidCredentials
from app.ui import menu_auth, menu_utama, menu_dashboard
from app.ui.auth_workspace import AuthWorkspace
from app.ui.animations import LOGO
from app.ui import loket_workspace
from app.ui.ui_theme import STYLE
from test_loket_workspace_009 import ScreenOutput, snapshot

SESSION = UserSession(7, 'demo', 'Petugas Simulasi', 'LOKET')


def script(actions, *, size=(34,100), enabled=True, opening=True, authenticate=None):
    output = ScreenOutput(*size)
    frames, calls, modes, focus, buffers = [], [], [], [], []
    events = [Event() for _ in actions]
    errors = []
    if authenticate is None:
        def authenticate(u,p):
            return (SESSION, '') if (u,p)==('demo','valid-secret') else (None,'Username atau password tidak valid.')
    def verify(u,p):
        calls.append((u,p))
        return authenticate(u,p)
    with create_pipe_input() as pipe:
        view = AuthWorkspace(verify,input=pipe,output=output,opening=opening,motion_enabled=enabled)
        def render(_):
            frame = snapshot(view,output.size)
            frames.append(frame)
            modes.append(view.mode)
            focus.append('password' if view.app.layout.has_focus(view.password) else 'username' if view.app.layout.has_focus(view.username) else 'other')
            buffers.append((view.username.text, bool(view.password.text)))
            for event,(condition,_) in zip(events,actions):
                if condition(view,frame): event.set()
        view.app.after_render += render
        def send():
            try:
                for ev,(_,keys) in zip(events,actions):
                    if not ev.wait(4):
                        errors.append('frame tidak ditemukan'); return
                    pipe.send_text(keys)
            finally:
                for _ in range(50):
                    if not view.app.is_running: return
                    time.sleep(.08)
                if view.app.is_running:
                    view.app.loop.call_soon_threadsafe(lambda: view.app.exit(result=None))
        t=Thread(target=send,daemon=True); t.start()
        result=view.run(); t.join(5)
    assert not errors, errors
    assert output.entered==output.exited==1
    assert view.password.text == ''
    return result,frames,calls,modes,focus,buffers


def form(v,f): return v.mode=='form' and 'LOGIN PETUGAS' in f


def test_preview_opening_reveal_dan_card_tinggi_dinamis():
    result,frames,calls,modes,_,_=script([(form,'\x1b')])
    assert result is None and not calls
    intro=[f for f,m in zip(frames,modes) if m=='intro']
    assert len(set(intro))>=3
    assert any(LOGO[1].strip() in f for f in intro)
    frame=next(f for f,m in zip(frames,modes) if m=='form')
    lines=frame.splitlines()
    top=next(i for i,l in enumerate(lines) if '┌' in l)
    bottom=next(i for i,l in enumerate(lines) if '└' in l)
    assert bottom-top < 17
    assert bottom < len(lines)-2
    assert not any('│' in l for l in lines[bottom+1:])
    assert 'Periksa Koneksi Database' not in frame and 'Informasi SIRASA' not in frame


@pytest.mark.parametrize('size', [(34,100),(24,80),(18,60)])
def test_login_gagal_inline_masking_dan_retry(size):
    actions=[(form,'demo\rwrong-secret'),
             (lambda v,f:v.password.text=='wrong-secret','\r'),
             (lambda v,f:'Username atau password tidak valid.' in f,'valid-secret'),
             (lambda v,f:v.password.text=='valid-secret','\r')]
    result,frames,calls,modes,focus,buffers=script(actions,size=size,opening=False)
    assert result==SESSION
    assert calls==[('demo','wrong-secret'),('demo','valid-secret')]
    assert all('wrong-secret' not in f and 'valid-secret' not in f for f in frames)
    assert any('************' in f for f in frames)
    fail=next(i for i,f in enumerate(frames) if 'Username atau password tidak valid.' in f)
    assert focus[fail]=='password' and buffers[fail]==('demo',False)
    success=[f for f,m in zip(frames,modes) if m=='success']
    assert len(set(success))>=3 and any('Petugas Simulasi' in f for f in success)
    assert any('PETUGAS LOKET' in f for f in success)


def test_enter_kosong_tidak_panggil_service_tab_exit():
    result,frames,calls,modes,_,_=script([(form,'\r\r'),
        (lambda v,f:'Username dan password wajib diisi.' in f,'\t\t\t\r')],enabled=False)
    assert result is None and calls==[] and 'intro' not in modes


def test_pending_tetap_form_dan_tidak_double_submit():
    def verify(u,p):
        time.sleep(.5)
        return SESSION,''
    actions=[(form,'demo\rvalid-secret\r'),(lambda v,f:v.mode=='busy' and 'Memverifikasi akun' in f,'\r\r\r')]
    result,frames,calls,modes,_,_=script(actions,opening=False,authenticate=verify)
    assert result==SESSION and len(calls)==1
    assert all('LOGIN PETUGAS' in f for f,m in zip(frames,modes) if m=='busy')
    assert all('PROSES SISTEM' not in f for f in frames)


def test_motion_disabled_login_langsung_hasil():
    result,frames,calls,modes,_,_=script([(form,'demo\rvalid-secret\r')],enabled=False)
    assert result==SESSION and 'intro' not in modes and 'success' not in modes


def test_logout_kembali_ke_login_tanpa_opening_ulang(monkeypatch):
    sessions=iter([SESSION, SESSION, None]); opened=[]; routed=[]
    def login(*,opening):
        opened.append(opening); return next(sessions)
    monkeypatch.setattr(menu_utama,'run_login',login)
    monkeypatch.setattr(menu_utama,'run_dashboard',lambda s,**kw:routed.append((s,kw)))
    menu_utama.jalankan()
    assert opened==[True,False,False] and routed==[(SESSION,{'show_opening':False})]*2


@pytest.mark.parametrize('role', ['ADMIN','LOKET','POLI','DOKTER'])
def test_router_role_tetap_sesuai_sesi(monkeypatch,role):
    from importlib import import_module
    target = 'clinical' if role in ('POLI','DOKTER') else role.lower()
    module = import_module('app.ui.menu_'+target)
    called=[]
    monkeypatch.setattr(module,'run_'+target+'_dashboard',lambda s,**kw:called.append((s,kw)))
    s=UserSession(9,'demo','Simulasi',role)
    menu_dashboard.run_dashboard(s,show_opening=False)
    assert called==[(s,{'show_opening':False} if role!='ADMIN' else {})]


def test_controller_pakai_service_dan_error_generik(monkeypatch):
    def reject(*args): raise InvalidCredentials('secret-detail')
    monkeypatch.setattr(menu_auth,'login',reject)
    assert menu_auth.authenticate('demo','test')==(None,'Username atau password tidak valid.')
    monkeypatch.setattr(menu_auth,'login',lambda *args:SESSION)
    assert menu_auth.authenticate('demo','test')==(SESSION,'')
    assert loket_workspace.STYLE is STYLE


def test_env_motion_dibaca_sebelum_login(monkeypatch,tmp_path):
    from app.ui import auth_workspace as auth
    (tmp_path/'.env').write_text('SIRASA_NO_MOTION=1\n')
    monkeypatch.setattr(auth,'PROJECT_ROOT',tmp_path)
    # monkeypatch mencatat perubahan agar load_dotenv tidak bocor ke test lain.
    monkeypatch.setenv('SIRASA_NO_MOTION','0')
    monkeypatch.delenv('SIRASA_NO_MOTION')
    with create_pipe_input() as pipe:
        v=AuthWorkspace(lambda *_: (None,''),input=pipe,output=ScreenOutput())
        assert not v.motion.enabled and v.mode=='form'
        monkeypatch.setenv('SIRASA_NO_MOTION','0')
        v=AuthWorkspace(lambda *_:(None,''),input=pipe,output=ScreenOutput())
        assert v.motion.enabled and v.mode=='intro'


def test_center_card_judul_dan_tombol_dalam_renderer():
    _,frames,*_=script([(form,'\x1b')],enabled=False)
    rows=frames[0].splitlines()
    card=next(row for row in rows if '┌' in row)
    center=(card.index('┌')+card.index('┐'))/2
    for label in ['LOGIN PETUGAS','Masuk menggunakan akun SIRASA','Keluar Aplikasi']:
        row=next(row for row in rows if label in row)
        assert abs(row.index(label)+(len(label)-1)/2-center)<=1


def test_database_error_tidak_bocorkan_psycopg(monkeypatch):
    from app.db import PsycopgError
    def fail(*args): raise PsycopgError('test secret internal')
    monkeypatch.setattr(menu_auth,'login',fail)
    session,error=menu_auth.authenticate('demo','test')
    assert session is None and 'database' in error and 'secret' not in error
