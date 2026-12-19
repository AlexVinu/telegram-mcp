"""Configure user startup. Keep launchd outside macOS-protected Documents."""
import importlib.util
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import time
import access

LABEL = 'local.telegram-mcp.sync'
DOMAIN = f'gui/{os.getuid()}' if sys.platform == 'darwin' else None
AGENT = Path.home() / 'Library/LaunchAgents' / (LABEL+'.plist')


def launch(*args):
    return subprocess.run(['/bin/launchctl', *args], capture_output=True, timeout=15).returncode == 0


def installed():
    return AGENT.exists() and launch('print', DOMAIN+'/'+LABEL)


def configure(enabled, discovery=False):
    if sys.platform != 'darwin':
        import desktop
        return desktop.configure(enabled, discovery)
    configure_mac(enabled, discovery)


def configure_mac(enabled, discovery=False):
    runtime = access.HOME/'runtime'
    live = bool(enabled and (discovery or access.load('access.json').get('events'))
                and access.load('tunnel.json').get('id'))
    if live:
        import dot_tunnel
        # A separate Codex installation can reuse the already running launchd bundle.
        if not dot_tunnel.CLIENT.is_file() and not (runtime/'tunnel-client').is_file():
            raise FileNotFoundError('tunnel-client')
    if AGENT.exists():
        existing = plistlib.loads(AGENT.read_bytes())
        owned = {str(access.HOME/'runtime'/name) for name in ('local_sync.py','dot_live.py')}
        if existing.get('Label') != LABEL or owned.isdisjoint(existing.get('ProgramArguments', [])):
            raise FileExistsError('Другая задача с таким именем')
        if installed():
            if not launch('bootout',DOMAIN+'/'+LABEL):
                raise RuntimeError('Не удалось остановить задачу')
            for _ in range(60):
                if not installed():
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError('Задача ещё останавливается')
        AGENT.unlink()
    if not enabled:
        return
    runtime.mkdir(exist_ok=True, mode=0o700)
    for name in ('telethon','rsa','pyasn1','pyaes'):
        source = Path(importlib.util.find_spec(name).origin).parent
        shutil.copytree(source, runtime/name, dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__'))
    for name in ('host.py','vault.py','access.py','local_sync.py','dot_events.py','dot_tunnel.py','dot_http.py','dot_live.py'):
        shutil.copyfile(Path(__file__).with_name(name), runtime/name)
    if live and dot_tunnel.CLIENT.is_file():
        for name in ('tunnel-client', 'cloudflared', 'cloudflared-manifest.json'):
            source = dot_tunnel.CLIENT.with_name(name)
            if name == 'tunnel-client' or source.is_file():
                shutil.copy2(source, runtime/name)
    python = Path(sys.base_prefix)/'bin'/f'python{sys.version_info.major}.{sys.version_info.minor}'
    if not python.is_file():
        python = Path(sys._base_executable)
    args = [str(python),'-E','-s','-B',str(runtime/('dot_live.py' if live else 'local_sync.py'))]
    subprocess.run(args[:4]+['-c','import local_sync,dot_live'], cwd=runtime, check=True, timeout=15)
    payload = dict(Label=LABEL, ProgramArguments=args, RunAtLoad=True, ProcessType='Background',
                   StartCalendarInterval=[dict(Minute=m) for m in range(0,60,5)])
    if live:
        payload.pop('StartCalendarInterval')
        payload.update(KeepAlive=True,ThrottleInterval=20)
    AGENT.parent.mkdir(parents=True,exist_ok=True)
    AGENT.write_bytes(plistlib.dumps(payload))
    if not launch('bootstrap',DOMAIN,str(AGENT)) or not installed():
        raise RuntimeError('Проверьте фоновые объекты macOS')
