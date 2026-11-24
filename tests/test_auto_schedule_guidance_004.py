"""Mock UI guide, no PostgreSQL or file mutation.
Run from SIRASA root: python -m unittest discover -s tests -p 'test_auto_schedule_guidance_004.py' -v
"""
import importlib
import sys
import types
import unittest
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
for name in ('app','app.ui','app.services'):
    pkg = types.ModuleType(name)
    pkg.__path__ = [str(ROOT.joinpath(*name.split('.')))]
    sys.modules[name] = pkg


def stub(name, **members):
    module = types.ModuleType(name)
    vars(module).update(members)
    sys.modules[name] = module
    return module

@dataclass
class Field:
    key: str
    label: str
    default: object = ''
    options: object = None
    secret: bool = False

class Page:
    def __init__(self, title, **kwargs):
        self.title=title
        for k,v in kwargs.items(): setattr(self,k,v)

class Error(ValueError): pass

stub('app.ui.admin_workspace',Page=Page,Field=Field)
stub('app.ui.admin_schedule',BACK=('back','Kembali'),BREAD='Admin / Jadwal & Penugasan',ScheduleController=object,today_wib=lambda:date(2026,11,24))
stub('app.services.admin_service',AdminValidationError=Error)
multi=stub('app.services.auto_schedule_multi_service', MultiPlan=object, preview=lambda *a:None, generate=lambda *a:None)
mod=importlib.import_module('app.ui.admin_auto_schedule_multi')


def parent(actions):
    view=SimpleNamespace(menu=AsyncMock(side_effect=actions),form=AsyncMock())
    return SimpleNamespace(view=view, options=AsyncMock(return_value=[]),session=SimpleNamespace(role='ADMIN'),message=AsyncMock())


def plan(*,issues=(),missing=(),safe=False):
    return SimpleNamespace(demand=('Sampel',),total=3,covered=2,by_role=(('LOKET',1,1,0),('POLI',1,1,0),('DOKTER',1,0,0)),sessions=(),issues=issues,missing=missing,safe_to_save=safe,complete=False)

class GuidanceTests(unittest.IsolatedAsyncioTestCase):
    def test_role_missing_gives_staff_menu(self):
        explanation,steps=mod.MultiAutoScheduleController._advice('Tidak ada akun petugas DOKTER aktif.')
        self.assertIn('akun aktif',explanation.lower())
        self.assertIn('Manajemen Petugas',' '.join(steps))

    def test_missing_room_gives_facility_menu(self):
        _,steps=mod.MultiAutoScheduleController._advice('Poli Umum belum mempunyai ruang Dokter aktif.')
        self.assertIn('Kelola Ruang Dokter',' '.join(steps))

    def test_weekly_pattern_not_mislabeled_as_saved(self):
        _,steps=mod.MultiAutoScheduleController._advice('ada pola mingguan lama, tetapi belum menjadi penugasan harian.')
        self.assertIn('Jadwal Mingguan',' '.join(steps))
        self.assertIn('preview',' '.join(steps).lower())

    def test_cancelled_slot_not_autorecreated(self):
        _,steps=mod.MultiAutoScheduleController._advice('ada riwayat dibatalkan/diganti; perbaiki manual.')
        self.assertIn('Jangan hapus riwayat',' '.join(steps))

    async def test_guide_one_problem_per_page_next_then_edit(self):
        p=parent(['next','edit']);c=mod.MultiAutoScheduleController(p)
        ret=await c.guided_fix(plan(issues=('Shift pilihan tidak aktif / tidak tersedia.',),missing=('2026-11-25 · DOKTER: kekurangan petugas untuk slot ini.',)))
        self.assertTrue(ret)
        self.assertEqual(p.view.menu.await_count,2)
        a,b=[x.args[0] for x in p.view.menu.await_args_list]
        self.assertIn('MASALAH 1 DARI 2',a.cards[0][0]);self.assertIn('MASALAH 2 DARI 2',b.cards[0][0])
        self.assertIn('Ubah kebutuhan dan preview ulang',str(b.choices))

    async def test_preview_offers_actionable_path(self):
        p=parent(['guide']);c=mod.MultiAutoScheduleController(p)
        c.guided_fix=AsyncMock(return_value=True)
        ret=await c.preview(plan(missing=('petugas/ruang yang memenuhi aturan bentrok, istirahat, dan hari kerja',)))
        self.assertTrue(ret)
        self.assertIn('Panduan perbaikan',str(p.view.menu.await_args.args[0].choices))
        c.guided_fix.assert_awaited_once()

    async def test_preview_edit_returns_to_form(self):
        p=parent(['edit']);c=mod.MultiAutoScheduleController(p)
        self.assertTrue(await c.preview(plan(issues=('Shift pilihan tidak aktif / tidak tersedia.',))))

    async def test_form_keeps_previous_inputs_after_edit(self):
        p=parent([]); c=mod.MultiAutoScheduleController(p)
        entered=dict(begin='2026-11-24',end='2026-11-28',weekdays='1,2,3,4,5',shift_id=0)
        p.view.form.side_effect=[entered,None]
        c.preview=AsyncMock(return_value=True)
        with patch.object(multi,'preview',return_value=plan()): await c.form(detailed=False)
        self.assertEqual(p.view.form.await_count,2)
        second=p.view.form.await_args_list[1].args[1]
        self.assertEqual({f.key:f.default for f in second},entered)

    async def test_no_database_mutation_from_guide(self):
        p=parent(['back']); c=mod.MultiAutoScheduleController(p)
        with patch.object(multi,'generate') as save:
            self.assertFalse(await c.guided_fix(plan(issues=('ada penugasan lama tidak valid',))))
            save.assert_not_called()

if __name__=='__main__':unittest.main()
