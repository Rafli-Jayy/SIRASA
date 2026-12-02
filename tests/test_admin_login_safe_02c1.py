"""Login/navigation must not generate or publish schedules implicitly."""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from app.ui.admin_controller import AdminController
from app.ui.admin_scheduling_01d2 import SchedulingController
from app.ui.admin_schedule_flow_004 import ScheduleFlowController


class DummyView:
    def __init__(self, actions):
        self.actions=list(actions)
        self.received=[]
    async def menu(self,page,*,load=None):
        self.received.append(page)
        action=self.actions.pop(0)
        if page != 'DASHBOARD':
            assert action in dict(page.choices)
        return action


class DummyAdmin:
    def __init__(self,role='ADMIN',actions=('logout',)):
        self.session=SimpleNamespace(role=role)
        self.view=DummyView(actions)
        self.messages=[]
        self.dashboard_calls=0
    def dashboard(self):
        self.dashboard_calls+=1
        return 'DASHBOARD'
    async def message(self,title,content,**kwargs):
        self.messages.append((title,content,kwargs))


class SafeAdminLogin02C1Tests(unittest.TestCase):
    def test_admin_login_only_loads_dashboard(self):
        app=DummyAdmin()
        with patch.object(SchedulingController,'choose',side_effect=AssertionError('unexpected scheduling')):
            asyncio.run(AdminController.run(app))
        self.assertEqual(app.view.received,['DASHBOARD'])
        self.assertEqual(app.dashboard_calls,1)
        self.assertEqual(app.messages,[])

    def test_navigating_schedule_does_not_auto_generate(self):
        app=DummyAdmin(actions=('schedules','back','logout'))
        with patch.object(ScheduleFlowController,'choose',side_effect=AssertionError('unexpected generator')):
            asyncio.run(AdminController.run(app))
        self.assertEqual(app.dashboard_calls,2)
        self.assertEqual(app.view.received[1].title,'JADWAL & PENUGASAN')
        self.assertEqual(app.messages,[])

    def test_non_admin_rejected_before_dashboard(self):
        app=DummyAdmin(role='LOKET')
        asyncio.run(AdminController.run(app))
        self.assertEqual(app.view.received,[])
        self.assertEqual(app.dashboard_calls,0)
        self.assertEqual(app.messages[0][0],'AKSES DITOLAK')

    def test_no_auto_generator_call_inside_login(self):
        app=DummyAdmin(actions=('schedules','wizard','back','logout'))
        with patch.object(ScheduleFlowController,'choose',autospec=True) as choose:
            asyncio.run(AdminController.run(app))
        choose.assert_awaited_once()
        self.assertIn('Buat Jadwal Pelayanan',dict(app.view.received[1].choices)['wizard'])
        self.assertEqual(app.dashboard_calls,2)
        self.assertEqual(app.messages,[])


if __name__=='__main__': unittest.main()
