"""Experimental foreground-only Android session in a Linux userland."""
import asyncio
import sys
import time

import access
import dot_live
import dot_setup
import host
import worker


async def monitor():
    last_delivery = None
    last_ready = None
    previous = time.time()
    while True:
        now = time.time()
        if now - previous > 15:
            print(f'Пауза процесса {now - previous:.0f} с', flush=True)
        previous = now
        state = access.load('tunnel-state.json')
        ready = bool(state.get('ready') and now - state.get('stamp', 0) < 35)
        if ready != last_ready:
            print('Туннель готов' if ready else 'Ожидание туннеля', flush=True)
            last_ready = ready
        delivery = access.load('delivery.json')
        if delivery and delivery != last_delivery:
            print(f"Последняя доставка {time.ctime(delivery['stamp'])}, HTTP {delivery['status']}", flush=True)
            last_delivery = delivery
        await asyncio.sleep(5)


async def session(key):
    status = asyncio.create_task(monitor())
    try:
        await dot_live.main(key)
    finally:
        status.cancel()
        await asyncio.gather(status, return_exceptions=True)


def listen(key):
    access.save('tunnel-state.json', {})
    try:
        asyncio.run(session(key))
    finally:
        access.save('tunnel-state.json', {})


def main():
    access.HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (access.HOME / 'worker.lock').open('a') as lock:
        host.exclusive(lock)
        policy = access.load('access.json')
        if not policy.get('events') and not access.load('tunnel.json').get('id'):
            if not (policy.get('auto') and policy.get('chats')):
                sys.exit('Сначала выберите чаты и автообновление в mobile-settings.')
            print('Локальное обновление каждые пять минут. Для выхода нажмите Ctrl+C.')
            asyncio.run(worker.periodic())
        else:
            dot_setup.main(foreground=listen)


if __name__ == '__main__':
    if sys.platform != 'linux':
        sys.exit('Мобильный режим требует Linux-окружение на Android.')
    try:
        main()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    except Exception as exc:
        sys.exit('Не удалось запустить мобильный режим. ' + type(exc).__name__)
