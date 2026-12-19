"""Background tasks owned by the current desktop user."""
import os
from pathlib import Path
import subprocess
import sys
import time

import access

UNIT = 'local.telegram-mcp.sync.service'
TASK_PREFIX = 'TelegramMCP-'
MARKER = 'Telegram MCP user sync v1'
WORKER = Path(__file__).with_name('worker.py').resolve()


def command(live):
    python = Path(sys.executable)
    if sys.platform == 'win32':
        python = python.with_name('pythonw.exe')
    return [str(python), '-E', '-s', '-B', str(WORKER)] + (['--live'] if live else [])


def unit_text(args):
    def quote(arg):
        if any(ord(c) < 32 for c in arg):
            raise ValueError('Недопустимый путь')
        escaped = arg.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%')
        return f'"{escaped}"'
    # The colon disables systemd environment substitution, including in paths.
    return f"""# {MARKER}
[Unit]
Description=Telegram MCP

[Service]
Type=exec
ExecStart={' '.join(map(quote, [':' + args[0], *args[1:]]))}
Restart=on-failure
RestartSec=20
UMask=0077

[Install]
WantedBy=default.target
"""


def systemctl(*args):
    subprocess.run(['systemctl', '--user', *args], check=True, capture_output=True, timeout=30)


def linux(enabled, live):
    base = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    if not base.is_absolute():
        raise ValueError('XDG_CONFIG_HOME')
    unit = base / 'systemd/user' / UNIT
    if unit.is_symlink() or (unit.exists() and not unit.read_text().startswith(f'# {MARKER}\n')):
        raise FileExistsError('Другая служба с таким именем')
    if not enabled:
        if unit.exists():
            systemctl('disable', '--now', UNIT)
            unit.unlink()
            systemctl('daemon-reload')
        return
    content = unit_text(command(live))
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text(content, encoding='utf-8')
    systemctl('daemon-reload')
    systemctl('enable', UNIT)
    systemctl('restart', UNIT)
    systemctl('is-active', '--quiet', UNIT)


def windows(enabled, live):
    import win32api
    import win32con
    import win32security
    from win32com.client import Dispatch
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
    finally:
        token.Close()
    user = win32security.ConvertSidToStringSid(sid)
    scheduler = Dispatch('Schedule.Service')
    scheduler.Connect()
    schedule(scheduler, user, enabled, live)


def schedule(scheduler, user, enabled, live):
    folder = scheduler.GetFolder('\\')
    name = TASK_PREFIX + user
    for task in folder.GetTasks(1):  # Include hidden tasks when checking for collisions.
        if task.Name.casefold() != name.casefold():
            continue
        if task.Definition.RegistrationInfo.Description != MARKER:
            raise FileExistsError('Другая задача с таким именем')
        if task.State in (2, 4):  # queued, running
            task.Stop(0)
            for _ in range(100):
                if folder.GetTask(name).State not in (2, 4):
                    break
                time.sleep(.1)
            else:
                raise RuntimeError('Задача ещё останавливается')
        folder.DeleteTask(name, 0)
        break
    if not enabled:
        return
    definition = scheduler.NewTask(0)
    definition.RegistrationInfo.Description = MARKER
    definition.Principal.UserId = user
    definition.Principal.LogonType = 3  # Interactive token, no password
    settings = definition.Settings
    settings.ExecutionTimeLimit = 'PT0S'
    settings.DisallowStartIfOnBatteries = False
    settings.StopIfGoingOnBatteries = False
    settings.RestartInterval = 'PT1M'
    settings.RestartCount = 3
    settings.MultipleInstances = 2  # IgnoreNew
    trigger = definition.Triggers.Create(9)  # TASK_TRIGGER_LOGON
    trigger.UserId = user
    action = definition.Actions.Create(0)
    python, *args = command(live)
    if '%' in python or any('%' in arg for arg in args):
        raise ValueError('Планировщик подставляет переменные в путях с %')
    action.Path = python
    action.Arguments = subprocess.list2cmdline(args)
    registered = folder.RegisterTaskDefinition(name, definition, 2, user, '', 3)  # TASK_CREATE
    registered.Run(None)


def configure(enabled, discovery):
    live = bool((discovery or access.load('access.json').get('events'))
                and access.load('tunnel.json').get('id'))
    if sys.platform == 'linux':
        linux(enabled, live)
    elif sys.platform == 'win32':
        windows(enabled, live)
    else:
        raise RuntimeError('Автозапуск недоступен')
