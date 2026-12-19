"""Integration with OpenAI's official local control-plane emulator. No real credentials."""
import argparse
import base64
from datetime import datetime, timezone
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import httpx
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import dot_tunnel as tunnel
import dot_events as events
import access
import local_sync

parser = argparse.ArgumentParser()
parser.add_argument('--probe', type=int, nargs='?', const=600, default=0)
seconds = parser.parse_args().probe
if not 0 <= seconds <= 3600:
    parser.error('Probe must be between 0 and 3600 seconds')
if not __debug__:
    sys.exit('Run without Python optimization to enable assertions.')


def probe(call, send):
    print(f'Локальный тест на {seconds} с. Можно выключить экран.', flush=True)
    start = previous = time.time()
    longest = 0
    count = 0
    while previous - start < seconds:
        time.sleep(min(5, seconds - (previous - start)))
        now = time.time()
        longest = max(longest, now - previous)
        previous = now
        assert call('ping') == {}
        count += 1
        events.enqueue(42, '1', [dict(id=count, date=datetime.now(timezone.utc).isoformat(),
                                     outgoing=False, sender_id=1, text='probe')])
        before = send.call_count
        events.drain()
        assert send.call_count == before + 1
        assert json.loads(send.call_args.args[2])['data']['message_id'] == str(count)
    print(f'Тестовых событий принято: {count}. Максимальный интервал: {longest:.1f} с.')
    if longest > 15:
        sys.exit('Обнаружена пауза дольше 15 секунд.')


with tempfile.TemporaryDirectory() as folder:
    access.HOME=Path(folder)

    with tunnel.bridge('tunnel_'+'2'*32,'dummy') as (profile,env):
        subprocess.run([str(tunnel.CLIENT),'doctor','--config',str(profile)],env=env,check=True,capture_output=True)
        path=access.HOME/'proxy.json'
        proxy=subprocess.Popen([str(tunnel.CLIENT),'dev','proxy','--profile-file',str(profile),
            '--url-file',str(path),'--duration',f'{seconds+60}s'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if path.exists() and path.stat().st_size:
                    break
                time.sleep(.1)
            url=json.loads(path.read_text())['mcp_url']
            def call(method,params=None):
                r=httpx.post(url,headers={'Accept':'application/json, text/event-stream'},
                    json=dict(jsonrpc='2.0',id=1,method=method,params=params or {}),trust_env=False)
                assert r.status_code==200,(r.status_code,r.text[:350])
                return r.json()['result']
            assert 'events' in call('initialize',dict(protocolVersion='2025-11-25',capabilities={},clientInfo=dict(name='check',version='1')))['capabilities']
            assert call('tools/call',dict(name='list_chats'))['content'][0]['text']=='[]'
            local_sync.select(42,{'1':{'title':'Учёба'},'2':{'title':'Личное'}},True,['1'])
            assert 'Личное' not in call('tools/call',dict(name='list_chats'))['content'][0]['text']
            assert call('events/list')['events'][0]['name']==events.NAME
            p=dict(name=events.NAME,arguments={'chat_id':'1'},delivery=dict(mode='webhook',
                url='https://chatgpt.com/test',secret='whsec_'+base64.b64encode(b'a'*32).decode()))
            with patch.object(events,'send',side_effect=lambda s,i,b:(200,b.encode())) as send:
                assert call('events/subscribe',p)['id'].startswith('sub_')
                if seconds:
                    probe(call, send)
                assert call('events/unsubscribe',p)=={}
            print('doctor + official dev proxy: initialize, tools, events/list, subscribe and unsubscribe passed')
        finally:
            proxy.terminate()
            proxy.wait(timeout=10)
