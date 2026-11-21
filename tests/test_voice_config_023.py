"""DEV-023: filesystem sementara, WAV nyata, worker/repository tiruan. Tidak ada audio/DB nyata."""
from dataclasses import replace
from unittest.mock import Mock, MagicMock
import json
from pathlib import Path
import struct
import wave
import pytest
from app.services import voice_config_service as svc, voice_runtime_service as runtime
from app.services.admin_service import AdminValidationError
from app.utils.permissions import AccessDenied
from app.utils.tts_engine import PiperVoiceEngine, VoiceEngineError, scale_pcm16
from app.session import UserSession
from app.ui.admin_preview import PreviewService
from app.ui.admin_voice import dashboard
from app.ui.admin_workspace import AdminWorkspace
from test_tts_persistent import files_for_test, fake_process_factory
from test_loket_workspace_009 import ScreenOutput
from prompt_toolkit.input import create_pipe_input

ADMIN=UserSession(1,'admin','Admin','ADMIN')
MODEL='id_ID-news_tts-medium.onnx'

@pytest.mark.parametrize('p',[('../foo.onnx',1,100),('x/y.onnx',1,100),('model.exe',1,100),(MODEL,'nan',100),(MODEL,0,100),(MODEL,1,101),(MODEL,1,1.5),(MODEL,True,100)])
def test_invalid_profile(p):
    with pytest.raises(AdminValidationError): svc.profile(*p)


def test_role_rejected_before_connection(monkeypatch):
    monkeypatch.setattr(svc,'open_connection',Mock(side_effect=AssertionError('DB tidak boleh diakses')))
    user=UserSession(1,'loket','Loket','LOKET')
    for method,args in [(svc.snapshot,()),(svc.save,(MODEL,1,100,1)),(svc.request_test,(MODEL,1,100))]:
        with pytest.raises(AccessDenied): method(user,*args)


def test_discover_only_local_indonesian_single_speaker(tmp_path):
    base=files_for_test(tmp_path); root=base.model.parent
    meta={'espeak':{'voice':'id'},'num_speakers':1,'audio':{'sample_rate':22050,'quality':'medium'}}
    base.model.with_name(base.model.name+'.json').write_text(json.dumps(meta))
    for name,m in [('multi.onnx',dict(meta,num_speakers=2)),('english.onnx',dict(meta,espeak={'voice':'en'})),('broken.onnx',None)]:
        (root/name).write_bytes(b'fake')
        if m: (root/(name+'.json')).write_text(json.dumps(m))
    assert [m['name'] for m in runtime.discover(base)]==[MODEL]
    assert runtime.config_for(base,(MODEL,1.25,65),runtime.discover(base)).volume==65
    with pytest.raises(VoiceEngineError):runtime.config_for(base,('english.onnx',1,100),runtime.discover(base))


@pytest.mark.parametrize('volume',[0,50,100])
def test_pcm_volume(tmp_path,volume):
    original=tmp_path/'original.wav'; dest=tmp_path/'scaled.wav'
    samples=[-32768,-10000,0,10001,32767]
    with wave.open(str(original),'wb') as w:
        w.setparams((1,2,22050,0,'NONE','not compressed')); w.writeframes(struct.pack('<5h',*samples))
    before=original.read_bytes(); scale_pcm16(original,dest,volume)
    with wave.open(str(dest),'rb') as w:
        assert struct.unpack('<5h',w.readframes(5))==tuple(int(x*volume/100) for x in samples)
    assert original.read_bytes()==before


def test_stale_heartbeat_not_ready():
    assert not svc.freshness(dict(age=46,voice_runtime={'phase':'READY'}))
    assert not svc.freshness(dict(age=0,voice_runtime={'phase':'OFFLINE'}))
    assert svc.freshness(dict(age=2,voice_runtime={'phase':'PLAYING'}))


def test_save_version_conflict_and_audit(monkeypatch):
    conn=Mock(); ctx=Mock();ctx.__enter__=Mock(return_value=conn);ctx.__exit__=Mock(return_value=False)
    monkeypatch.setattr(svc,'open_connection',lambda _:ctx);monkeypatch.setattr(svc,'_check',lambda *a:None)
    monkeypatch.setattr(svc,'_allowed',lambda *a:None)
    monkeypatch.setattr(svc.repo,'settings',lambda *a,**kw:dict(model_name=MODEL,length_scale=1.1,volume=100,version=2))
    update=Mock(return_value={'version':3}); audit=Mock()
    monkeypatch.setattr(svc.repo,'update',update);monkeypatch.setattr(svc.admin_repo,'log_action',audit)
    with pytest.raises(AdminValidationError):svc.save(ADMIN,MODEL,1,80,1)
    update.assert_not_called();audit.assert_not_called()
    assert svc.save(ADMIN,MODEL,1,80,2)==3
    update.assert_called_once_with(conn,(MODEL,1.,80),2,1);audit.assert_called_once()


def test_test_duplicate_rejected(monkeypatch):
    conn=Mock(); ctx=Mock();ctx.__enter__=Mock(return_value=conn);ctx.__exit__=Mock(return_value=False)
    monkeypatch.setattr(svc,'open_connection',lambda _:ctx);monkeypatch.setattr(svc,'_check',lambda *a:None)
    monkeypatch.setattr(svc,'_allowed',lambda *a:None);monkeypatch.setattr(svc.repo,'expire_tests',Mock())
    monkeypatch.setattr(svc.repo,'add_test',Mock(return_value=None))
    with pytest.raises(AdminValidationError):svc.request_test(ADMIN,MODEL,1,100)


def make_runtime(tmp_path,monkeypatch):
    base=files_for_test(tmp_path); conn=Mock(); engine=Mock(using_legacy_fallback=False)
    monkeypatch.setattr(runtime,'discover',lambda _: [{'name':MODEL}])
    monkeypatch.setattr(runtime.repo,'controller',lambda _:None)
    monkeypatch.setattr(runtime.repo,'register_controller',lambda _:1)
    for method in ['initialize','expire_tests','heartbeat','finish_test']:
        monkeypatch.setattr(runtime.repo,method,Mock())
    replacement=Mock(using_legacy_fallback=False)
    factory=Mock(return_value=replacement)
    rt=runtime.VoiceRuntime(conn,base,engine,Mock(),factory)
    return rt,engine,replacement,factory


def test_reload_keeps_last_valid_on_failure(tmp_path,monkeypatch):
    rt,old,new,factory=make_runtime(tmp_path,monkeypatch)
    row=dict(version=3,model_name=MODEL,length_scale=1.3,volume=50)
    monkeypatch.setattr(runtime.repo,'settings',lambda _:row)
    new.warm_up.side_effect=VoiceEngineError('fail')
    assert rt.refresh() is old;assert rt.applied is None and rt.failure
    old.close.assert_not_called();new.close.assert_called_once()
    rt.refresh();assert factory.call_count==1 # tidak retry terus
    row['version']=4;new.warm_up.side_effect=None
    assert rt.refresh() is new; assert rt.applied==4 and rt.failure is None
    old.close.assert_called_once()


def test_preview_skips_when_patient_waits(tmp_path,monkeypatch):
    rt,old,new,factory=make_runtime(tmp_path,monkeypatch)
    job=dict(id=2,model_name=MODEL,length_scale=1.1,volume=100)
    monkeypatch.setattr(runtime.repo,'claim_test',lambda _:job)
    monkeypatch.setattr(runtime.repo,'patients_waiting',lambda _:True)
    old.preview.side_effect=lambda message,gate: gate()
    assert rt.test_one();runtime.repo.finish_test.assert_called_once_with(rt.conn,2,'DILEWATI','Panggilan pasien menunggu')
    old.speak.assert_not_called()


def test_real_synthesis_stub_preview_gate(tmp_path):
    from app.utils.tts_engine import PersistentPiperVoiceEngine
    base=files_for_test(tmp_path);factory,_=fake_process_factory(tmp_path); played=[]
    with PersistentPiperVoiceEngine(base,popen_factory=factory,player=lambda p:played.append(p)) as engine:
        assert not engine.preview('Nomor satu',lambda:False)
        assert not played
        assert engine.preview('Nomor dua',lambda:True)
        assert len(played)==1


@pytest.mark.parametrize('height,width',[(24,38),(24,80),(30,100),(46,140)])
def test_voice_dashboard_geometry(height,width):
    data=PreviewService().voice_snapshot(ADMIN); page=dashboard(data)
    out=ScreenOutput(height,width)
    with create_pipe_input() as pipe:
        v=AdminWorkspace('Admin',input=pipe,output=out,motion_enabled=False);v.page=page;v.mode='menu'
        from prompt_toolkit.utils import get_cwidth
        rows,_=v._rows()
        assert all(sum(get_cwidth(t) for _,t in row)<=width for row in rows)
        assert len(v._dashboard_pages())>=1
        assert len(page.choices)==7


def test_preview_in_memory():
    preview=PreviewService(); d=preview.voice_snapshot(ADMIN)
    assert d['settings']['volume']==100
    preview.voice_save(ADMIN,MODEL,1.2,60,1)
    preview.voice_request_test(ADMIN,MODEL,1.2,60)
    d=preview.voice_snapshot(ADMIN)
    assert d['settings']['volume']==60 and d['test']['state']=='DILEWATI'


def test_prior_profile_restored_on_restart(tmp_path,monkeypatch):
    base=files_for_test(tmp_path);conn=Mock();old=Mock(using_legacy_fallback=False);new=Mock(using_legacy_fallback=False)
    monkeypatch.setattr(runtime,'discover',lambda _: [{'name':MODEL}])
    monkeypatch.setattr(runtime.repo,'controller',lambda _:dict(voice_runtime=dict(active=[MODEL,1.4,60],applied_version=7)))
    monkeypatch.setattr(runtime.repo,'register_controller',lambda _:1)
    for method in ['initialize','expire_tests','heartbeat']:monkeypatch.setattr(runtime.repo,method,Mock())
    rt=runtime.VoiceRuntime(conn,base,old,Mock(),Mock(return_value=new))
    assert rt.engine is new and rt.applied==7 and rt.active==(MODEL,1.4,60)
    row=dict(model_name=MODEL,length_scale=1.5,volume=80,version=8)
    monkeypatch.setattr(runtime.repo,'settings',lambda _:row)
    failed=Mock();failed.warm_up.side_effect=VoiceEngineError('fail');rt.factory=Mock(return_value=failed)
    assert rt.refresh() is new and rt.applied==7
    new.close.assert_not_called();failed.close.assert_called_once()


def test_repository_parameterized_and_patient_priority():
    from app.repositories import voice_config_repo as repo
    conn=MagicMock(); cur=Mock(); conn.cursor.return_value.__enter__.return_value=cur
    cur.fetchone.return_value=None
    repo.update(conn,(MODEL,1.1,75),4,2)
    sql,args=cur.execute.call_args.args
    assert MODEL not in sql and args==(MODEL,1.1,75,2,4)
    assert 'WHERE id=1 AND version=%s' in sql
    repo.claim_test(conn)
    sql,args=cur.execute.call_args.args
    assert 'NOT EXISTS' in sql and 'sirasa.tts_events' in sql and 'FOR UPDATE SKIP LOCKED' in sql
