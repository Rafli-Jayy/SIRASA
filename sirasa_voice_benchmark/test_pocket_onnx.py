import contextlib
import io
import json
import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from . import pocket_onnx as p
from .benchmark import inspect_wav


class NativeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='pocket test ')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.exe = self.root/'pocket-tts.exe'
        self.exe.write_bytes(b'fake')
        self.voice = self.root/'reference voice.wav'
        self.voice.write_bytes(b'fake')
        self.models = self.root/'onnx'; self.models.mkdir()
        for name in p.MODEL_FILES:
            (self.models/name).write_bytes(b'fake')
        self.args = p.parser().parse_args(['--exe', str(self.exe), '--model-dir', str(self.models),
                                          '--voice-file',str(self.voice),'--output',str(self.root)])

    def quiet_run(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return p.run(self.args)

    def test_command_and_report(self):
        raw = struct.pack('<ff', .2, -.3)*120
        with patch.object(p.subprocess,'run', return_value=subprocess.CompletedProcess([],0,raw)) as proc:
            report, folder = self.quiet_run()
        self.assertEqual(report['status'],'OK')
        self.assertEqual(len(report['samples']),4)
        self.assertTrue(all(r['phase']=='cold' for r in report['samples']))
        self.assertIsNone(report['warm_median_seconds'])
        self.assertIsNone(report['init_seconds'])
        self.assertEqual(inspect_wav(folder/'loket_001_r1.wav'),(.01,24000))
        args, kwargs = proc.call_args
        self.assertIn('--no-cache',args[0]); self.assertIn('--stdout',args[0])
        self.assertIn(str(self.models/'tokenizer.model'),args[0])
        self.assertFalse(kwargs['shell']); self.assertEqual(kwargs['timeout'],120)
        command = args[0]
        self.assertEqual(command[command.index('--voices-dir')+1], str(self.voice.parent.resolve()))
        self.assertEqual(command[-1], self.voice.name)
        self.assertEqual(proc.call_count,4)
        self.assertEqual(json.loads((folder/'report.json').read_text())['status'],'OK')

    def test_missing_assets(self):
        (self.models/'tokenizer.model').unlink()
        report,_=self.quiet_run()
        self.assertEqual(report['status'],'FAILED'); self.assertIn('tokenizer.model',report['error'])

    def test_bad_audio(self):
        for raw in (b'', b'abc', struct.pack('<f',float('nan')), struct.pack('<f',5.), b'\0'*40):
            with patch.object(p.subprocess,'run',return_value=subprocess.CompletedProcess([],0,raw)):
                report,_=self.quiet_run()
            self.assertEqual(report['status'],'FAILED')
            self.assertEqual(report['samples'],[])

    def test_exit_and_timeout(self):
        with patch.object(p.subprocess,'run',return_value=subprocess.CompletedProcess([],3,b'')):
            report,_=self.quiet_run()
        self.assertIn('exit 3',report['error'])
        with patch.object(p.subprocess,'run',side_effect=subprocess.TimeoutExpired([],120)):
            report,_=self.quiet_run()
        self.assertIn('timeout',report['error'])

    def test_invalid_options(self):
        self.args.temperature=float('nan')
        with self.assertRaises(ValueError): p.run(self.args)

    @unittest.skipIf(os.name=='nt','Fixture executable POSIX; native Windows belum diuji')
    def test_real_subprocess(self):
        self.exe.write_text(
            '#!/usr/bin/env python3\n'
            'import sys,struct,pathlib\n'
            'directory = sys.argv[sys.argv.index("--voices-dir")+1]\n'
            'voice = pathlib.Path(directory + "/" + sys.argv[-1])\n'
            'if not voice.is_file(): sys.exit(1)\n'
            'sys.stdout.buffer.write(struct.pack("<ff",.2,-.3)*120)\n'
        )
        self.exe.chmod(0o755)
        report,folder=self.quiet_run()
        self.assertEqual(report['status'],'OK',report['error'])
        self.assertEqual(len(list(folder.glob('*.wav'))),4)
