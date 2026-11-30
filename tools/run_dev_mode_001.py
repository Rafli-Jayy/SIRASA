"""Launch verified DEV overlay without altering the normal .env or parent environment."""
from pathlib import Path
import argparse,os,sys,subprocess,json,hashlib
from preflight_batch_dev_mode_001 import WORK,ROOT,DB,BASE28,source_settings,need

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--voice-sim',action='store_true');args=parser.parse_args()
    try:
        m=json.loads((WORK/'manifest.json').read_text(encoding='utf-8'))
        actual={p.relative_to(WORK).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in (WORK/'app').rglob('*.py')}
        need(m['base28']==BASE28 and m['files']==actual,'DEV workspace berubah atau belum disiapkan')
        params=source_settings()
        import psycopg
        with psycopg.connect(**params,dbname=DB,options='-c default_transaction_read_only=on') as conn:
            need(conn.execute("SELECT current_database(),to_regclass('sirasa.dev_virtual_clock') IS NOT NULL").fetchone()==(DB,True),'Database DEV marker tidak ditemukan')
            need(conn.execute('SELECT count(*) FROM sirasa.dev_virtual_clock WHERE id=1').fetchone()==(1,),'Clock belum disiapkan')
        env={k:v for k,v in os.environ.items() if not k.upper().startswith(('DB_','PG','PYTHONPATH','SIRASA_DEV_MODE','DATABASE_URL'))}
        env.update(DB_HOST=str(params['host']),DB_PORT=str(params['port']),DB_USER=params['user'],DB_PASSWORD=params['password'],DB_CONNECT_TIMEOUT=str(params['connect_timeout']),DB_NAME=DB,SIRASA_DEV_MODE='1',APP_NAME='SIRASA DEV MODE')
        if args.voice_sim:
            argv=[sys.executable,'-B','-c','from app.dev_clock import simulate_voice; raise SystemExit(simulate_voice())']
        else:argv=[sys.executable,'-B','-m','app.launcher','--client']
        print('DEV MODE | sirasa_dev_db | Audio asli dinonaktifkan.',flush=True)
        return subprocess.call(argv,cwd=WORK,env=env)
    except (OSError,ValueError,RuntimeError,KeyError,ImportError) as exc:
        print('DEV launch ditolak: '+type(exc).__name__+'. Periksa laporan persiapan dan koneksi.');return 1
    except Exception as exc:
        print('DEV launch ditolak: '+type(exc).__name__+'.');return 1

if __name__=='__main__':raise SystemExit(main())
