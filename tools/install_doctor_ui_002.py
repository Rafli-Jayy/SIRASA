"""UI-DOKTER-002: source-only install, offline regression, exact V4 checkpoint."""
from __future__ import annotations
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import traceback
from zipfile import ZipFile, ZIP_DEFLATED
from doctor_ui_002 import build

ROOT=Path(__file__).resolve().parents[1]
TAG='refs/tags/v4.0-checkpoint'
COMMIT='f17225f47e44e189ce4b5a94da2cbefd422f9c1e'
MIN_PASS=531 # 515 previous + 16 Doctor UI tests (including full renderer)


def need(ok,msg):
    if not ok:raise RuntimeError(msg)


def canon(data):return data.replace(b'\r\n',b'\n')
def blob(data):return hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
def sha(data):return hashlib.sha256(data).hexdigest()


def safe(root,name):
    p=Path(name)
    need(not p.is_absolute() and not p.drive and '..' not in p.parts and p.parts[0] in ('app','tests'),'Path tidak diizinkan: '+name)
    dest=root/p
    need(dest.resolve().is_relative_to(root.resolve()),'Path keluar root: '+name)
    for part in (dest,*dest.parents):
        if part==root:break
        need(not part.is_symlink(),'Symlink tidak diizinkan: '+name)
        if hasattr(part,'is_junction'):need(not part.is_junction(),'Junction tidak diizinkan: '+name)
    return dest


def git(*args):
    p=subprocess.run(['git',*args],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=90,check=False)
    need(p.returncode==0,'Git gagal: '+args[0]+'; pastikan tag checkpoint tersedia.')
    return p.stdout


def raw_snapshot(commit):
    """Read original Git objects, not git archive (which can convert LF to CRLF)."""
    tree=git('ls-tree','-r','-z',commit,'--','app','tests')
    entries=[];seen=set()
    for row in tree.split(b'\0'):
        if not row:continue
        meta,raw_name=row.split(b'\t',1)
        mode,kind,oid=meta.decode('ascii').split()
        name=raw_name.decode('utf-8')
        need(kind=='blob' and mode in ('100644','100755'),'Entry Git bukan file biasa: '+name)
        need(re.fullmatch(r'[0-9a-f]{40}',oid) is not None,'OID Git tidak valid: '+name)
        need(name not in seen,'Path Git ganda: '+name)
        seen.add(name);entries.append((name,oid))
    need(bool(entries),'Tree checkpoint kosong')
    req=''.join(oid+'\n' for _,oid in entries).encode('ascii')
    p=subprocess.run(['git','cat-file','--batch'],input=req,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=90,check=False)
    need(p.returncode==0,'Git cat-file gagal')
    from io import BytesIO
    stream=BytesIO(p.stdout)
    for name,oid in entries:
        header=stream.readline().decode('ascii').split()
        need(len(header)==3 and header[:2]==[oid,'blob'] and header[2].isdigit(),'Header blob tidak valid: '+name)
        size=int(header[2]);data=stream.read(size)
        need(len(data)==size and stream.read(1)==b'\n' and blob(data)==oid,'Integritas blob tidak cocok: '+name)
        yield name,oid,data
    need(not stream.read(1),'Output blob berlebih')


def plan(target,emit):
    commit=git('rev-parse',TAG+'^{commit}').decode().strip()
    need(commit==COMMIT,'Tag bukan commit checkpoint f17225f')
    tracked=set();changes={}
    for name,oid,expected in raw_snapshot(commit):
        path=safe(ROOT,name);dest=safe(target,name)
        need(path.is_file(),'File checkpoint hilang: '+name)
        current=path.read_bytes()
        need(canon(current)==canon(expected),'Konflik source lokal (tidak ditimpa): '+name)
        if name in build.PINS:need(oid==build.PINS[name],'Hash baseline tidak cocok: '+name)
        tracked.add(name);dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(expected)
        if name in build.PINS:
            updated=build.transform(name,canon(expected).decode('utf-8')).encode('utf-8')
            compile(updated,name,'exec');need(updated!=canon(expected),'Patch kosong: '+name)
            dest.write_bytes(updated);changes[name]=(current,updated)
    emit('PASS raw Git blobs '+str(len(tracked))+' file; pin SHA-1 diperiksa tanpa konversi CRLF')
    need(set(build.PINS)==set(changes),'File baseline patch tidak lengkap')
    for name,template in build.NEW.items():
        p=safe(ROOT,name);need(not p.exists(),'File baru sudah ada: '+name)
        new=(build.T/template).read_bytes();compile(new,name,'exec');dest=safe(target,name);dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(new);changes[name]=(None,new)
    for directory in ('app','tests'):
        for p in (ROOT/directory).rglob('*.py'):
            name=p.relative_to(ROOT).as_posix()
            need(name in tracked,'File Python lokal tambahan; review dahulu: '+name)
    emit('PASS snapshot source checkpoint '+commit)
    for name in changes:emit('STAGE '+name)
    return changes


def regress(target,scratch,emit):
    env={k:v for k,v in os.environ.items() if not(k.upper().startswith(('PG','DB_','SIRASA_','DATABASE','PYTEST','PYTHONPATH','POSTGRES')) or k.upper() in ('HOME','USERPROFILE','HOMEDRIVE','HOMEPATH'))}
    env.update(HOME=str(scratch),USERPROFILE=str(scratch),PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',SIRASA_NO_MOTION='1')
    p=subprocess.run([sys.executable,'-I','-B',str(build.T/'offline_runner.py'),str(target)],cwd=target,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=240,check=False)
    output=p.stdout.decode('utf-8',errors='replace');emit(output)
    n=re.findall(r'(\d+) passed',output)
    need(p.returncode==0 and n and int(n[-1])>=MIN_PASS and not re.search(r'\d+ skipped',output),'Regresi/renderer belum PASS penuh; pemasangan dibatalkan')


def atomic(path,content):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,temp=tempfile.mkstemp(prefix='.doctor-ui-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:f.write(content);f.flush();os.fsync(f.fileno())
        os.replace(temp,path)
    finally:
        if os.path.exists(temp):os.unlink(temp)


def check_current(changes):
    for name,(before,_) in changes.items():
        p=safe(ROOT,name)
        need((not p.exists()) if before is None else (p.is_file() and p.read_bytes()==before),'Source berubah saat persiapan: '+name)


def install(changes,backup,emit):
    check_current(changes)
    manifest={n:dict(before_sha256=None if a is None else sha(a),after_sha256=sha(b)) for n,(a,b) in changes.items()}
    with ZipFile(backup,'x',compression=ZIP_DEFLATED) as z:
        for n,(a,_) in changes.items():
            if a is not None:z.writestr(n,a)
        z.writestr('MANIFEST.json',json.dumps(manifest,indent=2))
    with ZipFile(backup) as z:need(z.testzip() is None,'Backup source tidak valid')
    emit('PASS backup source '+backup.name)
    written=[]
    try:
        for name,(before,after) in changes.items():
            check_current({name:(before,after)})
            atomic(safe(ROOT,name),after);written.append(name)
        for name,(_,after) in changes.items():need(safe(ROOT,name).read_bytes()==after,'Verifikasi file gagal: '+name)
    except BaseException:
        conflicts=[]
        for name in reversed(written):
            before,after=changes[name];p=safe(ROOT,name)
            if not p.is_file() or p.read_bytes()!=after:conflicts.append(name);continue
            if before is None:p.unlink()
            else:atomic(p,before)
        emit('Source dipulihkan; konflik perlu review: '+(', '.join(conflicts) or 'tidak ada'))
        raise
    emit('PASS verifikasi '+str(len(changes))+' file source/test')


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--apply',action='store_true');args=parser.parse_args()
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f');report=ROOT/f'DOCTOR_UI_002_REPORT_{stamp}.txt'
    with report.open('x',encoding='utf-8') as f:
        def emit(line):print(line,flush=True);f.write(line+'\n');f.flush()
        try:
            with tempfile.TemporaryDirectory(prefix='sirasa_doctor_ui_') as tmp:
                scratch=Path(tmp);target=scratch/'source';target.mkdir()
                changes=plan(target,emit);regress(target,scratch,emit)
                if args.apply:
                    install(changes,ROOT/f'DOCTOR_UI_002_BACKUP_{stamp}.zip',emit)
                    emit('DOCTOR UI INSTALLATION PASS — NOT RELEASE PASS')
                else:emit('DOCTOR UI PREFLIGHT PASS — NO INSTALLATION')
        except Exception as exc:
            emit('BLOCKED '+type(exc).__name__+': '+str(exc));emit('DOCTOR UI BLOCKED');return 1
        finally:
            emit('No DB connection/migration/reset, no Git commit/push. NOT TESTED: real PostgreSQL statistics, Windows live terminal, concurrent clients.')
            emit('REPORT '+report.name)
    return 0


if __name__=='__main__':raise SystemExit(main())
