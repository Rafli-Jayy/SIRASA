"""VOICE-NAME-001. Offline preflight; no database or Git mutation."""
from __future__ import annotations
import argparse,hashlib,json,os,re,shutil,subprocess,sys,tempfile
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
from voice_name_001.transform import PINS,transform

ROOT=Path(__file__).resolve().parents[1]
PACKAGE=Path(__file__).resolve().parent/'voice_name_001'
TAG='v4.0-checkpoint'
TEST='tests/test_voice_name_001.py'

def need(ok,msg):
    if not ok:raise RuntimeError(msg)


def safe(root,name):
    root=root.resolve();p=root/name
    need(p.resolve().is_relative_to(root),'Path keluar proyek: '+str(name))
    need(not p.is_symlink() and not any(q.is_symlink() for q in p.parents if q!=root and q.is_relative_to(root)), 'Symlink tidak diizinkan: '+str(name))
    return p


def canon(b):return b.replace(b'\r\n',b'\n')


def blob(b):return hashlib.sha1(f'blob {len(b)}\0'.encode()+b).hexdigest()


def digest(b):return blob(canon(b))


def baseline(root,name,oid):
    result=subprocess.run(['git','cat-file','blob',TAG+':'+name],cwd=root,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=30)
    need(result.returncode==0,'Raw blob tag tidak tersedia: '+name+'; git fetch origin --tags')
    need(blob(result.stdout)==oid,'Hash baseline tag tidak cocok: '+name)
    return result.stdout


def plans(root,emit):
    changes={}
    for name,oid in PINS.items():
        original=baseline(root,name,oid)
        after=transform(name,original)
        p=safe(root,name);need(p.is_file(),'File hilang: '+name)
        before=p.read_bytes();normalized=canon(before)
        if normalized==after:
            emit('ALREADY '+name);continue
        need(normalized==original,'Konflik source lokal; tidak ditimpa: '+name)
        if b'\r\n' in before and b'\n' not in before.replace(b'\r\n',b''):
            after=after.replace(b'\n',b'\r\n')
        changes[name]=(before,after);emit('STAGE '+name)
    p=safe(root,TEST);after=(PACKAGE/'test_voice_name_001.py').read_bytes()
    if p.exists():need(canon(p.read_bytes())==canon(after),'Konflik test lokal: '+TEST)
    else:changes[TEST]=(None,after);emit('STAGE '+TEST)
    return changes


def snapshot(root,target,changes):
    for folder in ('app','tests'):
        source=safe(root,folder);need(source.is_dir(),'Folder hilang: '+folder)
        for p in source.rglob('*.py'):
            name=p.relative_to(root).as_posix();safe(root,name)
            dest=safe(target,name);dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(p.read_bytes())
    for name,(_,data) in changes.items():
        dest=safe(target,name);dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(data)


def regress(target,scratch,emit):
    env={k:v for k,v in os.environ.items() if not(k.upper().startswith(('PG','DB_','SIRASA_','DATABASE','PYTEST','PYTHONPATH','POSTGRES')) or k.upper() in ('HOME','USERPROFILE','HOMEDRIVE','HOMEPATH'))}
    env.update(HOME=str(scratch),USERPROFILE=str(scratch),PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
    p=subprocess.run([sys.executable,'-I','-B',str(PACKAGE/'offline_runner.py'),str(target)],cwd=target,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=240)
    output=p.stdout.decode('utf-8',errors='replace');emit(output)
    n=re.findall(r'(\d+) passed',output)
    need(p.returncode==0 and n and int(n[-1])>=30 and not re.search(r'\d+ (?:skipped|xfailed|xpassed)',output),'Regresi suara belum PASS penuh')

def check_current(root,changes):
    for name,(before,_) in changes.items():
        p=safe(root,name)
        need((not p.exists()) if before is None else (p.is_file() and p.read_bytes()==before),'Source berubah saat pengujian: '+name)


def atomic(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.voice-name-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)


def install(root,changes,backup,emit):
    check_current(root,changes)
    if not changes:emit('Semua file sudah versi target');return
    with ZipFile(backup,'x',compression=ZIP_DEFLATED) as z:
        manifest={}
        for name,(before,after) in changes.items():
            if before is not None:z.writestr(name,before)
            manifest[name]={'before_sha256':hashlib.sha256(before).hexdigest() if before is not None else None,'after_sha256':hashlib.sha256(after).hexdigest()}
        z.writestr('MANIFEST.json',json.dumps(manifest,indent=2))
    with ZipFile(backup) as z:need(z.testzip() is None,'Backup source tidak valid')
    emit('PASS backup source '+backup.name)
    written=[]
    try:
        for name,(before,after) in changes.items():
            check_current(root,{name:(before,after)})
            atomic(safe(root,name),after);written.append(name)
        for name,(_,after) in changes.items():need(safe(root,name).read_bytes()==after,'Verifikasi file gagal: '+name)
    except BaseException:
        conflicts=[]
        for name in reversed(written):
            before,after=changes[name];p=safe(root,name)
            if not p.is_file() or p.read_bytes()!=after:conflicts.append(name);continue
            if before is None:p.unlink()
            else:atomic(p,before)
        emit('Pemulihan source; konflik perlu review: '+(', '.join(conflicts) or 'tidak ada'))
        raise
    emit('PASS verifikasi '+str(len(changes))+' file source/test')


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--apply',action='store_true');args=ap.parse_args()
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f');report=ROOT/f'VOICE_NAME_001_REPORT_{stamp}.txt'
    with report.open('x',encoding='utf-8') as f:
        def emit(s):print(s,flush=True);f.write(s+'\n');f.flush()
        try:
            with tempfile.TemporaryDirectory(prefix='sirasa_voice_name_001_') as tmp:
                scratch=Path(tmp);target=scratch/'source';target.mkdir()
                changes=plans(ROOT,emit);snapshot(ROOT,target,changes);regress(target,scratch,emit)
                if args.apply:
                    install(ROOT,changes,ROOT/f'VOICE_NAME_001_BACKUP_{stamp}.zip',emit)
                    emit('VOICE NAME INSTALLATION PASS — NOT RELEASE PASS')
                else:emit('VOICE NAME PREFLIGHT PASS — NO INSTALLATION')
        except Exception as exc:
            emit('BLOCKED '+type(exc).__name__+': '+str(exc));return 1
        finally:
            emit('Tidak konek DB/migrasi/reset, tidak mengubah .env/Piper/Git. Worker tetap tunggal. Belum uji SQL nyata, speaker, konkurensi, dan regresi penuh.')
            emit('REPORT '+report.name)
    return 0

if __name__=='__main__':raise SystemExit(main())
