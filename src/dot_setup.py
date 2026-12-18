"""Interactive setup for a private, single-user tunnel."""
from getpass import getpass
import re
import subprocess
import sys
import access
import dot_tunnel as tunnel
import startup


def main():
    access.HOME.mkdir(mode=0o700,parents=True,exist_ok=True)
    policy=access.load('access.json')
    existing=access.load('tunnel.json').get('id') or access.load('pending-tunnel.json').get('id')
    if not policy.get('events'):
        print('Сначала проверим подключение. Доступ Dot ко всем чатам закрыт.')
    print('Нужен отдельный туннель, доступный только вам. Не выбирайте общую рабочую область.')
    print('https://platform.openai.com/settings/organization/tunnels')
    print('Для отключения и удаления подписок введите ВЫКЛ.')
    if existing:
        print('Telegram Mac · '+existing)
    tid=input('Enter — использовать этот туннель, либо введите другой ID: ' if existing else 'ID туннеля: ').strip() or existing or ''
    if tid=='ВЫКЛ':
        disconnect(policy)
        return
    if not re.fullmatch(r'tunnel_[a-zA-Z0-9_-]{8,100}',tid):
        sys.exit('Неверный ID')
    if not tunnel.CLIENT.is_file():
        sys.exit('Установите официальный tunnel-client в .venv/openai по инструкции docs/dot.md.')
    print('https://platform.openai.com/settings/organization/api-keys')
    key=getpass('Ограниченный ключ с Tunnels Read + Use (ввод скрыт): ').strip()
    if not re.fullmatch(r'sk-[a-zA-Z0-9_-]{20,512}',key) or key.startswith('sk-admin-'):
        sys.exit('Нужен runtime-ключ.')
    if access.load('tunnel.json').get('id') not in (None,tid):
        sys.exit('Сначала отключите прежний туннель командой ВЫКЛ.')
    # Test the local transport without serializing the credential to disk.
    with tunnel.bridge(tid,key) as (path,env):
        subprocess.run([str(tunnel.CLIENT),'doctor','--config',str(path)],env=env,
                       timeout=40,capture_output=True,check=True)
    tunnel.store(key)
    access.save('tunnel.json',dict(id=tid))
    startup.configure(True, discovery=not policy.get('events'))
    print('Локальная проверка пройдена. Ожидаю готовности туннеля…')
    import time
    for _ in range(30):
        time.sleep(1)
        if tunnel.ready():
            print('Туннель готов. Добавьте Telegram Mac через Plugins → Add custom MCP server → Tunnel.')
            if not policy.get('events'):
                print('Выберите чаты в «Личный Telegram.command» и включите События Dot.')
            return
    sys.exit('Готовность не подтверждена. Проверьте права ключа, сеть и доступ к Связке ключей.')


def disconnect(policy):
    import local_sync
    if policy.get('account'):
        local_sync.select(policy['account'],policy['chats'],policy.get('auto',False))
    access.save('tunnel.json',{})
    access.save('tunnel-state.json',{})
    startup.configure(bool(policy.get('auto') and policy['chats']))
    subprocess.run(['/usr/bin/security','delete-generic-password','-a',tunnel.account(),'-s',tunnel.SERVICE],
                   capture_output=True)
    print('Локальная доставка отключена. Отзовите ключ также в OpenAI Platform.')


if __name__=='__main__':
    try:
        main()
    except (Exception,KeyboardInterrupt) as exc:
        sys.exit('Подключение не подтверждено. Проверьте настройки и Связку ключей. '+type(exc).__name__)
