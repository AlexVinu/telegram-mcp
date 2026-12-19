"""Rebuild a private macOS plugin from its exported ChatGPT ZIP."""
import argparse
import json
import os
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'plugins/telegram-mcp'
MANIFEST = '.codex-plugin/plugin.json'


def build(source, destination):
    with zipfile.ZipFile(source) as archive:
        original = json.loads(archive.read(MANIFEST))
        name = original['name']
        app_id = json.loads(archive.read('.app.json'))['apps'][name]['id']
    if not re.fullmatch(r'asdk_app_[a-zA-Z0-9_-]{16,100}', app_id):
        raise ValueError('Не найдено подключение Telegram')
    data = json.loads((BASE / MANIFEST).read_text(encoding='utf-8'))
    data.update(name=name, author=original['author'], apps='./.app.json',
                description='Чтение выбранных чатов, локальная панель Codex и уведомления Dot.')
    ui = data['interface']
    ui.update(developerName=original['interface']['developerName'], shortDescription=data['description'],
              longDescription='Выбирайте чаты в локальной панели на Mac. В Codex доступны история и поиск задач, в Dot — уведомления о новых сообщениях по подписке.',
              screenshots=[])
    ui['defaultPrompt'][1] = 'Проверь состояние уведомлений Telegram в Dot'
    root = '$HOME/Library/Application Support/TelegramMCP-Codex'
    command = f'exec "{root}/.venv/bin/python" -E -s "{root}/src/server.py"'
    server = {'command': '/bin/sh', 'args': ['-c', command]}
    with zipfile.ZipFile(destination, 'x', compression=zipfile.ZIP_DEFLATED) as out:
        out.writestr(MANIFEST, json.dumps(data, ensure_ascii=False, indent=2))
        out.writestr('.app.json', json.dumps({'apps': {name: {'id': app_id}}}))
        out.writestr('.mcp.json', json.dumps({'mcpServers': {'telegram': server}}))
        for path in ('skills/telegram/SKILL.md', 'assets/icon.svg'):
            out.write(BASE / path, path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    output = ROOT / 'dist/Telegram-personal.zip'
    output.parent.mkdir(exist_ok=True)
    build(args.source, output)
    print('Личный архив для редактора ChatGPT. Не публикуйте его в Git.', output)
