"""Build candidate 28 from pinned candidate 27, never modify working app."""
from pathlib import Path
from difflib import unified_diff
T=Path(__file__).resolve().parent/'batch_hsc_001'
NEW={'app/repositories/hsc_repo.py':'hsc_repo.py','app/services/hsc_service.py':'hsc_service.py','app/ui/admin_hsc.py':'admin_hsc.py','tests/test_hsc_001.py':'test_hsc_001.py'}
PATHS=('app/services/holiday_service.py','app/services/holiday_replan_service.py','app/ui/admin_monitor.py','app/ui/admin_controller.py','app/services/schema_contract.py','tests/test_rev006_release_integration_001.py')

def one(s,a,b):
    if s.count(a)!=1:raise ValueError('HSC anchor drift: '+a[:130])
    return s.replace(a,b)

def transform(path,s):
    if path=='app/services/holiday_service.py':
        s=one(s,'def deadline(day, now, shifts, fallback_starts=()):','def deadline(day, now, shifts, fallback_starts=(), *, force=False):')
        s=one(s,"    if now>cutoff:\n        raise single.ClosureError('Batas konfirmasi libur H-1 jam telah lewat.')", "    if (now>=cutoff+HOLIDAY_LEAD if force else now>cutoff):\n        raise single.ClosureError('Batas konfirmasi libur H-1 jam telah lewat atau pembukaan sudah tiba.')")
        s=one(s,'def _prepare(conn, session, day, reason):','def _prepare(conn, session, day, reason, *, force=False):')
        s=one(s,'cutoff=deadline(day,now,shifts,starts)','cutoff=deadline(day,now,shifts,starts,force=True) if force else deadline(day,now,shifts,starts)')
        s=one(s,'holiday_deadline=cutoff) for s in opened','holiday_deadline=cutoff+HOLIDAY_LEAD if force else cutoff) for s in opened')
        s=one(s,'def _prepare_cancel(conn, session, day, reason):','def _prepare_cancel(conn, session, day, reason, *, force=False):')
        return one(s,"    if now>cutoff:\n        raise single.ClosureError('Batas pembatalan normal H-3 jam telah lewat. Perlu penanganan darurat terpisah.')", "    if (now>=cutoff+EDIT_LEAD if force else now>cutoff):\n        raise single.ClosureError('Batas pembatalan normal H-3 jam telah lewat. Perlu penanganan darurat terpisah.')")
    if path=='app/services/holiday_replan_service.py':
        s=one(s,'def build_plan(row, options, now, reason):','def build_plan(row, options, now, reason, *, force=False):')
        return one(s,'if now.astimezone(WIB).date()>day or now>cutoff:', 'if now.astimezone(WIB).date()>day or (now>=cutoff+timedelta(hours=3) if force else now>cutoff):')
    if path=='app/ui/admin_monitor.py':return one(s,"('operational','09  Monitoring Soft Closing & Auto Checkout'),('logout','Logout')]","('operational','09  Monitoring Soft Closing & Auto Checkout'),('hsc','10  HSC · Kendali Khusus'),('logout','Logout')]")
    if path=='app/ui/admin_controller.py':return one(s,'                        await show(self)\n                    elif action==\'history\':','                        await show(self)\n                    elif action==\'hsc\':\n                        from .admin_hsc import show\n                        await show(self)\n                    elif action==\'history\':')
    if path=='app/services/schema_contract.py':
        s=one(s,'"staff_readiness_history", "operational_checkout_countdowns",','"staff_readiness_history", "operational_checkout_countdowns", "hsc_action_log",')
        s=one(s,'    "guard_operational_checkout_rev006", "clear_operational_countdown_rev006", "operational_tick_rev006", "guard_operational_call_rev006",','    "guard_operational_checkout_rev006", "clear_operational_countdown_rev006", "operational_tick_rev006", "guard_operational_call_rev006",\n    "guard_hsc_action_rev006", "guard_hsc_complete_rev006", "hsc_force_rev006", "hsc_reset_blocked_rev006", "hsc_snapshot_rev006", "hsc_reset_rev006",')
        return one(s,'    "check_operational_checkout_rev006", "clear_operational_countdown_rev006", "check_operational_call_rev006",','    "check_operational_checkout_rev006", "clear_operational_countdown_rev006", "check_operational_call_rev006",\n    "check_hsc_action_rev006", "check_hsc_complete_rev006",')
    if path=='tests/test_rev006_release_integration_001.py':return one(s,'assert len(contract.EXPECTED_TABLES)==38','assert len(contract.EXPECTED_TABLES)==39')
    raise ValueError(path)

def build(target):
    result=[]
    for p in PATHS:
        a=(target/p).read_bytes().decode('utf-8');b=transform(p,a);compile(b,p,'exec')
        result.append(f'diff --git a/{p} b/{p}\n'+''.join(unified_diff(a.splitlines(True),b.splitlines(True),fromfile='a/'+p,tofile='b/'+p)))
    for p,n in NEW.items():
        if (target/p).exists():raise ValueError('Path already exists: '+p)
        b=(T/n).read_bytes().decode('utf-8');compile(b,p,'exec')
        result.append(f'diff --git a/{p} b/{p}\nnew file mode 100644\n'+''.join(unified_diff([],b.splitlines(True),fromfile='/dev/null',tofile='b/'+p)))
    return ''.join(result).encode('utf-8')
