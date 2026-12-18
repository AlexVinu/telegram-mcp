"""One bounded snapshot per selected chat. Invoked by launchd and on demand."""
import asyncio
import fcntl
import time
from contextlib import contextmanager, asynccontextmanager
from datetime import datetime, timezone

from telethon import errors
import access
import dot_events

LIMIT = 100


@contextmanager
def locked():
    with (access.HOME / 'sync.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def select(uid, chats, enabled, events=()):
    with locked():
        old = access.load('access.json')
        revision = old.get('revision', 0) + 1
        data = access.load('inbox.json')
        keep = data.get('chats', {}) if uid == data.get('account') == old.get('account') else {}
        access.save('access.json', dict(account=uid, chats=chats, auto=enabled, revision=revision, events=sorted(set(events) & chats.keys()) if enabled else []))
        access.save('inbox.json', dict(account=uid, chats={
            key: keep[key] for key in chats if key in keep and key in old.get('chats', {})
        }))


    dot_events.prune()


def cached(chat_id, after_id=0):
    if after_id < 0:
        raise ValueError('Некорректный ID')
    with locked():
        uid, allowed = access.snapshot()
        if not uid or chat_id not in allowed:
            raise PermissionError
        data = access.load('inbox.json')
        row = data.get('chats', {}).get(chat_id, {}) if data.get('account') == uid else {}
        return dict(updated=row.get('updated'), error=row.get('error') or data.get('error'),
                    messages=[m for m in row.get('messages', []) if m['id'] > after_id])


def update(policy, chat_id=None, **changes):
    with locked():
        if access.load('access.json') != policy:
            return False
        data = access.load('inbox.json')
        if data.get('account') != policy['account']:
            data = dict(account=policy['account'], chats={})
        if chat_id is None:
            data.update(changes)
        else:
            data['chats'].setdefault(chat_id, {}).update(changes)
        access.save('inbox.json', data)
        return True


async def latest(client, key, uid):
    peer = await access.resolve_peer(client, key, uid)
    items = []
    # The cache stays bounded even when the backlog spans several pages.
    scan_from = dot_events.backlog(key)
    async for msg in client.iter_messages(peer, limit=None if scan_from else LIMIT):
        if str(msg.chat_id) != key:
            raise PermissionError
        if scan_from and len(items)>=LIMIT and msg.date.timestamp()<scan_from:
            break
        if getattr(msg, 'ttl_period', None) or getattr(msg, 'action', None):
            continue
        items.append(dict(id=msg.id, date=msg.date.isoformat(), outgoing=msg.out,
                          sender_id=msg.sender_id, text=msg.message or ''))
        if len(items) >= LIMIT and (not scan_from or msg.date.timestamp()<scan_from):
            break
        if len(items)%100==0 and (access.HOME/'yield-session').exists():
            break
    return items


@asynccontextmanager
async def borrowed(session):
    yield session


async def sync(manual=False, session=None):
    policy = access.load('access.json')
    if not policy.get('chats') or not (manual or policy.get('auto')):
        return 'Нет выбранных чатов или автозагрузка выключена'
    if access.load('inbox.json').get('retry', 0) > time.time():
        return 'Telegram попросил подождать'
    failed = 0
    try:
        source = borrowed(session) if session else access.connect()
        async with asyncio.timeout(240), source as (client, uid):
            if uid != policy['account']:
                update(policy, chats={}, error='Аккаунт изменился')
                return 'Проверьте аккаунт Telegram'
            for key in policy['chats']:
                if session and (access.HOME/'yield-session').exists():
                    return 'Пауза'
                if access.load('access.json') != policy:
                    return 'Права изменились'
                try:
                    items = await latest(client, key, uid)
                except errors.FloodWaitError:
                    raise
                except (PermissionError, ValueError, errors.ChannelPrivateError, errors.ChatForbiddenError):
                    failed += 1
                    update(policy, key, messages=[], updated=None, error='Нет доступа в Telegram')
                except errors.RPCError:
                    failed += 1
                    update(policy, key, error='Ошибка Telegram')
                else:
                    if not update(policy, key, messages=items[:LIMIT], updated=datetime.now(timezone.utc).isoformat(), error=None):
                        return 'Права изменились'
                    if key in policy.get('events', []):
                        dot_events.enqueue(uid,key,reversed(items))
                        if items and not (access.HOME/'yield-session').exists():
                            dot_events.scanned(uid,key,int(datetime.fromisoformat(items[0]['date']).timestamp()))
    except BlockingIOError:
        return 'Telegram занят, повтор при следующем запуске'
    except errors.FloodWaitError as exc:
        update(policy, retry=int(time.time())+exc.seconds+1, error='Ограничение Telegram')
        return 'Telegram попросил подождать'
    except PermissionError:
        update(policy, chats={}, error='Требуется вход')
        return 'Требуется вход'
    except Exception as exc:
        update(policy, error=type(exc).__name__)
        return 'Не удалось обновить сообщения'
    update(policy, error=None, retry=0, finished=int(time.time()), failed=failed)
    return f"Обновлено чатов: {len(policy['chats'])-failed} из {len(policy['chats'])}"


if __name__ == '__main__':
    print(asyncio.run(sync()))
