"""Test generator candidate against the pinned baseline in a temporary directory."""
from pathlib import Path
import subprocess
import sys
import tempfile

import preflight_schedule_complete_001_fix003 as base

ROOT = Path(__file__).resolve().parents[1]
PATCH = 'patches/candidates/SCHEDULE_GENERATOR_24H_001.patch'
TEST = 'tests/test_generator_24h_candidate_001.py'
HASHES = {PATCH: 'bdf02841b96b01f188bf74201d49a53fee962570',
          TEST: 'a68c167ae556598ded05f010b2ea906eef021cde'}


def read_verified(name):
    data = (ROOT / (name + '.txt' if name == TEST else name)).read_bytes().replace(b'\r\n', b'\n')
    if base.blob_id(data) != HASHES[name]:
        raise RuntimeError(f'Hash tidak cocok: {name}')
    return data


def main():
    try:
        with tempfile.TemporaryDirectory(prefix='sirasa_generator24h_') as path:
            target = Path(path) / 'source'
            target.mkdir()
            print(f'BASELINE {base.BASE}', flush=True)
            print(f'OK {base.extract_sources(ROOT, base.BASE, target)} raw Git blobs', flush=True)
            patch = Path(path) / 'candidate.patch'
            patch.write_bytes(read_verified(PATCH))
            base.apply_one(target, PATCH, patch)
            print(f'OK kompilasi {base.compile_sources(target)} file Python', flush=True)
            (target / TEST).write_bytes(read_verified(TEST))
            subprocess.run([sys.executable, '-m', 'pytest', '-q', TEST], cwd=target, check=True)
        print('GENERATOR CANDIDATE PASS — bukan izin deploy atau uji PostgreSQL.')
        return 0
    except (RuntimeError, OSError, ValueError, SyntaxError, subprocess.CalledProcessError) as exc:
        print(f'GAGAL: {exc}\nSource aktif dan DB tidak diubah.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
