"""REV-006 candidate 20: verified temporary snapshot only."""
from pathlib import Path
from hashlib import sha256
import subprocess
import sys
import tempfile
import preflight_schedule_operational_clock_24h_001 as operational
import build_schedule_legacy_compat_24h_001 as builder

ROOT=Path(__file__).resolve().parents[1]
PATCH='patches/candidates/SCHEDULE_LEGACY_COMPAT_24H_001.patch'
CHECK='tools/check_schedule_legacy_compat_24h_001.py'
BUILD_HASH='a9f5c57cad2fbd85b403109f413f5b2e2d613fb4031e55ac55590f797e75264c'
CHECK_HASH='0a5011f9e0ac4b02c9f7bdc7c8b8d4664dc74563fbb148b723567b595dfbdc1f'
# Candidate 19 from the user's successful preflight, not rebuilt from unpinned inputs.
OPERATIONAL_HASH='2a01af16a09f0343cc6db78487360c80e81b4e600c6dcdd154df116213835b1c'
EXPECTED={'app/ui/admin_scheduling_01d2.py': '31cb1fae08c6cbf1b5171de92d5147af9941e3ec3b81f015d9d423d86ba65042', 'app/repositories/scheduling_wizard_repo.py': '7cba1e4f87af677ca0cefd0357474048eb00f93365b40e5bb56d0f7e26795c93', 'app/services/scheduling_wizard_service.py': '2d6791104a33d453fc4b2b7e16c777e942c1d6338cc9f6ed9113bb0ea6dc8534', 'app/services/scheduling_monitor_service.py': 'a09c685770aa46aa41b380ea7de2d6dcc6e22919bfeff2c15d35ec305ead9fef', 'app/repositories/daily_shift_reconciliation_repo.py': '9a05e41f53954c509a3392580aa7e424d3cbe28651854bdbf09ce21f3b5ab34f', 'app/services/daily_shift_reconciliation_service.py': '5ee5dd458f19c493bc2b931344dfdcb676bc47e6dc94eaa7494eb1171cb6c29b', 'app/repositories/rollover_shift_guard_repo.py': 'db8ad8db4b389eceda890e615bc9d7784e15d34ffc1b33d8a487b6581a07f6c7'}


def main():
    print('SCHEDULE-LEGACY-COMPAT-24H-001 / REV-006 PARTIAL LEGACY',flush=True)
    try:
        snapshot=operational.snapshot; adapter=snapshot.adapter; core=adapter.core
        audit=core.audit; base=audit.prev.base
        head=base.git(ROOT,'rev-parse','HEAD').decode().strip()
        print(f'BASELINE {audit.BASE}\nHEAD aktif {head} (tidak diubah)',flush=True)
        audit.prev.checked(ROOT/'tools/build_schedule_legacy_compat_24h_001.py',BUILD_HASH)
        with tempfile.TemporaryDirectory(prefix='sirasa_legacy_clock_') as tmp:
            scratch=Path(tmp);target=scratch/'source';target.mkdir()
            if len(audit.build_snapshot(target,scratch))!=15:raise RuntimeError('Snapshot bukan 15 patch lama.')
            for module,number,digest in ((core,16,core.PATCH_HASH),(adapter,17,adapter.PATCH_HASH),(snapshot,18,snapshot.PATCH_HASH),(operational,19,OPERATIONAL_HASH)):
                for name,expected in module.EXPECTED.items():audit.prev.checked(target/name,expected)
                if number==17 and (target/'app/ui/shift_clock.py').exists():raise RuntimeError('Helper sudah ada.')
                candidate=scratch/f'{number}.patch';candidate.write_bytes(audit.prev.checked(ROOT/module.PATCH,digest))
                base.apply_one(target,module.PATCH,candidate)
            for name,digest in EXPECTED.items():
                audit.prev.checked(target/name,digest);print(f'OK source hash {name}',flush=True)
            data=builder.build(target,EXPECTED)
            candidate=scratch/'20.patch';candidate.write_bytes(data)
            base.apply_one(target,PATCH,candidate)
            print('OK 20/20 patch pada snapshot sementara',flush=True)
            print(f'OK kompilasi {base.compile_sources(target)} file Python',flush=True)
            for name,digest,filename in ((core.CHECK,core.CHECK_HASH,'core_check.py'),(adapter.CHECK,adapter.CHECK_HASH,'adapter_check.py'),(snapshot.CHECK,snapshot.CHECK_HASH,'snapshot_check.py'),(operational.CHECK,operational.CHECK_HASH,'operational_check.py'),(CHECK,CHECK_HASH,'legacy_check.py')):
                check=scratch/filename;check.write_bytes(audit.prev.checked(ROOT/name,digest))
                subprocess.run([sys.executable,str(check),str(target)],cwd=scratch,check=True)
            dest=ROOT/PATCH
            if dest.exists():
                if dest.read_bytes()!=data:raise RuntimeError('Patch sudah ada dengan isi berbeda; tidak ditimpa.')
            else:
                with dest.open('xb') as out:out.write(data)
            print(f'OUTPUT {PATCH}\nSHA256 {sha256(data).hexdigest()}')
        print('LEGACY COMPAT PARTIAL CANDIDATE PASS — bukan izin deploy atau uji PostgreSQL.')
        print('BLOKIR RILIS: audit sisa consumer, SQL REV-006, audit data, regresi integrasi dan runtime.')
        return 0
    except (OSError,RuntimeError,ValueError,KeyError,SyntaxError,subprocess.CalledProcessError) as exc:
        print(f'PREFLIGHT GAGAL: {exc}\nWorktree app aktif tidak dipatch.');return 1

if __name__=='__main__':raise SystemExit(main())
