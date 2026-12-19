from datetime import datetime, UTC
from types import SimpleNamespace
from unittest.mock import patch
from contextlib import asynccontextmanager
import unittest
import tempfile
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from telethon.tl.types import InputPeerUser
import local_sync as sync
import access
import startup
import plistlib
import subprocess


class SyncTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp=self.enterContext(tempfile.TemporaryDirectory())
        self.root=Path(tmp)
        self.enterContext(patch.object(access,'HOME',self.root))
        self.allowed={'1':dict(title='Группа')}
        self.ids=[5,4]
        self.calls=[]
        self.revoke=False
        self.uid=42
        async def entity(i):
            self.calls.append(i)
            return InputPeerUser(i,84)
        async def messages(peer,limit):
            self.assertEqual(limit,100)
            for i in self.ids:
                yield SimpleNamespace(id=i,chat_id=1,message='test',date=datetime.now(UTC),sender_id=3,out=False)
            if self.revoke:
                sync.select(42,{},True)
        @asynccontextmanager
        async def connect():
            yield SimpleNamespace(get_input_entity=entity,iter_messages=messages),self.uid
        self.enterContext(patch.object(access,'connect',connect))

    async def test_updates(self):
        sync.select(42,self.allowed,True)
        await sync.sync()
        self.assertEqual(self.calls,[1])
        self.assertEqual([x['id'] for x in sync.cached('1')['messages']],[5,4])
        self.ids=[6,5]
        await sync.sync()
        self.assertEqual([x['id'] for x in sync.cached('1',5)['messages']],[6])
        self.assertEqual(len(sync.cached('1')['messages']),2)
        with self.assertRaises(PermissionError):
            sync.cached('2')
        sync.select(42,{},True)
        self.assertFalse(access.load('inbox.json')['chats'])

    async def test_revoked_during_pull(self):
        sync.select(42,self.allowed,True)
        self.revoke=True
        await sync.sync()
        self.assertFalse(access.load('inbox.json')['chats'])

    async def test_manual_and_wrong_account(self):
        sync.select(42,self.allowed,False)
        await sync.sync()
        self.assertEqual(self.calls,[])
        await sync.sync(manual=True)
        self.uid=59
        await sync.sync(manual=True)
        self.assertEqual(self.calls,[1])
        self.assertFalse(sync.cached('1')['messages'])

    def test_codex_setup_keeps_existing_mac_tunnel(self):
        import dot_tunnel
        access.save('tunnel.json', {'id':'test'})
        agent = self.root / 'sync.plist'
        runtime = self.root / 'runtime'
        runtime.mkdir()
        with patch.object(startup, 'AGENT', agent), patch.object(startup, 'DOMAIN', 'gui/test'), \
                patch.object(startup, 'launch', return_value=True) as launch, \
                patch.object(dot_tunnel, 'CLIENT', self.root / 'missing'), patch.object(startup.subprocess, 'run'):
            with self.assertRaises(FileNotFoundError):
                startup.configure_mac(True, discovery=True)
            launch.assert_not_called()
            (runtime / 'tunnel-client').write_text('existing')
            startup.configure_mac(True, discovery=True)
            self.assertTrue(plistlib.loads(agent.read_bytes())['KeepAlive'])
            self.assertEqual((runtime / 'tunnel-client').read_text(), 'existing')

    @unittest.skipUnless(sys.platform == 'darwin', 'macOS launchd')
    def test_agent(self):
        file=self.root/'test.plist'
        with patch.object(startup,'AGENT',file),patch.object(startup,'launch',side_effect=[True,True,True,True,False]):
            startup.configure(True)
            job=plistlib.loads(file.read_bytes())
            self.assertTrue(job['RunAtLoad'])
            self.assertEqual(len(job['StartCalendarInterval']),12)
            subprocess.run(['plutil','-lint',str(file)],check=True)
            result=subprocess.run(job['ProgramArguments'],env={'HOME':str(self.root)},capture_output=True,check=True)
            self.assertIn('Нет выбранных',result.stdout.decode())
            startup.configure(False)
            self.assertFalse(file.exists())
