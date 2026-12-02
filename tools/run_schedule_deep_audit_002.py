"""Offline regression of installed SCHEDULE-DEEP-AUDIT-002 (not the old Git snapshot)."""
from pathlib import Path
import argparse
from datetime import datetime
import os
import shutil
import subprocess
import sys
import tempfile

MODULES = '''schedule_deep_audit_002 admin_scope_schedule_001 admin_monitoring_020 routine_publish_004 routine_allocation_003 routine_policy_002b schedule_calendar_003 shift_append_004a shift_time_edit_001 shift_change_004b1 shift_closure_complete_001 day_closure_001 daily_shift_reconciliation_01g2c doctor_scheduling_01e3 scheduling_generator_01c scheduling_inputs_01b scheduling_monitor_01g1 scheduling_publication_01d1 scheduling_wizard_001 snapshot_reader_compat_001 staff_replacement_01f2a staff_replacement_01f2b staff_availability_01f1 staff_emergency_01f3a staff_emergency_impact_01f3b1 scheduling_rules_01a holiday_rev006_001 holiday_replan_rev006_001 master_shift_004b4 scheduling_management_01d2 daily_shift_identity_01g2b operational_shift_window_004b2 routine_schedule_001 holiday_cutoff_rev006_001 doctor_eligibility_01e2 checkout_guard_002 operational_001 loket_service loket_auto_flow_006 poli_call_002 poli_dokter_001 doctor_exam_001 ui_poli_complete ui_exam_complete'''.split()
GUARD = '''def pytest_configure(config):
    try:
        import psycopg
    except ImportError:
        return
    def blocked(*args, **kwargs):
        raise psycopg.OperationalError('Audit offline: koneksi PostgreSQL nyata diblokir')
    psycopg.connect = blocked
    psycopg.Connection.connect = classmethod(blocked)
    psycopg.AsyncConnection.connect = classmethod(blocked)
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default='HASIL_SCHEDULE_DEEP_002')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = Path(args.output).resolve()
    if output.exists():
        base = output
        n = 1
        while output.exists():
            output = base.with_name(f'{base.name}_{n:03d}')
            n += 1
    output.mkdir(parents=True)
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith(('DB_', 'PG', 'SIRASA_', 'PYTEST_')) and k.upper()!='PYTHONPATH'}
    env.update(SIRASA_RUN_PG_TESTS='0', PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTHONUTF8='1')
    with tempfile.TemporaryDirectory(prefix='sirasa_schedule_deep_') as tmp:
        work=Path(tmp)
        ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '.env', '.env.*', '.pytest_cache')
        for folder in ('app','tests'):
            shutil.copytree(root/folder, work/folder, ignore=ignore)
        (work/'tools').mkdir()
        for name in ('preview_scheduling_generator_01c.py','reconcile_daily_shifts_01g2c.py','preview_routine_schedule_001.py'):
            src=root/'tools'/name
            if not src.is_file():
                print(f'File GitHub tidak tersedia: {src}'); return 2
            shutil.copy2(src, work/'tools'/name)
        (work/'pytest.ini').write_text('[pytest]\nmarkers =\n    integration: membutuhkan PostgreSQL\n',encoding='utf-8')
        (work/'audit_db_guard.py').write_text(GUARD,encoding='utf-8')
        command=[sys.executable,'-m','pytest','-p','audit_db_guard','-p','pytest_asyncio.plugin','-o','asyncio_default_fixture_loop_scope=function','-q','-m','not integration','--tb=short','--disable-warnings',f'--junitxml={output / "results.xml"}',*[f'tests/test_{m}.py' for m in MODULES]]
        print(f'SCHEDULE-DEEP-AUDIT-002 | {len(MODULES)} modul | offline\nHasil: {output}',flush=True)
        with (output/'run.log').open('w',encoding='utf-8') as log:
            result=subprocess.run(command,cwd=work,env=env,stdout=log,stderr=subprocess.STDOUT)
    lines=(output/'run.log').read_text(encoding='utf-8',errors='replace').splitlines()
    print('\n'.join(lines[-12:]))
    print(f'Exit code: {result.returncode}. Detail: {output / "run.log"}')
    return result.returncode


if __name__=='__main__':
    raise SystemExit(main())
