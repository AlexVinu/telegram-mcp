"""Provision an isolated personal account Worker. Do not reuse the Mac session."""
import asyncio
import base64
import getpass
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import webbrowser
import zlib

from telethon import TelegramClient
from telethon.sessions import StringSession

import setup as deploy
sys.path.insert(0, str(deploy.ROOT.parent/'src'))
from settings import panel

HOME = Path.home()/'Library/Application Support/TelegramMCP/personal'
ROOT = deploy.ROOT


def choose(uid, chats):
    ids = []
    server, url = panel(uid, chats, selection=ids)
    with server:
        if not webbrowser.open(url):
            print(url)
        print('Выберите чаты в браузере, сохраните и вернитесь сюда.')
        while not ids:
            server.handle_request()
    return ids


async def login():
    print('Параметры приложения доступны на https://my.telegram.org/apps')
    api_id = int(input('api_id: '))
    api_hash = getpass.getpass('api_hash: ').strip()
    if not re.fullmatch('[a-fA-F0-9]{32}', api_hash):
        sys.exit('Проверьте api_hash.')
    client = TelegramClient(StringSession(),api_id,api_hash,device_model='Telegram Dot Relay',
                            receive_updates=False)
    try:
        await client.start(phone=lambda:input('Телефон: ').strip(),
                           code_callback=lambda:getpass.getpass('Код Telegram: '),
                           password=lambda:getpass.getpass('Пароль 2FA: '))
        user = await client.get_me()
        if user.bot:
            raise PermissionError
        chats = {}
        async for d in client.iter_dialogs(ignore_migrated=True):
            if d.id != user.id:
                chats[str(d.id)] = dict(title=d.name or str(d.id),
                    kind='Группа' if d.is_group else 'Канал' if d.is_channel else 'Личный')
        if not chats:
            sys.exit('Нет доступных чатов.')
        return dict(owner=str(user.id),api_id=api_id,api_hash=api_hash,session=client.session.save()),chats
    finally:
        await client.disconnect()


def package(account, ids, url, key, folder):
    config = dict(account, ids=ids, url=url+'/personal', key=key)
    source = (ROOT/'personal/relay.py').read_bytes()
    code = base64.b64encode(zlib.compress(source)).decode()
    env = dict(TG_CONFIG=json.dumps(config,separators=(',',':')),TG_RELAY=code)
    dest = folder/'northflank.json'
    temp = folder/'runtime.tmp'
    temp.write_text(json.dumps(env,indent=2))
    temp.chmod(0o600)
    temp.replace(dest)
    return dest


def main():
    os.chdir(ROOT)
    os.umask(0o077)
    os.environ.update(WRANGLER_SEND_METRICS='false',WRANGLER_HIDE_BANNER='true',NO_COLOR='1')
    deploy.CONFIG = ROOT/'personal.json'
    deploy.KEYS = HOME/'worker.json'
    print('Только Workers Free и Northflank Sandbox. Не подключайте платный тариф.')
    print('Мастер создаст отдельный вход Telegram и опубликует панель на Cloudflare.')
    print('Northflank получит полноценную сессию Telegram при импорте переменных.')
    if input('Для входа и публикации введите ДА: ').strip()!='ДА':
        return
    HOME.mkdir(mode=0o700,parents=True,exist_ok=True)
    if deploy.CONFIG.exists() and not deploy.KEYS.exists():
        sys.exit('Для текущей базы отсутствует worker.json. Проверьте прежнюю установку.')
    account, chats = asyncio.run(login())
    if deploy.KEYS.exists():
        keys = json.loads(deploy.KEYS.read_text())
        if keys['OWNER_ID']!=account['owner']:
            sys.exit('Этот проект связан с другим аккаунтом Telegram.')
    else:
        keys = dict(SOURCE='personal',OWNER_ID=account['owner'],ADMIN_KEY=secrets.token_urlsafe(36),
                    WEBHOOK_KEY=secrets.token_urlsafe(36))
        deploy.KEYS.write_text(json.dumps(keys,indent=2))
    ids = choose(account['owner'],chats)
    deploy.wrangler('login')
    name = deploy.configure()['name']
    deploy.wrangler('d1','migrations','apply',name,'--remote','-c',str(deploy.CONFIG))
    log = deploy.wrangler('deploy','-c',str(deploy.CONFIG),'--secrets-file',str(deploy.KEYS),capture=True)
    match = re.search(r'https://'+re.escape(name)+r'\.[a-z0-9-]+\.workers\.dev\b',log)
    if not match:
        sys.exit('Нет адреса workers.dev. Проверьте настройки Cloudflare.')
    url = match.group()
    dest = package(account,ids,url,keys['WEBHOOK_KEY'],HOME)
    print('Панель',url,'\nMCP',url+'/mcp','\nДля Northflank используйте только',dest)
    print('Секрет панели ADMIN_KEY сохранён в',deploy.KEYS)
    print('Следующий шаг описан в cloud/personal/README.md. Не пересылайте файлы в чат.')


if __name__=='__main__':
    try:
        main()
    except (Exception,KeyboardInterrupt) as exc:
        sys.exit('Мастер остановлен ('+type(exc).__name__+'). Проверьте активные сессии Telegram Dot Relay в разделе Устройства.')
