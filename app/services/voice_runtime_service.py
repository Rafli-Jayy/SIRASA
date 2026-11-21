"""Siklus konfigurasi worker. Dipanggil hanya setelah speaker lock diperoleh."""
from dataclasses import replace
import json
import threading
import logging
from time import monotonic
from ..db import PsycopgError, DatabaseConnectionError, DatabaseDependencyError
from ..repositories import voice_config_repo as repo
from ..utils.tts_engine import PersistentPiperVoiceEngine, VoiceEngineError
from .voice_config_service import profile, row_profile
from .admin_service import AdminValidationError
from ..utils import pocket_assets, sherpa_assets
from ..utils.child_voice_engine import PersistentChildVoiceEngine
from ..utils.sherpa_engine import SherpaVoiceEngine
from ..utils.pocket_engine import PocketVoiceEngine

_LOG = logging.getLogger(__name__)
_HEARTBEAT_SECONDS = 5

EXAMPLE='Nomor antrean, nol nol satu. Silakan menuju Loket satu. Ini pengujian suara SIRASA.'


def discover(base):
    root=base.model.parent.resolve()
    models=[]
    for path in sorted(root.glob('*.onnx')):
        try:
            config=path.with_name(path.name+'.json')
            if path.resolve().parent!=root or config.resolve().parent!=root: continue
            profile(path.name,1,100)
            meta=json.loads(config.read_text(encoding='utf-8'))
            lang=meta.get('language',{}).get('code','').lower()
            espeak=meta.get('espeak',{}).get('voice','').lower()
            if not (lang in ('id','id_id','id-id') or espeak=='id'): continue
            if meta.get('num_speakers') != 1: continue
            models.append(dict(name=path.name,quality=str(meta.get('audio',{}).get('quality','—'))[:30],
                               sample_rate=meta.get('audio',{}).get('sample_rate'),speakers=1))
        except (OSError,ValueError,TypeError,AttributeError,AdminValidationError): continue
    return models + pocket_assets.discover(root.parent) + sherpa_assets.discover(root.parent)


def config_for(base, candidate, models):
    if candidate[0] not in {m['name'] for m in models}:
        raise VoiceEngineError('Model Indonesia single-speaker tidak tersedia.')
    path=base.model.parent/candidate[0]
    if path.resolve().parent!=base.model.parent.resolve() or path.with_name(path.name+'.json').resolve().parent!=base.model.parent.resolve():
        raise VoiceEngineError('Model di luar direktori speaker.')
    return replace(base,model=path,length_scale=candidate[1],volume=candidate[2])


class VoiceRuntime:
    def __init__(self, conn, base, engine, status, factory=PersistentPiperVoiceEngine, heartbeat_connection=None):
        self.conn,self.base,self.engine,self.status,self.factory=conn,base,engine,status,factory
        self.default=profile(base.model.name,base.length_scale,base.volume)
        self.active=self.default
        self.applied=None; self.attempted=None; self.failure=None
        self.event_id=None
        self._heartbeat_connection=heartbeat_connection
        self._owner_pid=conn.info.backend_pid if heartbeat_connection is not None else None
        self._wake=threading.Event(); self._stop=threading.Event(); self._thread=None
        self._payload=None
        self.models=discover(base); self.phase='READY'; self.last=0.; self.scan=monotonic()
        previous=repo.controller(conn)
        self.terminal=repo.register_controller(conn)
        if self.terminal is None: raise VoiceEngineError('Terminal pusat suara tidak tersedia.')
        repo.initialize(conn,self.default); repo.expire_tests(conn,recover=True); conn.commit()
        self.engine.phase_callback=self.report
        self.ready()
        if heartbeat_connection is not None:
            self._thread=threading.Thread(target=self._heartbeat_loop, name='sirasa-heartbeat', daemon=True)
            self._thread.start()
        # Pulihkan profil terakhir yang benar-benar berhasil, bukan permintaan gagal.
        old_runtime=(previous or {}).get('voice_runtime') or {}
        old_engine=None
        try:
            if old_runtime.get('active'):
                old_profile=profile(*old_runtime['active'])
                if old_profile!=self.active:
                    self.report("WARMING")
                    old_engine=self._create(old_profile)
                    old_engine.warm_up()
                    self.engine.close(); self.engine=old_engine; old_engine=None
                    self.active=old_profile
                self.applied=old_runtime.get('applied_version')
        except (VoiceEngineError,AdminValidationError,OSError,TypeError):
            self.failure='Profil sebelumnya tidak tersedia; menggunakan default lokal.'
        finally:
            if old_engine is not None: old_engine.close()
        self.engine.phase_callback=self.report
        self.ready()

    def _create(self,candidate):
        if len(candidate)==5 and candidate[3]=='sherpa':
            if not repo.sherpa_available(self.conn):
                self.conn.commit()
                raise VoiceEngineError('Migrasi DEV-023E belum tersedia.')
            self.conn.commit()
            if not any(m.get('engine')=='sherpa' and m['name']==candidate[0] and candidate[4]['sid'] in m.get('speaker_ids',[]) for m in self.models):
                raise VoiceEngineError('Aset Supertonic tidak tersedia pada speaker.')
            return SherpaVoiceEngine(self.base,candidate)
        if len(candidate)==5:
            if not any(m.get('engine')=='pocket' and m['name']==candidate[0] and candidate[4]['voice'] in m.get('voices',[]) for m in self.models):
                raise VoiceEngineError('Aset Pocket tidak tersedia pada speaker.')
            return PocketVoiceEngine(self.base,candidate)
        return self.factory(config_for(self.base,candidate,self.models))

    def _heartbeat_loop(self):
        while not self._stop.is_set():
            self._wake.clear()
            self._publish_independent()
            self._wake.wait(_HEARTBEAT_SECONDS)

    def _publish_independent(self):
        try:
            with self._heartbeat_connection() as conn:
                repo.heartbeat_owned(conn, self.terminal, self._payload, self._owner_pid)
        except (PsycopgError, DatabaseConnectionError, DatabaseDependencyError, RuntimeError) as exc:
            _LOG.warning('Heartbeat gagal (%s, SQLSTATE=%s).', type(exc).__name__, getattr(exc,'sqlstate',None))

    def set_event(self, event_id):
        self.event_id=event_id

    def report(self,phase):
        self.status(phase); self.phase=phase
        self._payload=dict(phase=phase,models=self.models,default=list(self.default),
            active=list(self.active),applied_version=self.applied,attempted_version=self.attempted,
            error=self.failure,event_id=self.event_id,
            event_engine=(self.engine.event_engine if isinstance(self.engine,PersistentChildVoiceEngine) else "piper"),
            engine_fallback=bool(isinstance(self.engine,PersistentChildVoiceEngine) and self.engine.degraded))
        if self._heartbeat_connection is not None:
            self._wake.set()
            return
        try:
            repo.heartbeat(self.conn,self.terminal,self._payload)
            self.conn.commit(); self.last=monotonic()
        except PsycopgError as exc:
            _LOG.warning('Heartbeat gagal (SQLSTATE=%s).',getattr(exc,'sqlstate',None))
            try: self.conn.rollback()
            except PsycopgError: pass

    def ready(self):
        self.report('READY_FALLBACK' if self.engine.using_legacy_fallback else 'READY')

    def refresh(self):
        # Call at event boundaries only; no replacement while current audio plays.
        if monotonic()-self.scan>=5:
            models=discover(self.base); self.scan=monotonic()
            if models != self.models:
                self.models=models
                self.report(self.phase)
        row=repo.settings(self.conn); self.conn.commit()
        if row and row['version']!=self.attempted:
            self.attempted=row['version']; self.failure=None
            candidate_engine=None
            try:
                candidate=row_profile(row)
                if candidate!=self.active or (isinstance(self.engine,PersistentChildVoiceEngine) and self.engine.degraded):
                    self.report('WARMING')
                    candidate_engine=self._create(candidate)
                    candidate_engine.warm_up()
                    old=self.engine; self.engine=candidate_engine; candidate_engine=None
                    self.engine.phase_callback=self.report
                    self.active=candidate; old.close()
                self.applied=row['version']
            except (VoiceEngineError,AdminValidationError,OSError):
                self.failure='Konfigurasi baru gagal dimuat; suara sebelumnya dipertahankan.'
            finally:
                if candidate_engine is not None: candidate_engine.close()
            self.ready()
        elif self._heartbeat_connection is None and monotonic()-self.last>=5:
            self.report(self.phase)
        return self.engine

    def test_one(self):
        repo.expire_tests(self.conn)
        job=repo.claim_test(self.conn); self.conn.commit()
        if not job: return False
        candidate_engine=None
        try:
            candidate=row_profile(job)
            engine=self.engine
            if candidate!=self.active or (isinstance(self.engine,PersistentChildVoiceEngine) and self.engine.degraded):
                candidate_engine=self._create(candidate)
                engine=candidate_engine
                engine.phase_callback=self.report
            def before_play():
                waiting=repo.patients_waiting(self.conn); self.conn.commit()
                return not waiting
            played=engine.preview(EXAMPLE,before_play)
            repo.finish_test(self.conn,job['id'],'DIPUTAR' if played else 'DILEWATI',None if played else 'Panggilan pasien menunggu')
        except (VoiceEngineError,AdminValidationError,OSError):
            repo.finish_test(self.conn,job['id'],'GAGAL','Model atau audio uji gagal')
        finally:
            if candidate_engine is not None: candidate_engine.close()
        self.conn.commit(); self.ready(); return True

    def close(self):
        self.event_id=None
        self._stop.set(); self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=8)
        self.report('OFFLINE')
        # Koneksi pemilik lock masih hidup; jika thread tersangkut, jangan tulis
        # bersamaan. Status kedaluwarsa akan menunjukkan kondisi tak diketahui.
        if self._heartbeat_connection is not None and not self._thread.is_alive():
            self._publish_independent()
