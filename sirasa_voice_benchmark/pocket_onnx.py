"""DEV-023F: cold CLI benchmark PocketTTS.cpp; no app, database or playback."""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import platform
import statistics
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from .benchmark import ROOT, SAMPLES, MemorySampler, inspect_wav, pcm16

MODEL_FILES = ('flow_lm_flow_int8.onnx', 'flow_lm_main_int8.onnx',
               'mimi_decoder_int8.onnx', 'mimi_encoder.onnx', 'text_conditioner.onnx',
               'tokenizer.model')
RATE = 24000  # documented PocketTTS.cpp --stdout format


def parser():
    p = argparse.ArgumentParser(description='SIRASA DEV-023F | Pocket ONNX cold CLI benchmark')
    p.add_argument('--exe', type=Path, required=True, help='Executable PocketTTS.cpp lokal')
    p.add_argument('--model-dir', type=Path, default=ROOT/'assets'/'tts'/'pocket_onnx'/'onnx')
    p.add_argument('--voice-file', type=Path, required=True, help='WAV referensi dengan izin')
    p.add_argument('--threads', type=int, choices=range(1, 9), default=2)
    p.add_argument('--eos', type=float, choices=(-6., -5.5, -5., -4.5, -4., -3., -2.), default=-5.)
    p.add_argument('--tail-frames', type=int, choices=range(1, 17), default=8)
    p.add_argument('--lsd-steps', type=int, choices=range(1, 11), default=1)
    p.add_argument('--temperature', type=float, default=.7)
    p.add_argument('--timeout', type=int, default=120, help='Detik per proses CLI')
    p.add_argument('--repeat', type=int, choices=range(1, 6), default=1)
    p.add_argument('--output', type=Path, default=ROOT/'voice_benchmark_results')
    return p


class NativePocket:
    def __init__(self, args):
        self.exe = args.exe.expanduser().resolve()
        self.models = args.model_dir.expanduser().resolve()
        self.voice = args.voice_file.expanduser().resolve()
        self.timeout = args.timeout
        if not self.exe.is_file():
            raise ValueError(f'Executable belum tersedia: {self.exe}. Lihat README DEV-023F.')
        if self.voice.suffix.lower() != '.wav' or not self.voice.is_file() or self.voice.stat().st_size == 0:
            raise ValueError('Pilih WAV referensi lokal berizin yang tersedia.')
        missing = [name for name in MODEL_FILES if not (self.models/name).is_file() or
                   (self.models/name).stat().st_size == 0]
        if missing:
            raise ValueError(f'Aset belum lengkap di {self.models}: {", ".join(missing)}')
        self.command = [str(self.exe), '--precision', 'int8', '--models-dir', str(self.models),
                        '--tokenizer', str(self.models/'tokenizer.model'), '--voices-dir', str(self.voice.parent),
                        '--threads', str(args.threads), '--eos-threshold', str(args.eos),
                        '--eos-extra', str(args.tail_frames), '--lsd-steps', str(args.lsd_steps),
                        '--temperature', str(args.temperature), '--no-cache', '--stdout']

    def synthesize(self, text, path):
        import numpy as np
        # stdout hanya float32 little-endian; stderr dipertahankan untuk diagnosis.
        # subprocess.run membunuh dan menunggu child pada timeout/interrupt.
        log = path.with_suffix('.runtime.log')
        with log.open('wb') as stderr:
            try:
                # Native CLI joins --voices-dir and the positional voice name itself.
                proc = subprocess.run([*self.command, text, self.voice.name], cwd=self.exe.parent,
                                      stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=stderr,
                                      timeout=self.timeout, check=False, shell=False)
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError(f'Pocket native timeout {self.timeout}s; lihat {log.name}') from exc
        if proc.returncode:
            raise RuntimeError(f'Pocket native exit {proc.returncode}; lihat {log.name}')
        if not proc.stdout or len(proc.stdout) % 4:
            raise ValueError(f'PCM float32 kosong/tidak lengkap; lihat {log.name}')
        audio = np.frombuffer(proc.stdout, dtype='<f4')
        if not np.isfinite(audio).all() or np.max(np.abs(audio)) > 4:
            raise ValueError(f'PCM tidak valid atau stdout berisi log; lihat {log.name}')
        pcm16(path, audio, RATE)


def run(args, factory=NativePocket):
    if not math.isfinite(args.temperature) or not 0 <= args.temperature <= 1.5:
        raise ValueError('--temperature harus 0–1.5.')
    if not 1 <= args.timeout <= 600:
        raise ValueError('--timeout harus 1–600 detik.')
    folder = args.output.resolve()/f'{datetime.now():%Y%m%d_%H%M%S_%f}_pocket_onnx_cold'
    folder.mkdir(parents=True, exist_ok=False)
    report = dict(engine='pocket-onnx', profile='indonesian_6l_int8', measurement_mode='cold_cli_no_cache',
                  platform=platform.platform(), python=sys.version.split()[0], logical_cpus=os.cpu_count(),
                  cpu_threads_requested=args.threads, voice_file=args.voice_file.name, eos_threshold=args.eos,
                  tail_frames=args.tail_frames, lsd_steps=args.lsd_steps, temperature=args.temperature,
                  timeout_seconds=args.timeout, init_seconds=None, warm_median_seconds=None,
                  warm_max_seconds=None, warm_median_rtf=None, download_permitted=False,
                  status='FAILED', error=None, samples=[])
    print(f'SIRASA | POCKET ONNX COLD CLI\nHasil: {folder}', flush=True)
    with MemorySampler() as memory:
        try:
            t = time.perf_counter()
            engine = factory(args)
            report['preflight_seconds'] = round(time.perf_counter()-t, 4)
            for repeat in range(1, args.repeat+1):
                for name, text in SAMPLES:
                    path = folder/f'{name}_r{repeat}.wav'
                    t = time.perf_counter()
                    engine.synthesize(text, path)
                    duration, rate = inspect_wav(path)
                    elapsed = time.perf_counter()-t
                    row = dict(file=path.name, text=text, repeat=repeat, phase='cold',
                               synthesis_seconds=round(elapsed,4), audio_seconds=round(duration,4),
                               rtf=round(elapsed/duration,4), sample_rate=rate)
                    report['samples'].append(row)
                    print(f'{path.name:24} {elapsed:7.2f}s | WAV {duration:6.2f}s | RTF {elapsed/duration:.3f}', flush=True)
            report['status'] = 'OK'
        except KeyboardInterrupt:
            report['error'] = 'Dibatalkan pengguna.'
        except Exception as exc:
            report['error'] = f'{type(exc).__name__}: {exc}'
    rows = report['samples']
    report['sampled_peak_rss_mib'] = memory.mib
    report['cold_median_seconds'] = statistics.median(r['synthesis_seconds'] for r in rows) if rows else None
    report['cold_max_seconds'] = max((r['synthesis_seconds'] for r in rows), default=None)
    report['cold_median_rtf'] = statistics.median(r['rtf'] for r in rows) if rows else None
    (folder/'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    with (folder/'samples.csv').open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=('file','text','repeat','phase','synthesis_seconds','audio_seconds','rtf','sample_rate'))
        writer.writeheader(); writer.writerows(rows)
    print(f"Status: {report['status']} | cold median: {report['cold_median_seconds']}s | peak RSS: {memory.mib} MiB")
    if report['error']:
        print(report['error'], file=sys.stderr)
    print(f'Report: {folder / "report.json"}')
    return report, folder


def main(argv=None):
    try:
        report, _ = run(parser().parse_args(argv))
        return 0 if report['status'] == 'OK' else 1
    except (ValueError, OSError) as exc:
        print(f'Benchmark gagal: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
