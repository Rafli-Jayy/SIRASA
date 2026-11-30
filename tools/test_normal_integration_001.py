"""Pure local tests; no DB or Git repo required."""
import importlib.util
from pathlib import Path
import json
from zipfile import ZipFile
import pytest

spec=importlib.util.spec_from_file_location('normal',Path(__file__).with_name('preflight_normal_integration_001.py'))
normal=importlib.util.module_from_spec(spec);spec.loader.exec_module(normal)

def put(root,name,value):
    p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(value)

def roots(tmp):
    a,b,c=(tmp/n for n in ('base','candidate','local'))
    for p in (a,b,c):p.mkdir()
    return a,b,c

def test_new_changed_and_unchanged(tmp_path):
    a,b,c=roots(tmp_path)
    for r in a,b,c:put(r,'app/same.py',b'same\n')
    put(a,'app/edit.py',b'old\n');put(b,'app/edit.py',b'new\n');put(c,'app/edit.py',b'old\r\n')
    put(b,'tests/new.py',b'new\n')
    actual=normal.plan_source(a,b,c,lambda _:None)
    assert set(actual)=={'app/edit.py','tests/new.py'}
    assert actual['app/edit.py']['before_sha256']==normal.sha(b'old\r\n')
    assert actual['tests/new.py']['before_sha256'] is None
    assert (c/'app/edit.py').read_bytes()==b'old\r\n'

def test_already_candidate(tmp_path):
    a,b,c=roots(tmp_path)
    put(a,'app/x.py',b'old');put(b,'app/x.py',b'new\n');put(c,'app/x.py',b'new\r\n')
    assert normal.plan_source(a,b,c,lambda _:None)=={}

@pytest.mark.parametrize('kind',['changed','missing','extra','deletion'])
def test_block_conflicts(tmp_path,kind):
    a,b,c=roots(tmp_path)
    put(a,'app/x.py',b'old')
    if kind!='deletion':put(b,'app/x.py',b'new')
    if kind!='missing':put(c,'app/x.py',b'local' if kind=='changed' else b'old')
    if kind=='extra':put(c,'app/extra.py',b'local')
    with pytest.raises(RuntimeError):normal.plan_source(a,b,c,lambda _:None)

def test_stage_archive_only_delta_and_rollback(tmp_path):
    a,b,c=roots(tmp_path)
    put(a,'app/x.py',b'old');put(b,'app/x.py',b'new');put(c,'app/x.py',b'old')
    put(b,'app/.env',b'private');put(c,'.env',b'private')
    changes=normal.plan_source(a,b,c,lambda _:None)
    out=tmp_path/'stage.zip'
    normal.stage_archive(out,b,changes,['SELECT 1;']*8)
    with ZipFile(out) as z:
        assert set(z.namelist())=={'source_delta/app/x.py','MANIFEST.json','README.txt','MIGRATION_REVIEW_ROLLBACK_ONLY.txt'}
        manifest=json.loads(z.read('MANIFEST.json'))
        assert manifest['release_ready'] is False
        assert z.read('MIGRATION_REVIEW_ROLLBACK_ONLY.txt').endswith(b'ROLLBACK;\n')
    with pytest.raises(FileExistsError):normal.stage_archive(out,b,changes,['SELECT 1;']*8)

def test_gate_blocks_open_tickets_and_attendance():
    class Cursor:
        def __init__(self,row):self.row=row
        def fetchone(self):return self.row
    class Conn:
        def execute(self,q):
            if 'current_database()' in q and 'pg_stat_activity' not in q:return Cursor(('sirasa_db',))
            if 'pg_stat_activity' in q or 'pg_event_trigger' in q:return Cursor(None)
            return Cursor((1 if 'sirasa.tickets' in q or 'sirasa.attendances' in q else 0,))
    logs=[]
    with pytest.raises(RuntimeError,match='belum kosong'):normal.maintenance_gate(Conn(),logs.append)
    assert 'GATE active tickets: 1' in logs and 'GATE open attendance: 1' in logs
