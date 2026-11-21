"""Inventaris Supertonic 3 pada komputer speaker, tanpa unduhan."""
from importlib.util import find_spec

MODEL = 'sherpa-onnx-supertonic-3-tts-int8-2026-05-11'
FILES = {
    'duration_predictor': 'duration_predictor.int8.onnx',
    'text_encoder': 'text_encoder.int8.onnx',
    'vector_estimator': 'vector_estimator.int8.onnx',
    'vocoder': 'vocoder.int8.onnx',
    'tts_json': 'tts.json',
    'unicode_indexer': 'unicode_indexer.bin',
    'voice_style': 'voice.bin',
}
# Sample rate native paket model INT8 ini, sesuai benchmark pengguna.
SAMPLE_RATE = 44100
SPEAKERS = tuple(range(10))
DEFAULTS = dict(sid=0, speed=1.0, steps=8, threads=2)


def model_files(root):
    folder = root / 'sherpa' / MODEL
    # Model bundle is fixed, not a user-specified path.
    if folder.resolve() != root.resolve() / 'sherpa' / MODEL:
        raise ValueError('Folder Supertonic di luar lokasi aset.')
    files = {key: folder / name for key, name in FILES.items()}
    if any(p.resolve().parent != folder.resolve() or not p.is_file() or p.stat().st_size == 0 for p in files.values()):
        raise ValueError('Aset Supertonic 3 belum lengkap.')
    return files


def discover(root):
    try:
        if not all(find_spec(m) is not None for m in ('sherpa_onnx', 'numpy')):
            return []
        model_files(root)
    except (OSError, ValueError, ImportError):
        return []
    return [dict(name=MODEL, engine='sherpa', quality='INT8', sample_rate=SAMPLE_RATE,
                 speakers=10, speaker_ids=list(SPEAKERS))]
