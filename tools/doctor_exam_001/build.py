"""Deterministic patch against candidate 28, with optional exact UI-POLI-001."""
from pathlib import Path
T=Path(__file__).resolve().parent
CHANGED=('app/services/clinical_service.py','app/ui/menu_clinical.py','app/services/schema_contract.py','tests/test_rev006_release_integration_001.py','tests/test_poli_dokter_001.py','tests/test_operational_001.py')
NEW={'app/services/exam_fields.py':'exam_fields.py','app/services/exam_service.py':'exam_service.py','app/repositories/exam_record_repo.py':'exam_record_repo.py','app/ui/doctor_workspace.py':'doctor_workspace.py','tests/test_doctor_exam_001.py':'test_doctor_exam_001.py'}
FUNCTIONS=('exam_record_create_001','exam_record_guard_001','exam_record_close_guard_001','exam_record_final_guard_001')


def one(s,a,b):
    if s.count(a)!=1:raise RuntimeError('DOCTOR-EXAM anchor drift: '+a[:120])
    return s.replace(a,b)


def transform(path,s):
    if path=='app/services/clinical_service.py':
        s=one(s,'def finish_exam(session,ident,qid,cycle,*,take_rest=False):','def finish_exam(session,ident,qid,cycle,*,take_rest=False,record_version=None):')
        return one(s,'        eid=repo.finish_exam(conn,d,row)','        from .exam_service import finalize_record\n        finalize_record(conn,row[\'examination_id\'],record_version)\n        eid=repo.finish_exam(conn,d,row)')
    if path=='app/ui/menu_clinical.py':
        return one(s,'def run_clinical_dashboard(session,*,show_opening=True):', '''def run_clinical_dashboard(session,*,show_opening=True):
    if session.role=='DOKTER':
        from .doctor_workspace import DoctorController,DoctorWorkspace
        view=DoctorWorkspace(session.full_name,role_label='Dokter')
        view.run(DoctorController(session,view).run,show_opening=show_opening)
        return''')
    if path=='app/services/schema_contract.py':
        s=one(s,'"hsc_action_log",','"hsc_action_log", "examination_records",')
        extra=' '+', '.join('"'+n+'"' for n in FUNCTIONS)+','
        s=one(s,'    "guard_hsc_action_rev006",', '   '+extra+'\n    "guard_hsc_action_rev006",')
        return one(s,'    "check_hsc_action_rev006",','   '+extra+'\n    "check_hsc_action_rev006",')
    if path=='tests/test_rev006_release_integration_001.py':return one(s,'assert len(contract.EXPECTED_TABLES)==39','assert len(contract.EXPECTED_TABLES)==40')
    if path=='tests/test_poli_dokter_001.py':
        s=one(s,'    monkeypatch.setattr(s.repo,\'finish_exam\',finish)', '''    monkeypatch.setattr(s.repo,'finish_exam',finish)
    from app.services import exam_service
    monkeypatch.setattr(exam_service,'finalize_record',lambda c,eid,version:events.append(('record_final',eid,version)))''')
        s=one(s,'s.finish_exam(DOC,7,11,1)==1','s.finish_exam(DOC,7,11,1,record_version=5)==1')
        s=one(s,'s.finish_exam(DOC,7,11,1,take_rest=True)==1','s.finish_exam(DOC,7,11,1,take_rest=True,record_version=5)==1')
        s=one(s,"events[-4:]==['finish',('AVAILABLE',9,None),'DOKTER_FINISH','commit']","events[-5:]==[('record_final',30,5),'finish',('AVAILABLE',9,None),'DOKTER_FINISH','commit']")
        return one(s,"events[-6:]==['finish',('availability',9,'ISTIRAHAT'),('REST',9,None),'DOKTER_REST','DOKTER_FINISH','commit']","events[-7:]==[('record_final',30,5),'finish',('availability',9,'ISTIRAHAT'),('REST',9,None),'DOKTER_REST','DOKTER_FINISH','commit']")
    if path=='tests/test_operational_001.py':return one(s,'c.finish_exam(DOC,7,11,1)==1','c.finish_exam(DOC,7,11,1,record_version=5)==1')
    raise ValueError(path)
