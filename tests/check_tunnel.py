"""Integration with OpenAI's official local control-plane emulator. No real credentials."""
import base64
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

with tempfile.TemporaryDirectory() as folder:
    access.HOME=Path(folder)

    with tunnel.bridge('tunnel_'+'2'*32,'dummy') as (profile,env):
        subprocess.run([str(tunnel.CLIENT),'doctor','--config',str(profile)],env=env,check=True,capture_output=True)
        path=access.HOME/'proxy.json'
        proxy=subprocess.Popen([str(tunnel.CLIENT),'dev','proxy','--profile-file',str(profile),
            '--url-file',str(path),'--duration','30s'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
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
            with patch.object(events,'send',side_effect=lambda s,i,b:(200,b.encode())):
                assert call('events/subscribe',p)['id'].startswith('sub_')
                assert call('events/unsubscribe',p)=={}
            print('doctor + official dev proxy: initialize, tools, events/list, subscribe and unsubscribe passed')
        finally:
            proxy.terminate()
            proxy.wait(timeout=10)
