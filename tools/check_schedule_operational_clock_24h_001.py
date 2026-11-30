"""Test actual candidate functions/SQL on the snapshot with fake cursors only.
No app launcher, no live DB, no external speaker.
"""
import ast
from datetime import date, datetime, time, timedelta
from pathlib import Path
import sys
from types import SimpleNamespace
from typing import Any
import unittest


def run(source):
    root=Path(source).resolve()
    sys.path.insert(0,str(root))
    from app.services import scheduling_rules as rules
    def extract(path, names, env=None):
        tree=ast.parse((root/path).read_text(encoding='utf-8'))
        selected=[]
        for node in tree.body:
            if isinstance(node,ast.FunctionDef) and node.name in names:
                selected.append(node)
            elif isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id in names for t in node.targets):
                selected.append(node)
        g={'Any':Any,'datetime':datetime,'date':date,'time':time,'timedelta':timedelta,'ShiftWindow':rules.ShiftWindow,'WIB':rules.WIB,'parse_shift_clock':rules.parse_shift_clock}
        g.update(env or {})
        exec(compile(ast.Module(body=selected,type_ignores=[]),path,'exec'),g)
        if set(names)-g.keys(): raise AssertionError(f'Missing symbols: {path}: {set(names)-g.keys()}')
        return g
    inp=extract('app/repositories/scheduling_inputs_repo.py',['_rows','_decode_shift_ends','_shift_rows'])
    decode=inp['_decode_shift_ends']
    env={'_decode_shift_ends':decode,'_rows':inp['_rows'],'_shift_rows':inp['_shift_rows']}
    lok=extract('app/repositories/loket_repo.py',['_DUTIES','_records','_one','list_duties','read_duty','lock_duty'],env)
    poli=extract('app/repositories/poli_repo.py',['_DUTIES','_rows','_one','list_duties','lock_duty'],env)
    checkout=extract('app/repositories/checkout_repo.py',['_rows','open_duties'],env)
    monitor=extract('app/repositories/admin_monitor_repo.py',['fetch','attendance','active_service_dates'],env)
    avail=extract('app/repositories/staff_availability_repo.py',['affected'],env)
    replace=extract('app/repositories/staff_replacement_repo.py',['duty'],env)
    emergency=extract('app/repositories/staff_emergency_impact_repo.py',['duties'],env)
    admin=extract('app/repositories/admin_repo.py',['_LIST_QUERIES','_fetch_records','list_records'],env)
    state=extract('app/services/admin_monitor_service.py',['shift_bounds','attendance_state','summarize_attendance'])
    class Cursor:
        def __init__(self, names=('end_time',), rows=(('24:00:00',),)):
            self.description=[SimpleNamespace(name=n) for n in names]; self.rows=list(rows)
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def execute(self,sql,params=()):
            self.sql=sql; self.params=params
            if sql.count('%s')!=len(params):raise AssertionError('Parameter count mismatch')
        def fetchall(self):return self.rows
    class Conn:
        def __init__(self,c):self.c=c
        def cursor(self):return self.c
    day=date(2026,12,7); eod=rules.END_OF_DAY
    class Checks(unittest.TestCase):
        def check_rows(self, fn, args):
            c=Cursor(); rows=fn(Conn(c),*args)
            self.assertEqual(rows[0]['end_time'],eod)
            self.assertIn('end_time::text AS end_time',c.sql)
            return c
        def test_loket_list(self):
            c=self.check_rows(lok['list_duties'],(1,));self.assertEqual(c.params,(1,));self.assertNotIn('::date-1',c.sql)
        def test_loket_lock(self):
            c=Cursor();self.assertEqual(lok['lock_duty'](Conn(c),1,2)['end_time'],eod);self.assertIn('FOR UPDATE OF da',c.sql);self.assertEqual(c.params,(1,2))
        def test_poli_list(self):
            c=self.check_rows(poli['list_duties'],(1,));self.assertNotIn('::date-1',c.sql)
        def test_poli_lock(self):
            c=Cursor();self.assertEqual(poli['lock_duty'](Conn(c),1,2)['end_time'],eod);self.assertIn('FOR UPDATE OF da',c.sql)
        def test_checkout_preserve_old(self):
            c=self.check_rows(checkout['open_duties'],(1,'LOKET'));self.assertIn('old_pending',c.sql);self.assertIn('checked_out_at IS NULL',c.sql)
        def test_admin_master(self):
            self.check_rows(admin['list_records'],('shifts',))
        def test_monitor_attendance(self):
            self.check_rows(monitor['attendance'],(day,))
        def test_monitor_current_date(self):
            c=Cursor(('work_date',),[(day,)]);self.assertEqual(monitor['active_service_dates'](Conn(c),day),(day,));self.assertEqual(c.params,(day,));self.assertNotIn('date - 1',c.sql)
        def test_staff_affected(self):
            self.check_rows(avail['affected'],(1,datetime(2026,12,7,23),datetime(2026,12,8,1)))
        def test_staff_replacement(self):
            c=Cursor();self.assertEqual(replace['duty'](Conn(c),1)['end_time'],eod);self.assertIn('end_time::text AS end_time',c.sql)
        def test_emergency_keeps_open_attendance(self):
            c=self.check_rows(emergency['duties'],(datetime(2026,12,7,23),));self.assertIn('a.checked_out_at IS NULL',c.sql);self.assertEqual(len(c.params),3)
        def test_non_clock_row_unchanged(self):
            self.assertEqual(decode([{'id':4}]),[{'id':4}])
        def test_bad_clock(self):
            with self.assertRaises(rules.SchedulingRuleError):decode([{'end_time':'24:00:01'}])
        def test_normal_clock(self):
            self.assertEqual(decode([{'end_time':'21:30:01.123456'}])[0]['end_time'],time(21,30,1,123456))
        def test_monitor_midnight(self):
            r=dict(work_date=day,start_time=time(18),end_time=eod,assignment_status='TERJADWAL',check_out=None,account_active=True,shift_active=True,location_active=True,check_in=datetime(2026,12,7,18),availability='AKTIF')
            self.assertEqual(state['attendance_state'](r,datetime(2026,12,7,23,59)),'AKTIF')
            self.assertEqual(state['attendance_state'](r,datetime(2026,12,8)),'SHIFT BERAKHIR')
            self.assertFalse(state['summarize_attendance']([r],datetime(2026,12,8))[0]['in_shift'])
        def test_monitor_reject_overnight(self):
            with self.assertRaises(rules.SchedulingRuleError):state['shift_bounds'](dict(work_date=day,start_time=time(23),end_time=time(1)),datetime(2026,12,7,23))
        def test_loket_progress_contract(self):
            text=(root/'app/ui/menu_loket.py').read_text(encoding='utf-8');self.assertIn('window = ShiftWindow(d.work_date, d.start_time, d.end_time)',text);self.assertNotIn('datetime.combine(d.work_date, d.end_time',text)
        def test_admin_dashboard_contract(self):
            text=(root/'app/ui/admin_dashboards.py').read_text(encoding='utf-8');self.assertIn('format_shift_clock(b,end=True)',text);self.assertNotIn("time.fromisoformat(str(r['end_time']))",text)
    return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Checks)).wasSuccessful() else 1

if __name__=='__main__':raise SystemExit(run(sys.argv[1]))
