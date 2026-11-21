"""Persistent synthesis subprocess and shared WAV playback, for optional engines."""
from dataclasses import replace
import json
import logging
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import wave
from .tts_engine import PersistentPiperVoiceEngine, VoiceEngineError, scale_pcm16
from ..config import PROJECT_ROOT

_LOG = logging.getLogger(__name__)


class PersistentChildVoiceEngine:
    engine_name = None
    label = 'Engine alternatif'
    process_module = None
    sample_rate = 24000

    def child_env(self):
        return dict(os.environ, PYTHONIOENCODING='utf-8')

    def __init__(self, base, candidate, *, player=None, fallback_factory=PersistentPiperVoiceEngine,
                 popen_factory=subprocess.Popen):
        self.config = replace(base,volume=candidate[2])
        self.options = dict(candidate[4])
        self.phase_callback = None
        self._fallback = fallback_factory(self.config, player=player)
        self._popen = popen_factory
        self._process = None
        self._lines = queue.Queue()
        self.using_legacy_fallback = False
        self.event_engine = self.engine_name
        self.degraded = False

    def _phase(self, phase):
        if self.phase_callback:
            self.phase_callback(phase)

    def _request(self, req):
        try:
            self._process.stdin.write(json.dumps(req)+'\n')
            self._process.stdin.flush()
            response = self._lines.get(timeout=self.config.timeout_seconds)
            if not response or json.loads(response).get('ok') is not True:
                raise VoiceEngineError(f'{self.label} tidak berhasil menghasilkan audio/model.')
        except (OSError,ValueError,TypeError,queue.Empty,AttributeError) as exc:
            raise VoiceEngineError(f'{self.label} gagal atau timeout.') from exc

    def _start(self):
        if self._process is not None and self._process.poll() is None:
            return
        self._stop()
        env = self.child_env()
        try:
            self._process = self._popen([sys.executable,'-u','-m',self.process_module],
                cwd=str(PROJECT_ROOT),env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                stderr=None,text=True,encoding='utf-8',bufsize=1,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            self._lines = queue.Queue()
            def read(process, lines):
                try:
                    for line in process.stdout:
                        lines.put(line)
                except (OSError,ValueError):
                    pass
                finally:
                    lines.put(None)
            threading.Thread(target=read,args=(self._process,self._lines),daemon=True).start()
            self._request(dict(self.options,root=str(self.config.model.parent.parent)))
        except (OSError,VoiceEngineError) as exc:
            self._stop()
            raise VoiceEngineError(f'{self.label} belum siap; periksa aset dan library pada speaker.') from exc

    def _stop(self):
        process,self._process = self._process,None
        if process is None: return
        try:
            if process.stdin: process.stdin.close()
            if process.poll() is None: process.terminate()
            try: process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill(); process.wait(timeout=2)
        except (OSError,ValueError,subprocess.TimeoutExpired):
            _LOG.warning('%s child tidak dapat ditutup normal.', self.label)
        finally:
            if process.stdout and process.poll() is not None: process.stdout.close()

    def _synthesize(self,message,path):
        if not isinstance(message,str) or not message.strip() or len(message)>500:
            raise VoiceEngineError('Teks pengumuman tidak valid.')
        try:
            self._start()
            self._request(dict(text=message,path=str(path)))
            with wave.open(str(path),'rb') as wav:
                size=wav.getnframes(); rate=wav.getframerate()
                data=wav.readframes(size)
                if not size or rate!=self.sample_rate or wav.getnchannels()!=1 or wav.getsampwidth()!=2 or len(data)!=size*2 or not any(data):
                    raise VoiceEngineError(f'WAV {self.label} tidak valid.')
        except (VoiceEngineError,OSError,EOFError,wave.Error) as exc:
            self._stop()
            raise VoiceEngineError(f'Sintesis {self.label} gagal.') from exc

    def warm_up(self):
        self._fallback.validate_request('Persiapan suara SIRASA.')
        with tempfile.TemporaryDirectory(prefix=f'sirasa_{self.engine_name}_warm_') as folder:
            path=Path(folder)/'warm.wav'
            self._synthesize('Persiapan suara SIRASA.',path)
            if self.config.volume!=100: scale_pcm16(path,Path(folder)/'scaled.wav',self.config.volume)

    def preview(self,message,before_play):
        return self._play(message,before_play,False)

    def preview_patient(self,message,before_play):
        return self._play(message,before_play,True)

    def _play(self,message,before_play,allow_fallback):
        self.event_engine=self.engine_name; self.using_legacy_fallback=False
        self._phase('SYNTHESIZING')
        with tempfile.TemporaryDirectory(prefix=f'sirasa_{self.engine_name}_') as folder:
            path=Path(folder)/'audio.wav'
            try:
                if allow_fallback and self.degraded:
                    raise VoiceEngineError(f'{self.label} dalam mode fallback.')
                self._synthesize(message,path)
            except VoiceEngineError:
                if not allow_fallback: raise
                if not self.degraded:
                    _LOG.warning('%s sintesis gagal; fallback Piper sebelum playback hingga konfigurasi diterapkan ulang.', self.label)
                self.degraded=True
                self.event_engine='piper'; self.using_legacy_fallback=True
                self._phase('SYNTHESIZING')
                self._fallback.phase_callback=self._phase
                return self._fallback.preview(message,before_play)
            if not before_play(): return False
            self._phase('PLAYING')
            # Never retry after this point, including playback error.
            self._fallback.play_wav(path)
            return True

    def close(self):
        self._stop(); self._fallback.close()
