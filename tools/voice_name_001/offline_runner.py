"""Child-only pytest runner: use a temporary snapshot and fake DB only."""
from pathlib import Path
import os
import sys
import socket


def main():
    target=Path(sys.argv[1]).resolve()
    if target != Path.cwd().resolve() or not (target/'app').is_dir():
        raise RuntimeError('Runner hanya untuk snapshot sementara.')
    sys.dont_write_bytecode=True
    os.environ['PYTEST_DISABLE_PLUGIN_AUTOLOAD']='1'
    for key in ('PYTEST_ADDOPTS','PYTEST_PLUGINS'):
        os.environ.pop(key,None)
    # Real driver entrypoints must not be used; mocks at service level are allowed.
    try:
        import psycopg
    except ImportError:
        psycopg=None
    attempts=[]
    def deny(*a,**k):
        attempts.append('real DB or external I/O blocked')
        raise RuntimeError('OFFLINE REGRESSION: akses DB/IO eksternal ditolak')
    if psycopg is not None:
        psycopg.connect=deny
        psycopg.Connection.connect=classmethod(deny)
        psycopg.AsyncConnection.connect=classmethod(deny)
    # asyncio needs an internal socketpair on Windows (loopback implementation).
    # Permit only calls inside the standard library socketpair itself.
    pair_depth=0
    original_pair=socket.socketpair
    def local_pair(*a,**k):
        nonlocal pair_depth
        pair_depth+=1
        try:return original_pair(*a,**k)
        finally:pair_depth-=1
    socket.socketpair=local_pair
    # Block network and process launches, including a real CLI/voice worker.
    def hook(event,args):
        if event=='socket.connect' and pair_depth:
            return
        if event in ('socket.connect','socket.getaddrinfo','subprocess.Popen','os.system','os.posix_spawn','os.exec','os.startfile','os.spawn'):
            deny()
        if event=='open' and args and isinstance(args[0],(str,bytes,os.PathLike)):
            name=Path(os.fsdecode(args[0])).name.casefold()
            if name=='.env' or name.startswith('.env.'):
                deny()
    sys.addaudithook(hook)
    sys.path.insert(0,str(target))
    sys.path.insert(0,str(target/'tests'))
    import pytest
    files=['test_voice_service.py','test_voice_name_001.py']
    rc=pytest.main(['-q','-ra','--tb=short','-p','no:cacheprovider','--basetemp',str(target/'pytest-temp'),*['tests/'+f for f in files]])
    if attempts:
        print('OFFLINE SAFETY GATE: blocked access attempts',len(attempts),flush=True)
        return 1
    return int(rc)

if __name__=='__main__': raise SystemExit(main())
