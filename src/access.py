import asyncio
import host
import json
import os
from contextlib import asynccontextmanager
from getpass import getpass
from pathlib import Path
from tempfile import NamedTemporaryFile

from telethon import TelegramClient, utils

HOME = host.data_dir()
os.umask(0o077)


def load(name):
    try:
        return json.loads((HOME / name).read_text())
    except FileNotFoundError:
        return {}


def save(name, value):
    with NamedTemporaryFile(mode="w", dir=HOME, delete=False) as tmp:
        path = Path(tmp.name)
    try:
        path.write_text(json.dumps(value), encoding="utf-8")
        host.replace(path, HOME / name)
    finally:
        path.unlink(missing_ok=True)


@asynccontextmanager
async def connect(setup=False, live=False):
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (HOME / "lock").open("a") as lock:
        for attempt in range(60):
            try:
                host.exclusive(lock)
                break
            except BlockingIOError:
                if live or attempt==59:
                    raise
                if attempt==0:
                    (HOME / "yield-session").touch()
                await asyncio.sleep(.2)
        (HOME / "yield-session").unlink(missing_ok=True)
        credentials = load("api.json")
        if not credentials and setup:
            print("Получите api_id и api_hash на https://my.telegram.org/apps")
            credentials = dict(api_id=int(input("api_id: ")), api_hash=getpass("api_hash: ").strip())
        if not credentials:
            raise PermissionError
        client = TelegramClient(str(HOME / "telegram"), **credentials,
                                receive_updates=live, flood_sleep_threshold=0)
        try:
            if setup:
                await client.start(phone=lambda: input("Телефон с кодом страны: "),
                                   code_callback=lambda: getpass("Код Telegram: "),
                                   password=lambda: getpass("Пароль 2FA: "))
            else:
                await client.connect()
            user = await client.get_me()
            if not user or user.bot:
                raise PermissionError
            if setup:
                save("api.json", credentials)
            yield client, user.id
        finally:
            await client.disconnect()


async def catalog():
    async with connect(True) as (client, uid):
        chats = {str(uid): dict(title="Избранное", kind="Личный")}
        async for d in client.iter_dialogs(ignore_migrated=True):
            if d.id == uid:
                continue
            kind = "Группа" if d.is_group else "Канал" if d.is_channel else "Личный"
            chats[str(d.id)] = dict(title=d.name or str(d.id), kind=kind)
        return uid, chats


def snapshot():
    policy = load("access.json")
    return policy.get("account"), policy.get("chats", {})


async def resolve_peer(client, chat_id, uid):
    peer = (await client.get_me(input_peer=True) if chat_id == str(uid)
            else await client.get_input_entity(int(chat_id)))
    if str(utils.get_peer_id(peer)) != chat_id:
        raise PermissionError
    return peer


async def read(chat_id, limit, before_id):
    uid, chats = snapshot()
    if not uid or chat_id not in chats:
        raise PermissionError
    if not 1 <= limit <= 50 or before_id < 0:
        raise ValueError
    async with asyncio.timeout(25), connect() as (client, actual):
        if uid != actual:
            raise PermissionError
        peer = await resolve_peer(client, chat_id, actual)
        result = []
        async for msg in client.iter_messages(peer, limit=limit, offset_id=before_id):
            if str(msg.chat_id) != chat_id:
                raise PermissionError
            result.append(dict(id=msg.id, date=msg.date.isoformat(), outgoing=msg.out,
                               sender_id=msg.sender_id, text=msg.message or ""))
    current, allowed = snapshot()
    if current != uid or chat_id not in allowed:
        raise PermissionError
    return result
