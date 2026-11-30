"""UI-POLI-001. Build, offline test, backup, apply six source/test files. No SQL."""
from __future__ import annotations
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[1]
TOOLS=ROOT/'tools'
BASE='b38cfb8e184c1582119a02b37ca70b620e10be9c'
BASE28='85a83b512b9c014c6fe0dcbad42ca367bd9302c374196609204d61ff1619cffa'
STAGE='SIRASA_NORMAL_STAGE_001_20261126_130759_765823.zip'
PINS={
 'deploy_normal_001.py':'d1e2f2bb3ec7776080fca37019417f285360006182c1bf53acfcb633c50904dc',
 'run_schedule_rev006_regression_001.py':'e1cf3ce9608c6217486f67b0ed6ca69fe779b20ea71bc7971b66133a8fd1a196',
 'build_batch_poli_dokter_001.py':'b61df9c005e48f7a72457b8b2a0fff4deb67bad4e1b877ad466e390dafa31886',
}
SOURCE_PINS={
 'app/ui/menu_clinical.py':'7a704e00ee40d13c9959ca7713ee9c207fbdf490a6a20aeb05113e5bb3169711',
 'app/services/clinical_service.py':'21dcf97e75591a8c7135e16a2f1c7775b9454614a40ef5696f798bcf2d452487',
}


def need(ok,msg):
    if not ok:raise RuntimeError(msg)


def sha(data):return hashlib.sha256(data).hexdigest()
def canonical(data):return data.replace(b'\r\n',b'\n')


def check_tools():
    for name,h in PINS.items():
        path=TOOLS/name
        need(path.is_file() and sha(canonical(path.read_bytes()))==h,'Tool lama berbeda atau hilang: '+name)


def source_plan(stage, target, emit):
    from poli_ui_001 import build
    import build_batch_poli_dokter_001 as old
    import deploy_normal_001 as deploy
    need(sha((ROOT/'patches/candidates/BATCH_HSC_001.patch').read_bytes())==BASE28,'Patch kandidat 28 tidak cocok')
    raw=subprocess.run(['git','show',BASE+':app/ui/loket_workspace.py'],cwd=ROOT,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=30).stdout
    blob=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\x00'+raw).hexdigest()
    need(blob=='b87ec6a6c06090a4438cefd8f759286705cac9bc','Git blob Workspace tidak cocok dengan referensi')
    # Candidate 25 changed the form footer before candidate 26 generalized role_label.
    source=raw.decode('utf-8')
    footer="        self.footer = 'Tab / Shift+Tab Pindah | Panah Pilih Poli | Enter Pilih | Esc Batal pengisian'"
    source=build.one(source,footer,"        self.footer = ('Tab / Shift+Tab Pindah | Panah Pilih Poli | Enter Pilih | Esc Batal pengisian' if clinics else 'Tab / Shift+Tab Pindah | Enter Pilih | Esc Batal pengisian')")
    original=old.transform('app/ui/loket_workspace.py',source).encode('utf-8')
    expected=dict(SOURCE_PINS,**{'app/ui/loket_workspace.py':sha(original)})
    changes={}
    with ZipFile(stage) as z:
        need(z.testzip() is None and len(z.namelist())==len(set(z.namelist())),'Staging rusak')
        m=json.loads(z.read('MANIFEST.json'))
        need(m['baseline']==BASE and m['candidate28']==BASE28 and m['database']=='sirasa_db' and len(m['files'])==107,'Manifest bukan staging kandidat 28')
        for name in build.CHANGED:
            old_bytes=z.read('source_delta/'+name)
            need(sha(old_bytes)==m['files'][name]['after_sha256'] and sha(canonical(old_bytes))==expected[name],'Staging source tidak cocok: '+name)
            p=deploy.safe_path(ROOT,name)
            current=p.read_bytes()
            need(canonical(current)==canonical(old_bytes),'Konflik source lokal: '+name)
            desired=build.transform(name,canonical(old_bytes).decode('utf-8')).encode('utf-8')
            compile(desired,name,'exec');need(desired!=canonical(old_bytes),'Transform kosong: '+name)
            q=deploy.safe_path(target,name);q.parent.mkdir(parents=True,exist_ok=True);q.write_bytes(desired)
            changes[name]={'before_sha256':sha(current),'after_sha256':sha(desired)}
        for name,src in build.NEW.items():
            p=deploy.safe_path(ROOT,name);need(not p.exists(),'File baru sudah ada: '+name)
            desired=(build.TEMPLATES/src).read_bytes();compile(desired,name,'exec')
            q=deploy.safe_path(target,name);q.parent.mkdir(parents=True,exist_ok=True);q.write_bytes(desired)
            changes[name]={'before_sha256':None,'after_sha256':sha(desired)}
    emit('PASS 6 source/test files planned against deployed candidate 28')
    for n in changes:emit('STAGE '+n)
    return changes


def snapshot(target):
    # Copy only app/tests, not .env, assets, database, tools or other local files.
    import deploy_normal_001 as deploy
    for folder in ('app','tests'):
        for p in (ROOT/folder).rglob('*'):
            if not p.is_file():continue
            name=p.relative_to(ROOT).as_posix()
            if any(x.startswith('.') or x=='__pycache__' for x in p.relative_to(ROOT).parts) or p.suffix in ('.pyc','.pyo'):continue
            src=deploy.safe_path(ROOT,name)
            q=target/name;q.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,q)


def run_tests(target,scratch,emit):
    runner=(TOOLS/'run_schedule_rev006_regression_001.py').read_text(encoding='utf-8')
    anchor="'test_loket_service.py','test_rev006_release_integration_001.py',"
    need(runner.count(anchor)==1,'Offline test list changed')
    runner=runner.replace(anchor,anchor+"\n        'test_holiday_001.py','test_holiday_rev006_001.py','test_holiday_cutoff_rev006_001.py','test_holiday_replan_rev006_001.py','test_loket_repo.py','test_poli_dokter_001.py','test_operational_001.py','test_hsc_001.py','test_poli_ui_001.py',")
    child=scratch/'runner_ui_poli.py';child.write_text(runner,encoding='utf-8')
    env={k:v for k,v in os.environ.items() if not(k.upper().startswith(('PG','DB_','SIRASA_','DATABASE','PYTEST','PYTHONPATH','POSTGRES')) or k.upper() in ('HOME','USERPROFILE','HOMEDRIVE','HOMEPATH'))}
    env.update(HOME=str(scratch),USERPROFILE=str(scratch),PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',SIRASA_NO_MOTION='1')
    result=subprocess.run([sys.executable,'-I','-B',str(child),str(target)],cwd=target,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=180,check=False)
    output=result.stdout.decode('utf-8',errors='replace');emit(output);emit(f'PYTEST EXIT {result.returncode}')
    counts=re.findall(r'(\d+) passed',output)
    need(result.returncode==0 and counts and int(counts[-1])>=485 and not re.search(r'\d+ skipped',output),'Regresi/renderer belum PASS penuh; tidak memasang')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--apply',action='store_true',help='Install UI-only after tests')
    p.add_argument('--stage',type=Path,default=ROOT/STAGE)
    args=p.parse_args();need(args.apply,'Gunakan --apply setelah menutup semua aplikasi SIRASA')
    now=datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    report=ROOT/f'UI_POLI_001_REPORT_{now}.txt';log=report.open('x',encoding='utf-8')
    def emit(message):
        print(message,flush=True);log.write(str(message)+'\n');log.flush()
    marker=ROOT/'UI_POLI_001_IN_PROGRESS.json'
    try:
        need(not (ROOT/'NORMAL_DEPLOY_001_IN_PROGRESS.json').exists(),'Normal deploy belum selesai')
        need(not marker.exists(),'Ada pemasangan UI yang belum selesai. Jangan jalankan aplikasi; kirim report sebelumnya.')
        check_tools();import deploy_normal_001 as deploy
        stage=args.stage.resolve();need(stage.is_file(),'ZIP staging kandidat 28 tidak ditemukan')
        with tempfile.TemporaryDirectory(prefix='sirasa_ui_poli_') as temp:
            scratch=Path(temp);target=scratch/'source';target.mkdir()
            snapshot(target);changes=source_plan(stage,target,emit)
            for name in changes:compile((target/name).read_bytes(),name,'exec')
            run_tests(target,scratch,emit)
            deploy.check_before(ROOT,changes)
            backup=ROOT/f'UI_POLI_001_SOURCE_BACKUP_{now}.zip'
            deploy.source_backup(ROOT,changes,backup);emit('PASS backup source '+backup.name)
            with marker.open('x',encoding='utf-8') as f:
                json.dump({'backup':backup.name,'changes':changes},f,indent=2)
                f.flush();os.fsync(f.fileno())
            try:
                deploy.apply_source(ROOT,target,changes)
            except BaseException:
                deploy.restore_source(ROOT,changes,backup);marker.unlink()
                emit('PASS source dipulihkan dari backup');raise
            marker.unlink()
            emit('UI POLI INSTALLATION PASS — 6 file, tanpa SQL atau perubahan .env')
            emit('NOT TESTED: CLI Windows live, PostgreSQL live, perangkat voice, konkurensi')
        return 0
    except BaseException as exc:
        emit(f'BLOCKED {type(exc).__name__}: {exc}')
        for item in traceback.extract_tb(exc.__traceback__):emit(f'  {Path(item.filename).name}:{item.lineno} in {item.name}')
        emit('STOP. Jika marker masih ada, jangan buka aplikasi atau ulangi pemasangan.')
        return 1
    finally:
        log.close();print('REPORT '+report.name,flush=True)


if __name__=='__main__':raise SystemExit(main())
