"""Transform only verified V4 checkpoint files; no SQL DDL or business mutations."""
from pathlib import Path
T=Path(__file__).resolve().parent
PINS={
 'app/ui/doctor_workspace.py':'3bb1080233dee8d3f8084ec622cac1b0bb8b12df',
 'app/ui/loket_workspace.py':'62359ea36e2d741922476ca02793044c1eb77bc0',
 'app/services/clinical_service.py':'56b4e5e71e3c65091abd8718b87c8890fa090ef6',
 'app/repositories/exam_record_repo.py':'a5db8055f3300442a199ce9f07e8231a7c8064b9',
}
NEW={'app/ui/doctor_motion.py':'doctor_motion.py','tests/test_doctor_ui_002.py':'test_doctor_ui_002.py'}

def one(s,a,b):
    if s.count(a)!=1:raise RuntimeError('Anchor source berbeda: '+a[:120])
    return s.replace(a,b)


def transform(path,s):
    if path=='app/ui/doctor_workspace.py':
        s=one(s,'from .loket_workspace import Choice, Page, Workspace, card_lines, metric_lines','from .loket_workspace import Choice, Page, Workspace, card_lines, metric_lines\nfrom . import doctor_motion as dm')
        start=s.index('def dashboard(data,notice=\'\'):');end=s.index('\ndef review_page(',start)
        s=s[:start]+(T/'dashboard.py.txt').read_text(encoding='utf-8')+'\n'+s[end:]
        s=one(s,"            elif action=='shift':await self.shift(ident)","            elif action=='patient_status':\n                await self.live('Status Pelayanan',lambda:status_page(self.data(ident)))\n            elif action=='shift':await self.shift(ident)")
        return one(s,"line('✓ Hasil final tersimpan · pelayanan ditutup','success')","dm.marker('done','Hasil final tersimpan · pelayanan ditutup')")
    if path=='app/services/clinical_service.py':
        return one(s,"        return result\n\n\ndef check_in", "        else:\n            from ..repositories import exam_record_repo\n            result['doctor_metrics']=exam_record_repo.dashboard_metrics(conn,d,patients)\n        return result\n\n\ndef check_in")
    if path=='app/repositories/exam_record_repo.py':
        return s+'\n\n'+(T/'metrics.py.txt').read_text(encoding='utf-8')
    if path=='app/ui/loket_workspace.py':
        s=one(s,'from . import poli_motion as pm','from . import poli_motion as pm\nfrom . import doctor_motion as dm')
        s=one(s,'if style == CARD and tall and (is_ticket or is_call or is_done or text == pm.RECEIPT):','if style == CARD and tall and (is_ticket or is_call or is_done or text in (pm.RECEIPT, dm.ACTIVE, dm.DONE)):')
        s=one(s,'            has_voice = any(s.startswith(\'voice:\') for s, _ in group)', '''            if text in (dm.ACTIVE, dm.DONE):
                group = [dm.render_marker(s,v,motion) if s.startswith(dm.PREFIX) else (s,v) for s,v in group]
                if text == dm.DONE and effect == 'success':
                    border = 'class:success'
            has_voice = any(s.startswith('voice:') for s, _ in group)''')
        return one(s,"pm.frame_key(self.state.page.lines,self.motion) if self.state and self.mode == 'menu' else ())","pm.frame_key(self.state.page.lines,self.motion) if self.state and self.mode == 'menu' else (),\n                       dm.frame_key(self.state.page.lines,self.motion) if self.state and self.mode == 'menu' else ())")
    raise ValueError(path)
