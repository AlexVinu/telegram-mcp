from contextlib import nullcontext
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import access
import dot_setup
import local_sync
import mobile_run


class MobileTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(access, 'HOME', Path(tmp)))
        self.enterContext(patch.object(sys, 'platform', 'linux'))
        self.enterContext(patch('builtins.print'))
        self.startup = self.enterContext(patch.object(dot_setup.startup, 'configure'))
        self.backend = self.enterContext(patch.object(dot_setup.vault, '_access'))
        self.chats = {'1': {'title':'test'}}

    def tearDown(self):
        self.startup.assert_not_called()
        self.backend.assert_not_called()

    def test_mobile_local(self):
        with self.assertRaises(SystemExit):
            mobile_run.main()
        local_sync.select(42, self.chats, True)
        with patch.object(mobile_run.worker, 'periodic') as periodic:
            mobile_run.main()
            periodic.assert_awaited_once()

    def test_ephemeral_key_and_disconnect(self):
        local_sync.select(42, self.chats, True, ['1'])
        key = 'sk-' + 'k'*30
        tid = 'tunnel_' + 't'*12
        with patch('builtins.input', return_value=tid), patch.object(dot_setup, 'getpass', return_value=key), \
                patch.object(dot_setup.tunnel, 'CLIENT', Path(__file__)), \
                patch.object(dot_setup.tunnel, 'bridge', return_value=nullcontext(('test', {}))), \
                patch.object(dot_setup.subprocess, 'run'), patch.object(mobile_run.dot_live, 'main') as live:
            mobile_run.main()
            live.assert_awaited_once_with(key)
        self.assertEqual(access.load('tunnel.json'), {'id':tid})
        self.assertFalse(any(key.encode() in p.read_bytes() for p in access.HOME.iterdir()))
        with patch('builtins.input', return_value='ВЫКЛ'):
            mobile_run.main()
        self.assertEqual(access.load('tunnel.json'), {})
        self.assertEqual(access.load('access.json')['events'], [])
        self.assertEqual(access.snapshot(), (42, self.chats))
