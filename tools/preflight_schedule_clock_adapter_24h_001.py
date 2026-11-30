"""REV-006 clock adapter candidate: prior 16 patches + explicit clock adapter."""
from pathlib import Path
import subprocess
import sys
import tempfile
import preflight_schedule_same_day_24h_001 as core

ROOT = Path(__file__).resolve().parents[1]
PATCH = 'patches/candidates/SCHEDULE_CLOCK_ADAPTER_24H_001.patch'
PATCH_HASH = 'ba2d15794a76542306a41e47c257dbce654ee87bf13b09e361b0b7c44ae8d75b'
CHECK = 'tools/check_schedule_clock_adapter_24h_001.py'
CHECK_HASH = '268aadf362ddbf46df1b24f7b6266123682560d5c7b5e54bdb59fc58a8e1953e'
EXPECTED = {'app/repositories/master_shift_repo.py': '0e2fef15db978a971fdc5d0bd7cecfa2f03012eb19a4b79fd25944cc63d9667d', 'app/repositories/scheduling_inputs_repo.py': '3ab8422305b43dc88b0bef87fb99bef918c0ffeb8fdccca96159660d2a6c8716', 'app/repositories/scheduling_management_repo.py': '1b9ecd45f844951e587e04234d38ed4bd93c5b11048f456c840e874a3434aef2', 'app/services/master_shift_service.py': 'be8859529591b4120722bf69fc8081d80f2b7342fcc84e7aca2edf076b1400f9', 'app/ui/admin_master_shift.py': '58ca1646879c690f573660f518a534c4f19f996fce778ef71dcc10eeb4e76c3b', 'app/ui/admin_shift_time_edit.py': '821433b97ae363b1f363acad6007126c7ed4ca23b36d981c5aeb132d9b70dbe2'}



def main():
    print('SCHEDULE-CLOCK-ADAPTER-24H-001 / REV-006 PARTIAL ADAPTER',flush=True)
    try:
        audit=core.audit
        base=audit.prev.base
        head=base.git(ROOT,'rev-parse','HEAD').decode().strip()
        print(f'BASELINE {audit.BASE}\nHEAD aktif {head} (tidak diubah)',flush=True)
        with tempfile.TemporaryDirectory(prefix='sirasa_clock_adapter_') as tmp:
            scratch=Path(tmp)
            target=scratch/'source';target.mkdir()
            if len(audit.build_snapshot(target,scratch))!=15:
                raise RuntimeError('Snapshot bukan 15 patch lama.')
            for name,digest in core.EXPECTED.items():
                audit.prev.checked(target/name,digest)
            candidate=scratch/'16.patch'
            candidate.write_bytes(audit.prev.checked(ROOT/core.PATCH,core.PATCH_HASH))
            base.apply_one(target,core.PATCH,candidate)
            for name,digest in EXPECTED.items():
                audit.prev.checked(target/name,digest)
                print(f'OK source hash {name}',flush=True)
            if (target/'app/ui/shift_clock.py').exists():
                raise RuntimeError('File helper baru sudah ada; tidak ditimpa.')
            candidate=scratch/'17.patch'
            candidate.write_bytes(audit.prev.checked(ROOT/PATCH,PATCH_HASH))
            base.apply_one(target,PATCH,candidate)
            print('OK 17/17 patch pada snapshot sementara',flush=True)
            print(f'OK kompilasi {base.compile_sources(target)} file Python',flush=True)
            for name,digest,filename in ((core.CHECK,core.CHECK_HASH,'core_check.py'),(CHECK,CHECK_HASH,'adapter_check.py')):
                check=scratch/filename
                check.write_bytes(audit.prev.checked(ROOT/name,digest))
                subprocess.run([sys.executable,str(check),str(target)],cwd=scratch,check=True)
        print('CLOCK ADAPTER PARTIAL CANDIDATE PASS — bukan izin deploy atau uji PostgreSQL.')
        print('BLOKIR RILIS: adapter snapshot/rutin dan consumer lain, SQL, audit data, revisi suite regresi.')
        return 0
    except (OSError,RuntimeError,ValueError,KeyError,SyntaxError,subprocess.CalledProcessError) as exc:
        print(f'PREFLIGHT GAGAL: {exc}\nWorktree aktif tidak dipatch.')
        return 1

if __name__=='__main__':
    raise SystemExit(main())
