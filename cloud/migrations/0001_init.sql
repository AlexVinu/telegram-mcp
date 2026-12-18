CREATE TABLE chats(id TEXT PRIMARY KEY,title TEXT NOT NULL,history INTEGER DEFAULT 0,events INTEGER DEFAULT 0, history_since INTEGER DEFAULT 0, events_since INTEGER DEFAULT 0);
CREATE TABLE connection(id TEXT PRIMARY KEY,seq INTEGER);
CREATE TABLE messages(chat TEXT,mid INTEGER,stamp INTEGER,body TEXT,PRIMARY KEY(chat,mid));
CREATE TABLE subs(id TEXT PRIMARY KEY,chat TEXT,url TEXT,key TEXT,old TEXT,rotation INTEGER,expires INTEGER,verified INTEGER);
CREATE INDEX subscriptions ON subs(chat);
CREATE TABLE queue(sub TEXT,eid TEXT,body TEXT,due INTEGER,tries INTEGER DEFAULT 0,PRIMARY KEY(sub,eid));
CREATE INDEX pending ON queue(due);
CREATE TABLE grants(hash TEXT PRIMARY KEY,kind TEXT,value TEXT,expires INTEGER);
CREATE TABLE seen(id INTEGER PRIMARY KEY,stamp INTEGER);
CREATE INDEX seen_date ON seen(stamp);
CREATE INDEX retention ON messages(stamp);
CREATE TRIGGER revoke_events AFTER UPDATE OF events ON chats WHEN NEW.events=0 BEGIN
 DELETE FROM subs WHERE chat=NEW.id;
END;
CREATE TRIGGER revoke_history AFTER UPDATE OF history ON chats WHEN NEW.history=0 BEGIN
 DELETE FROM messages WHERE chat=NEW.id;
END;
CREATE TRIGGER stop AFTER DELETE ON subs BEGIN
 DELETE FROM queue WHERE sub=OLD.id;
END;
CREATE TRIGGER forget AFTER DELETE ON chats BEGIN
 DELETE FROM subs WHERE chat=OLD.id;
 DELETE FROM messages WHERE chat=OLD.id;
END;
