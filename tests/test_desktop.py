import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import access
import desktop
import startup
import worker


class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(access, 'HOME', self.home))
        self.enterContext(patch.dict(os.environ, XDG_CONFIG_HOME=str(self.home)))
        self.unit = self.home / 'systemd/user' / desktop.UNIT

    def test_linux_modes(self):
        with patch.object(sys, 'platform', 'linux'), patch.object(desktop, 'systemctl') as ctl:
            startup.configure(False)
            ctl.assert_not_called()
            access.save('access.json', {'events':['1']})
            startup.configure(True)
            self.assertNotIn('--live', self.unit.read_text())
            self.assertIn('worker.py', self.unit.read_text())
            access.save('tunnel.json', {'id':'test'})
            startup.configure(True)
            self.assertIn('--live', self.unit.read_text())
            access.save('access.json', {})
            startup.configure(True, discovery=True)
            self.assertIn('--live', self.unit.read_text())
            ctl.assert_has_calls([call('daemon-reload'), call('enable', desktop.UNIT),
                                  call('restart', desktop.UNIT), call('is-active', '--quiet', desktop.UNIT)])
            startup.configure(False)
            ctl.assert_any_call('disable', '--now', desktop.UNIT)
            self.assertFalse(self.unit.exists())

    def test_foreign_unit(self):
        self.unit.parent.mkdir(parents=True)
        self.unit.write_text('other')
        with patch.object(desktop, 'systemctl') as ctl:
            for enabled in (True, False):
                with self.assertRaises(FileExistsError):
                    desktop.linux(enabled, False)
            ctl.assert_not_called()
            self.assertEqual(self.unit.read_text(), 'other')

    def test_unit_escaping(self):
        text = desktop.unit_text(['/path with %h/$VAR/python', 'test" x'])
        self.assertIn('":/path with %%h/$VAR/python"', text)
        self.assertIn('test\\" x', text)
        with self.assertRaises(ValueError):
            desktop.unit_text(['/path\nExecStart=bad'])

    def test_windows_task(self):
        scheduler = Mock()
        folder = scheduler.GetFolder.return_value
        folder.GetTasks.return_value = []
        user = 'S-1-test'
        with patch.object(sys, 'platform', 'win32'), patch.object(desktop, 'WORKER', self.home / 'Два слова.py'):
            desktop.schedule(scheduler, user, True, True)
        definition = scheduler.NewTask.return_value
        self.assertEqual(definition.Triggers.Create.return_value.UserId, user)
        self.assertEqual(definition.Principal.LogonType, 3)
        action = definition.Actions.Create.return_value
        self.assertTrue(action.Path.endswith('pythonw.exe'))
        self.assertIn('Два слова.py" --live', action.Arguments)
        folder.RegisterTaskDefinition.return_value.Run.assert_called_once_with(None)
        task = Mock(Name='TelegramMCP-'+user, State=4)
        folder.GetTasks.return_value = [task]
        with self.assertRaises(FileExistsError):
            desktop.schedule(scheduler, user, False, False)
        task.Stop.assert_not_called()
        task.Definition = definition
        folder.GetTask.return_value.State = 3
        desktop.schedule(scheduler, user, False, False)
        task.Stop.assert_called_once_with(0)
        folder.DeleteTask.assert_called_once_with(task.Name, 0)

    def test_worker_selects_mode(self):
        for args in ([], ['--live']):
            with patch.object(sys, 'argv', ['worker.py', *args]), patch.object(worker, 'windows_job'), \
                    patch.object(worker, 'periodic') as periodic, patch.object(worker.dot_live, 'main') as live:
                worker.main()
                self.assertEqual(live.await_count, int(bool(args)))
                self.assertEqual(periodic.await_count, int(not args))
