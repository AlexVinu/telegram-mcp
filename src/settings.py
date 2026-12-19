import asyncio
import host as system_host
import json
import secrets
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import access
import local_sync
import startup
import dot_events
import time

UI = Path(__file__).resolve().parents[1] / "ui"


def panel(uid, chats, demo=False, selection=None, mobile=False):
    token = secrets.token_urlsafe(32)
    owner, previous = (None, {}) if demo or selection is not None else access.snapshot()
    selected = list(previous.keys() & chats.keys()) if uid == owner else []
    revision = 0
    auto = access.load("access.json").get("auto", True) if not demo and selection is None else False
    enabled = list(dot_events.allowed()[1] & set(selected)) if uid == owner and not demo else []
    warning = ""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respond(self, data, mime="application/json"):
            self.send_response(200)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            files = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
                     "/app.js": ("app.js", "text/javascript")}
            if self.headers.get("Host") != host or self.path not in files:
                return self.send_error(404)
            name, mime = files[self.path]
            self.respond((UI / name).read_bytes(), mime)

        def do_POST(self):
            nonlocal selected, revision, auto, warning, enabled
            if (self.headers.get("Host") != host or self.headers.get("Origin") != "http://" + host
                    or self.headers.get("Authorization") != "Bearer " + token):
                return self.send_error(403)
            if self.path == "/save":
                try:
                    size = int(self.headers["Content-Length"])
                    if not 0 < size <= 1000000:
                        raise ValueError
                    payload = json.loads(self.rfile.read(size))
                    ids = payload["ids"]
                    if not isinstance(ids, list) or not all(i in chats for i in ids):
                        raise ValueError
                    requested = payload.get("events", [])
                    if not isinstance(requested,list) or not set(requested).issubset(ids):
                        raise ValueError
                    if requested and (not payload.get("auto") or selection is not None):
                        raise ValueError
                    if payload["revision"] != revision:
                        return self.send_error(409)
                except (KeyError, ValueError, TypeError):
                    return self.send_error(400)
                if selection is not None:
                    if not 1 <= len(ids) <= 30:
                        return self.send_error(400)
                    selection[:] = ids
                elif not demo:
                    auto = payload.get("auto") is True
                    local_sync.select(uid, {i: chats[i] for i in ids}, auto, requested)
                    warning = ""
                    try:
                        if not mobile:
                            startup.configure(auto and bool(ids))
                    except Exception:
                        warning = "Права сохранены. Не удалось настроить фоновую задачу. Проверьте автозапуск и повторите сохранение."
                elif demo:
                    auto = payload.get("auto") is True
                enabled = requested
                selected = ids
                revision += 1
            elif self.path == "/sync" and not demo and selection is None:
                return self.respond(json.dumps(dict(message=asyncio.run(local_sync.sync(manual=True)))).encode())
            elif self.path != "/state":
                return self.send_error(404)
            status = {}
            if not demo and selection is None:
                status = dot_status(uid)
            self.respond(json.dumps(dict(chats=chats, events=enabled, dot=status, selected=selected, account=str(uid),
                                         demo=demo, mobile=mobile, personal=selection is not None, revision=revision,
                                         auto=auto, warning=warning, finished=access.load("inbox.json").get("finished") if not demo else None)).encode())

    server = HTTPServer(("127.0.0.1", 0), Handler)
    host = f"127.0.0.1:{server.server_port}"
    return server, f"http://{host}/#{token}"


def dot_status(uid):
    status = access.load("tunnel-state.json")
    result = dict(configured=bool(access.load("tunnel.json").get("id")),
                  ready=bool(status.get("ready") and time.time()-status.get("stamp",0)<35),
                  subscriptions={}, delivery=access.load("delivery.json"))
    if (access.HOME / "events.sqlite").exists():
        with dot_events.database() as db:
            result["subscriptions"]=dict(db.execute("SELECT chat,count(*) FROM subs WHERE owner=? AND expires>? GROUP BY chat",
                                                    (uid,int(time.time()))))
    return result


def main():
    demo = "--demo" in sys.argv
    if demo:
        uid = "Демо"
        chats = {str(i): dict(title=t, kind=k) for i, (t, k) in enumerate([
            ("Университет", "Группа"), ("Аня", "Личный"), ("Новости факультета", "Канал"),
            ("Проектная команда", "Группа"), ("Избранное", "Личный")], 1)}
    else:
        access.HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock = (access.HOME / "settings.lock").open("a")
        system_host.exclusive(lock)
        uid, chats = asyncio.run(access.catalog())
    mobile = "--mobile" in sys.argv
    server, url = panel(uid, chats, demo, mobile=mobile)
    with server:
        print("Настройки открыты. После сохранения нажмите Ctrl+C в Терминале.")
        if mobile or not webbrowser.open(url):
            print(url)
        server.serve_forever()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except BlockingIOError:
        sys.exit("Уже открыты настройки или идёт чтение. Повторите позже.")
    except Exception as exc:
        sys.exit(f"Ошибка {type(exc).__name__}. Проверьте данные входа и подключение.")
