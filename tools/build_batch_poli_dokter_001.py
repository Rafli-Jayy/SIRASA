"""Build incremental patch 26 against candidate 25, never the active app."""
from pathlib import Path
from difflib import unified_diff
from hashlib import sha256

TEMPLATES=Path(__file__).resolve().parent/'batch_poli_dokter_001'
NEW={
 'app/repositories/clinical_repo.py':'clinical_repo.py',
 'app/services/clinical_service.py':'clinical_service.py',
 'app/ui/menu_clinical.py':'menu_clinical.py',
 'tests/test_poli_dokter_001.py':'test_poli_dokter_001.py',
}
CHANGED=('app/ui/loket_workspace.py','app/ui/menu_dashboard.py','app/ui/menu_poli.py','app/services/schema_contract.py','tests/test_rev006_release_integration_001.py')
PIN_BASE={'app/ui/menu_dashboard.py':'8801d31f1cb1d6380b6658ef11ac058a70e026f67ed5bd763e1d88423e43b96b'}


def one(s,a,b,n=1):
    if s.count(a)!=n:raise ValueError('Anchor drift: '+a[:150])
    return s.replace(a,b)


def transform(path,s):
    if path=='app/ui/loket_workspace.py':
        s=one(s,'def __init__(self, user: str, *, input=None, output=None, interval=1.0, motion_enabled=None):','def __init__(self, user: str, *, input=None, output=None, interval=1.0, motion_enabled=None, role_label="Loket"):')
        s=one(s,'        self.user = user','        self.user = user\n        self.role_label = role_label')
        s=one(s,"self.location = 'LOKET'",'self.location = role_label.upper()')
        s=one(s,"self.title = 'Loket'",'self.title = self.role_label',2)
        s=one(s,"('class:title', 'Ruang Kerja Loket')","('class:title', f'Ruang Kerja {self.role_label}')")
        return one(s,"'Menyiapkan ruang kerja Loket'","f'Menyiapkan ruang kerja {self.role_label}'")
    if path=='app/ui/menu_dashboard.py':
        return one(s,'''    if session.role == "POLI":
        from .menu_poli import run_poli_dashboard
        run_poli_dashboard(session)
        return''','''    if session.role in ("POLI", "DOKTER"):
        from .menu_clinical import run_clinical_dashboard
        run_clinical_dashboard(session, show_opening=show_opening)
        return''')
    if path=='app/ui/menu_poli.py':
        marker='def run_poli_dashboard(session: UserSession) -> None:'
        if s.count(marker)!=1:raise ValueError('Old Poli entrypoint drift')
        # Keep historic helper APIs available for review, but route old public entrypoint to the same workspace.
        return s[:s.index(marker)]+'''def run_poli_dashboard(session: UserSession) -> None:
    """Compatibility entrypoint: use the same fullscreen operational workflow."""
    from .menu_clinical import run_clinical_dashboard
    run_clinical_dashboard(session)
'''
    if path=='app/services/schema_contract.py':
        s=one(s,'"ticket_capacity_reservations",','"ticket_capacity_reservations", "staff_readiness_history",')
        s=one(s,'    "require_capacity_reservation_rev006", "guard_reserved_identity_rev006",','    "require_capacity_reservation_rev006", "guard_reserved_identity_rev006",\n    "record_readiness_rev006", "capture_readiness_rev006", "guard_readiness_history_rev006",\n    "clinical_availability_rev006", "clinical_ready_since_rev006", "guard_clinical_busy_rev006", "guard_clinical_exam_rev006",')
        return one(s,'    "guard_reserved_ticket_rev006", "guard_reserved_session_rev006", "guard_reserved_visit_rev006",','    "guard_reserved_ticket_rev006", "guard_reserved_session_rev006", "guard_reserved_visit_rev006",\n    "check_readiness_history_rev006", "capture_readiness_rev006", "check_clinical_busy_rev006", "check_clinical_exam_rev006",')
    if path=='tests/test_rev006_release_integration_001.py':
        return one(s,'assert len(contract.EXPECTED_TABLES)==36','assert len(contract.EXPECTED_TABLES)==37')
    raise ValueError(path)


def build(target):
    parts=[]
    for path in CHANGED:
        raw=(target/path).read_bytes()
        if path in PIN_BASE and sha256(raw).hexdigest()!=PIN_BASE[path]:raise ValueError('Pinned baseline differs: '+path)
        a=raw.decode('utf-8');b=transform(path,a);compile(b,path,'exec')
        if a==b:raise ValueError('No diff '+path)
        parts.append(f'diff --git a/{path} b/{path}\n'+''.join(unified_diff(a.splitlines(True),b.splitlines(True),fromfile='a/'+path,tofile='b/'+path)))
    for path,name in NEW.items():
        if (target/path).exists():raise ValueError('New path already exists: '+path)
        b=(TEMPLATES/name).read_bytes().decode('utf-8');compile(b,path,'exec')
        parts.append(f'diff --git a/{path} b/{path}\nnew file mode 100644\n'+''.join(unified_diff([],b.splitlines(True),fromfile='/dev/null',tofile='b/'+path)))
    return ''.join(parts).encode('utf-8')
