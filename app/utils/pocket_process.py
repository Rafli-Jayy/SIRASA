"""Child isolated: stdin JSON, stdout protocol; no database or speaker."""
import contextlib
import json
import sys
import wave
from pathlib import Path


def run():
    protocol = sys.stdout
    # Third-party progress/logs must not contaminate the line protocol.
    def reply(ok):
        print(json.dumps({'ok': ok}), file=protocol, flush=True)
    with contextlib.redirect_stdout(sys.stderr):
        try:
            from .pocket_assets import MODEL_CONFIG, voice_path
            request = json.loads(sys.stdin.readline())
            import torch
            import numpy as np
            from pocket_tts import TTSModel
            torch.set_num_threads(request['threads'])
            model = TTSModel.load_model(config=MODEL_CONFIG, eos_threshold=request['eos'])
            state = model.get_state_for_audio_prompt(str(voice_path(Path(request['root']),request['voice'])))
            tail = request['tail']
            reply(True)
        except Exception as exc:
            print('Pocket init:', type(exc).__name__, file=sys.stderr, flush=True)
            reply(False)
            return 1
        for line in sys.stdin:
            try:
                req = json.loads(line)
                torch.manual_seed(42)
                with torch.no_grad():
                    audio = model.generate_audio(state,req['text'],frames_after_eos=tail).detach().cpu().numpy()
                values = np.asarray(audio,dtype=np.float32).reshape(-1)
                if not values.size or not np.isfinite(values).all() or not values.any():
                    raise ValueError('Audio kosong')
                pcm = (np.clip(values,-1,1)*32767).astype('<i2')
                with wave.open(req['path'],'wb') as out:
                    out.setparams((1,2,int(model.sample_rate),0,'NONE','not compressed'))
                    out.writeframes(pcm.tobytes())
                reply(True)
            except Exception as exc:
                print('Pocket synthesis:',type(exc).__name__,file=sys.stderr,flush=True)
                reply(False)
                return 1  # State possibly corrupted; never reuse.
    return 0


if __name__ == '__main__':
    raise SystemExit(run())
