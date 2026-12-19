import os
import sys
import tempfile
import threading
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from datetime import datetime, UTC

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from telethon.tl.types import InputPeerUser

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import access
import server
import settings


class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.enterContext(patch.object(access, "HOME", self.home))
        self.chats = {"1": dict(title="Учёба", kind="Группа"), "2": dict(title="Банк", kind="Личный")}

    def allow(self):
        access.save("access.json", dict(account=42, chats={"1": self.chats["1"]}))

    async def test_stdio(self):
        params = StdioServerParameters(command=sys.executable, args=[str(ROOT/"src/server.py")],
                                       env={k: str(self.home) for k in ("HOME", "USERPROFILE", "LOCALAPPDATA")})
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            tools = {t.name:t for t in (await client.list_tools()).tools}
            self.assertEqual(set(tools), {"read_messages","list_chats","synced_messages",
                                          "show_telegram","open_telegram_settings","telegram_dot_status"})
            uri = tools["show_telegram"].meta["ui"]["resourceUri"]
            resource = (await client.read_resource(uri)).contents[0]
            self.assertEqual(resource.mimeType, "text/html;profile=mcp-app")
            self.assertIn("ui/initialize", resource.text)
            self.assertIn("window", tools["show_telegram"].inputSchema["properties"])
            self.assertFalse(tools["open_telegram_settings"].annotations.readOnlyHint)
            self.assertTrue((await client.call_tool("read_messages", {"chat_id":"2"})).isError)
            self.assertFalse((await client.call_tool("list_chats", {})).isError)

    async def test_interactive_login_does_not_save_challenges(self):
        async def start(phone, code_callback, password):
            self.assertEqual((phone(), code_callback(), password()), ('phone', 'code', 'password'))

        async def dialogs(**kwargs):
            yield SimpleNamespace(id=1, name='Study', is_group=True, is_channel=False)

        client = SimpleNamespace(start=start, get_me=AsyncMock(return_value=SimpleNamespace(id=42, bot=False)),
                                 iter_dialogs=dialogs, disconnect=AsyncMock())
        with patch.object(access, 'TelegramClient', return_value=client), patch('builtins.print'), \
                patch('builtins.input', side_effect=['1234', 'phone']), \
                patch.object(access, 'getpass', side_effect=['api-secret', 'code', 'password']):
            uid, chats = await access.catalog()
        self.assertEqual(uid, 42)
        self.assertEqual(set(chats), {'1', '42'})
        self.assertEqual(access.load('api.json'), {'api_id':1234, 'api_hash':'api-secret'})
        self.assertEqual(server.list_chats(), [])
        client.disconnect.assert_awaited_once()

    async def test_rejected_login(self):
        for identity in [None, SimpleNamespace(id=42, bot=True)]:
            client = SimpleNamespace(start=AsyncMock(), get_me=AsyncMock(return_value=identity),
                                     disconnect=AsyncMock())
            with patch.object(access, 'TelegramClient', return_value=client), patch('builtins.print'), \
                    patch('builtins.input', return_value='1234'), patch.object(access, 'getpass', return_value='fake'), \
                    self.assertRaises(PermissionError):
                await access.catalog()
            client.disconnect.assert_awaited_once()
            self.assertEqual(access.load('api.json'), {})

    async def test_saved_messages(self):
        async def dialogs(**kwargs):
            yield SimpleNamespace(id=42, name='Profile name')
        async def get_me(input_peer):
            self.assertTrue(input_peer)
            return InputPeerUser(42,12)
        client=SimpleNamespace(iter_dialogs=dialogs,get_me=get_me)
        @asynccontextmanager
        async def fake(setup):
            yield client,42
        with patch.object(access,'connect',fake):
            uid,chats=await access.catalog()
            self.assertEqual(chats,{'42':dict(title='Избранное',kind='Личный')})
            self.assertEqual((await access.resolve_peer(client,'42',uid)).user_id,42)

    async def test_block(self):
        self.assertEqual(server.list_chats(), [])
        self.allow()
        self.assertEqual([x["chat_id"] for x in server.list_chats()], ["1"])
        with patch.object(access,"connect") as conn:
            for key in ["2", "01", "@test", "-1"]:
                with self.assertRaises(PermissionError):
                    await access.read(key, 1, 0)
            with self.assertRaises(ValueError):
                await access.read("1", 51, 0)
            conn.assert_not_called()

    async def test_account_peer_revocation(self):
        self.allow()
        async def entity(i):
            return InputPeerUser(peer, 12)
        async def messages(*args, **kwargs):
            if revoke:
                access.save("access.json", {})
            yield SimpleNamespace(chat_id=1, id=8, date=datetime.now(UTC), sender_id=1, out=False, message="ok")
        @asynccontextmanager
        async def fake():
            yield SimpleNamespace(get_input_entity=entity, iter_messages=messages), uid
        with patch.object(access, "connect", fake):
            uid, peer, revoke = 42, 1, False
            self.assertEqual((await access.read("1", 2, 0))[0]["text"], "ok")
            for uid, peer, revoke in [(43,1,False), (42,2,False), (42,1,True)]:
                with self.assertRaises(PermissionError):
                    await access.read("1", 2, 0)
