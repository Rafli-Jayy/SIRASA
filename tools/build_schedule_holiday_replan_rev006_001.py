"""Candidate 24 builder: exact anchor changes to verified candidate 23, plus new modules."""
from difflib import unified_diff


def one(s,a,b):
    if s.count(a)!=1:raise ValueError('Anchor drift: '+a[:120])
    return s.replace(a,b)


UI='''    async def replan_holiday(self,day):
        from ..services import holiday_replan_service as replan
        value=await self.view.form('SUSUN ULANG HARI LIBUR',[Field('reason','Alasan pembatalan','')])
        if value is None:return False
        try:
            plan=await self.parent.call(replan.preview,day,value['reason'])
            action=await self.view.menu(Page('KONFIRMASI ATOMIC REPLAN',cards=[('RENCANA PEMBUKAAN',plan.lines())],choices=[('confirm','Simpan dan batalkan libur'),BACK],breadcrumb=CAL_BREAD))
            if action!='confirm':return False
            await self.parent.call(replan.save,plan,confirmed=True)
        except ValueError as exc:
            await self.view.menu(Page('HARI TETAP LIBUR',notice=str(exc),choices=[BACK],breadcrumb=CAL_BREAD));return False
        return True

'''


def transform(path,s):
    if path.endswith('/schema_contract.py'):
        s=one(s,'    "operational_holidays",','    "operational_holidays", "operational_holiday_replan_details",')
        s=one(s,'    "guard_holiday_completion_rev006",','    "guard_holiday_completion_rev006",\n    "guard_holiday_detail_rev006", "capture_holiday_detail_rev006",\n    "holiday_replan_candidates_rev006", "validate_holiday_replan_rev006",\n    "guard_holiday_replan_completion_rev006",')
        return one(s,'    "check_holiday_completion_rev006",','    "check_holiday_completion_rev006",\n    "check_holiday_detail_rev006", "capture_holiday_detail_rev006",\n    "check_holiday_replan_completion_rev006",')
    if path.endswith('/test_rev006_release_integration_001.py'):
        return one(s,'assert len(contract.EXPECTED_TABLES)==34','assert len(contract.EXPECTED_TABLES)==35')
    if path.endswith('/admin_schedule_flow_004.py'):
        s=one(s,"                if holiday:choices.append(('cancel_holiday','Batalkan hari libur'))", "                if holiday:\n                    choices.append(('replan_holiday','Susun ulang & batalkan libur') if shifts else ('cancel_holiday','Batalkan hari libur'))")
        s=one(s,"            elif action=='cancel_holiday':\n                if await self.cancel_holiday(day):saved=None", "            elif action=='replan_holiday':\n                if await self.replan_holiday(day):saved=None\n            elif action=='cancel_holiday':\n                if await self.cancel_holiday(day):saved=None")
        return one(s,'    async def close_day(self,day):',UI+'    async def close_day(self,day):')
    raise ValueError(path)


def build(target,repo_src,service_src,test_src):
    result=[]
    for path in ('app/services/schema_contract.py','tests/test_rev006_release_integration_001.py','app/ui/admin_schedule_flow_004.py'):
        a=(target/path).read_bytes().decode('utf-8');b=transform(path,a)
        compile(b,path,'exec')
        result.append(f'diff --git a/{path} b/{path}\n'+''.join(unified_diff(a.splitlines(True),b.splitlines(True),fromfile='a/'+path,tofile='b/'+path)))
    for path,src in (('app/repositories/holiday_replan_repo.py',repo_src),('app/services/holiday_replan_service.py',service_src),('tests/test_holiday_replan_rev006_001.py',test_src)):
        if (target/path).exists():raise ValueError('File baru sudah ada: '+path)
        compile(src,path,'exec')
        result.append(f'diff --git a/{path} b/{path}\nnew file mode 100644\n'+''.join(unified_diff([],src.splitlines(True),fromfile='/dev/null',tofile='b/'+path)))
    return ''.join(result).encode('utf-8')
