"""Static checks and isolated execution of COMPLETE functions in candidate diff.

Not a live DB or complete module import test. Candidate is intentionally not applied.
"""
from pathlib import Path
from datetime import date
import re
import subprocess
import ast
import pytest

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / 'patches/candidates/SCHEDULE_OVERNIGHT_LOKET_001.patch'
DAY = date(2026, 12, 2)
NEXT = date(2026, 12, 3)


def hunks():
    files = {}
    current = None
    for line in PATCH.read_text(encoding='utf8').splitlines():
        if line.startswith('diff --git '):
            name = line.split()[2][2:]
            files[name] = []
        elif line.startswith('@@ '):
            match = re.fullmatch(r'@@ -(\d+),(\d+) \+(\d+),(\d+) @@', line)
            assert match, line
            current = [tuple(map(int, match.groups())), []]
            files[name].append(current)
        elif line.startswith(('--- ', '+++ ')):
            continue
        else:
            assert current is not None and line[:1] in (' ', '+', '-')
            current[1].append(line)
    return files


def new_text(path):
    return '\n'.join(line[1:] for _, lines in hunks()[path] for line in lines if not line.startswith('-'))


REPO = 'app/repositories/loket_repo.py'
SERVICE = 'app/services/loket_service.py'


def complete_definition(name):
    # These definitions are wholly contained in one actual diff hunk.
    for _, lines in hunks()[REPO]:
        text = '\n'.join(line[1:] for line in lines if not line.startswith('-'))
        match = re.search(rf'^def {name}\(.*?(?=\n\n\ndef |\n\n\n_|\Z)', text, re.M | re.S)
        if match:
            source = match.group(0).rstrip() + '\n'
            node = ast.parse(source)
            assert len(node.body) == 1 and isinstance(node.body[0], ast.FunctionDef)
            assert isinstance(node.body[0].body[-1], ast.With)
            assert isinstance(node.body[0].body[-1].body[-1], ast.Return)
            return source
    raise AssertionError(name)


class Cursor:
    def __init__(self, replies=()):
        self.replies = iter(replies)
        self.calls = []
    def __enter__(self): return self
    def __exit__(self, *exc): return False
    def execute(self, query, params=()):
        assert query.count('%s') == len(params)
        self.calls.append((query, params))
    def fetchone(self): return next(self.replies)
    def fetchall(self): return next(self.replies)


class Conn:
    def __init__(self, cursor): self.cur = cursor
    def cursor(self): return self.cur


def load_func(name):
    env = {'_one': lambda cur: cur.fetchone()}
    match = re.search(r'^_DAILY_STREAK = """(.*?)"""', new_text(REPO), re.M | re.S)
    assert match
    env['_DAILY_STREAK'] = match.group(1)
    exec(compile(complete_definition(name), '<candidate-hunk>', 'exec'), env)
    return env[name]


def test_hunk_counts_and_coordinates():
    for chunks in hunks().values():
        delta = 0
        for (a, ac, b, bc), lines in chunks:
            assert b == a + delta
            assert sum(l[0] != '+' for l in lines) == ac
            assert sum(l[0] != '-' for l in lines) == bc
            delta += bc - ac


def test_diff_applies_to_hunk_scaffold(tmp_path):
    # Reconstruct ONLY original hunk lines, padding omitted regions.
    # This checks patch format/context consistency, NOT actual full checkout.
    for path, chunks in hunks().items():
        rows = []
        for (a, ac, _, _), lines in chunks:
            assert len(rows) <= a - 1
            rows.extend(['# omitted original source'] * (a - 1 - len(rows)))
            rows.extend(l[1:] for l in lines if l[0] != '+')
        f = tmp_path / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text('\n'.join(rows) + '\n', encoding='utf8')
    subprocess.run(['git', 'apply', '--check', str(PATCH)], cwd=tmp_path, check=True, capture_output=True)


@pytest.mark.parametrize('day', [DAY, NEXT])
def test_summary_passes_service_date(day):
    cur = Cursor([[('REGULER', 4), ('PRIORITAS', 1)]])
    assert load_func('queue_summary')(Conn(cur), day) == {'REGULER': 4, 'PRIORITAS': 1}
    query, params = cur.calls[0]
    assert 't.service_date=%s' in query and params == (day,)
    assert 'clock_timestamp' not in query


@pytest.mark.parametrize('all_dates,lock', [(False, False), (False, True), (True, False), (True, True)])
def test_current_entry_parameters(all_dates, lock):
    cur = Cursor([{'queue_id': 9}])
    result = load_func('current_entry')(Conn(cur), 7, DAY, all_dates=all_dates, lock=lock)
    assert result == {'queue_id': 9}
    query, params = cur.calls[0]
    assert 't.service_date<>%s AS outside_today' in query
    assert params == ((DAY, 7) if all_dates else (DAY, 7, DAY))
    assert ('AND t.service_date=%s' in query) is not all_dates
    assert ('FOR UPDATE OF qe' in query) is lock


def test_queue_control_locks_before_date_specific_history():
    cur = Cursor([(12,), (12, 2)])
    assert load_func('queue_control_for_update')(Conn(cur), DAY) == (12, 2)
    assert 'FOR UPDATE' in cur.calls[0][0]
    query, params = cur.calls[1]
    assert params == (DAY,)
    assert 't.service_date=%s' in query and 'LIMIT 2' in query
    assert "ce.call_type='AWAL'" in query
    assert 'categories[1]' in query and 'categories[2]' in query
    assert 'qc.priority_streak' not in query


def test_queue_control_missing():
    cur = Cursor([None])
    assert load_func('queue_control_for_update')(Conn(cur), DAY) is None
    assert len(cur.calls) == 1


def test_absolute_shift_and_closed_snapshot():
    text = new_text(REPO)
    assert 'sh.starts_at <= statement_timestamp()' in text
    assert 'statement_timestamp() < sh.ends_at' in text
    assert "sh.daily_status IS DISTINCT FROM 'DITUTUP'" in text
    assert "::date-1" in text


def test_registration_and_missed_use_same_date():
    text = new_text(SERVICE)
    assert "repo.current_doctor_shift(conn, clinic_id, entry['service_date'])" in text
    assert "conn, clinic_id, int(doctor_shift[0]), entry['service_date']" in text
    assert 'row["category"], duty.work_date,' in text
    assert 'result["service_date"] != duty.work_date' in text
    assert 'repo.current_entry(conn, duty.counter_id, duty.work_date, all_dates=True)' in text
