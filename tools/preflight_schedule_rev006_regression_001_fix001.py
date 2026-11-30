"""REV006 candidate 21 FIX001. Same source changes; repair stale regression fixtures only."""
from pathlib import Path
from hashlib import sha256
import os
import subprocess
import sys
import tempfile
import audit_schedule_rev006_release_001 as audit
import build_schedule_rev006_regression_001_fix001 as builder
from preflight_schedule_rev006_regression_001 import EXPECTED, APP_HASHES, TOOL_HASHES

ROOT=Path(__file__).resolve().parents[1]
PATCH='patches/candidates/SCHEDULE_REV006_REGRESSION_001_FIX001.patch'
REPORT='SIRASA_SCHEDULE_REV006_REGRESSION_001_FIX001.txt'

def verify(path,digest):
    if sha256(path.read_bytes()).hexdigest()!=digest:raise RuntimeError(f'Hash berbeda: {path.name}')


def main():
    print('SCHEDULE-REV006-REGRESSION-001 FIX001 / CANDIDATE 21',flush=True)
    try:
        verify(ROOT/'tools/preflight_schedule_rev006_regression_001.py','65a10151838ced7441c747eaa40c1f9048b5202f524bb6be4d2fdf5483e87215')
        verify(ROOT/'tools/build_schedule_rev006_regression_001_fix001.py','30da7a89fcda9933c6f089c5b2f61573b22cc0588a3efbb8b4b6d89c3f11047f')
        for name,digest in TOOL_HASHES.items():verify(ROOT/'tools'/name,digest)
        if (ROOT/REPORT).exists():raise RuntimeError(f'Pindahkan {REPORT} dahulu; tidak akan ditimpa.')
        with tempfile.TemporaryDirectory(prefix='sirasa_rev006_regression_') as tmp:
            scratch=Path(tmp);target=scratch/'source';target.mkdir()
            baseline,head,hashes=audit.build_snapshot(target,scratch)
            print(f'BASELINE {baseline} / HEAD {head}',flush=True)
            if len(hashes)!=20:raise RuntimeError('Snapshot bukan 20 patch.')
            actual={p.relative_to(target).as_posix():sha256(p.read_bytes()).hexdigest() for p in (target/'app').rglob('*.py')}
            if actual!=APP_HASHES:raise RuntimeError('Inventory source berbeda dari laporan audit REV006.')
            data=builder.build(target,EXPECTED)
            candidate=scratch/'21.patch';candidate.write_bytes(data)
            import preflight_schedule_legacy_compat_24h_001 as legacy
            pre=legacy.operational.snapshot.adapter.core.audit.prev.base
            pre.apply_one(target,PATCH,candidate)
            print(f'OK 21/21 patch; kompilasi {pre.compile_sources(target)} file Python',flush=True)
            # Generated test is copied only into the temporary tree. Persist its diff separately only when regression passes.
            test_name='test_rev006_release_integration_001.py'
            test_src=(ROOT/'tools'/test_name).read_bytes()
            new=target/'tests'/test_name
            if new.exists():raise RuntimeError('Test target sudah ada.')
            new.write_bytes(test_src)
            env={k:v for k,v in os.environ.items() if not (k.upper().startswith(('PG','DB_','SIRASA_','DATABASE','PYTEST','PYTHONPATH','POSTGRES')) or k.upper() in ('USERPROFILE','HOME','HOMEDRIVE','HOMEPATH'))}
            env.update(HOME=str(scratch),USERPROFILE=str(scratch),PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',SIRASA_NO_MOTION='1')
            runner=scratch/'runner.py';runner.write_bytes((ROOT/'tools/run_schedule_rev006_regression_001.py').read_bytes())
            command=[sys.executable,'-I','-B',str(runner),str(target)]
            print('Mulai pytest offline pada modul nyata; output disimpan sebagai laporan.',flush=True)
            result=subprocess.run(command,cwd=target,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=180,check=False)
            output=result.stdout.decode('utf-8',errors='replace')
            print(output,flush=True)
            with (ROOT/REPORT).open('x',encoding='utf-8',newline='\n') as f:
                f.write(f'REV006 REGRESSION 001 FIX001\nBASELINE {baseline}\nHEAD {head}\n21 candidate patches in temporary snapshot\nPYTEST EXIT {result.returncode}\n'+output+'\nNOT A RELEASE PASS\n')
            print(f'OUTPUT {REPORT}',flush=True)
            if result.returncode!=0:
                print('REGRESSION REVIEW REQUIRED — upload laporan. Tidak memasang diff pada source aktif.')
                return 1
            # Persist both code/test changes as a candidate unified diff, no overwrite.
            import difflib
            rel='tests/'+test_name
            newdiff='diff --git a/'+rel+' b/'+rel+'\nnew file mode 100644\n'+''.join(difflib.unified_diff([],test_src.decode('utf-8').splitlines(True),fromfile='/dev/null',tofile='b/'+rel))
            full=data+newdiff.encode('utf-8')
            dest=ROOT/PATCH
            if dest.exists() and dest.read_bytes()!=full:raise RuntimeError('Patch berbeda sudah ada; tidak ditimpa.')
            if not dest.exists():
                with dest.open('xb') as f:f.write(full)
            print(f'OUTPUT {PATCH}\nSHA256 {sha256(full).hexdigest()}\nREV006 FIX001 OFFLINE REGRESSION PASS — belum uji PostgreSQL/CLI nyata, bukan izin deploy.')
            return 0
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,KeyError,SyntaxError) as exc:
        print(f'REGRESSION BLOCKED: {exc}\nSource aktif tidak diubah.')
        return 1

if __name__=='__main__':raise SystemExit(main())
