"""DEV-023A: status pusat, event lokal, manual guard, heartbeat thread.
Semua DB stub; thread nyata dan render terminal tanpa perangkat audio.
"""
from unittest.mock import Mock, MagicMock
import threading
from contextlib import contextmanager
import pytest
from app.services import voice_call_service as voice, voice_worker_service as worker
from app.services import voice_runtime_service as runtime
from app.utils.tts_engine import PersistentPiperVoiceEngine
from app.ui import menu_loket as ui
from app.ui.loket_workspace import info_rows
from app.ui.animations import Motion
from test_voice_config_023 import files_for_test
from test_voice_worker import fake_event

ROW = {'queue_id': 8, 'call_cycles': 2}


@pytest.mark.parametrize('state', ['MENUNGGU','DIPROSES','GAGAL','DILEWATI',None])
def test_not_heard_without_confirmation(monkeypatch,state):
    monkeypatch.setattr(voice.tts_repo,'latest_call_voice',lambda *_:dict(call_id=10,tts_id=11,state=state))
    audit=Mock()
    with pytest.raises(voice.VoiceActionError): voice.check_before_absence(Mock(),ROW,None,1,audit)
    audit.assert_not_called()


@pytest.mark.parametrize('state,final',[('MENUNGGU','DILEWATI'),('DIPROSES','GAGAL')])
def test_manual_needs_exclusive_lock(monkeypatch,state,final):
    monkeypatch.setattr(voice.tts_repo,'latest_call_voice',lambda *_:dict(call_id=10,tts_id=11,state=state))
    lock=Mock(return_value=False); finish=Mock(); audit=Mock(); conn=Mock()
    monkeypatch.setattr(voice.tts_repo,'try_manual_speaker_lock',lock)
    monkeypatch.setattr(voice.tts_repo,'mark_finished',finish)
    with pytest.raises(voice.VoiceActionError): voice.check_before_absence(conn,ROW,10,1,audit)
    finish.assert_not_called(); audit.assert_not_called()
    lock.return_value=True
    voice.check_before_absence(conn,ROW,10,1,audit)
    assert finish.call_args.args[1:3] == (11,final)
    assert audit.call_args.args[2:5] == ('VOICE_MANUAL_CALL','call_events',10)


def test_manual_old_event_rejected(monkeypatch):
    monkeypatch.setattr(voice.tts_repo,'latest_call_voice',lambda *_:dict(call_id=12,tts_id=13,state='GAGAL'))
    with pytest.raises(voice.VoiceActionError): voice.check_before_absence(Mock(),ROW,10,1,Mock())


def test_played_and_failed_paths(monkeypatch):
    e=dict(call_id=10,tts_id=11,state='DIPUTAR'); audit=Mock()
    monkeypatch.setattr(voice.tts_repo,'latest_call_voice',lambda *_:e)
    voice.check_before_absence(Mock(),ROW,None,1,audit); audit.assert_not_called()
    e['state']='GAGAL';voice.check_before_absence(Mock(),ROW,10,1,audit);audit.assert_called_once()


def test_worker_phase_only_for_matching_event(monkeypatch):
    monkeypatch.setattr(voice.tts_repo,'latest_call_voice',lambda *_:dict(call_id=10,tts_id=11,state='DIPROSES'))
    for e,fresh in [(12,True),(11,False)]:
        assert 'phase' not in voice.call_snapshot(Mock(),ROW,dict(fresh=fresh,event_id=e,phase='PLAYING'))
    assert voice.call_snapshot(Mock(),ROW,dict(fresh=True,event_id=11,phase='PLAYING'))['phase']=='PLAYING'
    assert voice.speaker_label(dict(fresh=True,phase='READY'))[0]=='success'
    assert voice.speaker_label(dict(fresh=False,phase='PLAYING'))[0]=='muted'


def test_real_engine_branch_rechecks_before_play(monkeypatch):
    from app.repositories import tts_repo
    conn=Mock(); engine=Mock(spec=PersistentPiperVoiceEngine); ids=[]; finished=Mock()
    monkeypatch.setattr(tts_repo,'oldest_pending',lambda _:fake_event())
    monkeypatch.setattr(tts_repo,'mark_processing',Mock())
    monkeypatch.setattr(tts_repo,'is_current_call',Mock(side_effect=[True,False]))
    monkeypatch.setattr(tts_repo,'mark_finished',finished)
    engine.preview.side_effect=lambda msg,gate: gate()
    assert worker.process_one(conn,engine,on_event=ids.append)=='skipped'
    assert ids==[24,None]
    assert finished.call_args.args[2]=='DILEWATI'
    engine.speak.assert_not_called()


def test_heartbeat_separate_connection_during_playing(tmp_path,monkeypatch):
    base=files_for_test(tmp_path); conn=Mock(); conn.info.backend_pid=71
    engine=Mock(using_legacy_fallback=False); beat_conn=Mock()
    got=threading.Event(); reports=[]
    monkeypatch.setattr(runtime,'_HEARTBEAT_SECONDS',.02)
    @contextmanager
    def factory(): yield beat_conn
    for name in ['initialize','expire_tests']:
        monkeypatch.setattr(runtime.repo,name,Mock())
    monkeypatch.setattr(runtime.repo,'controller',lambda _:None)
    monkeypatch.setattr(runtime.repo,'register_controller',lambda _:1)
    monkeypatch.setattr(runtime,'discover',lambda _:[])
    def publish(c,tid,payload,pid):
        assert c is beat_conn and pid==71
        reports.append((payload['phase'],payload['event_id']))
        if reports.count(('PLAYING',11))>=2:got.set()
    monkeypatch.setattr(runtime.repo,'heartbeat_owned',publish)
    rt=runtime.VoiceRuntime(conn,base,engine,Mock(),heartbeat_connection=factory)
    try:
        rt.set_event(11); rt.report('PLAYING')
        assert got.wait(2)
        assert ('PLAYING',11) in reports
    finally:
        rt.close()
    assert reports[-1]==('OFFLINE',None)
    assert not rt._thread.is_alive()


def test_animation_only_for_matching_playing():
    c=dict(daily_number=12,status='DIPANGGIL',category='REGULER',call_cycles=1,attempt=1)
    motion=Motion(clock=lambda:0.0)
    def render(state,phase=None):
        lines=ui.patient_lines(dict(c,voice=dict(state=state,phase=phase)))
        rows=info_rows(lines,80,motion=motion,effect_slot='call')
        return '\n'.join(''.join(t for _,t in row) for row in rows)
    playing=render('DIPROSES','PLAYING'); waiting=render('MENUNGGU')
    assert '▂▄▆█▆▄▂' in playing and 'Pengumuman sedang diputar' in playing
    assert '▂▄▆█▆▄▂' not in waiting and 'Menunggu giliran suara' in waiting
    assert 'Panggilan tercatat' not in waiting


def test_muted_patient_announcement_requires_manual(monkeypatch):
    from app.repositories import tts_repo
    conn=Mock(); engine=Mock(spec=PersistentPiperVoiceEngine);engine.config=Mock(volume=0)
    monkeypatch.setattr(tts_repo,'oldest_pending',lambda _:fake_event())
    finished=Mock();monkeypatch.setattr(tts_repo,'mark_finished',finished)
    monkeypatch.setattr(tts_repo,'mark_processing',Mock())
    assert worker.process_one(conn,engine)=='skipped'
    assert finished.call_args.args[2]=='DILEWATI'
    engine.preview.assert_not_called();engine.speak.assert_not_called()
    assert voice.speaker_label(dict(fresh=True,phase='READY',muted=True))[1]=='Suara dibisukan'


def test_poli_recall_and_missed_guard_real_service(monkeypatch):
    from app.services import poli_service as p
    from app.session import UserSession
    from contextlib import nullcontext
    c=Mock();session=UserSession(1,'p','Poli','POLI');duty=Mock(attendance_id=2)
    monkeypatch.setattr(p,'load_settings',lambda:None)
    monkeypatch.setattr(p,'open_connection',lambda _:nullcontext(c))
    monkeypatch.setattr(p,'_pastikan_poli_siap',lambda *_:duty)
    monkeypatch.setattr(p,'_kunci_antrian_poli',lambda *_:1)
    entry=dict(queue_id=8,call_cycles=1,status='DIPANGGIL',daily_number=12,category='REGULER')
    monkeypatch.setattr(p,'_current_for_change',lambda *_:entry)
    attempt=Mock(return_value=1);monkeypatch.setattr(p.repo,'last_attempt',attempt)
    monkeypatch.setattr(p.repo,'add_recall',Mock());monkeypatch.setattr(p.repo,'update_missed',Mock())
    monkeypatch.setattr(voice.tts_repo,'latest_call_voice',lambda *_:dict(call_id=10,tts_id=11,state='MENUNGGU'))
    with pytest.raises(p.PoliValidationError,match='Tunggu suara'):p.recall(session,1,8)
    attempt.return_value=3
    with pytest.raises(p.PoliValidationError,match='Tunggu suara'):p.mark_missed(session,1,8)
    p.repo.add_recall.assert_not_called();p.repo.update_missed.assert_not_called()


def test_heartbeat_sql_rejects_wrong_owner():
    from app.repositories import voice_config_repo as repo
    conn=MagicMock();cur=conn.cursor.return_value.__enter__.return_value
    cur.rowcount=0
    with pytest.raises(RuntimeError):repo.heartbeat_owned(conn,1,{'phase':'PLAYING'},42)
    sql,args=cur.execute.call_args.args
    assert 'pg_locks' in sql and 'pid=%s' in sql and args[1:]==(1,42,2026,4101)


def test_normal_action_rejects_changed_call(monkeypatch):
    monkeypatch.setattr(voice.tts_repo,'latest_call_voice',lambda *_:dict(call_id=12,tts_id=13,state='DIPUTAR'))
    with pytest.raises(voice.VoiceActionError,match='berubah'):
        voice.check_before_absence(Mock(),ROW,None,1,Mock(),expected_call_id=10)
