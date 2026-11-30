"""Isolated repository/form checks. No database or terminal UI is launched."""
import asyncio
from datetime import date, time
from pathlib import Path
from types import SimpleNamespace, ModuleType
from unittest import TestCase, TextTestRunner, defaultTestLoader
from unittest.mock import patch
import sys


def run(source):
    sys.path.insert(0,str(Path(source).resolve()))
    from app.services import scheduling_rules as r
    from app.repositories import scheduling_inputs_repo as inp, master_shift_repo as master, scheduling_management_repo as mg
    from app.ui import shift_clock as ui

    class Cursor:
        def __init__(self, rows=()):
            self.rows=rows
            self.description=[SimpleNamespace(name=k) for k in ('id','name','start_time','end_time','is_active')]
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def execute(self,sql,params=()): self.sql,self.params=sql,params
        def fetchall(self): return self.rows
        def fetchone(self): return (42,)

    def conn(cur): return SimpleNamespace(cursor=lambda:cur)
    def stub(name,**attrs):
        m=ModuleType(name);m.__dict__.update(attrs);return m
    # Use real target UI files; replace only their dependencies (no prompt_toolkit/DB).
    stubs={
        'app.ui.admin_workspace':stub('app.ui.admin_workspace',Field=lambda *a:a),
        'app.ui.admin_schedule_layout':stub('app.ui.admin_schedule_layout',schedule_page=lambda title,**kw:dict(title=title,**kw)),
        'app.services.master_shift_service':stub('app.services.master_shift_service',change=object()),
        'app.services.scheduling_management_service':stub('app.services.scheduling_management_service',create_shift=object(),snapshot=object()),
        'app.services.shift_time_edit_service':stub('app.services.shift_time_edit_service',preview=object(),save=object()),
    }
    with patch.dict(sys.modules,stubs):
        from app.ui import admin_master_shift as master_ui, admin_shift_time_edit as edit_ui

    class Checks(TestCase):
        def test_master_read_exact_end(self):
            cur=Cursor([(1,'Malam',time(18),'24:00:00',True),(2,'Pagi',time(0),'06:30:01.123456',True)])
            rows=inp.shifts(conn(cur));self.assertEqual(rows[0]['end_time'],r.END_OF_DAY)
            self.assertEqual(rows[1]['end_time'],time(6,30,1,123456));self.assertEqual(rows[1]['start_time'],time(0))
            self.assertIn('end_time::text AS end_time',cur.sql)
        def test_master_lock_same_representation(self):
            cur=Cursor([(1,'Malam',time(18),'24:00:00',True)])
            self.assertEqual(master.lock_shift(conn(cur),1),inp.shifts(conn(Cursor(cur.rows)))[0]);self.assertEqual(cur.params,(1,));self.assertIn('FOR UPDATE',cur.sql)
        def test_invalid_database_text_fails(self):
            for val in ('24:01:00',None,'24:00:01',time(0)):
                with self.subTest(val=val),self.assertRaises(r.SchedulingRuleError): inp.shifts(conn(Cursor([(1,'X',time(18),val,True)])))
        def test_create_parameterized(self):
            cur=Cursor(); self.assertEqual(mg.insert_shift(conn(cur),"A'B",time(18),r.END_OF_DAY),42)
            self.assertEqual(cur.params,("A'B",'18:00:00','24:00:00'));self.assertIn('%s::time',cur.sql);self.assertNotIn("A'B",cur.sql)
        def test_update_parameterized(self):
            cur=Cursor();master.update(conn(cur),7,'Malam',time(18),r.END_OF_DAY,True)
            self.assertEqual(cur.params,('Malam','18:00:00','24:00:00',True,7));self.assertIn('end_time=%s::time',cur.sql)
        def test_bad_start_no_sql(self):
            cur=Cursor()
            with self.assertRaises(r.SchedulingRuleError): mg.insert_shift(conn(cur),'X',r.END_OF_DAY,time(6))
            self.assertFalse(hasattr(cur,'sql'))
        def test_form_parser(self):
            self.assertEqual(ui.parse_form_clock(' 24:00 ',end=True),r.END_OF_DAY)
            self.assertEqual(ui.parse_form_clock('00:00'),time(0))
            for val in ('24:00:00','08:00:01','8:00','24:01','25:00'):
                with self.subTest(val=val),self.assertRaises(r.SchedulingRuleError): ui.parse_form_clock(val,end=True)
            with self.assertRaises(r.SchedulingRuleError): ui.parse_form_clock('24:00')
        def test_master_table(self):
            row=dict(id=1,name='Malam',start_time=time(18),end_time=r.END_OF_DAY,is_active=True)
            page=master_ui.master_page([row]);self.assertEqual(page['table_rows'][1][1]['end'],'24:00')
        def test_master_form_and_confirmation(self):
            events=[]
            async def form(title,fields): return dict(name='Malam',start='18:00',end='24:00')
            async def confirm(title,lines): events.append(lines);return True
            async def call(fn,*args,**kw): events.append((fn,args,kw))
            parent=SimpleNamespace(view=SimpleNamespace(form=form),confirm=confirm,call=call)
            self.assertIn('berhasil',asyncio.run(master_ui.MasterShiftController(parent).form(None)))
            self.assertIn('18:00–24:00 WIB',events[0]);self.assertEqual(events[1][1],('Malam',time(18),r.END_OF_DAY));self.assertTrue(events[1][2]['confirmed'])
        def test_master_form_overnight_blocked(self):
            async def form(*a): return dict(name='X',start='23:00',end='01:00')
            parent=SimpleNamespace(view=SimpleNamespace(form=form))
            with self.assertRaises(r.SchedulingRuleError): asyncio.run(master_ui.MasterShiftController(parent).form(None))
        def test_daily_form_preview_and_cancel(self):
            day=date(2026,12,1); events=[]
            old=r.ShiftWindow(day,time(18),time(23));new=r.ShiftWindow(day,time(18),r.END_OF_DAY)
            plan=SimpleNamespace(valid=True,blockers=(),impact=SimpleNamespace(old=old,new=new,assignment_ids=(1,)))
            async def form(*a): return dict(start='18:00',end='24:00')
            async def call(fn,*a,**kw): events.append((fn,a,kw)); return plan
            async def menu(page): events.append(page);return 'back'
            c=SimpleNamespace(view=SimpleNamespace(form=form,menu=menu),parent=SimpleNamespace(call=call))
            asyncio.run(edit_ui.edit(c,SimpleNamespace(day=day,daily_id=1,start=time(18),end=time(23),label='Malam'),'x'))
            self.assertEqual(len(events),2);self.assertEqual(events[0][1],(day,1,time(18),r.END_OF_DAY));self.assertIn('Baru: 18:00–24:00',events[1]['cards'][0][1])
        def test_daily_invalid_no_preview(self):
            events=[]
            async def form(*a):return dict(start='23:00',end='00:00')
            async def menu(page):events.append(page)
            c=SimpleNamespace(view=SimpleNamespace(form=form,menu=menu))
            asyncio.run(edit_ui.edit(c,SimpleNamespace(day=date(2026,12,1),daily_id=1,start=time(18),end=r.END_OF_DAY),'x'))
            self.assertEqual(events[0]['title'],'JAM BELUM DIUBAH')
    return TextTestRunner(verbosity=2).run(defaultTestLoader.loadTestsFromTestCase(Checks)).wasSuccessful()

if __name__=='__main__':
    raise SystemExit(0 if run(sys.argv[1]) else 1)
