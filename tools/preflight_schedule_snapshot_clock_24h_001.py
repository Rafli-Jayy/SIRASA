"""REV-006: 18th candidate on a pinned temporary source tree only."""
from pathlib import Path
import subprocess
import sys
import tempfile
import preflight_schedule_clock_adapter_24h_001 as adapter

ROOT = Path(__file__).resolve().parents[1]
PATCH = 'patches/candidates/SCHEDULE_SNAPSHOT_CLOCK_24H_001.patch'
PATCH_HASH = 'a58b6ec27c37c2de91a797940eb462341f5cd17992f5d1a9f279039cff6e5ff0'
CHECK = 'tools/check_schedule_snapshot_clock_24h_001.py'
CHECK_HASH = '23ae65e3bb2a6533a2838abb25c179a2fb1ce684735dd777369698869abf7b52'
EXPECTED = {'app/repositories/routine_policy_repo.py': 'd211c90607d89145e750f00c52fec68b61bda066fe73d83d2bbb86e9d899b4b3', 'app/repositories/routine_publish_repo.py': '28e0a99b2d5bd9e79b11fe09bd4c1341c5d8d3a9c4d1b5583a721ed7e3230e1a', 'app/repositories/shift_append_repo.py': '695b5fdbbed5aa99fb33e791e7f1f204ee92137991dd473b63ffd9b863883f9a', 'app/repositories/schedule_calendar_repo.py': 'cb900b66fe7182d0da1b54e34944f46445f5024784682e127e79cc44d9f1e464', 'app/repositories/scheduling_generator_repo.py': '859c1a76876952d3a29131ce3f4315e7ff17618bd47c69ed561252cfd73d7544', 'app/repositories/shift_time_edit_repo.py': 'ec7ef82da7481dffd30c6490d380549a809691b550a5fe90f1f051baf97ed769', 'app/services/snapshot_reader_compat.py': 'd9bca5fbd2064065625bc5b29ab074abe3d62854af14cf9e3ce06b55a900f363', 'app/services/routine_schedule_service.py': '50e4ef3f0a17c5d9427688d3f07b7435e12a71a0a51474c2dae164126ab184cb', 'app/services/daily_shift_identity.py': 'd0443efd83d208d09d35b6d5c4085977157d687877777c8d7b6c35b961149f20', 'app/services/schedule_calendar_service.py': 'ce9085dce1bee33bf3c29ef6e5586deff07fa191211849564163af034b3fdd6b', 'app/services/routine_allocation_service.py': 'ce20bb55c64b6d6e253e3b3e0a7a152bc0dc694d921a72b1fa4fbac58babc8cb', 'app/ui/admin_weekly_grid.py': '6c128215cf31aeb93df3883dcf8c957635dfbd23ff4007c3454b91abe7fab0d9', 'app/ui/admin_routine_policy_002b.py': 'e8b3a61a96d5660a1e2dd0cd8dfe53b070f5d5d733157ff40e496894db88712e', 'app/ui/admin_routine_allocation_003.py': '8648c1223eb79c62727cbc0477136a608e9389e49863992e61debd947ff3e177', 'app/ui/admin_schedule_flow_004.py': '7345340ef91cbd3baebf32b91bf9e2e719d91a153778b7b0a80d8788eed296c6', 'app/ui/admin_schedule_layout.py': '21ebcbf29fd18e6d9eb41b3e5094603677166b67f0a55f5c1cb62d39713b3cb2', 'app/ui/admin_scheduling_monitor_01g1.py': '3ec85d5254b505ee8274cee6a8ea88834c93c5f4358d2c140e09b5a57a2f665f', 'app/services/shift_time_edit_service.py': '6bec2fa317301708582d28dba97984e98dbb58b68de67ff3df1cd87297428da1'}


def main():
    print('SCHEDULE-SNAPSHOT-CLOCK-24H-001 / REV-006 PARTIAL SNAPSHOT', flush=True)
    try:
        core=adapter.core
        audit=core.audit
        base=audit.prev.base
        head=base.git(ROOT,'rev-parse','HEAD').decode().strip()
        print(f'BASELINE {audit.BASE}\nHEAD aktif {head} (tidak diubah)',flush=True)
        with tempfile.TemporaryDirectory(prefix='sirasa_snapshot_clock_') as tmp:
            scratch=Path(tmp)
            target=scratch/'source';target.mkdir()
            if len(audit.build_snapshot(target,scratch))!=15:
                raise RuntimeError('Snapshot bukan 15 patch lama.')
            for module,number in ((core,16),(adapter,17)):
                for name,digest in module.EXPECTED.items():
                    audit.prev.checked(target/name,digest)
                if number==17 and (target/'app/ui/shift_clock.py').exists():
                    raise RuntimeError('File helper baru sudah ada; tidak ditimpa.')
                candidate=scratch/f'{number}.patch'
                candidate.write_bytes(audit.prev.checked(ROOT/module.PATCH,module.PATCH_HASH))
                base.apply_one(target,module.PATCH,candidate)
            for name,digest in EXPECTED.items():
                audit.prev.checked(target/name,digest)
                print(f'OK source hash {name}',flush=True)
            candidate=scratch/'18.patch'
            candidate.write_bytes(audit.prev.checked(ROOT/PATCH,PATCH_HASH))
            base.apply_one(target,PATCH,candidate)
            print('OK 18/18 patch pada snapshot sementara',flush=True)
            print(f'OK kompilasi {base.compile_sources(target)} file Python',flush=True)
            for name,digest,filename in ((core.CHECK,core.CHECK_HASH,'core_check.py'),(adapter.CHECK,adapter.CHECK_HASH,'adapter_check.py'),(CHECK,CHECK_HASH,'snapshot_check.py')):
                check=scratch/filename
                check.write_bytes(audit.prev.checked(ROOT/name,digest))
                subprocess.run([sys.executable,str(check),str(target)],cwd=scratch,check=True)
        print('SNAPSHOT CLOCK PARTIAL CANDIDATE PASS — bukan izin deploy atau uji PostgreSQL.')
        print('BLOKIR RILIS: consumer operasional/staf/legacy, SQL, audit data, revisi suite regresi.')
        return 0
    except (OSError,RuntimeError,ValueError,KeyError,SyntaxError,subprocess.CalledProcessError) as exc:
        print(f'PREFLIGHT GAGAL: {exc}\nWorktree aktif tidak dipatch.')
        return 1

if __name__=='__main__':
    raise SystemExit(main())
