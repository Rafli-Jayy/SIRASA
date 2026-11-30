"""Audit candidate patches in a disposable source snapshot; never connects to PostgreSQL."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile

BASE = 'b38cfb8e184c1582119a02b37ca70b620e10be9c'
REVISION = 'PREFLIGHT-FIX-002'
POLI_PATCH = 'patches/candidates/SCHEDULE_OVERNIGHT_POLI_001_FIX002.patch'
POLI_SERVICE = 'app/services/poli_service.py'
POLI_SERVICE_BLOB = 'a742f7c2734c813fef90930a5936eb2a72290390'
POLI_PATCH_BLOB = '0de856eda27656ad97c5ed8ad0e13748a17428a3'
ROOT = Path(__file__).resolve().parents[1]
MANIFEST = Path(__file__).with_name('schedule_complete_001_manifest_fix002.json')
NEW = {'patches/candidates/SCHEDULE_OVERNIGHT_POLI_001_FIX002.patch',
       'patches/candidates/SCHEDULE_OVERNIGHT_MONITOR_001.patch'}


def blob_id(data: bytes) -> str:
    return hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()


def plan(profile: str) -> tuple[str, ...]:
    """Both profiles are hypothetical source-only integration, not install plans."""
    if profile not in ('core', 'all'):
        raise ValueError('Profil tidak dikenal')
    variant = 'HOLIDAY' if profile == 'all' else 'DAY_CLOSE'
    names = ['UI_FLOW_004B3_READERS', 'SCHEDULE_TIME_EDIT_READERS']
    if profile == 'all':
        names.append('SCHEDULE_HOLIDAY_001')
    names += [f'SCHEDULE_TIME_EDIT_{variant}', 'SCHEDULE_TIME_COMPAT_APPEND',
              f'SCHEDULE_TIME_COMPAT_{variant}']
    if profile == 'all':
        names.append('SCHEDULE_MASTER_VERSION_001')
    names += ['SCHEDULE_OVERNIGHT_GUARD_001', 'candidates/SCHEDULE_OVERNIGHT_LOKET_001',
              'candidates/SCHEDULE_OVERNIGHT_POLI_001_FIX002', 'candidates/SCHEDULE_OVERNIGHT_MONITOR_001']
    return tuple(f'patches/{name}.patch' for name in names)


def git(root: Path, *args: str) -> bytes:
    run = subprocess.run(['git', '-C', str(root), *args], capture_output=True, check=False)
    if run.returncode:
        raise RuntimeError(run.stderr.decode('utf-8', errors='replace').strip() or 'Git gagal')
    return run.stdout


def extract_sources(data: bytes, target: Path) -> None:
    """Extract only regular app/tests files; no links, executable hooks or config."""
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:') as archive:
        for entry in archive:
            path = Path(entry.name)
            if (path.is_absolute() or '..' in path.parts or not path.parts
                    or path.parts[0] not in ('app', 'tests')):
                raise RuntimeError(f'Path arsip tidak aman: {entry.name}')
            if entry.isdir():
                continue
            if not entry.isfile():
                raise RuntimeError(f'Bukan file biasa: {entry.name}')
            # Git source archive should not contain private config, even tracked accidentally.
            if any(part == '.env' or part.startswith('.env.') for part in path.parts):
                raise RuntimeError(f'Konfigurasi privat tidak disalin: {entry.name}')
            destination = target / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            source = archive.extractfile(entry)
            if source is None:
                raise RuntimeError(f'File arsip gagal dibaca: {entry.name}')
            destination.write_bytes(source.read())


def verified_patch(root: Path, name: str, expected: str) -> bytes:
    # Existing patches are read from the pinned commit, not an editable working tree.
    data = (root / name).read_bytes() if name in NEW else git(root, 'show', f'{BASE}:{name}')
    if blob_id(data) != expected:
        # Windows checkout may use CRLF for the two new text patches.
        normalized = data.replace(b'\r\n', b'\n')
        if blob_id(normalized) != expected:
            raise RuntimeError(f'Hash patch tidak cocok: {name}')
        data = normalized
    return data


def apply_one(target: Path, name: str, patch: Path) -> None:
    # No --reject, --3way or automatic force. Abort at the first mismatch.
    git(target, 'apply', '--check', '--verbose', str(patch))
    git(target, 'apply', str(patch))
    print(f'OK  {name}', flush=True)


def compile_sources(target: Path) -> int:
    count = 0
    for folder in ('app', 'tests'):
        for path in sorted((target / folder).rglob('*.py')):
            compile(path.read_bytes(), str(path.relative_to(target)), 'exec')
            count += 1
    return count


def preflight(root: Path, profile: str) -> None:
    print(f'REVISI {REVISION}', flush=True)
    print(git(root, '--version').decode().strip(), flush=True)
    manifest = json.loads(MANIFEST.read_text(encoding='utf-8'))
    if manifest.get(POLI_PATCH) != POLI_PATCH_BLOB:
        raise RuntimeError('Manifest FIX-002 tidak cocok dengan hash patch yang terverifikasi.')
    if blob_id(git(root, 'show', f'{BASE}:{POLI_SERVICE}')) != POLI_SERVICE_BLOB:
        raise RuntimeError('Blob Git baseline Poli tidak cocok dengan source terverifikasi.')
    print(f'BLOB BASELINE POLI {POLI_SERVICE_BLOB}', flush=True)
    poli_data = verified_patch(root, POLI_PATCH, POLI_PATCH_BLOB)
    print(f'BLOB PATCH POLI {blob_id(poli_data)}', flush=True)
    if git(root, 'rev-parse', f'{BASE}^{{commit}}').decode().strip() != BASE:
        raise RuntimeError('Commit baseline tidak ditemukan')
    head = git(root, 'rev-parse', 'HEAD').decode().strip()
    if head != BASE:
        print(f'CATATAN: HEAD {head[:12]} berbeda; audit tetap memakai commit {BASE[:12]} saja.')
    patches = plan(profile)
    print(f'BASELINE {BASE}\nPROFIL {profile}\nTidak menjalankan aplikasi, SQL, atau pytest lama.', flush=True)
    with tempfile.TemporaryDirectory(prefix='sirasa_preflight_') as work:
        temp = Path(work)
        target = temp / 'source'
        target.mkdir()
        extract_sources(git(root, 'archive', '--format=tar', BASE, 'app', 'tests'), target)
        for index, name in enumerate(patches, 1):
            patch = temp / f'{index:02d}.patch'
            patch.write_bytes(verified_patch(root, name, manifest[name]))
            try:
                if name == POLI_PATCH:
                    actual = blob_id((target / POLI_SERVICE).read_bytes())
                    print(f'BLOB POLI SEBELUM APPLY {actual}', flush=True)
                    if actual != POLI_SERVICE_BLOB:
                        raise RuntimeError('Isi service Poli dalam salinan sementara berbeda dari baseline; tidak dipaksa.')
                apply_one(target, name, patch)
            except RuntimeError as exc:
                raise RuntimeError(f'GAGAL pada {name}:\n{exc}') from exc
        print(f'OK  Kompilasi sintaks {compile_sources(target)} file Python')
    print('SOURCE PREFLIGHT LULUS (bukan uji database / bukan izin deploy).')
    print('BLOKIR RILIS: aturan generator 24h, migrasi permanen issuer/constraint, '
          'audit trigger/view, persetujuan schema dan pengujian PostgreSQL.')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', choices=('core', 'all'), default='core',
                        help='all menyimulasikan holiday + versi master; bukan persetujuan fitur')
    args = parser.parse_args()
    try:
        preflight(ROOT, args.profile)
    except (OSError, RuntimeError, ValueError, KeyError, SyntaxError, tarfile.TarError) as exc:
        print(f'PREFLIGHT GAGAL: {exc}\nTidak ada patch yang dipasang pada worktree aktif.')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
