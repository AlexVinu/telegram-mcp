import asyncio
import base64
import hashlib
import hmac
import json
from datetime import datetime, timezone
from pathlib import Path
import tempfile
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from telethon.tl.types import InputPeerUser, Message, PeerUser
import access
import dot_events as events
import dot_http
import dot_live
import local_sync


class DotTests(unittest.TestCase):
    def setUp(self):
        tmp=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(access,'HOME',Path(tmp)))
        self.clock=1800000000
        self.enterContext(patch.object(events,'now',side_effect=lambda:self.clock))
        self.chats={'1':dict(title='Учёба'),'2':dict(title='Приватный')}
        local_sync.select(42,self.chats,True,['1'])
        self.p=dict(name=events.NAME,arguments={'chat_id':'1'},delivery=dict(mode='webhook',
            url='https://chatgpt.com/test',secret='whsec_'+base64.b64encode(b'a'*32).decode()))
        self.send=self.enterContext(patch.object(events,'send',side_effect=lambda s,i,b:(200,b.encode())))

    def msg(self,mid=1,chat=1,out=False):
        return Message(id=mid,peer_id=PeerUser(chat),out=out,from_id=PeerUser(chat),
                       date=datetime.fromtimestamp(self.clock,timezone.utc),message='Тест')

    def test_scopes_and_callback(self):
        with self.assertRaises(ValueError):
            events.subscribe(dict(self.p,arguments={'chat_id':'2'}))
        with self.assertRaises(ValueError):
            events.subscribe(dict(self.p,delivery=dict(self.p['delivery'],url='https://chatgpt.com.example.org/test')))
        with self.assertRaises(ValueError):
            dot_http.rpc('tools/call',dict(name='read_messages',arguments={'chat_id':'2'}))
        self.send.assert_not_called()
        self.send.side_effect=lambda *args:(200,b'{}')
        with self.assertRaises(events.VerificationError):
            events.subscribe(self.p)
        self.assertIsNone(events.backlog('1'))

    def test_live_and_retry(self):
        sid=events.subscribe(self.p)['id']
        self.assertEqual(sid,events.subscribe(self.p)['id'])
        self.assertEqual(self.send.call_count,1)
        self.clock+=5
        for msg in [self.msg(chat=2),self.msg(out=True),self.msg(9),self.msg(9)]:
            dot_live.incoming(42,msg)
        self.send.side_effect=[(503,b''),(204,b'')]
        events.drain()
        self.clock+=11
        events.drain()
        self.assertEqual(self.send.call_count,3)
        self.assertEqual(self.send.call_args_list[1].args[1],self.send.call_args_list[2].args[1])
        self.assertEqual(json.loads(self.send.call_args.args[2])['data']['message_id'],'9')
        dot_live.incoming(42,self.msg(9))
        events.drain()
        self.assertEqual(self.send.call_count,3)
        dot_live.incoming(42,self.msg(10))
        local_sync.select(42,self.chats,True,[])
        events.drain()
        with events.database() as db:
            for table in ('outbox','subs','delivered'):
                self.assertEqual(db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)

    def test_backlog(self):
        events.subscribe(self.p)
        self.clock+=3600
        async def entity(i):
            return InputPeerUser(i,84)
        async def messages(peer,limit):
            self.assertIsNone(limit)
            for i in range(125,0,-1):
                yield self.msg(i)
        client=SimpleNamespace(get_input_entity=entity,iter_messages=messages)
        local_sync.select(42,{'1':self.chats['1']},True,['1'])
        asyncio.run(local_sync.sync(session=(client,42)))
        self.assertEqual(len(local_sync.cached('1')['messages']),100)
        with events.database() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM outbox').fetchone()[0],125)
        self.assertEqual(events.backlog('1'),self.clock)
        events.subscribe(self.p,remove=True)
        self.assertIsNone(events.backlog('1'))

    def test_outage_longer_than_first_six_retries(self):
        events.subscribe(self.p)
        self.clock += 10
        dot_live.incoming(42, self.msg(31))
        self.send.side_effect = ConnectionError
        for _ in range(8):
            events.drain()
            self.clock += 301
        with events.database() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM outbox').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT count(*) FROM delivered').fetchone()[0], 0)
        self.send.side_effect = lambda *args: (204, b'')
        events.drain()
        self.assertEqual(access.load('delivery.json')['status'], 204)
        dot_live.incoming(42, self.msg(31))
        events.drain()
        self.assertEqual(self.send.call_count, 10)

    def test_renewals_do_not_extend_message_retention(self):
        events.subscribe(self.p)
        self.clock += 10
        dot_live.incoming(42, self.msg(31))
        for _ in range(15):
            self.clock += 43200
            events.subscribe(self.p)
        before = self.send.call_count
        events.drain()
        self.assertEqual(self.send.call_count, before)
        with events.database() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM outbox').fetchone()[0], 0)

    def test_interrupted_history_replayed_once(self):
        events.subscribe(self.p)
        self.clock += 60
        since = events.backlog('1')
        offline = True
        async def entity(i):
            return InputPeerUser(i, 84)
        async def history(peer, limit):
            yield self.msg(12)
            if offline:
                raise ConnectionError
            yield self.msg(11)
        client = SimpleNamespace(get_input_entity=entity, iter_messages=history)
        asyncio.run(local_sync.sync(session=(client, 42)))
        self.assertEqual(events.backlog('1'), since)
        offline = False
        for _ in range(2):
            asyncio.run(local_sync.sync(session=(client, 42)))
            events.drain()
        delivered = [json.loads(c.args[2])['data']['message_id'] for c in self.send.call_args_list[1:]]
        self.assertEqual(delivered, ['11','12'])

    def test_saved_messages(self):
        local_sync.select(42,{'42':dict(title='Избранное')},True,['42'])
        events.subscribe(dict(self.p,arguments={'chat_id':'42'}))
        self.clock+=5
        dot_live.incoming(42,self.msg(44,chat=42,out=True))
        events.drain()
        self.assertEqual(self.send.call_count,2)
        self.assertEqual(json.loads(self.send.call_args.args[2])['data']['chat_id'],'42')

    def test_expiry(self):
        events.subscribe(dict(self.p,ttlMs=60000))
        self.clock+=10
        dot_live.incoming(42,self.msg())
        self.clock+=60
        events.drain()
        self.assertEqual(self.send.call_count,1)

    def test_signing_and_private_address(self):
        sub=dict(self.p['delivery'],id='sub',old=None,rotate=0)
        send=self.send
        with patch.object(events.socket,'getaddrinfo',return_value=[(2,1,6,'',('127.0.0.1',443))]):
            with self.assertRaises(ValueError):
                ORIGINAL(sub,'evt','{}')
        with patch.object(events.socket,'getaddrinfo',return_value=[(2,1,6,'',('8.8.8.8',443))]), \
            patch.object(events.socket,'socket'), patch.object(events.ssl,'create_default_context'), \
            patch.object(events.http.client,'HTTPSConnection') as conn:
            ORIGINAL(sub,'evt','{}')
            headers=conn.return_value.request.call_args.args[3]
            expected=hmac.digest(b'a'*32,('evt.'+str(self.clock)+'.{}').encode(),'sha256')
            self.assertEqual(headers['webhook-signature'],'v1,'+base64.b64encode(expected).decode())


ORIGINAL=events.send
