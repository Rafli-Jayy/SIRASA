"""Uji sintetis CPU. Tidak mengimpor worker, .env, atau database."""
from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import statistics
import sys
import threading
import time
import wave
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
POCKET_CONFIG = 'hf://anak10thn/pocket-tts-indonesian/indonesian_6l.yaml@17257664e384561c957b02ac92edd1a24807f0e5'
POCKET_MODELS = {
    '6l': POCKET_CONFIG,
    '24l': 'hf://anak10thn/pocket-tts-indonesian/indonesian_24l.yaml@635cde7a28301861b120f57ec4dda8525073017c',
}
POCKET_VOICES = {
    'casual': 'alba-mackenna/casual.wav',
    'announcer': 'alba-mackenna/announcer.wav',
}
POCKET_VOICE_REV = 'a73033b41726c0ae2f11647b426f04088ef8bb60'
MMS_MODEL = 'facebook/mms-tts-ind'
SHERPA_MODEL = 'sherpa-onnx-supertonic-3-tts-int8-2026-05-11'
SHERPA_FILES = {
    'duration_predictor': 'duration_predictor.int8.onnx',
    'text_encoder': 'text_encoder.int8.onnx',
    'vector_estimator': 'vector_estimator.int8.onnx',
    'vocoder': 'vocoder.int8.onnx',
    'tts_json': 'tts.json',
    'unicode_indexer': 'unicode_indexer.bin',
    'voice_style': 'voice.bin',
}
SAMPLES = (
    ('loket_001', 'Nomor antrean, nol nol satu. Silakan menuju Loket satu.'),
    ('loket_025', 'Nomor antrean, nol dua lima. Silakan menuju Loket dua.'),
    ('poli_108', 'Nomor antrean, satu nol delapan. Silakan menuju Ruang Dokter tiga.'),
    ('poli_097', 'Nomor antrean, nol sembilan tujuh. Silakan menuju Ruang Dokter empat.'),
)


class MemorySampler:
    """Peak RSS proses + anak, sampel 50 ms. Bukan RAM sistem atau PSS."""
    def __init__(self):
        self.peak = None
        self.stop = threading.Event()
        self.thread = None
        try:
            import psutil
        except ImportError:
            self.process = None
            return
        self.psutil = psutil
        self.process = psutil.Process()

    def sample(self):
        if self.process is None:
            return
        try:
            processes = [self.process, *self.process.children(recursive=True)]
            total = 0
            for proc in processes:
                try:
                    total += proc.memory_info().rss
                except self.psutil.Error:
                    continue
            self.peak = max(self.peak or 0, total)
        except self.psutil.Error:
            pass

    def __enter__(self):
        if self.process is not None:
            self.sample()
            def poll():
                while not self.stop.wait(0.05):
                    self.sample()
            self.thread = threading.Thread(target=poll, daemon=True)
            self.thread.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        if self.thread:
            self.thread.join()
        self.sample()

    @property
    def mib(self):
        return round(self.peak / 1048576, 2) if self.peak is not None else None


def pcm16(path, audio, rate):
    import numpy as np
    values = np.asarray(audio, dtype=np.float32).reshape(-1)
    if not values.size or not np.isfinite(values).all():
        raise ValueError('Audio kosong atau tidak valid.')
    samples = (np.clip(values, -1, 1) * 32767).astype('<i2')
    with wave.open(str(path), 'wb') as wav:
        wav.setparams((1, 2, int(rate), 0, 'NONE', 'not compressed'))
        wav.writeframes(samples.tobytes())


def inspect_wav(path):
    with wave.open(str(path), 'rb') as wav:
        count, rate = wav.getnframes(), wav.getframerate()
        channels, width = wav.getnchannels(), wav.getsampwidth()
        if count <= 0 or rate <= 0 or channels != 1 or width != 2:
            raise ValueError('WAV harus mono PCM16 dan tidak kosong.')
        data = wav.readframes(count)
        if len(data) != count * channels * width or not any(data):
            raise ValueError('WAV terpotong atau seluruh sampel nol.')
        return count / rate, rate


class Piper:
    def __init__(self, args):
        # Pakai adapter produksi 023A tanpa speak(), warm_up(), atau playback.
        from app.utils.tts_engine import PiperConfig, PersistentPiperVoiceEngine
        assets = Path(args.assets).resolve()
        model = assets / 'models' / args.model
        self.engine = PersistentPiperVoiceEngine(PiperConfig(
            assets / 'bin' / 'piper.exe', model, args.length_scale, 120))
        self.engine.config.validate()
        self.engine.start()

    def synthesize(self, text, path):
        # Tidak fallback diam-diam: bila persistent gagal, hasil benchmark gagal.
        self.engine.synthesize_wav(text, path)

    def close(self):
        self.engine.close()


class MMS:
    def __init__(self, args):
        import torch
        from transformers import AutoTokenizer, VitsModel
        self.torch = torch
        torch.set_num_threads(args.threads)
        self.tokenizer = AutoTokenizer.from_pretrained(MMS_MODEL, local_files_only=not args.allow_download,
                                                        trust_remote_code=False)
        self.model = VitsModel.from_pretrained(MMS_MODEL, local_files_only=not args.allow_download,
                                               use_safetensors=True).to('cpu').eval()

    def synthesize(self, text, path):
        self.torch.manual_seed(42)
        inputs = self.tokenizer(text, return_tensors='pt')
        with self.torch.inference_mode():
            audio = self.model(**inputs).waveform.detach().cpu().numpy()
        pcm16(path, audio, self.model.config.sampling_rate)

    def close(self):
        pass


class Pocket:
    def __init__(self, args):
        import torch
        from huggingface_hub import hf_hub_download
        from pocket_tts import TTSModel
        torch.set_num_threads(args.threads)
        self.torch = torch
        # Referensi suara publik yang dirilis CC BY 4.0, bukan rekaman pasien.
        voice = args.pocket_voice_file
        if voice is None:
            voice = hf_hub_download('kyutai/tts-voices', POCKET_VOICES[args.pocket_voice],
                                    revision=POCKET_VOICE_REV, local_files_only=not args.allow_download)
        self.frames_after_eos = args.pocket_tail_frames
        self.model = TTSModel.load_model(config=POCKET_MODELS[args.pocket_model], eos_threshold=args.pocket_eos)
        self.state = self.model.get_state_for_audio_prompt(str(voice))

    def synthesize(self, text, path):
        self.torch.manual_seed(42)
        # Pocket menggunakan thread autoregressive internal. Inference mode
        # bersifat thread-local dan tensor inference tidak dapat dimutasi
        # oleh thread biasa. no_grad tetap menonaktifkan autograd di sini.
        with self.torch.no_grad():
            audio = self.model.generate_audio(
                self.state, text, frames_after_eos=self.frames_after_eos
            ).detach().cpu().numpy()
        pcm16(path, audio, self.model.sample_rate)

    def close(self):
        pass


class Sherpa:
    """Supertonic 3 INT8 lokal, tanpa playback atau unduhan otomatis."""
    def __init__(self, args):
        folder = (args.sherpa_model_dir or
                  Path(args.assets) / 'sherpa' / SHERPA_MODEL).expanduser().resolve()
        files = {key: folder / filename for key, filename in SHERPA_FILES.items()}
        missing = [path.name for path in files.values()
                   if not path.is_file() or path.stat().st_size == 0]
        if missing:
            raise ValueError(f'Aset Sherpa belum lengkap di {folder}: {", ".join(missing)}. '
                             'Ekstrak paket Supertonic 3 resmi sesuai README.')
        import sherpa_onnx
        if not hasattr(sherpa_onnx, 'OfflineTtsSupertonicModelConfig') or not hasattr(sherpa_onnx, 'GenerationConfig'):
            raise RuntimeError('API Supertonic tidak tersedia. Gunakan sherpa-onnx==1.13.8.')
        config = sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                supertonic=sherpa_onnx.OfflineTtsSupertonicModelConfig(
                    **{key: str(path) for key, path in files.items()}),
                num_threads=args.threads, provider='cpu', debug=False))
        if not config.validate():
            raise ValueError('Konfigurasi Supertonic ditolak oleh Sherpa-ONNX.')
        self.tts = sherpa_onnx.OfflineTts(config)
        self.config = sherpa_onnx.GenerationConfig()
        self.config.sid = args.sherpa_sid
        self.config.speed = args.sherpa_speed
        self.config.num_steps = args.sherpa_steps
        self.config.extra = {'lang': 'id'}

    def synthesize(self, text, path):
        audio = self.tts.generate(text, self.config)
        pcm16(path, audio.samples, audio.sample_rate)

    def close(self):
        self.tts = None


ENGINES = {'piper': Piper, 'mms': MMS, 'pocket': Pocket, 'sherpa': Sherpa}


def parser():
    p = argparse.ArgumentParser(description='SIRASA DEV-023B-01D | Benchmark suara tanpa playback dan DB')
    p.add_argument('--engine', choices=ENGINES, required=True)
    p.add_argument('--assets', default=str(ROOT / 'assets' / 'tts'))
    p.add_argument('--model', default='id_ID-news_tts-medium.onnx', help='Nama ONNX Piper (bukan path)')
    p.add_argument('--length-scale', type=float, default=1.1)
    p.add_argument('--threads', type=int, choices=range(1, 9), default=2, metavar='1-8')
    p.add_argument('--pocket-model', choices=POCKET_MODELS, default='6l', help='Pocket: varian model')
    voices = p.add_mutually_exclusive_group()
    voices.add_argument('--pocket-voice', choices=POCKET_VOICES, default='casual',
                        help='Pocket: profil referensi publik')
    voices.add_argument('--pocket-voice-file', type=Path, help='Pocket: WAV lokal berizin untuk referensi')
    p.add_argument('--pocket-eos', type=float, choices=(-6.0, -5.5, -5.0, -4.5, -4.0), default=-6.0,
                   help='Pocket: ambang EOS; nilai kurang negatif menunda deteksi akhir')
    p.add_argument('--pocket-tail-frames', type=int, choices=range(1, 17), metavar='1-16', default=None,
                   help='Pocket: frame tambahan setelah EOS; default otomatis')
    p.add_argument('--sherpa-model-dir', type=Path, help='Folder hasil ekstrak Supertonic 3 INT8')
    p.add_argument('--sherpa-sid', type=int, choices=range(10), default=None, metavar='0-9')
    p.add_argument('--sherpa-speed', type=float, default=None, help='Kecepatan 0.5–2.0 (default 1.0)')
    p.add_argument('--sherpa-steps', type=int, choices=range(1, 17), default=None, metavar='1-16')
    p.add_argument('--repeat', type=int, choices=range(1, 6), default=2, metavar='1-5')
    p.add_argument('--allow-download', action='store_true', help='Izinkan download model alternatif pada run ini')
    p.add_argument('--output', type=Path, default=ROOT / 'voice_benchmark_results')
    return p


def run(args, factory=None):
    if Path(args.model).name != args.model or '/' in args.model or '\\' in args.model or not args.model.endswith('.onnx'):
        raise ValueError('--model harus berupa nama file .onnx saja.')
    if not 0.5 <= args.length_scale <= 2.0:
        raise ValueError('--length-scale harus 0.5–2.0.')
    if args.engine != 'pocket' and (args.pocket_eos != -6.0 or args.pocket_tail_frames is not None
                                    or args.pocket_model != '6l' or args.pocket_voice != 'casual'
                                    or args.pocket_voice_file is not None):
        raise ValueError('Opsi pocket hanya untuk --engine pocket.')
    if args.pocket_voice_file is not None:
        args.pocket_voice_file = args.pocket_voice_file.expanduser().resolve()
        if args.pocket_voice_file.suffix.lower() != '.wav' or not args.pocket_voice_file.is_file():
            raise ValueError('Referensi suara harus berupa file WAV lokal yang tersedia.')
    sherpa_options = (args.sherpa_model_dir, args.sherpa_sid, args.sherpa_speed, args.sherpa_steps)
    if args.engine != 'sherpa' and any(value is not None for value in sherpa_options):
        raise ValueError('Opsi Sherpa hanya untuk --engine sherpa.')
    if args.engine == 'sherpa':
        if args.allow_download:
            raise ValueError('Sherpa memakai aset lokal; unduh manual sesuai README, tanpa --allow-download.')
        args.sherpa_sid = 0 if args.sherpa_sid is None else args.sherpa_sid
        args.sherpa_speed = 1.0 if args.sherpa_speed is None else args.sherpa_speed
        args.sherpa_steps = 8 if args.sherpa_steps is None else args.sherpa_steps
        if not 0.5 <= args.sherpa_speed <= 2.0:
            raise ValueError('--sherpa-speed harus 0.5–2.0.')
    args.output.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    tag = args.engine
    if args.engine == 'pocket':
        tag += '_' + args.pocket_model + '_' + ('local' if args.pocket_voice_file else args.pocket_voice)
    if args.engine == 'sherpa':
        tag += f'_sid{args.sherpa_sid}'
    folder = args.output.resolve() / f'{stamp}_{tag}'
    folder.mkdir(exist_ok=False)
    # Cache percobaan sendiri; tidak mengubah .env atau cache pengguna global.
    os.environ['HF_HOME'] = str(ROOT / 'voice_benchmark_cache' / 'hf')
    os.environ['HF_HUB_OFFLINE'] = '0' if args.allow_download else '1'
    os.environ['TRANSFORMERS_OFFLINE'] = os.environ['HF_HUB_OFFLINE']
    result = {'engine': args.engine, 'profile': args.model if args.engine == 'piper' else
              (MMS_MODEL if args.engine == 'mms' else
               SHERPA_MODEL if args.engine == 'sherpa' else POCKET_MODELS[args.pocket_model]),
              'platform': platform.platform(), 'python': sys.version.split()[0],
              'logical_cpus': os.cpu_count(), 'cpu_threads_requested': args.threads if args.engine != 'piper' else None,
              'piper_length_scale': args.length_scale if args.engine == 'piper' else None,
              'pocket_model': args.pocket_model if args.engine == 'pocket' else None,
              'pocket_voice': (('local:' + args.pocket_voice_file.name) if args.pocket_voice_file else
                               'hf://kyutai/tts-voices/' + POCKET_VOICES[args.pocket_voice] + '@' + POCKET_VOICE_REV)
                               if args.engine == 'pocket' else None,
              'pocket_eos_threshold': args.pocket_eos if args.engine == 'pocket' else None,
              'pocket_tail_frames': args.pocket_tail_frames if args.engine == 'pocket' else None,
              'sherpa_sid': args.sherpa_sid if args.engine == 'sherpa' else None,
              'sherpa_speed': args.sherpa_speed if args.engine == 'sherpa' else None,
              'sherpa_steps': args.sherpa_steps if args.engine == 'sherpa' else None,
              'sherpa_language': 'id' if args.engine == 'sherpa' else None,
              'download_permitted': args.allow_download, 'init_seconds': None, 'samples': [],
              'status': 'FAILED', 'error': None}
    print(f'\nSIRASA | BENCHMARK {args.engine.upper()}\nHasil: {folder}', flush=True)
    engine = None
    with MemorySampler() as memory:
        try:
            started = time.perf_counter()
            engine = (factory or ENGINES[args.engine])(args)
            result['init_seconds'] = round(time.perf_counter() - started, 4)
            for repeat in range(1, args.repeat + 1):
                for name, text in SAMPLES:
                    path = folder / f'{name}_r{repeat}.wav'
                    started = time.perf_counter()
                    engine.synthesize(text, path)
                    duration, rate = inspect_wav(path)
                    elapsed = time.perf_counter() - started
                    row = {'file': path.name, 'text': text, 'repeat': repeat,
                           'phase': 'first' if not result['samples'] else 'warm',
                           'synthesis_seconds': round(elapsed, 4), 'audio_seconds': round(duration, 4),
                           'rtf': round(elapsed / duration, 4), 'sample_rate': rate}
                    result['samples'].append(row)
                    print(f"{path.name:24} {elapsed:7.2f}s | WAV {duration:6.2f}s | RTF {elapsed/duration:.3f}", flush=True)
            result['status'] = 'OK'
        except KeyboardInterrupt:
            result['error'] = 'Dibatalkan pengguna.'
        except Exception as exc:
            result['error'] = f'{type(exc).__name__}: {exc}'
        finally:
            if engine is not None:
                try:
                    engine.close()
                except Exception as exc:
                    result['status'] = 'FAILED'
                    result['error'] = result['error'] or f'Cleanup: {exc}'
    result['sampled_peak_rss_mib'] = memory.mib
    warm = [r for r in result['samples'] if r['phase'] == 'warm']
    result['warm_median_seconds'] = statistics.median(r['synthesis_seconds'] for r in warm) if warm else None
    result['warm_max_seconds'] = max((r['synthesis_seconds'] for r in warm), default=None)
    result['warm_median_rtf'] = statistics.median(r['rtf'] for r in warm) if warm else None
    (folder / 'report.json').write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    fields = ('file','text','repeat','phase','synthesis_seconds','audio_seconds','rtf','sample_rate')
    with (folder / 'samples.csv').open('w', encoding='utf-8-sig', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(result['samples'])
    print(f"Status: {result['status']} | init: {result['init_seconds']}s | warm median: {result['warm_median_seconds']}s | peak RSS: {memory.mib} MiB")
    if result['error']:
        print(result['error'], file=sys.stderr)
    print(f'Report: {folder / "report.json"}')
    return result, folder


def main(argv=None):
    try:
        result, _ = run(parser().parse_args(argv))
        return 0 if result['status'] == 'OK' else 1
    except (ValueError, OSError) as exc:
        print(f'Benchmark gagal: {exc}', file=sys.stderr)
        return 2
