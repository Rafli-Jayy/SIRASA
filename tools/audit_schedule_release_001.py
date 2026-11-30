"""Inventory possible legacy scheduling readers/writers on the verified core snapshot.
No imports from app, no DB connection, no pytest, no live patch installation.
"""
from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
import re
import tempfile

import preflight_schedule_append_24h_001 as prev

ROOT = Path(__file__).resolve().parents[1]
BASE = prev.base.BASE
REPORT = ROOT / 'SIRASA_SCHEDULE_RELEASE_AUDIT_001.txt'

# Broad heuristic: hits are review candidates, not confirmed bugs.
PATTERNS = {
    'calendar-clock': re.compile(r'\b(?:current_date|current_time|localtimestamp|localtime)\b|\b(?:date|datetime)\.(?:today|now)\s*\(|\.astimezone\s*\(|\.date\s*\(\)|\.time\s*\(\)', re.I),
    'window': re.compile(r'\b(?:start_time|end_time|starts_at|ends_at|effective_shift_window_004b3|ShiftWindow|validate_shift_gap|normal_change_deadline|validate_normal_change)\b|\bdatetime\.combine\s*\(', re.I),
    'date-scope': re.compile(r'\b(?:work_date|service_date)\b|\b(?:existing_assignments|operational_windows|protected_dates|unavailability|week_bounds)\s*\(', re.I),
    'write-or-lock': re.compile(r'\b(?:insert\s+into|update|delete\s+from|lock\s+table)\s+(?:sirasa\.)?(?:daily_shifts|shifts|duty_assignments|attendances|clinic_sessions|tickets|daily_ticket_sequences|scheduling_periods|routine_service_policy_shifts|staff_unavailability|operational_day_overrides)\b|\b(?:issue_counter_ticket|issue_ticket|lock_publication|lock_publish|guard_daily_shift_01g2a|database_ready|source_ready)\b', re.I),
}
SENSITIVE = re.compile(r'password|passwd|api[_-]?key|secret|token|dsn|postgres(?:ql)?://', re.I)


def review_source(path: Path, relative: str) -> list[str]:
    source = path.read_text(encoding='utf-8-sig')
    tree = ast.parse(source, filename=relative)
    lines = source.splitlines()
    found = []
    scopes = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    # Match only source lines, never runtime values. Mark owning function for review.
    for number, line in enumerate(lines, 1):
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        tags = [name for name, pattern in PATTERNS.items() if pattern.search(line)]
        if not tags:
            continue
        owners = [n for n in scopes if n.lineno <= number <= n.end_lineno]
        owner = max(owners, key=lambda n: n.lineno).name if owners else '<module>'
        safe = '[REDACTED: possible secret-related source line]' if SENSITIVE.search(line) else line.strip()
        found.append(f'{relative}:{number} {owner} [{", ".join(tags)}] {safe}')
    return found


def build_snapshot(target: Path, scratch: Path) -> list[tuple[str, str]]:
    b, g = prev.base, prev.generator
    manifest = json.loads(b.MANIFEST.read_text(encoding='utf-8'))
    if manifest.get(b.POLI_PATCH) != b.POLI_PATCH_BLOB:
        raise RuntimeError('Manifest Poli tidak cocok')
    if b.git(ROOT, 'rev-parse', f'{BASE}^{{commit}}').decode().strip() != BASE:
        raise RuntimeError('Baseline tidak cocok')
    if b.blob_id(b.git(ROOT, 'show', f'{BASE}:{b.POLI_SERVICE}')) != b.POLI_SERVICE_BLOB:
        raise RuntimeError('Blob baseline Poli tidak cocok')
    print(f'OK {b.extract_sources(ROOT, BASE, target)} raw Git blobs', flush=True)
    names = b.plan('core') + (g.PATCH,)
    materials = [(name, g.read_verified(name) if name == g.PATCH else b.verified_patch(ROOT, name, manifest[name])) for name in names]
    for name, digest in ((prev.PATCH, prev.PATCH_SHA256), (prev.PUBLISH_PATCH, prev.PUBLISH_PATCH_SHA256),
                         (prev.REPLACEMENT_PATCH, prev.REPLACEMENT_PATCH_SHA256), (prev.SNAPSHOT_PATCH, prev.SNAPSHOT_PATCH_SHA256),
                         (prev.APPEND_PATCH, prev.APPEND_PATCH_SHA256)):
        materials.append((name, prev.checked(ROOT / name, digest)))
    if len(materials) != 15 or len({name for name, _ in materials}) != 15:
        raise RuntimeError('Rencana audit harus tepat 15 patch unik')
    hashes = []
    for i, (name, data) in enumerate(materials, 1):
        if name == b.POLI_PATCH and b.blob_id((target / b.POLI_SERVICE).read_bytes()) != b.POLI_SERVICE_BLOB:
            raise RuntimeError('Blob Poli sebelum apply tidak cocok')
        patch = scratch / f'{i:02d}.patch'
        patch.write_bytes(data)
        b.apply_one(target, name, patch)
        hashes.append((name, hashlib.sha256(data).hexdigest()))
    return hashes


def main() -> int:
    print('SCHEDULE-RELEASE-AUDIT-001 (static inventory only)', flush=True)
    if REPORT.exists():
        print(f'File {REPORT.name} sudah ada; pindah/rename dahulu agar tidak tertimpa.')
        return 1
    try:
        with tempfile.TemporaryDirectory(prefix='sirasa_release_audit_') as tmp:
            scratch = Path(tmp)
            target = scratch / 'source'
            target.mkdir()
            hashes = build_snapshot(target, scratch)
            head = prev.base.git(ROOT, 'rev-parse', 'HEAD').decode().strip()
            report = ['SCHEDULE-RELEASE-AUDIT-001', f'BASELINE {BASE}', f'HEAD {head}',
                      'PROFILE core; 15 patches; static inventory only; NOT deployment approval.',
                      'No app imports, SQL execution, runtime data or old test execution.',
                      'Every match is a review candidate, not necessarily a defect.', '', 'PATCH SHA256:']
            report.extend(f'{sha} {name}' for name, sha in hashes)
            files = sorted((target / 'app').rglob('*.py'))
            report.extend(['', 'APP FILE INVENTORY:'])
            report.extend(f'{p.relative_to(target).as_posix()} {hashlib.sha256(p.read_bytes()).hexdigest()}' for p in files)
            report.extend(['', 'TRACKED SQL AND TOOLS PATHS (names only, baseline):'])
            paths = prev.base.git(ROOT, 'ls-tree', '-r', '--name-only', BASE, '--', 'sql', 'tools').decode().splitlines()
            report.extend(p for p in paths if not any(part.lower().startswith('.env') for part in p.split('/')))
            report.extend(['', 'SOURCE REVIEW CANDIDATES:'])
            hits = []
            for path in files:
                hits.extend(review_source(path, path.relative_to(target).as_posix()))
            report.extend(hits)
            report.extend(['', f'FILES SCANNED {len(files)}', f'REVIEW HITS {len(hits)}', 'END STATIC AUDIT'])
        # Exclusive creation: never replace a prior audit.
        with REPORT.open('x', encoding='utf-8', newline='\n') as out:
            out.write('\n'.join(report) + '\n')
        print(f'OK 15/15 patch; {len(files)} app files scanned; {len(hits)} review hits')
        print(f'OUTPUT {REPORT.name}')
        print('STATIC INVENTORY COMPLETE — NOT a release pass')
        return 0
    except (OSError, RuntimeError, ValueError, KeyError, SyntaxError) as exc:
        print(f'AUDIT GAGAL: {exc}\nWorktree aktif tidak dipatch.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
