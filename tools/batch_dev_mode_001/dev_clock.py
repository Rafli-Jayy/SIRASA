"""DEV-only UI and Python time adapter; one source of business time in PostgreSQL."""
from datetime import datetime, timezone, timedelta
from .db import open_connection
from .config import load_settings
from .utils.permissions import require_role, AccessDenied
from .utils.security import verify_password
WIB=timezone(timedelta(hours=7))

def dev_now_python(tz=None):
    with open_connection(load_settings()) as conn:
        n=conn.execute('SELECT sirasa.dev_now()').fetchone()[0]
    if n is None:raise RuntimeError('Virtual Clock belum tersedia')
    return n.astimezone(WIB).replace(tzinfo=None) if tz is None else n.astimezone(tz)

def dev_today_python():return dev_now_python(WIB).date()

def read(session):
    require_role(session,'ADMIN')
    with open_connection(load_settings()) as conn:
        if conn.execute('SELECT role,is_active FROM sirasa.users WHERE id=%s',(session.user_id,)).fetchone()!=('ADMIN',True):raise AccessDenied('Admin tidak aktif')
        return conn.execute('SELECT sirasa.dev_now(),paused,revision FROM sirasa.dev_virtual_clock WHERE id=1').fetchone()

def change(session,password,action,seconds,target,revision):
    require_role(session,'ADMIN')
    with open_connection(load_settings()) as conn:
        row=conn.execute('SELECT role,is_active,password_hash FROM sirasa.users WHERE id=%s',(session.user_id,)).fetchone()
        if not row or row[:2]!=('ADMIN',True) or not verify_password(password,row[2]):raise AccessDenied('Reautentikasi Admin gagal')
        return conn.execute('SELECT sirasa.dev_clock_change(%s,%s,%s,%s,%s)',(session.user_id,action,seconds,target,revision)).fetchone()[0]

async def show_clock(controller):
    import asyncio
    from .ui.admin_workspace import Page,Field
    from .db import PsycopgError,DatabaseConnectionError,DatabaseDependencyError
    from .config import ConfigurationError
    notice=''
    while True:
        try:
            stamp,paused,revision=await asyncio.to_thread(read,controller.session)
            action=await controller.view.menu(Page('DEV MODE · WAKTU VIRTUAL',cards=[('JAM SIMULASI',[stamp.astimezone(WIB).strftime('%d/%m/%Y %H:%M:%S WIB'),'PAUSE' if paused else 'BERJALAN','Maju saja; tidak mengubah database normal.'])],choices=[('PAUSE','Pause'),('RESUME','Resume'),(300,'+5 menit'),(900,'+15 menit'),(3600,'+1 jam'),(86400,'+1 hari'),('SET','Atur tanggal dan waktu'),('back','Kembali')],notice=notice))
            if action in (None,'back'):return
            fields=[Field('password','Password Admin DEV',secret=True)]
            if action=='SET':fields.insert(0,Field('target','Tanggal dan jam WIB (YYYY-MM-DD HH:MM:SS)'))
            values=await controller.view.form('Konfirmasi waktu DEV',fields)
            if values is None:continue
            try:
                target=datetime.strptime(values['target'],'%Y-%m-%d %H:%M:%S').replace(tzinfo=WIB) if action=='SET' else None
                await asyncio.to_thread(change,controller.session,values['password'],'ADVANCE' if isinstance(action,int) else action,action if isinstance(action,int) else None,target,revision)
            finally:values.clear()
            notice='Waktu virtual berhasil diubah.'
        except (ValueError,AccessDenied,PsycopgError,DatabaseConnectionError,DatabaseDependencyError,ConfigurationError) as exc:
            # Never print connection or password details.
            notice='Perubahan waktu ditolak. Periksa password, waktu maju dan transaksi aktif.'
            result=await controller.view.menu(Page('DEV MODE',notice=notice,error=True,choices=[('retry','Coba lagi'),('back','Kembali')]))
            if result in (None,'back'):return


def simulate_voice():
    """No playback: exercise the existing manual-confirmation path only."""
    from time import sleep
    from .repositories import tts_repo as repo
    print('DEV MODE · simulator TTS tanpa audio; Ctrl+C untuk berhenti.')
    with open_connection(load_settings()) as conn:
        if not repo.acquire_speaker_lock(conn):
            print('Simulator DEV lain aktif.');return 2
        conn.commit()
        try:
            while True:
                event=repo.oldest_pending(conn)
                if event:
                    repo.mark_finished(conn,int(event['tts_event_id']),'DILEWATI','DEV: tidak ada pemutaran audio; konfirmasi manual')
                conn.commit()
                if event:print('Event simulasi dilewati; gunakan konfirmasi panggilan manual.',flush=True)
                sleep(1)
        except KeyboardInterrupt:return 0
        finally:
            conn.rollback()
            repo.release_speaker_lock(conn);conn.commit()
