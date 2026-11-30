"""REV-006 core only: build 15 prior patches + new rules in a temporary snapshot."""
from pathlib import Path
import subprocess
import sys
import tempfile
import audit_schedule_release_001 as audit

ROOT = Path(__file__).resolve().parents[1]
PATCH = 'patches/candidates/SCHEDULE_SAME_DAY_24H_001.patch'
PATCH_HASH = '8308c26727c5f88058749fb2e60207e7534ac1c9a1b81aae5aa44ef787132983'
CHECK = 'tools/check_schedule_same_day_24h_001.py'
CHECK_HASH = '011c5d2e1bbe78ddf3fa4f019e1344bdef19393b219764bd2f58209dabb0dd08'
EXPECTED = {
    'app/services/scheduling_rules.py': 'd7bc03ac49302f784e3d906b4143d1d96c41c76f67231f98aa6333c128b9ee64',
    'app/services/operational_shift_window.py': 'dae1a0f9b0e8b6316d3ce43516cc8f9015bdf097d0839de9365877978a8bd795',
}


def main():
    print('SCHEDULE-SAME-DAY-24H-001 / REV-006 CORE ONLY', flush=True)
    try:
        base = audit.prev.base
        head = base.git(ROOT,'rev-parse','HEAD').decode().strip()
        print(f'BASELINE {audit.BASE}\nHEAD aktif {head} (tidak diubah)', flush=True)
        with tempfile.TemporaryDirectory(prefix='sirasa_same_day_') as tmp:
            scratch = Path(tmp)
            target = scratch / 'source'; target.mkdir()
            hashes = audit.build_snapshot(target, scratch)
            if len(hashes) != 15:
                raise RuntimeError('Snapshot bukan 15 patch lama.')
            for name, digest in EXPECTED.items():
                audit.prev.checked(target / name, digest)
                print(f'OK source hash {name}', flush=True)
            patch = scratch / '16.patch'
            patch.write_bytes(audit.prev.checked(ROOT / PATCH,PATCH_HASH))
            base.apply_one(target,PATCH,patch)
            print('OK 16/16 patch pada snapshot sementara',flush=True)
            print(f'OK kompilasi {base.compile_sources(target)} file Python',flush=True)
            check = scratch/'check.py'
            check.write_bytes(audit.prev.checked(ROOT / CHECK,CHECK_HASH))
            subprocess.run([sys.executable,str(check),str(target)],cwd=scratch,check=True)
        print('SAME-DAY CORE CANDIDATE PASS — belum integrasi UI/SQL atau deploy.')
        print('78 tes overnight lama sengaja tidak dijalankan: revisi suite diperlukan.')
        print('BLOKIR RILIS: adapter jam 24:00, seluruh consumer, SQL, audit data dan regresi.')
        return 0
    except (OSError,RuntimeError,ValueError,KeyError,SyntaxError,subprocess.CalledProcessError) as exc:
        print(f'PREFLIGHT GAGAL: {exc}\nWorktree aktif tidak dipatch.')
        return 1

if __name__ == '__main__':
    raise SystemExit(main())
