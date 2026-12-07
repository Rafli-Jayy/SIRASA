"""Offline tests for installer: no network, pip, DB or model downloads."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

import pytest

INSTALLER = Path(__file__).resolve().parents[1] / 'installer' / 'setup_sirasa.py'
if not INSTALLER.is_file():
    pytest.skip('Installer historis SETUP-SIRASA-001 tidak tersedia pada baseline ini; 8 test installer belum dijalankan.', allow_module_level=True)
SPEC = importlib.util.spec_from_file_location('setup_sirasa', INSTALLER)
installer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installer)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'project'
        (self.root / 'app').mkdir(parents=True)
        (self.root / 'app/launcher.py').write_text('# launcher\n')
        (self.root / 'requirements.txt').write_text('rich\n')
        (self.root / '.env.example').write_text('DB_PASSWORD=\nTTS_ASSETS_DIR=assets/tts\n')

    def test_dry_run_core_does_not_write(self):
        log = installer.install_core(self.root, dry_run=True)
        self.assertIn('pip', str(log))
        self.assertFalse((self.root / '.venv').exists())
        self.assertFalse((self.root / '.env').exists())

    def test_missing_core_rejected(self):
        (self.root / 'app/launcher.py').unlink()
        with self.assertRaises(installer.InstallError):
            installer.install_core(self.root, dry_run=True)

    def test_existing_env_not_overwritten_on_dry_run(self):
        (self.root / '.env').write_text('DB_PASSWORD=private-value\n')
        installer.install_core(self.root, dry_run=True)
        self.assertEqual((self.root / '.env').read_text(), 'DB_PASSWORD=private-value\n')

    def test_check_does_not_print_db_password(self):
        (self.root / '.env').write_text('DB_PASSWORD=secret123\n')
        result = '\n'.join(installer.check_status(self.root))
        self.assertNotIn('secret123', result)
        self.assertIn('BELUM diuji', result)

    def test_piper_copy_missing_does_not_overwrite(self):
        src = Path(self.tmp.name) / 'piper'
        for f in installer.PIPER_FILES + ('bin/espeak-ng.dll',):
            target = src / f
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b'new')
        dst = self.root / 'assets/tts/models/id_ID-news_tts-medium.onnx'
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(b'existing')
        log = installer.install_piper(self.root, src)
        self.assertEqual(dst.read_bytes(), b'existing')
        self.assertTrue((self.root / 'assets/tts/bin/piper.exe').is_file())
        self.assertIn('Lewati', '\n'.join(log))

    def test_piper_dry_run_does_not_copy(self):
        src = Path(self.tmp.name) / 'piper'
        for f in installer.PIPER_FILES + ('bin/espeak-ng.dll',):
            target = src / f
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b'assets')
        installer.install_piper(self.root, src, dry_run=True)
        self.assertFalse((self.root / 'assets').exists())

    def test_piper_missing_bundle_rejected(self):
        src = Path(self.tmp.name) / 'piper'
        src.mkdir()
        with self.assertRaises(installer.InstallError):
            installer.install_piper(self.root, src)

    def test_sherpa_copy_only_whitelist(self):
        src = Path(self.tmp.name) / 'sherpa'
        src.mkdir()
        for f in installer.SHERPA_FILES:
            (src / f).write_bytes(b'asset')
        (src / 'not-necessary.txt').write_text('ignore')
        installer.install_sherpa(self.root, src)
        dst = self.root / 'assets/tts/sherpa' / installer.SHERPA_NAME
        self.assertTrue((dst / 'voice.bin').is_file())
        self.assertFalse((dst / 'not-necessary.txt').exists())


if __name__ == '__main__':
    unittest.main()
