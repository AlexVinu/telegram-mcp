"""Install a private runtime and a small, copyable Codex marketplace package."""
import argparse
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from host import data_dir

MARKET = 'telegram-local'
PLUGIN = 'telegram-mcp'
SELECTOR = f'{PLUGIN}@{MARKET}'
DEST = data_dir().parent / 'TelegramMCP-Codex'


def cli():
    path = shutil.which('codex')
    if path:
        return path
    if sys.platform == 'darwin':
        for base in (Path('/Applications'), Path.home() / 'Applications', Path.home() / 'Desktop'):
            for app in ('ChatGPT', 'Codex'):
                resources = base / (app + '.app') / 'Contents/Resources'
                for binary in ('codex-cli/CodexCLI.app/Contents/MacOS/codex', 'codex'):
                    if (resources / binary).is_file():
                        return str(resources / binary)
    sys.exit('Установите Codex CLI и повторите установку. https://developers.openai.com/codex/cli/')


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')


def marketplace(dest, python, dot_id=None):
    market = dest / 'catalog'
    plugin = market / 'plugins' / PLUGIN
    app = plugin / '.app.json'
    if dot_id is None and app.exists():
        dot_id = json.loads(app.read_text(encoding='utf-8'))['apps']['telegram_mac']['id']
    if dot_id is not None and not re.fullmatch(r'(?:plugin_)?asdk_app_[a-zA-Z0-9_-]{16,100}', dot_id):
        sys.exit('Проверьте технический ID подключения Telegram Mac.')
    for relative in ('.codex-plugin/plugin.json', 'assets/icon.svg', 'skills/telegram/SKILL.md'):
        target = plugin / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / 'plugins' / PLUGIN / relative, target)
    shutil.copy2(ROOT / 'docs/assets/codex.png', plugin / 'assets/panel.png')
    if dot_id:
        dot_id = dot_id.removeprefix('plugin_')
        manifest = plugin / '.codex-plugin/plugin.json'
        data = json.loads(manifest.read_text(encoding='utf-8'))
        data['apps'] = './.app.json'
        data['interface']['shortDescription'] = 'Локальные чаты и уведомления Dot'
        data['interface']['defaultPrompt'][1] = 'Проверь состояние уведомлений Telegram в Dot'
        write_json(app, {'apps': {'telegram_mac': {'id': dot_id, 'required': False}}})
        write_json(manifest, data)
    write_json(plugin / '.mcp.json', {'mcpServers': {'telegram': {
        'command': str(python), 'args': ['-E', '-s', str(dest / 'src/server.py')]}}})
    write_json(market / '.agents/plugins/marketplace.json', {
        'name': MARKET, 'interface': {'displayName': 'Telegram · локальные плагины'},
        'plugins': [{'name': PLUGIN, 'source': {'source': 'local', 'path': './plugins/' + PLUGIN},
                     'policy': {'installation': 'AVAILABLE', 'authentication': 'ON_INSTALL'},
                     'category': 'Productivity'}]})
    return market


def runtime(dest):
    marker = dest / '.telegram-codex'
    if dest.is_symlink() or (dest.exists() and not marker.is_file()):
        sys.exit('Папка установки уже занята. Существующие файлы сохранены.')
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    marker.touch()
    for folder, pattern in [('src','*.py'), ('ui','*'), ('scripts','telegram.py'), ('tests','check_tunnel.py')]:
        (dest / folder).mkdir(exist_ok=True)
        for file in (ROOT / folder).glob(pattern):
            if file.is_file() and not file.is_symlink():
                shutil.copy2(file, dest / folder / file.name)
    for name in ('requirements.txt', 'Настройки.command', 'LICENSE'):
        shutil.copy2(ROOT / name, dest / name)
    subprocess.run([sys.executable, str(dest / 'scripts/telegram.py'), 'install'], check=True)
    return dest / ('.venv/Scripts/python.exe' if sys.platform == 'win32' else '.venv/bin/python')


def main():
    parser = argparse.ArgumentParser(description='Установка Telegram MCP в Codex')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--runtime-only', action='store_true', help='Обновить сервер без второй карточки')
    modes.add_argument('--catalog-only', action='store_true', help='Только добавить источник плагинов')
    parser.add_argument('--link-dot', action='store_true', help='Связать существующее подключение Telegram Mac')
    args = parser.parse_args()
    if sys.version_info < (3, 11):
        sys.exit('Нужен Python 3.11 или новее.')
    os.umask(0o077)
    if args.runtime_only:
        if args.link_dot:
            parser.error('--runtime-only не меняет подключение Dot')
        runtime(DEST)
        print('Локальный сервер обновлён. Каталог плагинов не изменён.')
        return
    codex = cli()
    print('1/3 · Подготовка Telegram MCP и зависимостей…', flush=True)
    python = runtime(DEST)
    dot_id = input('Технический ID Telegram Mac: ').strip() if args.link_dot else None
    catalog = marketplace(DEST, python, dot_id)
    print('2/3 · Добавление локального каталога…', flush=True)
    subprocess.run([codex, 'plugin', 'marketplace', 'add', str(catalog)], check=True)
    if args.catalog_only:
        print('Откройте Плагины → Telegram · локальные плагины → Telegram MCP → Установить.')
        return
    print('3/3 · Установка плагина…', flush=True)
    subprocess.run([codex, 'plugin', 'add', SELECTOR], check=True)
    print('В новом чате Codex выберите Telegram MCP и попросите «Открой панель Telegram».')
    print('Если карточки ещё нет, перезапустите приложение.')


if __name__ == '__main__':
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(f'Шаг установки не выполнен (код {error.returncode}). Проверьте сообщение выше.')
