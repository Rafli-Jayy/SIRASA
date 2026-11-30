"""Build and test candidate 19 in scratch only; output a reviewable patch on success."""
from pathlib import Path
from hashlib import sha256
import subprocess
import sys
import tempfile
import preflight_schedule_snapshot_clock_24h_001 as snapshot
import build_schedule_operational_clock_24h_001 as builder

ROOT=Path(__file__).resolve().parents[1]
PATCH='patches/candidates/SCHEDULE_OPERATIONAL_CLOCK_24H_001.patch'
CHECK='tools/check_schedule_operational_clock_24h_001.py'
BUILD_HASH='23ae0e9fb8768752ce449641d5fbb511effd65788e9064a43d12fc024905ed9b'
CHECK_HASH='cf8bb608d608b4ddcb7ac7b1a2b0d28254f414a774cdcd3ec69782159944ee37'
EXPECTED={'app/repositories/scheduling_inputs_repo.py': '0f354c8856f9d81408602a58d816bff234b28c0e9a7d08fb3090a67b227423e1', 'app/repositories/loket_repo.py': '5183aed45a19e492054ae71ef2a63d907c17055716fa2daccacd949d70a1ed08', 'app/repositories/poli_repo.py': 'c3402856f0e4168db374ad8e9d7b0a24762d15fc335aa3192d0267a41d29a281', 'app/repositories/checkout_repo.py': '668aac67049354b7201307ac78a9ec4b8fa5a1d6cae521abc302b5ffa1cf30ee', 'app/repositories/admin_monitor_repo.py': 'd5155e66be883c9b94d021b824f4cde6226a522f44ff29fdeb2a95904969cfcc', 'app/repositories/admin_repo.py': '19665ce4175ad4a9df9c5926cf176cae0465e0f591a8bbafcd654e535ae266e7', 'app/repositories/staff_availability_repo.py': 'b44fb2eaf9fdec12870c4990b9aae298a03e47ad9a8f73be8624540377f52256', 'app/repositories/staff_replacement_repo.py': '388bb7b76239447596ba5fcb860fd3e7da964c7b9d28ef0c84093c2dbfb4d84c', 'app/repositories/staff_emergency_impact_repo.py': 'd219fa9c39ae612a0377bc1c515f704e25288d7c7e99d3c56082528a71da12be', 'app/services/admin_monitor_service.py': 'c7bd057adb3333a818e63c32b68cabbb65b8cdd62d6da04d4b8780163de9e1be', 'app/ui/menu_loket.py': '034a10c96c9ef11ad9aeb2d6165c95478d51a5b12c0a5e10ac1dd929230135a6', 'app/ui/admin_dashboards.py': '5f66bfe369b342c88b4b3d9d7a0e3c747d54ad30da3f965cf4f6b819ec74c066', 'app/services/loket_service.py': '43407aadb6810ce7f37454b0521380e4a6ec680163eb6636f99f3689c28abbf1', 'app/services/poli_service.py': 'e91de88acc0d24201235fb69bf53ecc2e90143c18d594efa0c7ab6b81857d5e7', 'app/services/staff_emergency_service.py': '0e85d8954ac2e10ec5a66df6ab90629e1a603f6eb21697e6f8a5f63d1b3650c4'}


def main():
    print('SCHEDULE-OPERATIONAL-CLOCK-24H-001 / REV-006 PARTIAL OPERATIONAL',flush=True)
    try:
        adapter=snapshot.adapter; core=adapter.core; audit=core.audit; base=audit.prev.base
        head=base.git(ROOT,'rev-parse','HEAD').decode().strip()
        print(f'BASELINE {audit.BASE}\nHEAD aktif {head} (tidak diubah)',flush=True)
        audit.prev.checked(ROOT/'tools/build_schedule_operational_clock_24h_001.py',BUILD_HASH)
        with tempfile.TemporaryDirectory(prefix='sirasa_operational_clock_') as tmp:
            scratch=Path(tmp); target=scratch/'source'; target.mkdir()
            if len(audit.build_snapshot(target,scratch))!=15:raise RuntimeError('Snapshot bukan 15 patch lama.')
            for module,number in ((core,16),(adapter,17),(snapshot,18)):
                for name,digest in module.EXPECTED.items():audit.prev.checked(target/name,digest)
                if number==17 and (target/'app/ui/shift_clock.py').exists():raise RuntimeError('Helper baru sudah ada.')
                candidate=scratch/f'{number}.patch';candidate.write_bytes(audit.prev.checked(ROOT/module.PATCH,module.PATCH_HASH))
                base.apply_one(target,module.PATCH,candidate)
            for name,digest in EXPECTED.items():
                audit.prev.checked(target/name,digest); print(f'OK source hash {name}',flush=True)
            data=builder.build(target,EXPECTED)
            candidate=scratch/'19.patch';candidate.write_bytes(data)
            base.apply_one(target,PATCH,candidate)
            print('OK 19/19 patch pada snapshot sementara',flush=True)
            print(f'OK kompilasi {base.compile_sources(target)} file Python',flush=True)
            for name,digest,filename in ((core.CHECK,core.CHECK_HASH,'core_check.py'),(adapter.CHECK,adapter.CHECK_HASH,'adapter_check.py'),(snapshot.CHECK,snapshot.CHECK_HASH,'snapshot_check.py'),(CHECK,CHECK_HASH,'operational_check.py')):
                check=scratch/filename;check.write_bytes(audit.prev.checked(ROOT/name,digest))
                subprocess.run([sys.executable,str(check),str(target)],cwd=scratch,check=True)
            dest=ROOT/PATCH
            if dest.exists():
                if dest.read_bytes()!=data:raise RuntimeError('Patch output sudah ada dengan isi berbeda; tidak ditimpa.')
            else:
                with dest.open('xb') as out:out.write(data)
            print(f'OUTPUT {PATCH}\nSHA256 {sha256(data).hexdigest()}')
        print('OPERATIONAL CLOCK PARTIAL CANDIDATE PASS — bukan izin deploy atau uji PostgreSQL.')
        print('BLOKIR RILIS: jalur legacy/reconciliation/wizard, SQL, audit data, revisi suite regresi.')
        return 0
    except (OSError,RuntimeError,ValueError,KeyError,SyntaxError,subprocess.CalledProcessError) as exc:
        print(f'PREFLIGHT GAGAL: {exc}\nWorktree app aktif tidak dipatch.');return 1

if __name__=='__main__':raise SystemExit(main())
