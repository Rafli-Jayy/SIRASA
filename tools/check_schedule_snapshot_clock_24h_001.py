"""Repository and routine-clock regression with fake cursors; never connects to DB."""
from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace, ModuleType
from unittest import TestCase, TextTestRunner, defaultTestLoader
from unittest.mock import patch
import sys


def run(source):
    sys.path.insert(0, str(Path(source).resolve()))
    from app.services import scheduling_rules as rules, routine_schedule_service as routine
    from app.repositories import routine_policy_repo as policy, routine_publish_repo as publish
    from app.repositories import shift_append_repo as append, schedule_calendar_repo as calendar
    from app.repositories import scheduling_generator_repo as generator
    # Isolate just the lock dependency: these tests do not perform transactions.
    stub = ModuleType('app.repositories.shift_closure_repo')
    stub.lock = lambda *a: None
    with patch.dict(sys.modules, {'app.repositories.shift_closure_repo': stub}):
        from app.repositories import shift_time_edit_repo as edit
        from app.services import snapshot_reader_compat as compat

    class Cursor:
        def __init__(self, names=(), rows=(), one=(42,)):
            self.description = [SimpleNamespace(name=n) for n in names]
            self.rows, self.one = list(rows), one
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def execute(self, sql, params=()): self.sql, self.params = sql, params
        def fetchall(self): return self.rows
        def fetchone(self): return self.one

    class Connection:
        def __init__(self, *cursors): self.cursors = iter(cursors)
        def cursor(self): return next(self.cursors)

    day = date(2026, 12, 7)
    EOD = rules.END_OF_DAY
    row = routine.RoutineShift(1, 9, 'Malam', time(18), EOD)
    master = dict(id=9, name='Malam', start_time=time(18), end_time=EOD, is_active=True)

    class Checks(TestCase):
        def test_policy_read(self):
            c = Cursor(('weekday','shift_id','name','start_time','end_time'), [(1,9,'Malam',time(18),'24:00:00'),(2,10,'Pagi',time(0),'06:00:01.123456')])
            out = policy.selections(Connection(c), 4)
            self.assertEqual(out[0]['end_time'], EOD)
            self.assertEqual(out[1]['end_time'], time(6,0,1,123456))
            self.assertIn('r.end_time::text AS end_time', c.sql)
            self.assertEqual(c.params, (4,))
        def test_policy_write(self):
            c=Cursor(); policy.insert_selection(Connection(c), 4, row)
            self.assertEqual(c.params,(4,1,9,'18:00:00','24:00:00'))
            self.assertEqual(c.sql.count('%s::time'), 2)
        def test_publish_preserves_date(self):
            c=Cursor(); self.assertEqual(publish.insert_daily(Connection(c), 3, day, row, 7),42)
            self.assertEqual(c.params,(3,day,9,'18:00:00','24:00:00',7))
            self.assertEqual(c.sql.count('%s::time'), 2)
        def test_append_preserves_index(self):
            c=Cursor(); self.assertEqual(append.insert_daily(Connection(c), 3, day, row, 5, 7),42)
            self.assertEqual(c.params,(3,day,9,'18:00:00','24:00:00',5,7))
            self.assertEqual(c.sql.count('%s::time'), 2)
        def test_calendar_both_readers(self):
            keys=('id','work_date','start_time','end_time')
            a=Cursor(keys, [(1,day,time(18),'24:00:00')]); b=Cursor(keys, [(2,day,time(18),'24:00:00')])
            daily, assignments = calendar.read(Connection(a,b), day, day+timedelta(days=6))
            self.assertEqual(daily[0]['end_time'], EOD); self.assertEqual(assignments[0]['end_time'], EOD)
            self.assertIn('d.end_time::text AS end_time',a.sql)
            self.assertIn('s.end_time::text AS end_time',b.sql)
            self.assertIn('effective_shift_window_004b3',b.sql)
            self.assertEqual(a.params,b.params)
        def test_generator_existing(self):
            c=Cursor(('work_date','shift_id','start_time','end_time'), [(day,9,time(18),'24:00:00')])
            result=generator.existing_assignments(Connection(c),day,day)
            self.assertEqual(result[0]['end_time'], EOD)
            self.assertIn('sh.end_time::text AS end_time',c.sql)
            self.assertIn('effective_shift_window_004b3',c.sql)
            self.assertEqual(c.params,(day,day))
        def test_generator_empty_staff_stored_window(self):
            c=Cursor(('work_date','shift_id','start_time','end_time'), [(day,9,time(18),'24:00:00')])
            result=generator.stored_windows(Connection(c),day,day)
            self.assertEqual(rules.ShiftWindow(day,result[0]['start_time'],result[0]['end_time']).ends_at,datetime(2026,12,8,tzinfo=rules.WIB))
            self.assertIn('end_time::text AS end_time',c.sql)
            self.assertEqual(c.params,(day,day))
        def test_bad_db_text_fails(self):
            c=Cursor(('end_time',), [('24:00:01',)])
            with self.assertRaises(rules.SchedulingRuleError): generator.stored_windows(Connection(c),day,day)
        def test_edit_exact_old_new(self):
            c=Cursor(); impact=SimpleNamespace(new=rules.ShiftWindow(day,time(18),EOD), old=rules.ShiftWindow(day,time(18),time(23)), daily_id=1, day=day, shift_id=9, index=2)
            edit.update_time(Connection(c),impact)
            self.assertEqual(c.params,('18:00:00','24:00:00',1,day,9,'18:00:00','23:00:00',2))
            self.assertEqual(c.sql.count('%s::time'),4)
            self.assertIn('shift_index IS NOT DISTINCT FROM %s',c.sql)
            c=Cursor(one=None)
            with self.assertRaises(ValueError): edit.update_time(Connection(c),impact)
        def test_snapshot_exact_midnight(self):
            target=SimpleNamespace(daily_id=1,day=day,shift_id=9,start=time(18),end=EOD,status='TERBUKA')
            with patch.object(edit,'source_ready',return_value=True),patch.object(edit,'database_ready',return_value=True):
                c=Cursor(rows=[(1,time(18),'24:00:00','TERBUKA',True)])
                self.assertTrue(compat.verified_snapshot(Connection(c),target,master))
                self.assertIn('end_time::text AS end_time',c.sql)
                self.assertEqual(c.params,(day,9))
                for rows in ([], [(1,time(18),'00:00:00','TERBUKA',True)], [(1,time(18),'24:00:00','DITUTUP',True)], [(2,time(18),'24:00:00','TERBUKA',True)]):
                    self.assertFalse(compat.verified_snapshot(Connection(Cursor(rows=rows)),target,master))
        def test_snapshot_gate_still_required(self):
            target=SimpleNamespace(daily_id=1,day=day,shift_id=9,start=time(18),end=EOD,status='TERBUKA')
            with patch.object(edit,'source_ready',return_value=False):
                self.assertFalse(compat.verified_snapshot(Connection(),target,master))
            with patch.object(edit,'source_ready',return_value=True),patch.object(edit,'database_ready',return_value=False):
                self.assertFalse(compat.verified_snapshot(Connection(),target,master))
        def test_routine_mixed_sort(self):
            other=dict(master,id=8,name='Sore',end_time=time(23))
            self.assertEqual([m['id'] for m in routine.available_masters([master,other])],[8,9])
            out=routine.preview_calendar(day,[row,routine.RoutineShift(1,8,'Sore',time(18),time(23))],now=datetime(2026,12,6,8,tzinfo=rules.WIB))
            self.assertEqual([x.shift.shift_id for x in out],[8,9])
            with self.assertRaises(rules.SchedulingRuleError): routine.build_routine({1:[8,9]},[master,other])
        def test_routine_week_boundary(self):
            morning=dict(id=2,name='Pagi',start_time=time(0,30),end_time=time(6),is_active=True)
            self.assertEqual(len(routine.build_routine({7:[9],1:[2]},[master,morning])),2)
            with self.assertRaises(rules.SchedulingRuleError): routine.build_routine({7:[9],1:[2]},[master,dict(morning,start_time=time(0,29))])
        def test_routine_reject_overnight(self):
            wrong=dict(master,end_time=time(1))
            self.assertEqual(routine.available_masters([wrong]),())
            with self.assertRaises(rules.SchedulingRuleError): routine.build_routine({1:[9]},[wrong])
    return TextTestRunner(verbosity=2).run(defaultTestLoader.loadTestsFromTestCase(Checks)).wasSuccessful()

if __name__=='__main__':
    raise SystemExit(0 if run(sys.argv[1]) else 1)
