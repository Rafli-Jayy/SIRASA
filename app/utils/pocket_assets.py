"""Daftar aset Pocket produksi yang sudah diuji pengguna; tidak mengunduh apa pun."""
from pathlib import Path
from importlib.util import find_spec
from ..config import PROJECT_ROOT

MODEL = 'indonesian-6l'
MODEL_REPO = 'anak10thn/pocket-tts-indonesian'
MODEL_REV = '17257664e384561c957b02ac92edd1a24807f0e5'
MODEL_FILE = 'indonesian_6l.yaml'
MODEL_CONFIG = f'hf://{MODEL_REPO}/{MODEL_FILE}@{MODEL_REV}'
VOICE_REPO = 'kyutai/tts-voices'
VOICE_REV = 'a73033b41726c0ae2f11647b426f04088ef8bb60'
VOICES = {'casual': 'alba-mackenna/casual.wav', 'announcer': 'alba-mackenna/announcer.wav'}
CACHE = PROJECT_ROOT / 'voice_benchmark_cache' / 'hf'


def cached(repo, revision, filename):
    return CACHE / 'hub' / ('models--' + repo.replace('/', '--')) / 'snapshots' / revision / filename


def voice_path(root, voice):
    if voice in VOICES:
        path = cached(VOICE_REPO, VOICE_REV, VOICES[voice])
    elif voice.startswith('local:'):
        directory = (root / 'pocket' / 'voices').resolve()
        path = directory / voice[6:]
        if path.resolve().parent != directory:
            raise ValueError('Referensi di luar folder suara.')
    else:
        raise ValueError('Profil suara tidak dikenal.')
    if not path.is_file():
        raise ValueError('Referensi suara belum tersedia.')
    return path


def discover(root):
    # Ini hanya inventaris lokal; validasi bobot dan silent warm-up saat aktivasi.
    if not all(find_spec(m) is not None for m in ('torch','pocket_tts','huggingface_hub','numpy')):
        return []
    if not cached(MODEL_REPO, MODEL_REV, MODEL_FILE).is_file():
        return []
    names = list(VOICES)
    directory = root / 'pocket' / 'voices'
    names += ['local:' + p.name for p in sorted(directory.glob('*.wav'))]
    available = []
    import re
    for name in names:
        if name.startswith('local:') and ('..' in name or not re.fullmatch(r'local:[A-Za-z0-9][A-Za-z0-9_.-]{0,100}\.wav', name)):
            continue
        try:
            voice_path(root,name)
        except (OSError,ValueError):
            continue
        available.append(name)
    return [dict(name=MODEL,engine='pocket',quality='6L',sample_rate=24000,voices=available)] if available else []
