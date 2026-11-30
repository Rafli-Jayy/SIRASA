"""Focused release review on 20 pinned patches. No app import, SQL or test execution."""
from __future__ import annotations
import ast
from collections import Counter
from hashlib import sha256
from pathlib import Path
import re
import tempfile

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / 'SIRASA_SCHEDULE_REV006_RELEASE_AUDIT_001.txt'
LEGACY_HASH = 'bb1530aa0120c75e799c9f692754fe93eeffa5a57bae2d6560732c3dc6ca5b56'
SECRET = re.compile(r'password|passwd|api[_-]?key|secret|token|dsn|postgres(?:ql)?://', re.I)
END = re.compile(r'\bend_time\b|\.end\b|\bend_clock\b', re.I)
CLOCK = re.compile(r'\bstart_time\b|\bend_time\b|\.start\b|\.end\b|\b(?:ShiftWindow|OperationalShiftWindow)\b', re.I)
OLD = re.compile(r'overnight|lintas malam|lintas hari|07[:.]00|21[:.]30|time\(7\)|time\(21,\s*30\)', re.I)
BOUNDARY = re.compile(r'\b(?:operational_day|read_neighbor_context|existing_assignments|stored_windows|effective_shift_window_004b3|source_ready|database_ready)\b|\b(?:work_date|service_date)\b.*(?:date-1|date - 1|timedelta\(days=1\))', re.I)
SQL_END = re.compile(r'\b(?:\w+\.)?end_time\b(?!\s*::\s*text)', re.I)
TEST_SCOPE = re.compile(r'schedul|shift|routine|publish|wizard|reconcil|holiday|staff|loket|poli|checkout|monitor|rollover|voice|tts|schema|attendance|queue|ticket', re.I)
TEST_RISK = re.compile(r'psycopg|open_connection|load_settings|\.env|subprocess|os\.system|commit\(|rollback\(|INSERT INTO|DELETE FROM|UPDATE sirasa|TRUNCATE|CREATE DATABASE|DROP TABLE', re.I)


def source_text(node):
    return ast.unparse(node)


def tags_for(node):
    tags = set()
    if not isinstance(node, (ast.FormattedValue, ast.Compare, ast.Call, ast.Attribute, ast.Constant)):
        return tags
    code = source_text(node)
    if isinstance(node, ast.FormattedValue) and END.search(source_text(node.value)):
        if node.format_spec is not None and '%H' in source_text(node.format_spec):
            tags.add('END_FORMAT')
    if isinstance(node, ast.Compare) and END.search(code):
        if any(isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)) for op in node.ops):
            tags.add('END_COMPARE')
    if isinstance(node, ast.Call):
        fn = source_text(node.func)
        if END.search(code) and (fn.endswith('.combine') or fn.endswith('.fromisoformat') or fn.endswith('.strftime')):
            tags.add('END_NATIVE_TIME')
        if fn in ('sorted', 'min', 'max') and any(END.search(source_text(kw.value)) for kw in node.keywords if kw.arg == 'key'):
            tags.add('END_SORT_REVIEW')
    if isinstance(node, ast.Attribute) and node.attr in ('hour', 'minute', 'second', 'microsecond') and END.search(source_text(node.value)):
        tags.add('END_NATIVE_TIME')
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        value = node.value
        if re.search(r'\bSELECT\b', value, re.I) and SQL_END.search(value):
            # Only examine SELECT-list segments. SQL conditions can use native PG time.
            for part in re.findall(r'\bSELECT\s+(.+?)\bFROM\b', value, re.I | re.S):
                if SQL_END.search(re.sub(r"\b(?:\w+\.)?end_time\s*::\s*text(?:\s+AS\s+end_time\b)?", "", part, flags=re.I)):
                    tags.add('SQL_END_PROJECTION_REVIEW')
        if re.search(r'\b(?:INSERT INTO|UPDATE)\s+sirasa\.(?:shifts|daily_shifts|routine_service_policy_shifts)\b', value, re.I) and END.search(value):
            tags.add('SQL_TIME_WRITE_REVIEW')
    return tags


def safe_line(line):
    return '[REDACTED]' if SECRET.search(line) else line.strip()[:350]


def scan(path, rel):
    text = path.read_text(encoding='utf-8-sig')
    lines = text.splitlines()
    tree = ast.parse(text, filename=rel)
    scopes = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    hits = {}
    for node in ast.walk(tree):
        if not hasattr(node, 'lineno'):
            continue
        tags = tags_for(node)
        if tags:
            hits.setdefault(node.lineno, set()).update(tags)
    for no, line in enumerate(lines, 1):
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        if OLD.search(line) and (CLOCK.search(line) or re.search(r'overnight|lintas malam|lintas hari', line, re.I)):
            hits.setdefault(no, set()).add('OLD_CONTRACT_REVIEW')
        if BOUNDARY.search(line):
            hits.setdefault(no, set()).add('BOUNDARY_OR_GATE_REVIEW')
    for no, tags in sorted(hits.items()):
        owner = max((n for n in scopes if n.lineno <= no <= n.end_lineno), key=lambda n:n.lineno, default=None)
        yield rel, no, owner.name if owner else '<module>', tuple(sorted(tags)), safe_line(lines[no-1])


def build_snapshot(target, scratch):
    import preflight_schedule_legacy_compat_24h_001 as legacy
    operational = legacy.operational
    snapshot = operational.snapshot
    adapter = snapshot.adapter
    core = adapter.core
    audit = core.audit
    base = audit.prev.base
    hashes = audit.build_snapshot(target, scratch)
    if len(hashes) != 15:
        raise RuntimeError('Snapshot harus berawal dari 15 patch.')
    for module, number, digest in ((core,16,core.PATCH_HASH), (adapter,17,adapter.PATCH_HASH),
                                  (snapshot,18,snapshot.PATCH_HASH), (operational,19,legacy.OPERATIONAL_HASH),
                                  (legacy,20,LEGACY_HASH)):
        for name, expected in module.EXPECTED.items():
            audit.prev.checked(target/name, expected)
        if number == 17 and (target/'app/ui/shift_clock.py').exists():
            raise RuntimeError('Helper sudah ada.')
        data = audit.prev.checked(ROOT/module.PATCH, digest)
        candidate = scratch/f'{number}.patch'
        candidate.write_bytes(data)
        base.apply_one(target,module.PATCH,candidate)
        hashes.append((module.PATCH,sha256(data).hexdigest()))
    return audit.BASE, base.git(ROOT,'rev-parse','HEAD').decode().strip(), hashes


def main():
    print('REV006 RELEASE AUDIT 001 — static only', flush=True)
    if REPORT.exists():
        print(f'{REPORT.name} sudah ada; pindah/rename dulu. Tidak ditimpa.')
        return 1
    try:
        with tempfile.TemporaryDirectory(prefix='sirasa_rev006_audit_') as tmp:
            scratch=Path(tmp); target=scratch/'source'; target.mkdir()
            baseline,head,hashes=build_snapshot(target,scratch)
            files=sorted((target/'app').rglob('*.py'))
            tests=sorted((target/'tests').rglob('*.py'))
            report=['SIRASA REV006 RELEASE AUDIT 001',f'BASELINE {baseline}',f'HEAD {head}',
                '20 patches; no DB access, application import, pytest or deployment.',
                'Hits are review candidates, not verified defects. Missing hit is not proof of compatibility.', '', 'PATCH SHA256:']
            report.extend(f'{digest} {name}' for name,digest in hashes)
            report += ['', 'APP FILE INVENTORY (SHA256):']
            report.extend(f'{p.relative_to(target).as_posix()} {sha256(p.read_bytes()).hexdigest()}' for p in files)
            report += ['', 'FOCUSED CONSUMER HITS:']
            hits=[]
            for p in files:
                hits.extend(scan(p,p.relative_to(target).as_posix()))
            for rel,no,owner,tags,line in hits:
                report.append(f'{rel}:{no} {owner} [{", ".join(tags)}] {line}')
            report += ['', 'REGRESSION TEST INVENTORY (not executed):']
            functions=0
            for p in tests:
                rel=p.relative_to(target).as_posix()
                src=p.read_text(encoding='utf-8-sig')
                tree=ast.parse(src,filename=rel)
                names=[n.name for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name.startswith('test')]
                functions+=len(names)
                if not TEST_SCOPE.search(rel+' '+' '.join(names)):
                    continue
                flags=[]
                if OLD.search(src): flags.append('OLD_CONTRACT_REVIEW')
                if TEST_RISK.search(src): flags.append('DB_OR_IO_REVIEW')
                if not flags: flags.append('REVIEW_BEFORE_EXECUTION')
                report.append(f'{rel} [{", ".join(flags)}] {len(names)} tests; SHA256={sha256(p.read_bytes()).hexdigest()}')
                report.extend('  '+n for n in names)
            counts=Counter(t for _,_,_,tags,_ in hits for t in tags)
            report += ['', f'APP FILES {len(files)}', f'TEST FILES {len(tests)}',f'TEST FUNCTIONS {functions}',f'REVIEW HITS {len(hits)}']
            report.extend(f'{tag} {n}' for tag,n in sorted(counts.items()))
            report += ['END — NOT A RELEASE PASS']
        with REPORT.open('x',encoding='utf-8',newline='\n') as out:
            out.write('\n'.join(report)+'\n')
        print(f'OK 20/20 patch; {len(files)} app files; {len(tests)} test files; {len(hits)} focused hits')
        print(f'OUTPUT {REPORT.name}\nSTATIC AUDIT COMPLETE — NOT RELEASE PASS')
        return 0
    except (OSError,ValueError,RuntimeError,KeyError,SyntaxError) as exc:
        print(f'AUDIT GAGAL: {exc}\nWorktree app aktif tidak diubah.')
        return 1

if __name__=='__main__':
    raise SystemExit(main())
