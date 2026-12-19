import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import telegram


class LauncherTests(unittest.TestCase):
    def test_platform(self):
        for system, arch, expected in [('linux','aarch64','linux-arm64'), ('linux','x86_64','linux-amd64'),
                                       ('win32','AMD64','windows-amd64'), ('win32','ARM64','windows-arm64')]:
            with patch.object(sys, 'platform', system), patch.object(telegram.platform, 'machine', return_value=arch):
                self.assertEqual(telegram.target(), expected)
        with patch.object(telegram.platform, 'machine', return_value='armv7l'), self.assertRaises(SystemExit):
            telegram.target()

    def test_bundle(self):
        for name in telegram.DIGESTS:
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                archive = root / 'cli.zip'
                suffix = '.exe' if name.startswith('windows') else ''
                with zipfile.ZipFile(archive, 'w') as bundle:
                    for part in ('cloudflared'+suffix, 'tunnel-client'+suffix, 'cloudflared-manifest.json'):
                        bundle.writestr('folder/'+part, b'test')
                with self.assertRaises(SystemExit):
                    telegram.unpack(archive, root, name)
                self.assertEqual(list(root.iterdir()), [archive])
                digest = hashlib.sha256(archive.read_bytes()).hexdigest()
                with patch.dict(telegram.DIGESTS, {name:digest}):
                    telegram.unpack(archive, root, name)
                self.assertTrue((root / ('tunnel-client'+suffix)).exists())

    def test_existing_installation(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(telegram, 'VENV', Path(temp)), \
                patch.object(telegram, 'target', return_value='linux-arm64'):
            (Path(temp) / 'openai').mkdir()
            with self.assertRaises(SystemExit):
                telegram.install_tunnel()
