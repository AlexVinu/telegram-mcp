"""One private Telegram client. No inbound port and no bot token."""
import asyncio
import json
import logging
import os
import re
import urllib.request
from urllib.error import HTTPError

from telethon import TelegramClient, events, utils
from telethon.sessions import StringSession


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Relay:
    def __init__(self, config):
        self.owner = config['owner']
        self.allowed = set(config['ids'])
        self.url = config['url']
        if not re.fullmatch(r'https://telegram-dot-[a-f0-9]{8}\.[a-z0-9-]+\.workers\.dev/personal', self.url):
            raise ValueError('Invalid Worker URL')
        self.key = config['key']
        self.capacity = asyncio.Semaphore(3)

    def send(self, payload):
        req = urllib.request.Request(self.url, data=json.dumps(payload).encode(),
            headers={'Content-Type':'application/json','Authorization':'Bearer '+self.key})
        with urllib.request.build_opener(NoRedirect).open(req, timeout=12) as res:
            return json.load(res)

    async def post(self, action, **data):
        async with self.capacity:
            for delay in (0, 2, 5, 15, 30):
                await asyncio.sleep(delay)
                try:
                    return await asyncio.to_thread(self.send, dict(owner=self.owner, action=action, **data))
                except HTTPError as exc:
                    if exc.code < 500 and exc.code != 429:
                        raise
                except (OSError,ValueError):
                    pass
        raise ConnectionError('Worker unavailable')

    async def incoming(self, message):
        chat = str(message.chat_id)
        if chat not in self.allowed or message.out or message.action or str(message.sender_id)==self.owner:
            return
        meta = dict(chat=chat,date=int(message.date.timestamp()))
        # Neither the body nor the sender goes to the Worker before permission is checked.
        if (await self.post('check',**meta)).get('allow'):
            await self.post('message',**meta,mid=message.id,text=message.message or '')

    async def run(self, client):
        me = await client.get_me()
        if not me or me.bot or str(me.id)!=self.owner:
            raise PermissionError('Different account')
        peers = {}
        catalog = []
        async for d in client.iter_dialogs(ignore_migrated=True):
            ident = str(d.id)
            if ident in self.allowed and str(utils.get_peer_id(d.input_entity))==ident:
                peers[ident] = d.input_entity
                catalog.append(dict(id=ident,title=(d.name or ident)[:90]))
        self.allowed.intersection_update(peers)
        await self.post('catalog',chats=catalog)
        if not self.allowed:
            raise PermissionError('No matching dialogs')

        async def handler(event):
            try:
                await self.incoming(event.message)
            except Exception:
                print('Message relay failed',flush=True)

        client.add_event_handler(handler,events.NewMessage(incoming=True))
        print('Telegram connected',flush=True)
        while client.is_connected():
            await self.post('heartbeat')
            try:
                await asyncio.wait_for(asyncio.shield(client.disconnected),timeout=60)
            except TimeoutError:
                continue
        raise ConnectionError('Disconnected')


async def run(config):
    relay = Relay(config)
    client = TelegramClient(StringSession(config['session']),int(config['api_id']),config['api_hash'],
                            device_model='Telegram Dot Relay',auto_reconnect=True)
    try:
        await client.connect()
        await relay.run(client)
    finally:
        await client.disconnect()


if __name__=='__main__':
    logging.disable(logging.CRITICAL)
    try:
        asyncio.run(run(json.loads(os.environ['TG_CONFIG'])))
    except Exception as exc:
        print('Relay stopped:',type(exc).__name__,flush=True)
        raise SystemExit(1) from None
