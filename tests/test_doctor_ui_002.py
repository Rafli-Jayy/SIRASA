"""Doctor UI-only regression: real renderer on full checkpoint, simulated facts only."""
from datetime import timedelta
from types import SimpleNamespace
import pytest
from app.ui import doctor_workspace as ui, doctor_motion as dm
from app.services import clinical_service as s
from app.repositories import exam_record_repo as records
from test_poli_dokter_001 import DOC,POLI,NOW,duty,patient,tx


def data(rows=(), state='OPEN', metrics=None, **kw):
    return dict(duty=duty('DOKTER',**kw),state=state,patients=list(rows),speaker=None,doctors=[],doctor_metrics=metrics)


def active(**kw):
    return patient(**dict(dict(status='DILAYANI',accepted=True,examination_id=30,examiner_id=9,started_at=NOW-timedelta(seconds=504)),**kw))


def labels(page):return '\n'.join(t for _,t in page.lines)
def actions(page):return [c.value for c in page.choices]

@pytest.mark.parametrize('state,kw,expected,mutation',[
    ('OPEN',{},'Status: SIAP',None),('PREP',{},'Persiapan H-15',None),
    ('OPEN',{'attendance_id':None},'Belum check-in','checkin'),
    ('OPEN',{'availability':'BELUM_SIAP'},'Status: BELUM_SIAP','ready'),
    ('OPEN',{'availability':'ISTIRAHAT','rest_until':NOW+timedelta(seconds=60)},'Istirahat sampai',None),
    ('ENDED',{'checkout_seconds':42},'Auto check-out: 42 detik',None),
    ('ENDED',{},'Shift telah berakhir',None),
    ('BLOCKED',{},'Penugasan tidak tersedia',None),
    ('OPEN',{'checked_out_at':NOW},'Status: Check-out',None),
])
def test_status_and_stable_readonly_menu(state,kw,expected,mutation):
    page=ui.dashboard(data(state=state,**kw))
    assert expected in labels(page)
    assert actions(page)==([mutation] if mutation else [])+['history','shift','back','logout']


def test_allocation_handover_and_accept():
    row=active(status='DIPANGGIL',examination_id=None,accepted=False)
    page=ui.dashboard(data([row]))
    assert 'Dialokasikan · menunggu Poli' in labels(page)
    assert actions(page)==['history','shift','back','logout']
    assert 'Pasien Demo' not in labels(page) and '123456' not in labels(page)
    row=dict(row,status='DILAYANI');page=ui.dashboard(data([row]))
    assert 'Menunggu penerimaan' in labels(page) and ('patient',11) in actions(page)
    assert 'Terima pasien' in page.choices[0].title
    row=dict(row,accepted=True);page=ui.dashboard(data([row]))
    assert 'Persiapan pemeriksaan' in page.choices[0].title
    assert actions(ui.dashboard(data([row],state='PREP')))==['history','shift','back','logout']


def test_active_timer_progress_and_privacy():
    page=ui.dashboard(data([active()],metrics=dict(completed=8,average_seconds=720,progress=dict(resume_step=3,saved_mask=3))))
    assert 'Durasi: 00:08:24' in labels(page) and 'Tahap 03/06' in labels(page)
    assert '2/5 bagian tersimpan' in labels(page) and 'Selesai: 8' in labels(page) and 'Rata-rata: 00:12:00' in labels(page)
    # Current examination UI displays fictional identity after handover, not before.
    assert 'Pasien Demo' in labels(page) and 'ID simulasi: 123456' in labels(page)
    assert ('patient',11) in actions(page)
    assert 'Progres draft belum tersedia' in labels(ui.dashboard(data([active()])))


def test_unknown_and_conflicting_claim():
    assert 'Selesai: —' in labels(ui.dashboard(data()))
    assert 'Rata-rata: —' in labels(ui.dashboard(data(metrics=dict(completed=0,average_seconds=None))))
    assert 'Selesai: 0' in labels(ui.dashboard(data(metrics=dict(completed=0,average_seconds=None))))
    for rows in ([active(examiner_id=77)],[active(),active(queue_id=12)]):
        page=ui.dashboard(data(rows,metrics=dict(progress=dict(resume_step=3,saved_mask=3))))
        assert actions(page)==['history','shift','back','logout']
        assert 'bagian tersimpan' not in labels(page) and 'Durasi:' not in labels(page)


@pytest.mark.parametrize('kw',[{'attendance_id':None},{'checked_out_at':NOW}])
def test_no_progress_without_active_attendance(kw):
    page=ui.dashboard(data([active()],metrics=dict(progress=dict(resume_step=6,saved_mask=31)),**kw))
    assert 'bagian tersimpan' not in labels(page)


def test_duration_missing_and_review_progress():
    page=ui.dashboard(data([active(started_at=None)],metrics=dict(progress=dict(resume_step=6,saved_mask=31))))
    assert 'Durasi: —' in labels(page) and 'Tahap 06/06 · 5/5 bagian tersimpan' in labels(page)
    page=ui.dashboard(data([active(started_at=NOW+timedelta(seconds=1))]))
    assert 'Durasi: 00:00:00' in labels(page)


def test_scope_and_readonly_queries(monkeypatch):
    calls=[]
    def fake(c,sql,params):
        calls.append((sql,params));return dict(completed=2,average_seconds=600) if len(calls)==1 else dict(resume_step=2,saved_mask=1)
    monkeypatch.setattr(records,'one',fake)
    assert records.dashboard_metrics(None,duty('DOKTER'),[active()])['progress']['resume_step']==2
    assert [p for _,p in calls]==[(9,),(30,9)]
    assert all(q.strip().startswith('SELECT') for q,_ in calls)
    assert 'doctor_attendance_id=%s' in calls[0][0] and 'doctor_attendance_id=%s' in calls[1][0]
    calls.clear();assert records.dashboard_metrics(None,duty('DOKTER',attendance_id=None),[])['completed'] is None and not calls
    with pytest.raises(ValueError):records.dashboard_metrics(None,duty('POLI'),[])


def test_doctor_overview_readonly(tx,monkeypatch):
    events,state=tx;state['d']=duty('DOKTER');state['rows']=[active()]
    monkeypatch.setattr(records,'dashboard_metrics',lambda c,d,rows:dict(completed=4,progress=None))
    assert s.overview(DOC,7)['doctor_metrics']['completed']==4
    assert events==['begin','read_only','commit']


def test_motion_and_reduced_motion():
    m=SimpleNamespace(enabled=True,clock=lambda:0.,active_effect=lambda:'success')
    l=[dm.marker('allocated','Menunggu')];a=dm.frame_key(l,m);m.clock=lambda:.25
    assert dm.frame_key(l,m)!=a
    m.enabled=False;assert dm.frame_key(l,m)==() and dm.render_marker(*l[0],m)[1]=='◎  Menunggu'
    assert dm.glyph('done',m)=='✓'


def test_real_renderer():
    from app.ui import loket_workspace as ws
    if not hasattr(ws,'info_rows'):pytest.skip('Full checkpoint renderer required')
    from app.ui.animations import Motion,number_art
    from prompt_toolkit.utils import get_cwidth
    m=Motion(enabled=True,clock=lambda:0.);m.announce('success')
    p=ui.dashboard(data([active()],metrics=dict(completed=8,average_seconds=720,progress=dict(resume_step=3,saved_mask=3))))
    for width in (34,54,90):
        rows=ws.info_rows(p.lines,width,motion=m,tall=width>=68)
        text='\n'.join(''.join(t for _,t in row) for row in rows)
        assert all(get_cwidth(''.join(t for _,t in row))<=width for row in rows)
        assert '001' in text and '00:08:24' in text and 'doctor-motion:' not in text
        if width==90:assert number_art('001')[0] in text
    # Existing Loket card does not acquire Doctor motion.
    lines=ws.card_lines('NOMOR AKTIF DI LOKET INI',[('class:number','024')])
    assert dm.frame_key(lines,m)==()
