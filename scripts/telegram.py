"""Cross-platform launcher. Uses only the standard library before installation."""
import argparse
import hashlib
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VENV = ROOT / '.venv'
PYTHON = VENV / ('Scripts/python.exe' if sys.platform == 'win32' else 'bin/python')
RELEASE = 'v0.0.23'
# Plain CLI bundles from https://github.com/openai/tunnel-client/releases/tag/v0.0.23
DIGESTS = {
    'linux-amd64': 'efec9415c4a565f569d93cb535782428bf53d0ec9566afbb80a352e8525c192f',
    'linux-arm64': 'eb2613d8d6dbcfdb6ed1babf9e7cedb031a4294e9ebddeead74b59621a06787a',
    'windows-amd64': '9a6916c05318ec1eca4caeb2b1706e6f888560476633784aa93b887519bc5e36',
    'windows-arm64': '29e8c117560d0ec4b81c0ae4ce99d9469a4070a6c842ce18af8f46a0c7270ba1',
}


def target():
    system = {'linux':'linux', 'win32':'windows'}.get(sys.platform)
    machine = platform.machine().lower()
    arch = {'x86_64':'amd64', 'aarch64':'arm64'}.get(machine, machine)
    name = f'{system}-{arch}'
    if name not in DIGESTS:
        sys.exit('Для этой системы см. docs/dot.md.')
    return name


def unpack(archive, destination, name):
    with archive.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != DIGESTS[name]:
            sys.exit('Контрольная сумма архива не совпала.')
    suffix = '.exe' if name.startswith('windows-') else ''
    required = {'tunnel-client'+suffix, 'cloudflared'+suffix, 'cloudflared-manifest.json'}
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.infolist():
            if member.is_dir():
                continue
            path = destination / Path(member.filename).name
            if path.parent != destination or path.name in ('.', '..'):
                sys.exit('Недопустимый путь в архиве.')
            with bundle.open(member) as src, path.open('xb') as out:
                shutil.copyfileobj(src, out)
            if path.name in required and not path.name.endswith('.json'):
                path.chmod(0o700)
    if not all((destination / item).is_file() for item in required):
        sys.exit('Неполный комплект клиента туннеля.')


def install_tunnel():
    name = target()
    dest = VENV / 'openai'
    if dest.exists():
        sys.exit('Папка .venv/openai уже существует. Проверьте её перед заменой.')
    filename = f'tunnel-client-{RELEASE}-{name}.zip'
    url = f'https://github.com/openai/tunnel-client/releases/download/{RELEASE}/{filename}'
    with tempfile.TemporaryDirectory(dir=VENV) as temp:
        archive = Path(temp) / filename
        with urllib.request.urlopen(url, timeout=90) as response, archive.open('wb') as out:
            shutil.copyfileobj(response, out)
        staging = Path(temp) / 'bundle'
        staging.mkdir()
        unpack(archive, staging, name)
        staging.rename(dest)
    print(f'Установлен tunnel-client {RELEASE} ({name}).')


def run(*args):
    subprocess.run([str(PYTHON), *args], cwd=ROOT, check=True)


def main():
    parser = argparse.ArgumentParser(description='Telegram MCP')
    parser.add_argument('action', choices=['install', 'demo', 'settings', 'tunnel', 'check', 'dot',
                                            'mobile-settings', 'mobile-run', 'probe'])
    action = parser.parse_args().action
    if sys.version_info < (3, 11):
        sys.exit('Требуется Python 3.11 или новее.')
    if action == 'install':
        if not PYTHON.is_file():
            subprocess.run([sys.executable, '-m', 'venv', str(VENV)], check=True)
        run('-m', 'pip', 'install', '-r', 'requirements.txt')
        run('-m', 'pip', 'check')
        run('src/configure.py')
        return
    if not PYTHON.is_file():
        sys.exit('Сначала выполните install.')
    if action == 'tunnel':
        install_tunnel()
    elif action == 'check':
        run('tests/check_tunnel.py')
    elif action == 'mobile-settings':
        run('src/settings.py', '--mobile')
    elif action == 'mobile-run':
        run('src/mobile_run.py')
    elif action == 'probe':
        run('tests/check_tunnel.py', '--probe')
    elif action == 'dot':
        run('src/dot_setup.py')
    elif action == 'settings':
        run('src/configure.py')
        run('src/settings.py')
    else:
        run('src/settings.py', '--demo')


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)
