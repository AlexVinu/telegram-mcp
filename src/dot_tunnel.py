"""Run the official tunnel client with a private, local MCP endpoint."""
import asyncio
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from contextlib import contextmanager
import http.client
from urllib.parse import urlsplit

import access
import dot_http

SERVICE='local.telegram-mcp.dot'
CLIENT=Path(__file__).with_name('tunnel-client')
if not CLIENT.exists():
    CLIENT=Path(__file__).resolve().parents[1]/'.venv/openai/tunnel-client'


def account():
    return str(os.getuid())


def credential():
    p=subprocess.run(['/usr/bin/security','find-generic-password','-a',account(),'-s',SERVICE,'-w'],
                     capture_output=True,timeout=45,check=True)
    return p.stdout.decode().strip()


def store(key):
    if not re.fullmatch(r'sk-[a-zA-Z0-9_-]{20,512}',key) or key.startswith('sk-admin-'):
        raise ValueError('Нужен ограниченный runtime-ключ.')
    # Interactive stdin prevents the secret from appearing in the process list.
    command=f'add-generic-password -U -a {account()} -s {SERVICE} -w {key}\n'
    subprocess.run(['/usr/bin/security','-i'],input=command.encode(),capture_output=True,check=True,timeout=60)
    if credential()!=key:
        raise ValueError('Не удалось сохранить ключ')


def profile(server,tid):
    if not re.fullmatch(r'tunnel_[a-zA-Z0-9_-]{8,100}',tid):
        raise ValueError('Проверьте tunnel_id')
    path=access.HOME/'dot.yaml'
    path.write_text(f'''config_version: 1
control_plane:
  base_url: "https://api.openai.com"
  tunnel_id: "{tid}"
  api_key: "env:CONTROL_PLANE_API_KEY"
health:
  listen_addr: "127.0.0.1:0"
  url_file: {json.dumps(str(access.HOME/'health.url'))}
mcp:
  oauth_discovery: disabled
  extra_headers:
    X-Local-Key: "env:TG_LOCAL_KEY"
  discovery_extra_headers:
    X-Local-Key: "env:TG_LOCAL_KEY"
  server_urls:
    - channel: main
      url: "http://127.0.0.1:{server.server_port}/mcp"
''')
    return path


@contextmanager
def bridge(tid,key):
    with dot_http.endpoint() as server:
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            path=profile(server,tid)
            env=dict(HOME=str(Path.home()),PATH='/usr/bin:/bin',CONTROL_PLANE_API_KEY=key,TG_LOCAL_KEY=server.auth)
            yield path,env
        finally:
            server.shutdown()
            thread.join()


def ready():
    try:
        u=urlsplit((access.HOME/'health.url').read_text().strip())
        if u.hostname!='127.0.0.1' or u.scheme!='http':
            return False
        conn=http.client.HTTPConnection(u.hostname,u.port,timeout=2)
        try:
            conn.request('GET','/readyz')
            return conn.getresponse().status==200
        finally:
            conn.close()
    except (OSError,ValueError,http.client.HTTPException):
        return False


async def run():
    tid=access.load('tunnel.json').get('id')
    if not tid:
        return
    while True:
        try:
            key=await asyncio.to_thread(credential)
            with bridge(tid,key) as (path,env):
                (access.HOME/'health.url').unlink(missing_ok=True)
                proc=await asyncio.create_subprocess_exec(str(CLIENT),'run','--config',str(path),env=env,
                    stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)
                try:
                    while proc.returncode is None:
                        ok=await asyncio.to_thread(ready)
                        access.save('tunnel-state.json',dict(ready=ok,stamp=time.time()))
                        await asyncio.sleep(10)
                finally:
                    if proc.returncode is None:
                        proc.terminate()
                        await proc.wait()
        except Exception:
            pass
        access.save('tunnel-state.json',dict(ready=False,stamp=time.time()))
        await asyncio.sleep(45)
