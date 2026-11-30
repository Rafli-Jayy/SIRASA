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
    files=[
        'test_scheduling_rules_01a.py','test_operational_shift_window_004b2.py',
        'test_daily_shift_identity_01g2b.py','test_shift_change_004b1.py',
        'test_shift_time_edit_001.py','test_day_closure_001.py',
        'test_routine_allocation_003.py','test_routine_publish_004.py',
        'test_shift_append_004a.py','test_staff_replacement_01f2a.py',
        'test_staff_emergency_impact_01f3b1.py','test_loket_auto_flow_006.py',
        'test_loket_service.py','test_rev006_release_integration_001.py',
        'test_holiday_001.py','test_holiday_rev006_001.py','test_holiday_cutoff_rev006_001.py',
        'test_holiday_replan_rev006_001.py','test_loket_repo.py','test_poli_dokter_001.py',
        'test_operational_001.py','test_hsc_001.py','test_poli_ui_001.py','test_doctor_exam_001.py','test_doctor_ui_002.py','test_poli_call_002.py',
    ]
    if (target/'tests/test_hybrid_capacity_002.py').is_file() and (target/'sql/migrations/20261126_hybrid_capacity_002.sql').is_file():
        files.append('test_hybrid_capacity_002.py')
        print('Regresi tambahan: HC002',flush=True)
    menu=(target/'app/ui/menu_loket.py').read_text(encoding='utf-8')
    if 'Estimasi penuh; tiket masih dapat diterbitkan' in menu:
        files.append('test_ticket_flow_003.py')
        print('Regresi tambahan: TICKET-FLOW-003',flush=True)
    else:
        print('TICKET-FLOW-003 tidak terdeteksi pada UI; tidak diklaim telah terpasang/diuji.',flush=True)
    # No discovery of unrelated old/optional real-DB tests.
    rc=pytest.main(['-q','-ra','--tb=short','-p','no:cacheprovider','--basetemp',str(target/'pytest-temp'),*['tests/'+f for f in files]])
    if attempts:
        print('OFFLINE SAFETY GATE: blocked access attempts',len(attempts),flush=True)
        return 1
    return int(rc)

if __name__=='__main__': raise SystemExit(main())
