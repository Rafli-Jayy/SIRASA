"""Local filesystem/stage/backup tests. No real PostgreSQL or app launch."""
import json
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile
import pytest
import deploy_normal_001 as d


def put(root,name,data):
    p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)


def fixture(tmp_path):
    local=tmp_path/'local';target=tmp_path/'target';local.mkdir();target.mkdir()
    put(local,'app/a.py',b'old\r\n');put(target,'app/a.py',b'new\n')
    put(target,'tests/b.py',b'new-test');put(local,'.env',b'unchanged')
    changes={'app/a.py':{'before_sha256':d.sha(b'old\r\n'),'after_sha256':d.sha(b'new\n')},
             'tests/b.py':{'before_sha256':None,'after_sha256':d.sha(b'new-test')}}
    return local,target,changes


def test_backup_apply_restore(tmp_path):
    local,target,changes=fixture(tmp_path);backup=tmp_path/'backup.zip'
    d.source_backup(local,changes,backup);d.apply_source(local,target,changes)
    assert (local/'app/a.py').read_bytes()==b'new\n'
    assert (local/'tests/b.py').read_bytes()==b'new-test'
    d.restore_source(local,changes,backup)
    assert (local/'app/a.py').read_bytes()==b'old\r\n' and not (local/'tests/b.py').exists()
    assert (local/'.env').read_bytes()==b'unchanged'


def test_partial_install_recovery(tmp_path):
    local,target,changes=fixture(tmp_path);backup=tmp_path/'backup.zip'
    d.source_backup(local,changes,backup);d.atomic_write(local/'app/a.py',b'new\n')
    d.restore_source(local,changes,backup);d.check_before(local,changes)


def test_no_overwrite_local_change(tmp_path):
    local,target,changes=fixture(tmp_path);backup=tmp_path/'backup.zip'
    d.source_backup(local,changes,backup);put(local,'app/a.py',b'other')
    with pytest.raises(RuntimeError):d.apply_source(local,target,changes)
    assert (local/'app/a.py').read_bytes()==b'other'


def test_no_overwrite_external_during_recovery(tmp_path):
    local,target,changes=fixture(tmp_path);backup=tmp_path/'backup.zip'
    d.source_backup(local,changes,backup);d.apply_source(local,target,changes)
    put(local,'app/a.py',b'external')
    with pytest.raises(RuntimeError):d.restore_source(local,changes,backup)
    assert (local/'tests/b.py').is_file() and (local/'app/a.py').read_bytes()==b'external'


@pytest.mark.parametrize('name',['../.env','app/../.env','app/.env','C:/app/a.py','app/../../other','sql/a.py','app\\a.py'])
def test_bad_path(tmp_path,name):
    with pytest.raises(RuntimeError):d.safe_path(tmp_path,name)


def test_backup_never_overwrite(tmp_path):
    local,target,changes=fixture(tmp_path);backup=tmp_path/'backup.zip';backup.write_bytes(b'original')
    with pytest.raises(FileExistsError):d.source_backup(local,changes,backup)
    assert backup.read_bytes()==b'original'


def stage_fixture(tmp_path,monkeypatch):
    target=tmp_path/'target';target.mkdir()
    changes={}
    for i in range(107):
        n=f'app/f{i}.py';data=f'x={i}\n'.encode();put(target,n,data)
        changes[n]={'before_sha256':None,'after_sha256':d.sha(data)}
    normal=SimpleNamespace(BASE='base',BASE28='candidate',STAGES=tuple(d.SQL_PIN))
    fragments=[f'SELECT {i};' for i in range(8)]
    pins={n:d.sha(b.encode()) for n,b in zip(normal.STAGES,fragments)}
    monkeypatch.setattr(d,'SQL_PIN',pins)
    manifest={'baseline':'base','candidate28':'candidate','database':'sirasa_db','files':changes,'sql_stages':pins,'release_ready':False}
    review='-- REVIEW ONLY. NOT FOR MANUAL COMMIT.\nBEGIN;\nSET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE;\n'+'\n'.join('-- STAGE '+n+'\n'+b for n,b in zip(normal.STAGES,fragments))+'\nROLLBACK;\n'
    return target,changes,normal,fragments,manifest,review


@pytest.mark.parametrize('corrupt',[None,'payload','manifest','extra','sql','pin'])
def test_stage_validation(tmp_path,monkeypatch,corrupt):
    target,changes,normal,fragments,manifest,review=stage_fixture(tmp_path,monkeypatch)
    path=tmp_path/'stage.zip'
    with ZipFile(path,'w') as z:
        for n in changes:z.writestr('source_delta/'+n,b'altered' if corrupt=='payload' and n=='app/f0.py' else (target/n).read_bytes())
        if corrupt=='manifest':manifest['database']='sirasa_dev_db'
        z.writestr('MANIFEST.json',json.dumps(manifest));z.writestr('README.txt','review')
        z.writestr('MIGRATION_REVIEW_ROLLBACK_ONLY.txt',review.replace('ROLLBACK;','COMMIT;') if corrupt=='sql' else review)
        if corrupt=='extra':z.writestr('../.env','bad')
    if corrupt=='pin':fragments[0]='SELECT 999;'
    if corrupt is None:d.verify_stage(path,normal,target,changes,fragments)
    else:
        with pytest.raises(RuntimeError):d.verify_stage(path,normal,target,changes,fragments)


@pytest.mark.parametrize('scenario',['success','ddl_error','source_error','commit_uncertain','post_commit_error'])
def test_deploy_order_and_recovery(tmp_path,monkeypatch,scenario):
    """Mock transaction boundaries; not a PostgreSQL test."""
    import sys
    from contextlib import contextmanager
    local,target,changes=fixture(tmp_path);original=tmp_path/'original';original.mkdir()
    folder=tmp_path/'backup';folder.mkdir();monkeypatch.setattr(d,'ROOT',local)
    events=[]; state={'db':'old','checks':0,'tx':0}
    class SQL(str):
        def format(self,*a):return SQL(str(self).format(*a))
        def join(self,seq):return SQL(str(self).join(seq))
    class Result:
        def fetchone(self):return ('snapshot',)
    class Conn:
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def execute(self,q):return Result()
        @contextmanager
        def transaction(self,**kw):
            state['tx']+=1; n=state['tx'];events.append(f'enter{n}')
            try:yield
            except BaseException:
                events.append(f'rollback{n}');raise
            else:
                if n==2:
                    if scenario=='commit_uncertain':
                        state['db']='unknown';raise OSError('uncertain')
                    state['db']='new';events.append('commit')
        def __repr__(self):return 'Fake connection'
    class ClientCursor:
        def __init__(self,conn):pass
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def execute(self,q):
            events.append('ddl')
            if scenario=='ddl_error':raise RuntimeError('DDL failed')
        def nextset(self):return False
    monkeypatch.setitem(sys.modules,'psycopg',SimpleNamespace(ClientCursor=ClientCursor,sql=SimpleNamespace(SQL=SQL,Identifier=lambda *n:'.'.join(n))))
    normal=SimpleNamespace(connect_normal=Conn,maintenance_gate=lambda *a:None,
        tables=lambda c:[f't{i}' for i in range(33)],rows_state=lambda *a:{'rows':1},catalog_state=lambda *a:'catalog',
        plan_source=lambda *a: {} if (local/'app/a.py').read_bytes()==b'new\n' else changes,STAGES=tuple(d.SQL_PIN))
    monkeypatch.setattr(d,'pg_backup',lambda *a:events.append('backup'))
    monkeypatch.setattr(d,'baseline_matches',lambda *a:state['db']=='old')
    def check(*a):
        state['checks']+=1
        if scenario=='post_commit_error' and state['checks']==2:raise RuntimeError('post-check')
    monkeypatch.setattr(d,'candidate_check',check)
    original_apply=d.apply_source
    def apply(*a):
        events.append('source')
        if scenario=='source_error':
            d.atomic_write(local/'app/a.py',b'new\n');raise OSError('partial')
        original_apply(*a)
    monkeypatch.setattr(d,'apply_source',apply)
    ok,safe=d.deploy(normal,target,original,changes,['SELECT 1']*8,SimpleNamespace(pg_bin=None),folder,events.append)
    assert events.index('backup')<events.index('ddl')
    if scenario=='success':
        assert (ok,safe)==(True,True) and events.index('source')<events.index('commit')
        assert (local/'app/a.py').read_bytes()==b'new\n'
    elif scenario in ('ddl_error','source_error'):
        assert (ok,safe)==(False,True) and (local/'app/a.py').read_bytes()==b'old\r\n'
        assert 'commit' not in events
    else:
        assert (ok,safe)==(False,False) and (local/'app/a.py').read_bytes()==b'new\n'
