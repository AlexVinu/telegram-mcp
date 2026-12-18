"""Interactive setup. The bot token stays in memory and is only sent to Telegram."""
import getpass
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / 'wrangler.json'
KEYS = ROOT / '.secrets.json'
CLI = ROOT / 'node_modules/wrangler/bin/wrangler.js'


def wrangler(*args, capture=False):
    result = subprocess.run(['node', str(CLI), *args], check=True, text=True,
                            stdout=subprocess.PIPE if capture else None)
    return result.stdout or ''


def telegram(token, method, **kwargs):
    request = urllib.request.Request(f'https://api.telegram.org/bot{token}/{method}',
                  data=json.dumps(kwargs).encode(),headers={'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=20) as resp:
            body = json.load(resp)
    except Exception:
        sys.exit('Ошибка Telegram API. Проверьте токен и подключение.')
    if not body.get('ok'):
        sys.exit('Telegram отклонил запрос.')
    return body['result']


def pair(token, username):
    challenge = secrets.token_hex(10)
    print(f'Откройте https://t.me/{username} и отправьте боту в личном чате код {challenge}')
    input('После отправки нажмите Enter. ')
    updates = telegram(token, 'getUpdates', limit=100, allowed_updates=['message'])
    for item in updates:
        msg = item.get('message', {})
        if msg.get('text') == challenge and msg['chat']['type']=='private':
            return str(msg['chat']['id'])
    sys.exit('Код не найден. Нужен отдельный новый бот. Повторите запуск.')


def configure():
    if CONFIG.exists():
        return json.loads(CONFIG.read_text())
    config = json.loads((ROOT/'wrangler.example.json').read_text())
    config['name'] += '-' + secrets.token_hex(4)
    db = config['d1_databases'][0]
    db['database_name'] = config['name']
    wrangler('d1','create',config['name'],'--update-config=false')
    databases = json.loads(wrangler('d1','list','--json',capture=True))
    db['database_id'] = next(d['uuid'] for d in databases if d['name']==config['name'])
    CONFIG.write_text(json.dumps(config,indent=2)+'\n')
    return config


def main():
    os.chdir(ROOT)
    os.umask(0o077)
    os.environ.update(WRANGLER_SEND_METRICS='false',WRANGLER_HIDE_BANNER='true',NO_COLOR='1')
    if not shutil.which('node') or not CLI.exists():
        sys.exit('Установите Node.js 24 и выполните npm ci в папке cloud.')
    print('Нужны аккаунт Workers Free и новый бот из @BotFather. Платный план не включайте.')
    print('Будут созданы публичный Worker, база D1 и webhook Telegram. Содержимое проходит через Cloudflare.')
    if input('Для публикации на своём бесплатном аккаунте введите ДА: ').strip() != 'ДА':
        return
    token = getpass.getpass('Токен нового бота (ввод скрыт): ').strip()
    if not re.fullmatch(r'\d+:[\w-]+',token):
        sys.exit('Неверный формат токена.')
    bot = telegram(token,'getMe')
    old = telegram(token,'getWebhookInfo')['url']
    if old and not (CONFIG.exists() and KEYS.exists()):
        sys.exit('У бота уже настроен webhook. Используйте нового бота.')
    if KEYS.exists():
        keys = json.loads(KEYS.read_text())
        if keys['BOT_ID'] != str(bot['id']):
            sys.exit('Для этого проекта ранее выбран другой бот.')
    else:
        keys = dict(OWNER_ID=pair(token,bot['username']),BOT_ID=str(bot['id']),
                    ADMIN_KEY=secrets.token_urlsafe(36),WEBHOOK_KEY=secrets.token_urlsafe(36))
        KEYS.write_text(json.dumps(keys,indent=2)+'\n')
    wrangler('login')
    config=configure()
    name=config['name']
    wrangler('d1','migrations','apply',name,'--remote')
    log=wrangler('deploy','--secrets-file',str(KEYS),capture=True)
    print(log)
    match=re.search(r'https://'+re.escape(name)+r'\.[a-z0-9-]+\.workers\.dev\b',log)
    if not match:
        sys.exit('Адрес workers.dev не найден. Проверьте поддомен Cloudflare и повторите запуск.')
    url=match.group()
    if old and old!=url+'/telegram':
        sys.exit('Другой webhook сохранён без изменений.')
    telegram(token,'setWebhook',url=url+'/telegram',secret_token=keys['WEBHOOK_KEY'],max_connections=1,
             allowed_updates=['message','channel_post','business_connection','business_message','my_chat_member'])
    if telegram(token,'getWebhookInfo')['url']!=url+'/telegram':
        sys.exit('Telegram не подтвердил адрес.')
    print('Панель',url,'\nАдрес MCP для ChatGPT',url+'/mcp')
    print('Ключ владельца ADMIN_KEY сохранён в',KEYS)
    print('Пришлите боту сообщение, затем откройте панель и включите нужные разрешения.')


if __name__=='__main__':
    try:
        main()
    except (KeyboardInterrupt,subprocess.CalledProcessError):
        sys.exit('Установка остановлена. Уже созданные ресурсы сохранены.')
