"""Test actual candidate functions with fake cursors/contexts; no app launcher or DB."""
import ast
from collections import namedtuple
from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock
import sys
import unittest


def run(source):
    root=Path(source).resolve(); sys.path.insert(0,str(root))
    from app.services import scheduling_rules as rules
    from app.services.routine_schedule_service import available_masters
    from app.services.daily_shift_identity import DailyShift, rank_open_shifts
    EOD=rules.END_OF_DAY; day=date(2026,12,7); sunday=day-timedelta(days=1)
    now=datetime(2026,12,5,8,tzinfo=rules.WIB)
    def extract(path,names,env=None):
        tree=ast.parse((root/path).read_text(encoding='utf-8'))
        nodes=[n for n in tree.body if (isinstance(n,ast.FunctionDef) and n.name in names)
               or (isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id in names for t in n.targets))]
        g=dict(date=date,datetime=datetime,time=time,timedelta=timedelta,**{k:getattr(rules,k) for k in ('ShiftWindow','SchedulingRuleError','WIB','week_bounds','validate_shift_gap','validate_normal_change','parse_shift_clock','shift_clock_sql','format_shift_clock')})
        g.update(env or {})
        exec(compile(ast.Module(body=nodes,type_ignores=[]),path,'exec'),g)
        if set(names)-g.keys():raise AssertionError(f'Missing functions {set(names)-g.keys()} in {path}')
        return g
    inputs=extract('app/repositories/scheduling_inputs_repo.py',['_rows','_shift_rows'])
    env={'_rows':inputs['_rows'],'_shift_rows':inputs['_shift_rows']}
    ui=extract('app/ui/admin_scheduling_01d2.py',['_normal_shifts','_shift_label'],dict(available_masters=available_masters))
    wr=extract('app/repositories/scheduling_wizard_repo.py',['metadata'],env)
    rr=extract('app/repositories/daily_shift_reconciliation_repo.py',['snapshot','insert_daily'],env)
    roll=extract('app/repositories/rollover_shift_guard_repo.py',['_PROTECTED','protected_dates'])
    shift_draft=namedtuple('ShiftDraft','day shift_id name start end active_ids history_ids existing_id')
    week_draft=namedtuple('WeekDraft','begin end period_id rows blockers fingerprint')
    recon=extract('app/services/daily_shift_reconciliation_service.py',['build_week','_load'],dict(DailyShift=DailyShift,rank_open_shifts=rank_open_shifts,ShiftDraft=shift_draft,WeekDraft=week_draft,ReconciliationPlan=lambda weeks:NS(weeks=weeks),require_role=lambda *a:None))
    monitor=extract('app/services/scheduling_monitor_service.py',['build_monitor','_load'],dict(WeekInputs=object,WeekMonitor=namedtuple('WeekMonitor','observed_at plan outside')))
    wizard_preview=namedtuple('WizardPreview','day shift_id selected new_patterns plan blockers metadata')
    wizard=extract('app/services/scheduling_wizard_service.py',['_prepare'],dict(WizardPreview=wizard_preview,WizardError=ValueError,AccessDenied=PermissionError,require_role=lambda *a:None,normalize=tuple,FIELDS={'LOKET':'counter_id','POLI':'clinic_id','DOKTER':'room_id'}))

    class Cursor:
        def __init__(self,names=(),rows=(),one=(42,)):
            self.description=[NS(name=n) for n in names]; self.rows=list(rows);self.one=one
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def execute(self,sql,params=()):
            self.sql=sql;self.params=params
            if sql.count('%s')!=len(params):raise AssertionError('SQL parameter mismatch')
        def fetchall(self):return self.rows
        def fetchone(self):return self.one
    class Conn:
        def __init__(self,*c):self.c=iter(c)
        def cursor(self):return next(self.c)
    master=dict(id=9,name='Malam',start_time=time(18),end_time=EOD,is_active=True)
    def data(m=master):
        return dict(assignments=[dict(id=1,work_date=day,shift_id=9,duty_type='LOKET',status='TERJADWAL')],masters=[m],periods=[],daily=[],overrides=[],sessions=[])
    def context(shift=master):
        f=NS(role='LOKET',location_id=1,needed=1)
        slot=NS(day=day,shift_id=9,duty_type='LOKET',location_id=1,needed=1,location_name='Loket 1')
        existing=(NS(window=rules.ShiftWindow(sunday,time(18),EOD)),)
        windows=((8,rules.ShiftWindow(sunday,time(18),EOD)),)
        plan=NS(slots=[NS(slot=slot,state='USULAN')])
        builder=Mock(return_value=plan); neighbor=Mock(return_value=(existing,windows))
        wizard.update(inp=NS(account_status=lambda *a:('ADMIN',True),shifts=lambda *a:[shift],locations=lambda *a:[],weekly_demands=lambda *a:[],day_overrides=lambda *a:[],active_staff=lambda *a:[],unavailability=lambda *a:[]),
            gen=NS(database_now=lambda *a:now),management=NS(_shift=lambda *a:shift),repo=NS(metadata=lambda *a:([],[])),
            build_week_inputs=lambda *a,**k:NS(slots=[slot]),read_neighbor_context=neighbor,build_schedule_preview=builder,
            _doctor_mapping=lambda *a:{},pub=NS(publication_blockers=lambda *a:()))
        return f,slot,existing,windows,builder,neighbor,plan
    class Checks(unittest.TestCase):
        def test_legacy_filter(self):
            morning=dict(master,id=8,name='Awal',start_time=time(0),end_time=time(6))
            overnight=dict(master,id=10,start_time=time(23),end_time=time(1))
            inactive=dict(master,id=11,is_active=False)
            out=ui['_normal_shifts'](dict(shifts=[master,morning,overnight,inactive]))
            self.assertEqual([x[0] for x in out],[8,9]);self.assertIn('18:00–24:00',out[1][1])
        def test_wizard_metadata(self):
            p=Cursor(('id','status'),[(7,'DRAFT')]);d=Cursor(('end_time',),[('24:00:00',)])
            a,b=wr['metadata'](Conn(p,d),day,day);self.assertEqual(b[0]['end_time'],EOD)
            self.assertIn('end_time::text AS end_time',d.sql); self.assertEqual(p.params,(day,));self.assertEqual(d.params,(day,))
        def test_wizard_neighbor_context(self):
            f,slot,existing,windows,builder,neighbor,plan=context()
            conn=object(); result,_=wizard['_prepare'](conn,NS(user_id=1),day,9,[f])
            neighbor.assert_called_once_with(conn,day,day+timedelta(days=6))
            self.assertEqual(builder.call_args.kwargs['existing'],existing);self.assertEqual(builder.call_args.kwargs['stored_windows'],windows)
            self.assertEqual(result.blockers,())
        def test_wizard_other_day_proposal_blocks(self):
            f,slot,existing,windows,builder,neighbor,plan=context()
            plan.slots.append(NS(slot=NS(day=day+timedelta(days=1),shift_id=9),state='USULAN'))
            result,_=wizard['_prepare'](object(),NS(user_id=1),day,9,[f]);self.assertTrue(result.blockers)
        def test_wizard_reject_overnight(self):
            f,*_=context(dict(master,end_time=time(1)))
            with self.assertRaises(rules.SchedulingRuleError):wizard['_prepare'](object(),NS(user_id=1),day,9,[f])
        def test_monitor_counts_only_week(self):
            w0=rules.ShiftWindow(sunday,time(18),EOD);w1=rules.ShiftWindow(day,time(1),time(6))
            neighbor=NS(window=w0,key=('outside-week',),assignment_id=1);current=NS(window=w1,key=('outside-slot',),assignment_id=2)
            windows=((8,w0),);build=Mock(return_value=NS())
            monitor['generator']=NS(build_schedule_preview=build)
            snap=NS(begin=day,end=day+timedelta(days=6),slots=[])
            result=monitor['build_monitor'](snap,now,(neighbor,current),{},stored_windows=windows)
            self.assertEqual(result.outside,(current,));self.assertEqual(build.call_args.kwargs['existing'],(neighbor,current));self.assertEqual(build.call_args.kwargs['stored_windows'],windows)
        def test_monitor_load_neighbor_context(self):
            snap=NS(begin=day,end=day+timedelta(days=6),slots=[]);w=rules.ShiftWindow(sunday,time(18),EOD)
            read=Mock(return_value=((),((8,w),)));build=Mock(return_value=NS())
            monitor.update(_load_week_snapshot=lambda *a:snap,generator=NS(read_neighbor_context=read,_doctor_mapping=lambda *a:{},build_schedule_preview=build))
            conn=object();monitor['_load'](conn,object(),day,now)
            read.assert_called_once_with(conn,snap.begin,snap.end);self.assertEqual(build.call_args.kwargs['stored_windows'],((8,w),))
        def test_reconciliation_read(self):
            cs=[Cursor(),Cursor(('end_time',),[('24:00:00',)]),Cursor(),Cursor(('end_time',),[('24:00:00',)]),Cursor(),Cursor()]
            result=rr['snapshot'](Conn(*cs),day,day+timedelta(days=6))
            self.assertEqual(result['masters'][0]['end_time'],EOD);self.assertEqual(result['daily'][0]['end_time'],EOD)
            for c in (cs[1],cs[3]):self.assertIn('end_time::text AS end_time',c.sql)
        def test_reconciliation_insert(self):
            c=Cursor();row=NS(shift_id=9,day=day,start=time(18),end=EOD)
            self.assertEqual(rr['insert_daily'](Conn(c),7,row,1),42)
            self.assertEqual(c.params,(7,9,day,'18:00:00','24:00:00',1));self.assertEqual(c.sql.count('%s::time'),2)
        def test_reconciliation_keeps_midnight(self):
            result=recon['build_week'](day,data(),now.date());self.assertEqual(result.blockers,());self.assertEqual(result.rows[0].end,EOD)
        def test_reconciliation_reject_overnight(self):
            result=recon['build_week'](day,data(dict(master,end_time=time(1))),now.date());self.assertTrue(result.blockers);self.assertEqual(result.rows,())
        def test_reconciliation_neighbor_gap(self):
            previous=rules.ShiftWindow(sunday,time(18),EOD)
            for minute,blocked in ((29,True),(30,False)):
                m=dict(master,start_time=time(0,minute),end_time=time(6));result=recon['build_week'](day,data(m),now.date(),neighbors=[previous])
                self.assertEqual(bool(result.blockers),blocked)
        def test_reconciliation_snapshot_diff_blocked(self):
            d=data();d['periods']=[dict(id=3,week_start=day,week_end=day+timedelta(days=6),status='DRAFT',published_from=None)]
            d['daily']=[dict(id=2,work_date=day,shift_id=9,period_id=3,status='TERBUKA',shift_index=None,start_time=time(18),end_time=time(23))]
            result=recon['build_week'](day,d,now.date());self.assertTrue(result.blockers);self.assertEqual(result.rows[0].existing_id,2)
        def test_rollover_does_not_extend_overnight(self):
            c=Cursor(rows=[(day,)]);self.assertEqual(roll['protected_dates'](Conn(c),[day,day]),{day});self.assertEqual(c.params,([day],[day]))
            self.assertIn('WHERE end_time <= start_time',c.sql);self.assertIn("TIME '24:00'",c.sql);self.assertNotIn("INTERVAL '1 day'",c.sql)
    return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Checks)).wasSuccessful() else 1

if __name__=='__main__':raise SystemExit(run(sys.argv[1]))
