"""Tes adapter Supertonic tanpa bobot ONNX atau audio perangkat."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from . import benchmark as b


class SherpaTests(unittest.TestCase):
    def assets(self, directory):
        folder = Path(directory) / 'model'
        folder.mkdir()
        for name in b.SHERPA_FILES.values():
            (folder / name).write_bytes(b'dummy')
        return folder

    def test_adapter_config_and_wav(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = self.assets(tmp)
            args = b.parser().parse_args(['--engine','sherpa','--sherpa-model-dir',str(folder),
                                          '--sherpa-sid','6','--sherpa-speed','1.2','--sherpa-steps','8','--threads','4'])
            api = MagicMock()
            api.OfflineTtsConfig.return_value.validate.return_value = True
            api.GenerationConfig.return_value = SimpleNamespace()
            api.OfflineTts.return_value.generate.return_value = SimpleNamespace(samples=[0.2,-0.3]*120, sample_rate=24000)
            with patch.dict(sys.modules, {'sherpa_onnx':api}):
                engine = b.Sherpa(args)
                api.OfflineTtsSupertonicModelConfig.assert_called_once_with(**{k:str(folder / v) for k,v in b.SHERPA_FILES.items()})
                api.OfflineTtsModelConfig.assert_called_once_with(supertonic=api.OfflineTtsSupertonicModelConfig.return_value,
                                                                num_threads=4,provider='cpu',debug=False)
                self.assertEqual(vars(engine.config), dict(sid=6,speed=1.2,num_steps=8,extra={'lang':'id'}))
                path = Path(tmp)/'test.wav'
                engine.synthesize('Nomor antrean',path)
                self.assertEqual(b.inspect_wav(path),(.01,24000))
                engine.tts.generate.assert_called_once_with('Nomor antrean',engine.config)
                engine.close()
                self.assertIsNone(engine.tts)

    def test_missing_asset_report(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ'), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            args=b.parser().parse_args(['--engine','sherpa','--sherpa-model-dir',tmp,'--output',tmp])
            report,_=b.run(args)
            self.assertEqual(report['status'],'FAILED')
            self.assertIn('voice.bin',report['error'])
            self.assertIsNone(report['init_seconds'])

    def test_report_defaults_and_sid(self):
        from .test_benchmark import FakeEngine
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ'), contextlib.redirect_stdout(io.StringIO()):
            for options, sid in [([],0),(['--sherpa-sid','9','--sherpa-steps','4'],9)]:
                args=b.parser().parse_args(['--engine','sherpa','--output',tmp,'--repeat','1',*options])
                report,folder=b.run(args,FakeEngine)
                self.assertEqual(report['status'],'OK')
                self.assertEqual(report['profile'],b.SHERPA_MODEL)
                self.assertEqual(report['sherpa_sid'],sid)
                self.assertEqual(report['sherpa_language'],'id')
                self.assertEqual(report['sherpa_steps'],8 if sid==0 else 4)
                self.assertEqual(report['sherpa_speed'],1.0)
                self.assertFalse(report['download_permitted'])
                self.assertEqual(len(report['samples']),4)
                self.assertTrue(folder.name.endswith(f'_sherpa_sid{sid}'))

    def test_invalid_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            for options in [['--engine','pocket','--sherpa-sid','0'],['--engine','sherpa','--sherpa-speed','nan'],
                            ['--engine','sherpa','--sherpa-speed','3'],['--engine','sherpa','--allow-download']]:
                args=b.parser().parse_args([*options,'--output',tmp])
                with self.assertRaises(ValueError): b.run(args)
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_invalid_native_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=self.assets(tmp)
            args=b.parser().parse_args(['--engine','sherpa','--sherpa-model-dir',str(folder)])
            api=MagicMock()
            api.OfflineTtsConfig.return_value.validate.return_value=False
            with patch.dict(sys.modules,{'sherpa_onnx':api}), self.assertRaisesRegex(ValueError,'ditolak'):
                b.Sherpa(args)
            api.OfflineTts.assert_not_called()
