import contextlib
import io
import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch
from . import benchmark as b


class FakeEngine:
    def __init__(self, args):
        self.closed = False

    def synthesize(self, text, path):
        with wave.open(str(path), 'wb') as f:
            f.setparams((1, 2, 8000, 0, 'NONE', ''))
            f.writeframes(b'\x01\x00' * 4000)

    def close(self):
        self.closed = True


class BenchmarkTests(unittest.TestCase):
    def test_report(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ', clear=False), contextlib.redirect_stdout(io.StringIO()):
            args = b.parser().parse_args(['--engine', 'piper', '--repeat', '2', '--output', tmp])
            engine = FakeEngine(args)
            report, folder = b.run(args, lambda _: engine)
            self.assertTrue(engine.closed)
            self.assertEqual(report['status'], 'OK')
            self.assertEqual(len(report['samples']), 8)
            self.assertEqual(report['samples'][0]['phase'], 'first')
            self.assertTrue(all(r['phase']=='warm' for r in report['samples'][1:]))
            self.assertAlmostEqual(report['samples'][0]['audio_seconds'], .5)
            self.assertEqual(json.loads((folder/'report.json').read_text())['status'], 'OK')
            self.assertEqual(len(list(folder.glob('*.wav'))), 8)
            self.assertTrue((folder/'samples.csv').exists())
            self.assertEqual(__import__('os').environ['HF_HUB_OFFLINE'], '1')
            _, folder2 = b.run(args, FakeEngine)
            self.assertNotEqual(folder, folder2)

    def test_failure(self):
        class Broken(FakeEngine):
            def synthesize(self, text, path):
                raise RuntimeError('test failure')
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ', clear=False), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            args = b.parser().parse_args(['--engine', 'mms', '--output', tmp])
            engine = Broken(args)
            report, folder = b.run(args, lambda _: engine)
            self.assertTrue(engine.closed)
            self.assertEqual(report['status'], 'FAILED')
            self.assertEqual(report['samples'], [])
            self.assertIn('test failure', report['error'])
            self.assertTrue((folder/'report.json').exists())

    def test_bad_model_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = b.parser().parse_args(['--engine','piper','--model','../x.onnx','--output',tmp])
            with self.assertRaises(ValueError):
                b.run(args, FakeEngine)
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_silent_wav_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'silent.wav'
            with wave.open(str(path),'wb') as f:
                f.setparams((1,2,8000,0,'NONE',''))
                f.writeframes(b'\x00\x00'*100)
            with self.assertRaises(ValueError):
                b.inspect_wav(path)

    def test_pcm16(self):
        try:
            import numpy
        except ImportError:
            self.skipTest('numpy belum dipasang')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'sample.wav'
            b.pcm16(path, [0.1, -0.4, 2.0, -2.0], 16000)
            self.assertEqual(b.inspect_wav(path), (4/16000,16000))
            with self.assertRaises(ValueError):
                b.pcm16(path,[float('nan')],16000)

    def test_init_failure(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ', clear=False), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            args = b.parser().parse_args(['--engine', 'pocket', '--output', tmp, '--allow-download'])
            def broken(_):
                raise ImportError('library missing')
            report, _ = b.run(args, broken)
            self.assertIsNone(report['init_seconds'])
            self.assertTrue(report['download_permitted'])
            self.assertEqual(__import__('os').environ['HF_HUB_OFFLINE'], '0')

    def test_pocket_allows_threaded_tensor_mutation(self):
        try:
            import torch
            import numpy
        except ImportError:
            self.skipTest('torch/numpy belum dipasang')
        import threading

        class ThreadedModel:
            sample_rate = 16000

            def generate_audio(self, state, text, *, frames_after_eos):
                self.tail_frames = frames_after_eos
                # Simulasikan cache yang dibuat caller, lalu diubah thread
                # internal. Dengan inference_mode lama, add_ akan gagal.
                self.grad_enabled = torch.is_grad_enabled()
                cache = torch.zeros(160)
                errors = []

                def generate():
                    try:
                        with torch.no_grad():
                            cache.add_(0.25)
                    except Exception as exc:
                        errors.append(exc)

                worker = threading.Thread(target=generate)
                worker.start()
                worker.join()
                if errors:
                    raise errors[0]
                return cache

        fake = b.Pocket.__new__(b.Pocket)
        fake.torch = torch
        fake.model = ThreadedModel()
        fake.state = {}
        fake.frames_after_eos = 8
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'pocket.wav'
            fake.synthesize('Nomor antrean', path)
            self.assertFalse(fake.model.grad_enabled)
            self.assertEqual(fake.model.tail_frames, 8)
            self.assertEqual(b.inspect_wav(path), (0.01, 16000))

    def test_pocket_tuning_report(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ', clear=False), contextlib.redirect_stdout(io.StringIO()):
            args = b.parser().parse_args(['--engine', 'pocket', '--repeat', '1', '--output', tmp,
                                          '--pocket-eos', '-5', '--pocket-tail-frames', '8'])
            report, folder = b.run(args, FakeEngine)
            self.assertEqual(report['pocket_eos_threshold'], -5.0)
            self.assertEqual(report['pocket_tail_frames'], 8)
            self.assertEqual(len(report['samples']), 4)
            self.assertEqual(json.loads((folder/'report.json').read_text())['pocket_tail_frames'], 8)

    def test_pocket_defaults_and_nonpocket_rejection(self):
        args = b.parser().parse_args(['--engine', 'pocket'])
        self.assertEqual(args.pocket_eos, -6.0)
        self.assertIsNone(args.pocket_tail_frames)
        with tempfile.TemporaryDirectory() as tmp:
            args = b.parser().parse_args(['--engine', 'piper', '--pocket-tail-frames', '8', '--output', tmp])
            with self.assertRaises(ValueError):
                b.run(args, FakeEngine)
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_pocket_presets_and_model_selection(self):
        from unittest.mock import MagicMock
        import sys
        torch, hub, pocket = MagicMock(), MagicMock(), MagicMock()
        hub.hf_hub_download.return_value = 'voice.wav'
        args = b.parser().parse_args(['--engine', 'pocket', '--pocket-model', '24l',
                                      '--pocket-voice', 'announcer', '--pocket-eos', '-5',
                                      '--pocket-tail-frames', '8'])
        with patch.dict(sys.modules, {'torch': torch, 'huggingface_hub': hub, 'pocket_tts': pocket}):
            adapter = b.Pocket(args)
        hub.hf_hub_download.assert_called_once_with('kyutai/tts-voices', 'alba-mackenna/announcer.wav',
                                                   revision=b.POCKET_VOICE_REV, local_files_only=True)
        pocket.TTSModel.load_model.assert_called_once_with(config=b.POCKET_MODELS['24l'], eos_threshold=-5.0)
        adapter.model.get_state_for_audio_prompt.assert_called_once_with('voice.wav')
        self.assertEqual(adapter.frames_after_eos, 8)

    def test_pocket_local_reference(self):
        from unittest.mock import MagicMock
        import sys
        torch, hub, pocket = MagicMock(), MagicMock(), MagicMock()
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ', clear=False), contextlib.redirect_stdout(io.StringIO()):
            voice = Path(tmp) / 'voice.wav'
            FakeEngine(None).synthesize('', voice)
            args = b.parser().parse_args(['--engine', 'pocket', '--pocket-voice-file', str(voice),
                                          '--output', tmp, '--repeat', '1'])
            report, folder = b.run(args, FakeEngine)
            self.assertEqual(report['pocket_voice'], 'local:voice.wav')
            self.assertEqual(report['pocket_model'], '6l')
            self.assertTrue(folder.name.endswith('_pocket_6l_local'))
            with patch.dict(sys.modules, {'torch': torch, 'huggingface_hub': hub, 'pocket_tts': pocket}):
                adapter = b.Pocket(args)
            hub.hf_hub_download.assert_not_called()
            adapter.model.get_state_for_audio_prompt.assert_called_once_with(str(voice.resolve()))

    def test_pocket_variant_report(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ', clear=False), contextlib.redirect_stdout(io.StringIO()):
            args = b.parser().parse_args(['--engine', 'pocket', '--pocket-model', '24l',
                                          '--pocket-voice', 'announcer', '--output', tmp, '--repeat', '1'])
            report, folder = b.run(args, FakeEngine)
            self.assertEqual(report['profile'], b.POCKET_MODELS['24l'])
            self.assertEqual(report['pocket_model'], '24l')
            self.assertIn('announcer.wav@', report['pocket_voice'])
            self.assertTrue(folder.name.endswith('_pocket_24l_announcer'))

    def test_pocket_invalid_reference_and_wrong_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            for options in (['--engine', 'pocket', '--pocket-voice-file', str(Path(tmp)/'missing.wav')],
                            ['--engine', 'piper', '--pocket-model', '24l'],
                            ['--engine', 'mms', '--pocket-voice', 'announcer']):
                args = b.parser().parse_args(options + ['--output', tmp])
                with self.assertRaises(ValueError):
                    b.run(args, FakeEngine)
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_pocket_voice_options_exclusive(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            b.parser().parse_args(['--engine', 'pocket', '--pocket-voice', 'announcer',
                                  '--pocket-voice-file', 'x.wav'])

    def test_piper_adapter_no_playback(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ', clear=False):
            args = b.parser().parse_args(['--engine','piper','--assets',tmp])
            with patch('app.utils.tts_engine.PersistentPiperVoiceEngine') as cls:
                adapter = b.Piper(args)
                fake = cls.return_value
                path = Path(tmp)/'test.wav'
                adapter.synthesize('Nomor antrean',path)
                adapter.close()
                fake.start.assert_called_once()
                fake.synthesize_wav.assert_called_once_with('Nomor antrean',path)
                fake.close.assert_called_once()
                fake.play_wav.assert_not_called()
                fake.speak.assert_not_called()

if __name__ == '__main__':
    unittest.main()
