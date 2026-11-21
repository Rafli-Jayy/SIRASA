"""Uji renderer nyata prompt_toolkit, bukan Rich/Questionary mock untuk render."""
import asyncio
from threading import Thread, Event
import time

import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from prompt_toolkit.data_structures import Size

from app.ui.loket_workspace import Workspace, Page, Choice
from app.ui import menu_loket as ui
from workspace_fakes import ACTIVE, View, info, current, choices, service


class ScreenOutput(DummyOutput):
    def __init__(self, rows=26, cols=86):
        self.entered=0; self.exited=0; self.size=Size(rows=rows,columns=cols)
    def get_size(self): return self.size
    def enter_alternate_screen(self): self.entered+=1
    def quit_alternate_screen(self): self.exited+=1


def snapshot(view, size):
    screen=view.app.renderer.last_rendered_screen
    if screen is None: return ''
    return '\n'.join(''.join(screen.data_buffer[y][x].char for x in range(size.columns)).rstrip()
                     for y in range(size.rows))


@pytest.mark.parametrize('size', [(26,86),(18,60)])
def test_satu_alternate_screen_form_dan_menu(size):
    output=ScreenOutput(*size); seen=[]; result=[]; switched=Event(); entered=Event(); finished=Event()
    with create_pipe_input() as pipe:
        v=Workspace('Rafli Wijaya', input=pipe,output=output,interval=.02)
        v.location='Loket 1'; v.shift='Pagi'
        def rendered(_):
            text=snapshot(v,output.size); seen.append(text)
            if 'Nomor unik lama' in text: entered.set()
            if 'ID pasien' in text: switched.set()
            if 'Pendaftaran Berhasil' in text: finished.set()
        v.app.after_render += rendered
        async def controller():
            result.append(await v.menu(Page('Panggilan', [('', 'Nomor unik lama')],[Choice('Pasien Hadir','start')])))
            result.append(await v.form('Pendaftaran Pasien',[('', '001 | REGULER')], [('ID pasien',''),('Nama pasien','')],clinics=[(1,'Poli Umum'),(2,'Poli Gigi')]))
            await v.menu(Page('Pendaftaran Berhasil',[('class:success','Tersimpan')],[Choice('Kembali','back')]))
        def send():
            try:
                if entered.wait(2): pipe.send_text('\r')
                if switched.wait(2): pipe.send_text('990001\tAdit\t\x1b[B\t\r')
                if finished.wait(2): pipe.send_text('\r')
            finally:
                # Deadline mencegah test menggantung jika UI tidak terbuka.
                for _ in range(10):
                    if not v.app.is_running: return
                    time.sleep(.05)
                    try: pipe.send_text('\x03')
                    except OSError: return
        t=Thread(target=send,daemon=True); t.start(); v.run(controller); t.join(3)
    assert result==[('start',None),(['990001','Adit'],1)]
    assert output.entered==output.exited==1
    assert any('Pendaftaran Berhasil' in s and 'Nomor unik lama' not in s for s in seen)
    assert any('ID pasien' in s and 'Nomor unik lama' not in s for s in seen)


def test_live_poll_preserves_selection_and_enables_next():
    output=ScreenOutput(); seen=Event(); result=[]
    with create_pipe_input() as pipe:
        v=Workspace('Rafli',input=pipe,output=output,interval=.02)
        def render(_):
            if 'Panggil pasien berikutnya' in snapshot(v,output.size): seen.set()
        v.app.after_render+=render
        async def controller():
            result.append(await v.menu(ui.queue_page(info()),lambda:ui.queue_page(info(waiting_reguler=2))))
        def send():
            if seen.wait(2): pipe.send_text('\x1b[A\r')
            else: pipe.send_text('\x03')
        t=Thread(target=send,daemon=True);t.start();v.run(controller);t.join(2)
    assert result[0][0]=='next' and result[0][1]['waiting_reguler']==2
    assert output.entered==output.exited==1


def test_koneksi_gagal_hanya_menu_kembali(monkeypatch):
    def fail(*_): raise ui.DatabaseConnectionError('Koneksi ke PostgreSQL gagal.')
    monkeypatch.setattr(ui.loket,'queue_status',fail)
    v=View(['back']); v.run('calls',ACTIVE)
    assert choices(v.pages[0])==['back'] and v.pages[0].failed


def test_draft_tidak_disimpan_ke_pasien_berbeda(monkeypatch):
    state=service(monkeypatch,start=current('DILAYANI',number=1))
    class Changed(View):
        async def form(self,*args,**kwargs):
            result=await super().form(*args,**kwargs)
            state['current']=current('DILAYANI',number=2)
            return result
    v=Changed(['register','yes','back'],[(['990001','Adit'],3)]);v.run('calls',ACTIVE)
    assert state['completed']==0 and v.pages[-1].failed
    assert 'Status pasien berubah' in v.pages[-1].notice


def test_konfirmasi_terlewat_hanya_sesudah_tiga_panggilan(monkeypatch):
    state=service(monkeypatch,start=current(attempt=3))
    v=View(['absent','miss','yes','back']);v.run('calls',ACTIVE)
    assert state['missed']==1 and state['calls']==0
    assert 'Nomor dimundurkan' in v.pages[-1].notice
