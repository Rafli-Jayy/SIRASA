"""Audit core + generator + edit jam + publikasi 24h, tanpa database atau worktree mutation."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import preflight_schedule_complete_001_fix003 as base
import preflight_generator_24h_001 as generator

ROOT = Path(__file__).resolve().parents[1]
REVISION = 'SCHEDULE-PUBLISH-24H-001'
PATCH = 'patches/candidates/SCHEDULE_TIME_EDIT_24H_001.patch'
PATCH_SHA256 = 'e2e11cf5668b2c27696121c3e8194e2feb39f409ed037756845d46ef9a493152'
CHECK = 'tools/check_schedule_time_edit_24h_001.py'
CHECK_SHA256 = '439442fcc22eddd5cdef33e665ec8720dfeacc49c84711bf76b8a17e2c711256'

PUBLISH_PATCH = 'patches/candidates/SCHEDULE_PUBLISH_24H_001.patch'
PUBLISH_PATCH_SHA256 = 'bf6725b0cd994eef41520f5d850efa18f766b4835044498c87c8e6b9a8f56850'
PUBLISH_CHECK = 'tools/check_schedule_publish_24h_001.py'
PUBLISH_CHECK_SHA256 = 'be50599ad3b4be4fefdc3d71ef08b3cd14353fc49e774d1f9d92a0cbb1dd21f1'

def checked(path, digest):
    data = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(data).hexdigest() != digest:
        raise RuntimeError(f'Hash file tidak cocok: {path.name}')
    return data



def preflight(run_generator_tests: bool = False) -> None:
    print(f'{REVISION}\nBASELINE {base.BASE}\nPROFIL core + generator + edit jam + publikasi 24h', flush=True)
    manifest = json.loads(base.MANIFEST.read_text(encoding='utf-8'))
    if manifest.get(base.POLI_PATCH) != base.POLI_PATCH_BLOB:
        raise RuntimeError('Manifest Poli tidak cocok.')
    if base.git(ROOT, 'rev-parse', f'{base.BASE}^{{commit}}').decode().strip() != base.BASE:
        raise RuntimeError('Baseline tidak cocok.')
    if base.blob_id(base.git(ROOT, 'show', f'{base.BASE}:{base.POLI_SERVICE}')) != base.POLI_SERVICE_BLOB:
        raise RuntimeError('Blob baseline Poli tidak cocok.')
    head = base.git(ROOT, 'rev-parse', 'HEAD').decode().strip()
    print(f'HEAD aktif {head} (tidak diubah)', flush=True)
    names = base.plan('core') + (generator.PATCH,)
    if len(names) != 10 or len(set(names)) != 10:
        raise RuntimeError('Rencana integrasi bukan 10 patch unik.')
    with tempfile.TemporaryDirectory(prefix='sirasa_schedule_integration_') as directory:
        work = Path(directory)
        target = work / 'source'
        target.mkdir()
        print(f'OK {base.extract_sources(ROOT, base.BASE, target)} raw Git blobs', flush=True)
        for index, name in enumerate(names, 1):
            data = (generator.read_verified(name) if name == generator.PATCH
                    else base.verified_patch(ROOT, name, manifest[name]))
            patch = work / f'{index:02d}.patch'
            patch.write_bytes(data)
            if name == base.POLI_PATCH:
                if base.blob_id((target / base.POLI_SERVICE).read_bytes()) != base.POLI_SERVICE_BLOB:
                    raise RuntimeError('Source Poli sebelum apply tidak cocok.')
            try:
                base.apply_one(target, name, patch)
            except RuntimeError as exc:
                raise RuntimeError(f'Konflik patch {index}/10: {name}\n{exc}') from exc
        edit_patch = work / '11.patch'
        edit_patch.write_bytes(checked(ROOT / PATCH, PATCH_SHA256))
        base.apply_one(target, PATCH, edit_patch)
        publish_patch = work / '12.patch'
        publish_patch.write_bytes(checked(ROOT / PUBLISH_PATCH, PUBLISH_PATCH_SHA256))
        base.apply_one(target, PUBLISH_PATCH, publish_patch)
        print('OK 12/12 patch pada satu snapshot', flush=True)
        print(f'OK kompilasi {base.compile_sources(target)} file Python', flush=True)
        isolated_check = work / 'check_edit.py'
        isolated_check.write_bytes(checked(ROOT / CHECK, CHECK_SHA256))
        subprocess.run([sys.executable, str(isolated_check), str(target)], cwd=work, check=True)
        print('OK isolated time edit checks (mock repository, no SQL execution)', flush=True)
        publish_check = work / 'check_publish.py'
        publish_check.write_bytes(checked(ROOT / PUBLISH_CHECK, PUBLISH_CHECK_SHA256))
        subprocess.run([sys.executable, str(publish_check), str(target)], cwd=work, check=True)
        print('OK isolated publication checks (mock repository, no SQL execution)', flush=True)
        if run_generator_tests:
            test_path = target / generator.TEST
            test_path.parent.mkdir(parents=True, exist_ok=True)
            test_path.write_bytes(generator.read_verified(generator.TEST))
            subprocess.run([sys.executable, '-m', 'pytest', '-q', generator.TEST],
                           cwd=target, check=True)
            print('OK generator candidate tests pada source gabungan', flush=True)
        else:
            print('SKIP pytest generator (opsional; pemeriksaan edit terisolasi tetap dijalankan).', flush=True)
    print('PUBLISH CANDIDATE PASS — bukan izin deploy atau uji PostgreSQL.')
    print('BLOKIR RILIS: guard edit jam belum diubah, audit penggantian petugas dan jalur publikasi lain, '
          'migrasi permanen dan uji regresi PostgreSQL.')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-generator-tests', action='store_true',
                        help='Jalankan suite kandidat yang sama setelah seluruh patch diterapkan sementara.')
    args = parser.parse_args()
    try:
        preflight(args.run_generator_tests)
    except (OSError, RuntimeError, ValueError, KeyError, SyntaxError, subprocess.CalledProcessError) as exc:
        print(f'INTEGRATION GAGAL: {exc}\nPatch tidak dipasang pada worktree aktif.')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
