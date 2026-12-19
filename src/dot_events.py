"""Private MCP Events receiver and signed, persistent webhook outbox."""
import base64
import hashlib
import hmac
import http.client
import ipaddress
import json
import re
import secrets
import socket
import sqlite3
import ssl
import time
from contextlib import contextmanager, closing
from datetime import datetime, timezone
from urllib.parse import urlsplit

import access

NAME = 'message.created'


def now():
    return int(time.time())


def iso(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc).isoformat().replace('+00:00', 'Z')


@contextmanager
def database():
    with closing(sqlite3.connect(access.HOME/'events.sqlite', timeout=8)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA secure_delete=ON')
        db.executescript('''
          CREATE TABLE IF NOT EXISTS subs(
            id TEXT PRIMARY KEY, owner INTEGER, chat TEXT, url TEXT, secret TEXT, old TEXT,
            rotate INTEGER, start INTEGER, expires INTEGER, verified INTEGER);
          CREATE TABLE IF NOT EXISTS outbox(
            sub TEXT REFERENCES subs(id) ON DELETE CASCADE, eid TEXT, body TEXT,
            due INTEGER, tries INTEGER DEFAULT 0, PRIMARY KEY(sub,eid));
          CREATE TABLE IF NOT EXISTS checkpoint(
            sub TEXT PRIMARY KEY REFERENCES subs(id) ON DELETE CASCADE, stamp INTEGER);
          CREATE TABLE IF NOT EXISTS delivered(
            sub TEXT REFERENCES subs(id) ON DELETE CASCADE, eid TEXT, stamp INTEGER,
            PRIMARY KEY(sub,eid));
        ''')
        with db:
            yield db


def allowed():
    p = access.load('access.json')
    return p.get('account'), set(p.get('events', [])) & p.get('chats', {}).keys()


def prune():
    if not (access.HOME/'events.sqlite').exists():
        return
    with database() as db:
        owner, chats = allowed()
        for row in db.execute('SELECT * FROM subs').fetchall():
            if row['owner'] != owner or row['chat'] not in chats or row['expires'] <= now():
                db.execute('DELETE FROM subs WHERE id=?', (row['id'],))
        db.execute('UPDATE subs SET old=NULL WHERE old IS NOT NULL AND rotate<=?', (now(),))
        db.execute('DELETE FROM delivered WHERE stamp<?', (now()-8*86400,))


def validate_url(url):
    u = urlsplit(url)
    if (u.scheme != 'https' or u.port not in (443,None) or u.username is not None or
            u.fragment or not re.fullmatch(r'(?:[a-z0-9-]+\.)*(?:openai\.com|chatgpt\.com)',u.hostname or '')):
        raise ValueError
    return u


def key(value):
    if not value.startswith('whsec_') or len(value)>100:
        raise ValueError
    raw = base64.b64decode(value[6:], validate=True)
    if not 24<=len(raw)<=64:
        raise ValueError
    return raw


def send(sub, eid, body):
    u = validate_url(sub['url'])
    stamp = str(now())
    keys = [sub['secret']]
    if sub['old'] and sub['rotate']>now():
        keys.append(sub['old'])
    payload = (eid+'.'+stamp+'.'+body).encode()
    signatures = ['v1,'+base64.b64encode(hmac.digest(key(k),payload,'sha256')).decode() for k in keys]
    headers = {'Content-Type':'application/json','webhook-id':eid,'webhook-timestamp':stamp,
               'webhook-signature':' '.join(signatures),'X-MCP-Subscription-Id':sub['id']}
    # Pin DNS at connection time. Never use a proxy or follow a redirect.
    addresses = socket.getaddrinfo(u.hostname,443,type=socket.SOCK_STREAM)
    for family,kind,proto,_,addr in addresses:
        ip = ipaddress.ip_address(addr[0])
        if not ip.is_global or ip.is_multicast or getattr(ip,'ipv4_mapped',None):
            raise ValueError
    ctx = ssl.create_default_context()
    for family,kind,proto,_,addr in addresses[:3]:
        sock = socket.socket(family,kind,proto)
        sock.settimeout(6)
        try:
            sock.connect(addr)
        except OSError:
            sock.close()
            continue
        with closing(http.client.HTTPSConnection(u.hostname,timeout=6,context=ctx)) as conn:
            conn.sock = ctx.wrap_socket(sock,server_hostname=u.hostname)
            conn.request('POST',(u.path or '/')+('?' + u.query if u.query else ''),body.encode(),headers)
            response = conn.getresponse()
            return response.status,response.read(8192)
    raise ConnectionError


class VerificationError(Exception):
    pass


def subscribe(p, remove=False):
    owner, chats = allowed()
    args, delivery = p['arguments'], p['delivery']
    chat = args['chat_id']
    if (not owner or chat not in chats or set(args)!={'chat_id'} or p['name']!=NAME or
            delivery['mode']!='webhook'):
        raise ValueError
    url = delivery['url']
    validate_url(url)
    sid = 'sub_'+hashlib.sha256(json.dumps([owner,url,NAME,chat]).encode()).hexdigest()
    with database() as db:
        if remove:
            db.execute('DELETE FROM subs WHERE id=?',(sid,))
            return {}
        prev = db.execute('SELECT * FROM subs WHERE id=? AND expires>?',(sid,now())).fetchone()
    secret = delivery['secret']
    key(secret)
    ttl = p.get('ttlMs')
    if ttl is not None and (type(ttl)!=int or ttl<=0):
        raise ValueError
    expires = now()+max(60,min(86400,(ttl or 86400000)//1000))
    rotating = prev and prev['secret']!=secret
    sub = dict(id=sid,owner=owner,chat=chat,url=url,secret=secret,
               old=prev['secret'] if rotating else prev['old'] if prev else None,
               rotate=now()+300 if rotating else prev['rotate'] if prev else 0,
               start=prev['start'] if prev else now()+1,expires=expires,
               verified=prev['verified'] if prev else 0)
    if rotating or sub['verified']<now()-600:
        challenge = secrets.token_urlsafe(32)
        try:
            status,data = send(sub,'verify_'+secrets.token_hex(16),
                               json.dumps(dict(type='verification',challenge=challenge)))
            if not 200<=status<300 or not hmac.compare_digest(challenge,json.loads(data)['challenge']):
                raise ValueError
        except Exception as exc:
            raise VerificationError('timeout' if isinstance(exc,TimeoutError) else 'challenge_failed') from None
        sub['verified']=now()
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        current, permitted = allowed()
        if owner!=current or chat not in permitted:
            raise ValueError
        db.execute('DELETE FROM subs WHERE id=? AND expires<=?',(sid,now()))
        db.execute('''INSERT INTO subs VALUES(:id,:owner,:chat,:url,:secret,:old,:rotate,:start,:expires,:verified)
          ON CONFLICT(id) DO UPDATE SET secret=:secret, old=:old,rotate=:rotate,expires=:expires,verified=:verified''',sub)
    return dict(id=sid,refreshBefore=iso(expires),cursor=None,truncated=False)


def backlog(chat):
    if chat not in allowed()[1] or not (access.HOME/'events.sqlite').exists():
        return None
    with database() as db:
        stamp=db.execute("""SELECT min(max(start,coalesce(c.stamp,0))) FROM subs s
          LEFT JOIN checkpoint c ON c.sub=s.id WHERE chat=? AND owner=? AND expires>?""",
          (chat,allowed()[0],now())).fetchone()[0]
        return max(stamp, now()-7*86400) if stamp else None


def scanned(owner,chat,stamp):
    with database() as db:
        db.execute("""INSERT OR REPLACE INTO checkpoint SELECT id,? FROM subs
                   WHERE owner=? AND chat=? AND start<=?""",(stamp,owner,chat,stamp))


def enqueue(owner,chat,messages):
    current, permitted = allowed()
    if owner!=current or chat not in permitted:
        return
    with database() as db:
        subs = db.execute('SELECT * FROM subs WHERE owner=? AND chat=? AND expires>?',(owner,chat,now())).fetchall()
        for item in messages:
            if chat != str(owner) and (item['outgoing'] or item.get('sender_id')==owner):
                continue
            stamp = int(datetime.fromisoformat(item['date']).timestamp())
            eid = 'evt_'+hashlib.sha256(f"{owner}:{chat}:{item['id']}".encode()).hexdigest()
            for s in subs:
                if stamp<s['start'] or stamp<now()-7*86400:
                    continue
                data = dict(chat_id=chat,message_id=str(item['id']),text=item['text'])
                body = json.dumps(dict(eventId=eid,name=NAME,timestamp=iso(stamp),data=data,cursor=None))
                db.execute('''INSERT OR IGNORE INTO outbox(sub,eid,body,due)
                  SELECT ?,?,?,? WHERE EXISTS(SELECT 1 FROM subs WHERE id=?)
                  AND NOT EXISTS(SELECT 1 FROM delivered WHERE sub=? AND eid=?)''',
                  (s['id'],eid,body,now(),s['id'],s['id'],eid))


def drain():
    prune()
    for _ in range(12):
        with database() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('''SELECT s.*, q.eid, q.body, q.tries FROM outbox q JOIN subs s ON s.id=q.sub
                                WHERE q.due<=? ORDER BY q.rowid LIMIT 1''',(now(),)).fetchone()
            if not row:
                return
            pair = (row['id'],row['eid'])
            stamp = datetime.fromisoformat(json.loads(row['body'])['timestamp']).timestamp()
            if stamp < now() - 7*86400:
                db.execute('DELETE FROM outbox WHERE sub=? AND eid=?', pair)
                continue
            db.execute('UPDATE outbox SET due=? WHERE sub=? AND eid=?',(now()+60,*pair))
        owner, chats = allowed()
        if owner!=row['owner'] or row['chat'] not in chats or row['expires']<=now():
            continue
        try:
            status,_ = send(row,row['eid'],row['body'])
        except Exception:
            status = 503
        with database() as db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM outbox WHERE sub=? AND eid=?',pair).fetchone():
                continue
            if status==410:
                db.execute('DELETE FROM subs WHERE id=?',(row['id'],))
            elif status in (408,429) or status>=500:
                # A long outage must not turn a failed request into a delivery receipt.
                delay = min(300, 10 * 2**min(row['tries'], 5))
                db.execute('UPDATE outbox SET tries=tries+1,due=? WHERE sub=? AND eid=?',
                           (now()+delay,*pair))
            else:
                db.execute('DELETE FROM outbox WHERE sub=? AND eid=?',pair)
                db.execute('INSERT OR IGNORE INTO delivered VALUES(?,?,?)',(*pair,now()))
            access.save('delivery.json',dict(stamp=now(),status=status))
