import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import dot_tunnel
import vault


class VaultTests(unittest.TestCase):
    key = 'sk-' + 'x' * 30

    def test_commands(self):
        for platform, executable in [('darwin', '/usr/bin/security'), ('linux', 'secret-tool')]:
            with patch.object(sys, 'platform', platform), patch.object(os, 'getuid', create=True, return_value=42), \
                    patch.object(vault.subprocess, 'run') as run:
                run.return_value.stdout = self.key.encode() + b'\n'
                vault.store(self.key)
                vault.delete()
                self.assertEqual(run.call_count, 3)
                for call in run.call_args_list:
                    self.assertEqual(call.args[0][0], executable)
                    self.assertNotIn(self.key, str(call.args))
                    self.assertTrue(call.kwargs['check'])
                self.assertIn(self.key.encode(), run.call_args_list[0].kwargs['input'])

    def test_windows(self):
        win = Mock()
        win.CredRead.return_value = {'CredentialBlob': self.key.encode('utf-16-le')}
        with patch.object(sys, 'platform', 'win32'), patch.dict(sys.modules, win32cred=win), \
                patch.dict(os.environ, SystemRoot='Windows', UNRELATED_SECRET='private'):
            vault.store(self.key)
            self.assertEqual(win.CredWrite.call_args.args[0]['CredentialBlob'], self.key.encode('utf-16-le'))
            vault.delete()
            win.CredDelete.assert_called_once_with(vault.SERVICE, win.CRED_TYPE_GENERIC, 0)
            env = dot_tunnel.environment(self.key, 'auth')
            self.assertNotIn('UNRELATED_SECRET', env)
            self.assertIn('SystemRoot', env)

    def test_fail_closed(self):
        with patch.object(vault, '_access') as backend:
            for bad in ['sk-admin-' + 'x'*30, self.key+'\n', 'invalid']:
                with self.assertRaises(ValueError):
                    vault.store(bad)
            backend.assert_not_called()
            backend.side_effect = [None, self.key+'z']
            with self.assertRaises(ValueError):
                vault.store(self.key)
