"""Pure UI, controller and actual renderer regression; no live DB."""
import asyncio
from datetime import timedelta
from types import SimpleNamespace
import pytest
from app.ui import poli_workspace as ui, poli_motion as pm, loket_workspace as ws
from app.services import clinical_service as s
from test_poli_dokter_001 import duty, doctor, patient, NOW, POLI, tx


def data(rows=None, docs=None, recent=(), **kw):
    return dict(duty=duty(**kw),patients=rows or [],doctors=[doctor()] if docs is None else docs,
                recent_categories=recent,state='OPEN',speaker=None)


def called(**kw):
    return patient(**dict(dict(status='DIPANGGIL',call_cycles=1,called_at=NOW,call_id=22,visit_status='DIPANGGIL_POLI'),**kw))


def labels(page):return ' '.join(t for _,t in page.lines)
def choices(page):return [c.value for c in page.choices]


def test_preview_real_priority_and_fifo():
    rows=[patient(queue_id=1,daily_number=1),patient(queue_id=2,daily_number=2,category='PRIORITAS'),patient(queue_id=3,daily_number=3,category='PRIORITAS')]
    snapshot=data(rows,recent=('PRIORITAS','PRIORITAS'))
    assert [r['queue_id'] for r in ui.upcoming(snapshot)]==[1,2,3]
    assert snapshot['patients']==rows and snapshot['recent_categories']==('PRIORITAS','PRIORITAS')


def test_suspended_preview_requires_reactivation():
    p=patient(status='DITANGGUHKAN',call_cycles=2,called_at=NOW)
    assert ui.upcoming(data([p],now=NOW+timedelta(seconds=299)))==[]
    assert ui.upcoming(data([p],now=NOW+timedelta(minutes=5)))==[]
    assert ui.upcoming(data([dict(p,status="MENUNGGU")]))==[dict(p,status="MENUNGGU")]
    assert ui.upcoming(data([dict(p,call_cycles=3)],now=NOW+timedelta(minutes=5)))==[]


@pytest.mark.parametrize('status,docs,rows,expected',[
    ('OPEN',[],[patient()],'Menunggu dokter siap'),
    ('OPEN',[doctor()],[],'Tidak ada pasien siap dipanggil'),
    ('PREP',[doctor()],[patient()],'Penugasan belum aktif'),
    ('OPEN',[doctor()],[patient()],'Siap memanggil')])
def test_call_state(status,docs,rows,expected):
    snapshot=data(rows,docs);snapshot['state']=status
    page=ui.patient_page(snapshot)
    assert expected in labels(page)
    assert ('next' in choices(page))==(expected=='Siap memanggil')


def test_missing_priority_history_is_not_invented():
    snapshot=data([patient()]);del snapshot['recent_categories']
    assert 'Urutan belum dapat dipastikan' in labels(ui.dashboard(snapshot))
    assert 'next' not in choices(ui.patient_page(snapshot))


def test_no_identity_before_verification():
    row=called();snapshot=data([row]);page=ui.detail_page(snapshot,11,motion='call')
    assert choices(page)==['arrive','absent','back'] and page.motion=='call'
    assert row['simulated_nik'] not in labels(page) and row['full_name'] not in labels(page)
    assert row['simulated_nik'] in labels(ui.verification(row))
    assert row['full_name'] in labels(ui.verification(row))
    assert choices(ui.verification(row))==['yes','back']


def test_voice_style_and_manual_option(monkeypatch):
    row=called(voice={'state':'MENUNGGU'})
    monkeypatch.setattr(ui,'call_label',lambda v:('warning','Menunggu giliran suara'))
    page=ui.detail_page(data([row]),11)
    assert ('voice:warning','Menunggu giliran suara') in page.lines
    assert 'manual_miss' in choices(ui.absence_page(row))


def test_multiple_active_shared_pool():
    snapshot=data([called(),called(queue_id=12,daily_number=2)])
    page=ui.patient_page(snapshot)
    assert ('patient',11) in choices(page) and ('patient',12) in choices(page)
    assert '2 panggilan aktif di Poli ini' in labels(page)


def test_receipts_without_time_based_recall():
    row=called()
    assert 'Ditangguhkan' in labels(ui.receipt(row,absent='Ditangguhkan',motion='absent'))
    assert 'Recall paling awal' not in labels(ui.receipt(row,absent='Ditangguhkan'))
    assert 'Recall paling awal' not in labels(ui.receipt(dict(row,call_cycles=3),absent='Tidak hadir final'))
    assert 'next' in choices(ui.receipt(row,data=data([patient()])))
    assert 'next' not in choices(ui.receipt(row,data=data([patient()],[])))


def test_monitor_paging_and_no_false_ready():
    docs=[doctor(attendance_id=i,room_name=f'Ruang {i}',claimed=True) for i in range(1,6)]
    snapshot=data([patient(queue_id=i) for i in range(1,7)],docs)
    assert 'Siap: 0' in labels(ui.monitor_page(snapshot))
    assert choices(ui.monitor_page(snapshot))==['next','back']
    assert choices(ui.monitor_page(snapshot,9))==['prev','back']
    assert 'Halaman 2/2' in labels(ui.queue_page(snapshot,9))


def test_no_motion_fallback_and_frame_changes():
    m=SimpleNamespace(enabled=False)
    assert pm.glyph('waiting',m)=='◎' and pm.glyph('success',m)=='✓'
    assert pm.frame_key([pm.marker('waiting','Menunggu')],m)==()
    m=SimpleNamespace(enabled=True,clock=lambda:0,active_effect=lambda:'call')
    assert pm.glyph('waiting',m)==pm.FRAMES['call'][0]
    m.clock=lambda:.2
    assert pm.glyph('waiting',m)==pm.FRAMES['call'][1]
    m.active_effect=lambda:''
    assert pm.glyph('success',m)=='✓'
    assert pm.frame_key([('class:number','Loket')],m)==()


def test_overview_actual_recent_is_read_only(tx,monkeypatch):
    events,state=tx
    monkeypatch.setattr(s.repo,'recent_categories',lambda *_:['PRIORITAS','PRIORITAS'])
    snapshot=s.overview(POLI,7)
    assert snapshot['recent_categories']==['PRIORITAS','PRIORITAS']
    assert events==['begin','read_only','commit']


class FakeView:
    def __init__(self,answers):self.answers=iter(answers);self.pages=[]
    async def menu(self,page,load=None):
        self.pages.append(page)
        if load:load();load()  # refresh must be read-only, not replay action
        answer=next(self.answers)
        assert answer in choices(page), (answer,choices(page))
        return answer,page.data


def test_direct_call_arrive_verify_once(monkeypatch):
    row=called();snapshot=data([row]);actions=[]
    v=FakeView(['arrive','yes','back'])
    c=ui.PoliController(POLI,v);c.data=lambda ident:snapshot
    async def action(fn,*a,**kw):actions.append((fn,a,kw));return True,1
    c.action=action
    asyncio.run(c.detail(7,11,called=True))
    assert len(actions)==1 and actions[0][0] is s.confirm_arrival
    assert actions[0][1]==(7,11,1,('123456','Pasien Demo'))
    assert v.pages[0].motion=='call' and v.pages[-1].motion=='success'


def test_absent_once_and_no_new_call(monkeypatch):
    row=called();snapshot=data([row]);actions=[]
    v=FakeView(['absent','miss','yes','back']);c=ui.PoliController(POLI,v);c.data=lambda ident:snapshot
    async def action(fn,*a,**kw):actions.append((fn,a,kw));return True,'Ditangguhkan'
    c.action=action
    asyncio.run(c.detail(7,11))
    assert len(actions)==1 and actions[0][0] is s.mark_absent
    assert actions[0][1]==(7,11,1,22) and actions[0][2]=={'manual':False}
    assert v.pages[-1].motion=='absent'


def test_cancel_verification_never_mutates():
    v=FakeView(['arrive','back','back']);c=ui.PoliController(POLI,v);c.data=lambda ident:data([called()])
    async def forbidden(*a,**k):raise AssertionError('must not write')
    c.action=forbidden
    asyncio.run(c.detail(7,11))


def test_render_real_workspace():
    # Local developer harness has a minimal Workspace stub; installer requires the real renderer.
    if not hasattr(ws,'info_rows'):
        pytest.skip('renderer unavailable in local stub harness')
    from prompt_toolkit.utils import get_cwidth
    snapshot=data([called(),patient(queue_id=23,daily_number=23)])
    m=ws.Motion(enabled=False)
    for width in (36,60,82):
        for page in (ui.dashboard(snapshot),ui.detail_page(snapshot,11),ui.verification(called()),ui.receipt(called(),motion='success')):
            rows=ws.info_rows(page.lines,width,motion=m,tall=width>=68)
            text='\n'.join(''.join(v for _,v in r) for r in rows)
            assert all(not style.startswith(pm.PREFIX) for r in rows for style,_ in r)
            assert all(get_cwidth(''.join(v for _,v in r))<=width for r in rows)
            assert '001' in text
    assert ws.dashboard_signature(ui.dashboard(snapshot))[0]
