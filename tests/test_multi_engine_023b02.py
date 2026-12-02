"""No actual Pocket weights, Windows speaker or DB. Real PCM and subprocess protocol."""
import json
import subprocess
import sys
import wave
from pathlib import Path
from unittest.mock import Mock,MagicMock
import pytest
from app.services import voice_config_service as svc, voice_runtime_service as rt
from app.services import voice_worker_service as worker
from app.utils import pocket_assets as assets
from app.utils.pocket_engine import PocketVoiceEngine
from app.utils.tts_engine import VoiceEngineError
from app.services.admin_service import AdminValidationError
from app.repositories import voice_config_repo as repo
from app.ui.admin_preview import PreviewService
from app.ui.admin_voice import dashboard
from app.session import UserSession
from test_tts_persistent import files_for_test

OPTS=dict(voice='announcer',threads=2,eos=-5.,tail=8)
P=svc.profile(assets.MODEL,1,100,'pocket',OPTS)

@pytest.mark.parametrize('options',[dict(OPTS,voice='local:../x.wav'),dict(OPTS,threads=True),dict(OPTS,eos=-8),dict(OPTS,tail=17),dict(OPTS,unknown=1)])
def test_bad_options(options):
    with pytest.raises(AdminValidationError): svc.profile(assets.MODEL,1,100,'pocket',options)


def test_pocket_sql_and_round_trip():
    row=dict(model_name=P[0],length_scale=1,volume=100,engine_name='pocket',engine_options=OPTS)
    assert svc.row_profile(row)==P
    c=MagicMock();cur=c.cursor.return_value.__enter__.return_value;cur.fetchone.return_value=None
    repo.update(c,P,3,1)
    sql,args=cur.execute.call_args.args
    assert args[:4]==P[:4] and json.loads(args[4])==OPTS and args[5:]==(1,3)
    assert 'announcer' not in sql and 'WHERE id=1 AND version=%s' in sql
    repo.add_test(c,1,P)
    assert json.loads(cur.execute.call_args.args[1][-1])==OPTS


def test_inventory_only_cached_and_safe(tmp_path,monkeypatch):
    monkeypatch.setattr(assets,'CACHE',tmp_path/'cache'); monkeypatch.setattr(assets,'find_spec',lambda _:True)
    assert assets.discover(tmp_path)==[]
    for repo_name,rev,name in [(assets.MODEL_REPO,assets.MODEL_REV,assets.MODEL_FILE),(assets.VOICE_REPO,assets.VOICE_REV,assets.VOICES['announcer'])]:
        p=assets.cached(repo_name,rev,name);p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'x')
    local=tmp_path/'pocket'/'voices';local.mkdir(parents=True);(local/'formal.wav').write_bytes(b'x')
    assert assets.discover(tmp_path)[0]['voices']==['announcer','local:formal.wav']
    with pytest.raises(ValueError): assets.voice_path(tmp_path,'local:../outside.wav')


def test_inventory_rejects_symlink_escape(tmp_path,monkeypatch):
    monkeypatch.setattr(assets,'CACHE',tmp_path/'cache'); monkeypatch.setattr(assets,'find_spec',lambda _:True)
    for repo_name,rev,name in [(assets.MODEL_REPO,assets.MODEL_REV,assets.MODEL_FILE),(assets.VOICE_REPO,assets.VOICE_REV,assets.VOICES['announcer'])]:
        p=assets.cached(repo_name,rev,name);p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'x')
    local=tmp_path/'pocket'/'voices';local.mkdir(parents=True)
    (local/'formal.wav').write_bytes(b'x')
    outside=tmp_path/'outside.wav';outside.write_bytes(b'x')
    try:
        (local/'escape.wav').symlink_to(outside)
    except OSError as exc:
        if getattr(exc,'winerror',None)==1314:
            pytest.skip('Windows tidak mengizinkan pembuatan symbolic link (1314); kasus ini belum diuji.')
        raise
    assert assets.discover(tmp_path)[0]['voices']==['announcer','local:formal.wav']
    with pytest.raises(ValueError): assets.voice_path(tmp_path,'local:escape.wav')


FAKE='''import sys,json,wave
init=json.loads(sys.stdin.readline())
assert init['voice']=='announcer' and init['eos']==-5
print('{"ok":true}',flush=True)
for line in sys.stdin:
 r=json.loads(line)
 with wave.open(r['path'],'wb') as w:
  w.setparams((1,2,24000,0,'NONE','not compressed'));w.writeframes(b'\\x01\\x01'*120)
 print('{"ok":true}',flush=True)
'''

def make_engine(tmp_path,script=FAKE,**kwargs):
    base=files_for_test(tmp_path)
    calls=[]
    def spawn(cmd,**opts):
        assert opts['env']['HF_HUB_OFFLINE']=='1'
        calls.append(cmd)
        return subprocess.Popen([sys.executable,'-u','-c',script],**opts)
    return PocketVoiceEngine(base,P,popen_factory=spawn,**kwargs),calls


def test_real_child_reuse_and_gate(tmp_path):
    played=[];e,calls=make_engine(tmp_path,player=lambda path: played.append(path.read_bytes()))
    try:
        e.warm_up(); assert not played
        assert not e.preview_patient('Nomor satu',lambda:False)
        assert e.preview_patient('Nomor dua',lambda:True)
        assert len(calls)==1 and len(played)==1
    finally:e.close()
    assert e._process is None


def test_fallback_only_before_play_and_latched(tmp_path):
    fallback=Mock();fallback.preview.return_value=True
    e,calls=make_engine(tmp_path,script='raise RuntimeError()',fallback_factory=Mock(return_value=fallback))
    try:
        with pytest.raises(VoiceEngineError):e.warm_up()
        with pytest.raises(VoiceEngineError):e.preview('Test',lambda:True)
        fallback.preview.assert_not_called()
        assert e.preview_patient('Nomor satu',lambda:True) and e.degraded
        assert e.preview_patient('Nomor dua',lambda:True)
        assert len(calls)==3 and fallback.preview.call_count==2
        assert e.event_engine=='piper'
    finally:e.close()


def test_play_failure_never_fallback(tmp_path):
    fallback=Mock();fallback.play_wav.side_effect=VoiceEngineError('speaker failed')
    e,_=make_engine(tmp_path,fallback_factory=Mock(return_value=fallback))
    try:
        with pytest.raises(VoiceEngineError):e.preview_patient('Nomor satu',lambda:True)
        fallback.preview.assert_not_called();assert not e.degraded
    finally:e.close()


def test_pocket_worker_stale_event_gate(tmp_path,monkeypatch):
    e,_=make_engine(tmp_path,player=Mock()); c=Mock()
    monkeypatch.setattr(worker.repo,'oldest_pending',lambda _:dict(tts_event_id=9,relevant=True,daily_number=1,stage='LOKET',counter_name='Loket 1'))
    monkeypatch.setattr(worker.repo,'mark_processing',Mock()); monkeypatch.setattr(worker.repo,'mark_finished',Mock())
    monkeypatch.setattr(worker.repo,'is_current_call',Mock(side_effect=[True,False]))
    try:
        assert worker.process_one(c,e)=='skipped'
        worker.repo.mark_finished.assert_called_once_with(c,9,'DILEWATI','Panggilan berubah sebelum playback')
    finally:e.close()


def test_preview_workspace_pocket():
    service=PreviewService();user=UserSession(1,'admin','Admin','ADMIN')
    service.voice_save(user,*P[:3],1,*P[3:]);data=service.voice_snapshot(user)
    page=dashboard(data,True)
    assert 'Pocket TTS' in str(page.cards) and 'announcer' in str(page.cards)
    service.voice_save(user,'id_ID-news_tts-medium.onnx',1.1,100,2)
    assert svc.row_profile(service.voice_snapshot(user)['settings'])[0].endswith('.onnx')


def test_hot_switch_requires_warmup_and_retry(tmp_path,monkeypatch):
    base=files_for_test(tmp_path); conn=Mock(); old=Mock(using_legacy_fallback=False)
    models=[dict(name=base.model.name),dict(name=assets.MODEL,engine='pocket',voices=['announcer'])]
    monkeypatch.setattr(rt,'discover',lambda _:models)
    monkeypatch.setattr(rt.repo,'controller',lambda _:None)
    monkeypatch.setattr(rt.repo,'register_controller',lambda _:1)
    for name in ('initialize','expire_tests','heartbeat'):
        monkeypatch.setattr(rt.repo,name,Mock())
    row=dict(model_name=P[0],length_scale=1,volume=100,engine_name='pocket',engine_options=OPTS,version=2)
    monkeypatch.setattr(rt.repo,'settings',lambda _:row)
    runtime=rt.VoiceRuntime(conn,base,old,Mock())
    fail=Mock(); fail.warm_up.side_effect=VoiceEngineError('missing weights')
    good=Mock(using_legacy_fallback=False)
    create=Mock(side_effect=[fail,good]); monkeypatch.setattr(runtime,'_create',create)
    assert runtime.refresh() is old and runtime.applied is None
    assert runtime.failure; fail.close.assert_called_once(); old.close.assert_not_called()
    assert runtime.refresh() is old and create.call_count==1
    row['version']=3
    assert runtime.refresh() is good and runtime.active==P and runtime.applied==3
    old.close.assert_called_once()


def test_timeout_stops_child_and_fallback(tmp_path):
    from dataclasses import replace
    fallback=Mock(); fallback.preview.return_value=True
    e,calls=make_engine(tmp_path,script='import time; time.sleep(30)',fallback_factory=Mock(return_value=fallback))
    e.config=replace(e.config,timeout_seconds=0.15)
    try:
        assert e.preview_patient('Nomor satu',lambda:True)
        assert e._process is None and e.degraded and len(calls)==1
    finally:e.close()


def test_remote_profile_must_exist(monkeypatch):
    monkeypatch.setattr(svc.repo,'controller',lambda _:dict(age=0,voice_runtime=dict(phase='READY',models=[dict(name=P[0],engine='pocket',voices=['casual'])])))
    with pytest.raises(AdminValidationError):svc._allowed(Mock(),P)
    svc._allowed(Mock(),svc.profile(P[0],1,100,'pocket',dict(OPTS,voice='casual')))
