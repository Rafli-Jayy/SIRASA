"""Sintesis lokal Supertonic 3, protokol JSON lines. Tanpa DB atau playback."""
import contextlib
import json
import sys
import wave
from pathlib import Path
from .sherpa_assets import SAMPLE_RATE, model_files


class SherpaAudioError(ValueError):
    """Validasi audio dengan pesan statis yang aman untuk log worker."""


def load(request):
    import sherpa_onnx
    files = model_files(Path(request['root']))
    config = sherpa_onnx.OfflineTtsConfig(
        model=sherpa_onnx.OfflineTtsModelConfig(
            supertonic=sherpa_onnx.OfflineTtsSupertonicModelConfig(
                **{key: str(path) for key, path in files.items()}),
            num_threads=request['threads'], provider='cpu', debug=False))
    if not config.validate():
        raise ValueError('Konfigurasi Supertonic tidak valid.')
    tts = sherpa_onnx.OfflineTts(config)
    generation = sherpa_onnx.GenerationConfig()
    generation.sid = request['sid']
    generation.speed = request['speed']
    generation.num_steps = request['steps']
    generation.extra = {'lang': 'id'}
    return tts, generation


def synthesize(tts, generation, request):
    import numpy as np
    audio = tts.generate(request['text'], generation)
    values = np.asarray(audio.samples, dtype=np.float32).reshape(-1)
    if audio.sample_rate != SAMPLE_RATE:
        raise SherpaAudioError(f'Sample rate Supertonic tidak sesuai paket {SAMPLE_RATE} Hz.')
    if not values.size or not np.isfinite(values).all() or not values.any():
        raise SherpaAudioError('Audio Supertonic kosong, senyap, atau tidak finite.')
    pcm = (np.clip(values, -1, 1) * 32767).astype('<i2')
    if not pcm.any():
        raise SherpaAudioError('Audio Supertonic senyap setelah konversi PCM16.')
    with wave.open(request['path'], 'wb') as out:
        out.setparams((1, 2, SAMPLE_RATE, 0, 'NONE', 'not compressed'))
        out.writeframes(pcm.tobytes())


def run():
    protocol = sys.stdout
    def reply(ok):
        print(json.dumps({'ok': ok}), file=protocol, flush=True)
    with contextlib.redirect_stdout(sys.stderr):
        try:
            tts, generation = load(json.loads(sys.stdin.readline()))
            reply(True)
        except Exception as exc:
            print('Sherpa init:', type(exc).__name__, file=sys.stderr, flush=True)
            reply(False)
            return 1
        for line in sys.stdin:
            try:
                synthesize(tts, generation, json.loads(line))
                reply(True)
            except SherpaAudioError as exc:
                print('Sherpa synthesis:', str(exc), file=sys.stderr, flush=True)
                reply(False)
                return 1
            except Exception as exc:
                print('Sherpa synthesis:', type(exc).__name__, file=sys.stderr, flush=True)
                reply(False)
                return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(run())
