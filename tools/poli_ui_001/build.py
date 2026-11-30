"""Deterministic UI-only transforms of exact candidate 28 files."""
from pathlib import Path

TEMPLATES=Path(__file__).resolve().parent
CHANGED=('app/ui/menu_clinical.py','app/ui/loket_workspace.py','app/services/clinical_service.py')
NEW={'app/ui/poli_motion.py':'poli_motion.py','app/ui/poli_workspace.py':'poli_workspace.py','tests/test_poli_ui_001.py':'test_poli_ui_001.py'}


def one(s,a,b):
    if s.count(a)!=1:raise RuntimeError('UI-POLI anchor drift: '+a[:150])
    return s.replace(a,b)


def transform(path,s):
    if path=='app/ui/menu_clinical.py':
        return one(s,'    view.run(Controller(session,view).run,show_opening=show_opening)', '''    controller=Controller(session,view)
    if session.role=='POLI':
        from .poli_workspace import PoliController
        controller=PoliController(session,view)
    view.run(controller.run,show_opening=show_opening)''')
    if path=='app/services/clinical_service.py':
        return one(s,'        return dict(duty=d,patients=patients,doctors=doctors,speaker=speaker,state=window_state(d))', '''        result=dict(duty=d,patients=patients,doctors=doctors,speaker=speaker,state=window_state(d))
        if session.role=='POLI':
            result['recent_categories']=repo.recent_categories(conn,d)
        return result''')
    if path!='app/ui/loket_workspace.py':raise ValueError(path)
    s=one(s,'from .ui_theme import STYLE, ActionButton','''from .ui_theme import STYLE, ActionButton
from . import poli_motion as pm''')
    s=one(s,'({"NOMOR AKTIF DI LOKET INI"} if pair else set())','({"NOMOR AKTIF DI LOKET INI", pm.ACTIVE} if pair else set())')
    s=one(s,"if effect == 'call' and text == 'NOMOR AKTIF DI LOKET INI':","if effect == 'call' and text in ('NOMOR AKTIF DI LOKET INI', pm.ACTIVE):")
    s=one(s,"elif effect == 'success' and text in ('PASIEN TERDAFTAR', 'TIKET TERBIT DI LOKET INI', 'INFORMASI PENUGASAN'):","elif effect == 'success' and text in ('PASIEN TERDAFTAR', 'TIKET TERBIT DI LOKET INI', 'INFORMASI PENUGASAN', pm.RECEIPT):")
    s=one(s,"is_call = text == 'NOMOR AKTIF DI LOKET INI'","is_call = text in ('NOMOR AKTIF DI LOKET INI', pm.ACTIVE)")
    s=one(s,"if style == CARD and tall and (is_ticket or is_call or is_done):","if style == CARD and tall and (is_ticket or is_call or is_done or text == pm.RECEIPT):")
    s=one(s,"            has_voice = any(s.startswith('voice:') for s, _ in group)","""            if text in (pm.ACTIVE, pm.RECEIPT, pm.ABSENCE):
                group = [pm.render_marker(s,v,motion) if s.startswith(pm.PREFIX) else (s,v) for s,v in group]
            has_voice = any(s.startswith('voice:') for s, _ in group)""")
    s=one(s,"                        mark = WAVES[int(motion.clock()/FRAME_SECONDS)%len(WAVES)] if motion and motion.enabled else '───────'", """                        mark = (pm.glyph('voice',motion) if text == pm.ACTIVE else
                                WAVES[int(motion.clock()/FRAME_SECONDS)%len(WAVES)] if motion and motion.enabled else '───────')""")
    s=one(s,"return (tuple(groups.get('NOMOR AKTIF DI LOKET INI', [])), tuple(groups.get('ANTREAN SELANJUTNYA', [])))","return (tuple(groups.get('NOMOR AKTIF DI LOKET INI', groups.get(pm.ACTIVE, []))), tuple(groups.get('ANTREAN SELANJUTNYA', [])))")
    s=one(s,"self.motion.spinner() if self.processing else '', voice_frame)","self.motion.spinner() if self.processing else '', voice_frame,\n                       pm.frame_key(self.state.page.lines,self.motion) if self.state and self.mode == 'menu' else ())")
    return s
