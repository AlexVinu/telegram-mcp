import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import host
import access


class HostTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(access, 'HOME', self.home))

    def test_locations(self):
        with patch.object(Path, 'home', return_value=self.home), patch.dict(
                os.environ, LOCALAPPDATA=str(self.home)):
            for platform, relative in [('win32', 'TelegramMCP'), ('linux', '.local/share/TelegramMCP'),
                                       ('darwin', 'Library/Application Support/TelegramMCP')]:
                with patch.object(sys, 'platform', platform):
                    self.assertEqual(host.data_dir(), self.home / relative)

    def test_lock_released_on_close(self):
        path = self.home / 'lock'
        with path.open('a') as other:
            with path.open('a') as owner:
                host.exclusive(owner)
                with self.assertRaises(BlockingIOError):
                    host.exclusive(other)
            host.exclusive(other, wait=True)

    def test_failed_replace(self):
        access.save('test.json', {'previous': True})
        with patch.object(host, 'replace', side_effect=PermissionError), self.assertRaises(PermissionError):
            access.save('test.json', {'new': True})
        self.assertEqual(access.load('test.json'), {'previous': True})
        self.assertEqual(list(self.home.iterdir()), [self.home / 'test.json'])
