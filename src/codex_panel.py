"""Codex panel metadata and owner-only local settings launcher."""
from pathlib import Path
import shutil
import subprocess
import sys

import access

ROOT = Path(__file__).resolve().parents[1]
URI = 'ui://telegram/panel-v1.html'


def snapshot():
    policy = access.load('access.json')
    allowed = policy.get('chats', {}) if policy.get('account') else {}
    events = set(policy.get('events', []))
    saved = str(policy.get('account'))
    chats = [dict(chat_id=key, title=chat['title'], kind=chat.get('kind', ''),
                  events=key in events, saved=key == saved) for key, chat in allowed.items()]
    chats.sort(key=lambda c: (not c['saved'], c['title'].casefold()))
    return dict(chats=chats, configured=(access.HOME / 'telegram.session').is_file(),
                auto=bool(policy.get('auto') and chats))


def launch_settings():
    # Keep the panel's bearer token and the login challenge out of MCP results.
    script = str(ROOT / 'src/settings.py')
    args = [sys.executable, '-E', '-s', script]
    if sys.platform == 'darwin':
        subprocess.run(['/usr/bin/open', '-a', 'Terminal', str(ROOT / 'Настройки.command')],
                       check=True, timeout=10, capture_output=True)
    elif sys.platform == 'win32':
        subprocess.Popen(args, creationflags=subprocess.CREATE_NEW_CONSOLE)
    else:
        terminal = next((p for p in ('x-terminal-emulator', 'gnome-terminal', 'konsole', 'xterm')
                         if shutil.which(p)), None)
        if not terminal:
            return 'Терминал не найден. Запустите python3 scripts/telegram.py settings из папки проекта.'
        flag = '--' if terminal == 'gnome-terminal' else '-e'
        subprocess.Popen([terminal, flag, *args], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return ('Запрошено открытие настроек на устройстве. Введите данные только в локальном терминале. '
            'Выберите чаты в браузере, сохраните и снова откройте панель Telegram.')


def local_panel():
    """Serve the widget to the owner's browser when the host lacks MCP Apps."""
    import asyncio
    import base64
    import hashlib
    import hmac
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import json
    import secrets
    import time

    token = secrets.token_urlsafe(32)
    html = (ROOT / 'ui/codex.html').read_bytes()
    script = html.split(b'<script>', 1)[1].split(b'</script>', 1)[0]
    digest = base64.b64encode(hashlib.sha256(script).digest()).decode()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def reply(self, body, mime):
            self.send_response(200)
            self.send_header('Content-Type', mime + '; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy',
                             f"default-src 'none'; script-src 'sha256-{digest}'; style-src 'unsafe-inline'; "
                             "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.headers.get('Host') != host or self.path != '/':
                return self.send_error(404)
            self.reply(html, 'text/html')

        def do_POST(self):
            if (self.path != '/tool' or self.headers.get('Host') != host
                    or self.headers.get('Origin') != 'http://' + host
                    or not hmac.compare_digest(self.headers.get('Authorization', '').encode(), bearer)):
                return self.send_error(403)
            try:
                length = int(self.headers['Content-Length'])
                if not 0 < length <= 2048:
                    raise ValueError
                payload = json.loads(self.rfile.read(length))
                name = payload['name']
                if name == 'show_telegram':
                    data = {'structuredContent': snapshot()}
                elif name == 'read_messages':
                    chat = payload['arguments']['chat_id']
                    if not isinstance(chat, str):
                        raise ValueError
                    messages = asyncio.run(access.read(chat, 20, 0))
                    data = {'structuredContent': {'result': messages}}
                elif name == 'open_telegram_settings':
                    data = {'content': [{'type':'text', 'text':launch_settings()}]}
                else:
                    return self.send_error(404)
            except Exception:
                return self.send_error(400)
            self.server.expires = time.monotonic() + 900
            self.reply(json.dumps(data).encode(), 'application/json')

    http = HTTPServer(('127.0.0.1', 0), Handler)
    host = f'127.0.0.1:{http.server_port}'
    bearer = ('Bearer ' + token).encode()
    http.expires = time.monotonic() + 900
    return http, f'http://{host}/#{token}'


def open_window():
    import threading
    import time
    http, url = local_panel()
    stopped = threading.Event()

    def serve():
        with http:
            http.timeout = 1
            while not stopped.is_set() and time.monotonic() < http.expires:
                http.handle_request()

    threading.Thread(target=serve, daemon=True).start()
    try:
        # Never pass the private URL to a text-mode browser using MCP stdio.
        if sys.platform == 'darwin':
            subprocess.run(['/usr/bin/open', url], check=True, capture_output=True, timeout=10)
        elif sys.platform == 'win32':
            import os
            os.startfile(url)
        else:
            subprocess.run(['xdg-open', url], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=True)
    except Exception:
        stopped.set()
        raise
    return 'Панель Telegram открыта в браузере на этом устройстве. После 15 минут бездействия доступ закроется.'
