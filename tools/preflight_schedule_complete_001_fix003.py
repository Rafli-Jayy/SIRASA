"""Audit candidate patches in a disposable source snapshot; never connects to PostgreSQL."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

BASE = 'b38cfb8e184c1582119a02b37ca70b620e10be9c'
REVISION = 'PREFLIGHT-FIX-003'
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


def extract_sources(root: Path, commit: str, target: Path) -> int:
    """Materialize exact Git blobs, not git archive/checkout filtered bytes."""
    listing = git(root, 'ls-tree', '-r', '-z', '--full-tree', commit, '--', 'app', 'tests')
    entries = []
    seen = set()
    for entry in listing.split(b'\0'):
        if not entry:
            continue
        meta, raw_name = entry.split(b'\t', 1)
        mode, kind, oid = meta.decode('ascii').split()
        name = raw_name.decode('utf-8')
        path = Path(name)
        if (path.is_absolute() or '..' in path.parts or not path.parts
                or path.parts[0] not in ('app', 'tests') or '\\' in name
                or ':' in name or name.casefold() in seen):
            raise RuntimeError(f'Path source tidak aman/duplikat: {name}')
        if any(part.casefold() == '.env' or part.casefold().startswith('.env.')
               for part in path.parts):
            raise RuntimeError(f'Konfigurasi privat tidak disalin: {name}')
        if mode not in ('100644', '100755') or kind != 'blob':
            raise RuntimeError(f'Bukan file biasa: {name}')
        if len(oid) != 40 or any(c not in '0123456789abcdef' for c in oid):
            raise RuntimeError(f'OID tidak valid: {name}')
        seen.add(name.casefold())
        entries.append((path, oid))
    if not entries:
        raise RuntimeError('Source baseline kosong.')
    # One subprocess for all source blobs; cat-file --batch returns raw bytes
    # independent of core.autocrlf, .gitattributes, and export filters.
    result = subprocess.run(['git', '-C', str(root), 'cat-file', '--batch'],
                            input=''.join(oid + '\n' for _, oid in entries).encode('ascii'),
                            capture_output=True, check=False)
    if result.returncode:
        raise RuntimeError(result.stderr.decode('utf-8', errors='replace'))
    data = result.stdout
    pos = 0
    for path, oid in entries:
        end = data.find(b'\n', pos)
        if end < 0:
            raise RuntimeError(f'Header blob tidak lengkap: {path}')
        fields = data[pos:end].split()
        if len(fields) != 3 or fields[:2] != [oid.encode('ascii'), b'blob']:
            raise RuntimeError(f'Blob tidak sesuai: {path}')
        size = int(fields[2])
        pos = end + 1
        content = data[pos:pos + size]
        pos += size
        if size < 0 or len(content) != size or data[pos:pos+1] != b'\n' or blob_id(content) != oid:
            raise RuntimeError(f'Hash blob source tidak cocok: {path}')
        pos += 1
        dest = target / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content)
    if pos != len(data):
        raise RuntimeError('Output cat-file memiliki byte tambahan.')
    return len(entries)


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
    git(target, '-c', 'core.autocrlf=false', '-c', 'core.eol=lf', 'apply', '--check', '--verbose', str(patch))
    git(target, '-c', 'core.autocrlf=false', '-c', 'core.eol=lf', 'apply', str(patch))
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
        count = extract_sources(root, BASE, target)
        print(f'OK  {count} file source disalin dari raw Git blob; hash cocok', flush=True)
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
    except (OSError, RuntimeError, ValueError, KeyError, SyntaxError) as exc:
        print(f'PREFLIGHT GAGAL: {exc}\nTidak ada patch yang dipasang pada worktree aktif.')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
