"""Supertonic API stub, real subprocess/PCM, no native Sherpa or PostgreSQL."""
import asyncio
import json
import subprocess
import sys
import types
import wave
from unittest.mock import Mock, AsyncMock, MagicMock
import pytest
from app.utils import sherpa_assets as assets, sherpa_process
from app.utils.sherpa_engine import SherpaVoiceEngine
from app.utils.tts_engine import VoiceEngineError
from app.services import voice_config_service as svc, voice_runtime_service as rt, voice_worker_service as worker
from app.services.admin_service import AdminValidationError
from app.repositories import voice_config_repo as repo
from app.ui.admin_preview import PreviewService
from app.ui.admin_voice import dashboard, VoiceController
from app.session import UserSession
from test_tts_persistent import files_for_test

OPTS=dict(sid=5,speed=1.1,steps=8,threads=2)
P=svc.profile(assets.MODEL,1,80,'sherpa',OPTS)

@pytest.mark.parametrize('options',[dict(OPTS,sid=True),dict(OPTS,sid=10),dict(OPTS,speed=float('nan')),dict(OPTS,speed=.4),dict(OPTS,steps=17),dict(OPTS,threads=0),dict(OPTS,voice='x')])
def test_invalid_options(options):
    with pytest.raises(AdminValidationError): svc.profile(assets.MODEL,1,80,'sherpa',options)


def test_sql_and_roundtrip():
    assert svc.row_profile(dict(model_name=P[0],length_scale=1,volume=80,engine_name='sherpa',engine_options=OPTS))==P
    c=MagicMock(); cur=c.cursor.return_value.__enter__.return_value; cur.fetchone.return_value=None
    repo.update(c,P,4,2)
    sql,args=cur.execute.call_args.args
    assert args[:4]==P[:4] and json.loads(args[4])==OPTS and args[-2:]==(2,4)
    assert 'sherpa' not in sql
    repo.add_test(c,2,P)
    assert json.loads(cur.execute.call_args.args[1][-1])==OPTS


def fill_assets(root):
    folder=root/'sherpa'/assets.MODEL; folder.mkdir(parents=True)
    for f in assets.FILES.values(): (folder/f).write_bytes(b'x')
    return folder


def test_inventory_requires_files_and_library(tmp_path,monkeypatch):
    monkeypatch.setattr(assets,'find_spec',lambda _:True)
    assert not assets.discover(tmp_path)
    folder=fill_assets(tmp_path)
    assert assets.discover(tmp_path)[0]['speaker_ids']==list(range(10))
    assert assets.discover(tmp_path)[0]['sample_rate']==44100
    (folder/'voice.bin').write_bytes(b'')
    assert not assets.discover(tmp_path)


def test_remote_migration_and_sid_guard(monkeypatch):
    terminal=dict(age=0,voice_runtime=dict(phase='READY',models=[dict(name=P[0],engine='sherpa',speaker_ids=[5])]))
    monkeypatch.setattr(svc.repo,'controller',lambda _:terminal)
    monkeypatch.setattr(svc.repo,'sherpa_available',lambda _:False)
    with pytest.raises(AdminValidationError,match='023E'): svc._allowed(Mock(),P)
    monkeypatch.setattr(svc.repo,'sherpa_available',lambda _:True)
    svc._allowed(Mock(),P)
    with pytest.raises(AdminValidationError): svc._allowed(Mock(),svc.profile(P[0],1,80,'sherpa',dict(OPTS,sid=4)))


def test_native_api_contract_with_stub(tmp_path,monkeypatch):
    fill_assets(tmp_path)
    tts=Mock();tts.generate.return_value=types.SimpleNamespace(samples=[.1,-.3,.2],sample_rate=44100)
    fake=types.SimpleNamespace(OfflineTtsSupertonicModelConfig=Mock(),OfflineTtsModelConfig=Mock(),OfflineTtsConfig=Mock(),OfflineTts=Mock(return_value=tts),GenerationConfig=types.SimpleNamespace)
    monkeypatch.setitem(sys.modules,'sherpa_onnx',fake)
    model,gen=sherpa_process.load(dict(OPTS,root=str(tmp_path)))
    assert gen.extra=={'lang':'id'} and gen.sid==5 and gen.speed==1.1 and gen.num_steps==8
    assert fake.OfflineTtsModelConfig.call_args.kwargs['num_threads']==2
    assert set(fake.OfflineTtsSupertonicModelConfig.call_args.kwargs)==set(assets.FILES)
    path=tmp_path/'out.wav'; sherpa_process.synthesize(model,gen,dict(text='Nomor satu',path=str(path)))
    with wave.open(str(path),'rb') as f: assert (f.getnchannels(),f.getsampwidth(),f.getframerate(),f.getnframes())==(1,2,44100,3)
    tts.generate.return_value.sample_rate=24000
    with pytest.raises(sherpa_process.SherpaAudioError,match='Sample rate'): sherpa_process.synthesize(model,gen,dict(text='x',path=str(path)))
    tts.generate.return_value.sample_rate=44100
    for samples in ([], [0,0], [float('nan')], [float('inf')], [1e-10]):
        tts.generate.return_value.samples=samples
        with pytest.raises(sherpa_process.SherpaAudioError): sherpa_process.synthesize(model,gen,dict(text='x',path=str(path)))


FAKE='''import sys,json,wave
init=json.loads(sys.stdin.readline()); assert init['sid']==5 and init['speed']==1.1
print('{"ok":true}',flush=True)
for line in sys.stdin:
 r=json.loads(line)
 with wave.open(r['path'],'wb') as w:
  w.setparams((1,2,44100,0,'NONE','not compressed'));w.writeframes(b'\\x10\\x27'*120)
 print('{"ok":true}',flush=True)
'''


def make_engine(tmp_path,script=FAKE,**kwargs):
    base=files_for_test(tmp_path); calls=[]
    def spawn(cmd,**opts):
        assert cmd[-1]=='app.utils.sherpa_process'; calls.append(cmd)
        return subprocess.Popen([sys.executable,'-u','-c',script],**opts)
    return SherpaVoiceEngine(base,P,popen_factory=spawn,**kwargs),calls


def test_persistent_child_volume_and_gate(tmp_path):
    played=[]
    def player(path):
        with wave.open(str(path),'rb') as f:
            assert f.getframerate()==44100 and f.getnframes()==120
            played.append(f.readframes(1))
    e,calls=make_engine(tmp_path,player=player)
    try:
        e.warm_up(); assert not played
        assert not e.preview_patient('Nomor 1',lambda:False)
        assert e.preview_patient('Nomor 2',lambda:True)
        assert e.event_engine=='sherpa' and len(calls)==1 and played==[int(8000).to_bytes(2,'little',signed=True)]
    finally: e.close()
    assert e._process is None


def test_failed_child_fallback_latched_and_preview_strict(tmp_path):
    f=Mock(); f.preview.return_value=True
    e,calls=make_engine(tmp_path,script='raise RuntimeError()',fallback_factory=Mock(return_value=f))
    try:
        with pytest.raises(VoiceEngineError): e.preview('uji',lambda:True)
        f.preview.assert_not_called()
        assert e.preview_patient('nomor 1',lambda:True)
        assert e.preview_patient('nomor 2',lambda:True)
        assert len(calls)==2 and e.degraded and e.event_engine=='piper' and f.preview.call_count==2
    finally:e.close()


def test_playback_failure_not_repeated(tmp_path):
    f=Mock(); f.play_wav.side_effect=VoiceEngineError('speaker')
    e,_=make_engine(tmp_path,fallback_factory=Mock(return_value=f))
    try:
        with pytest.raises(VoiceEngineError):e.preview_patient('nomor 1',lambda:True)
        f.preview.assert_not_called()
    finally:e.close()


def test_worker_rechecks_patient(tmp_path,monkeypatch):
    e,_=make_engine(tmp_path,player=Mock()); conn=Mock()
    monkeypatch.setattr(worker.repo,'oldest_pending',lambda _:dict(tts_event_id=9,relevant=True,daily_number=1,stage='LOKET',counter_name='Loket 1'))
    monkeypatch.setattr(worker.repo,'mark_processing',Mock()); monkeypatch.setattr(worker.repo,'mark_finished',Mock())
    monkeypatch.setattr(worker.repo,'is_current_call',Mock(side_effect=[True,False]))
    try:
        assert worker.process_one(conn,e)=='skipped'
        worker.repo.mark_finished.assert_called_once_with(conn,9,'DILEWATI','Panggilan berubah sebelum playback')
    finally:e.close()


def test_runtime_build_and_switch(tmp_path,monkeypatch):
    conn=Mock(); base=files_for_test(tmp_path); old=Mock(using_legacy_fallback=False)
    models=[dict(name=base.model.name),dict(name=P[0],engine='sherpa',speaker_ids=list(range(10)))]
    monkeypatch.setattr(rt,'discover',lambda _:models)
    monkeypatch.setattr(rt.repo,'controller',lambda _:None)
    monkeypatch.setattr(rt.repo,'register_controller',lambda _:1)
    monkeypatch.setattr(rt.repo,'sherpa_available',lambda _:True)
    for name in ('initialize','expire_tests','heartbeat'): monkeypatch.setattr(rt.repo,name,Mock())
    row=dict(model_name=P[0],length_scale=1,volume=80,engine_name='sherpa',engine_options=OPTS,version=2)
    monkeypatch.setattr(rt.repo,'settings',lambda _:row)
    r=rt.VoiceRuntime(conn,base,old,Mock())
    engine=SherpaVoiceEngine(base,P); engine.warm_up=Mock(); engine.close=Mock()
    create=Mock(return_value=engine); monkeypatch.setattr(rt,'SherpaVoiceEngine',create)
    assert r.refresh() is engine and r.applied==2 and r.active==P
    engine.warm_up.assert_called_once(); old.close.assert_called_once()
    engine.degraded=True; engine.event_engine='piper'; engine.using_legacy_fallback=True; r.ready()
    assert r._payload['engine_fallback'] and r._payload['event_engine']=='piper'
    row['version']=3
    replacement=SherpaVoiceEngine(base,P); replacement.warm_up=Mock()
    create.return_value=replacement
    assert r.refresh() is replacement and not r._payload['engine_fallback']


def test_admin_profile_display_and_cross_engine_switch():
    service=PreviewService(); user=UserSession(1,'admin','Admin','ADMIN')
    service.voice_save(user,*P[:3],1,*P[3:]); data=service.voice_snapshot(user)
    assert 'SID 5' in str(dashboard(data,True).cards)
    owner=Mock(); view=owner.view; ctl=VoiceController(owner); ctl.commit=AsyncMock()
    view.menu=AsyncMock(side_effect=['pocket','indonesian-6l','announcer','save'])
    asyncio.run(ctl.model(data,P))
    p=ctl.commit.call_args.args[1]; assert p[3]=='pocket' and set(p[4])=={'voice','threads','eos','tail'}
    view.menu=AsyncMock(side_effect=['sherpa',P[0],'7','save'])
    asyncio.run(ctl.model(data,p))
    p=ctl.commit.call_args.args[1]; assert p[3]=='sherpa' and p[4]==dict(assets.DEFAULTS,sid=7)


def test_wrong_rate_child_rejected_before_playback(tmp_path):
    player=Mock()
    e,_=make_engine(tmp_path,script=FAKE.replace('44100','24000'),player=player)
    try:
        with pytest.raises(VoiceEngineError): e.preview('uji',lambda:True)
        player.assert_not_called()
    finally: e.close()


def test_pocket_rate_and_preview_inventory_unchanged():
    from app.utils.pocket_engine import PocketVoiceEngine
    assert PocketVoiceEngine.sample_rate==24000
    assert SherpaVoiceEngine.sample_rate==44100
    data=PreviewService().voice_snapshot(UserSession(1,'admin','Admin','ADMIN'))
    models={m.get('engine','piper'):m['sample_rate'] for m in data['terminal']['voice_runtime']['models']}
    assert models=={'piper':22050,'pocket':24000,'sherpa':44100}


def test_controlled_audio_error_log_no_text(monkeypatch,capsys):
    import io
    monkeypatch.setattr(sherpa_process,'load',lambda _: (None,None))
    monkeypatch.setattr(sherpa_process,'synthesize',Mock(side_effect=sherpa_process.SherpaAudioError('Sample rate Supertonic tidak sesuai paket 44100 Hz.')))
    monkeypatch.setattr(sys,'stdin',io.StringIO('{}\n{"text":"Nomor fiktif rahasia"}\n'))
    assert sherpa_process.run()==1
    captured=capsys.readouterr()
    assert [json.loads(line) for line in captured.out.splitlines()]==[{'ok':True},{'ok':False}]
    assert '44100 Hz' in captured.err and 'Nomor fiktif rahasia' not in captured.err
