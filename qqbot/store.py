import json
import sqlite3
import threading
import time
import uuid
import difflib
from dataclasses import asdict
from .config import KINDS, Role
from .secrets import protect, unprotect
from .personal import PersonalStore, SCHEMA, UNASSIGNED


class Store(PersonalStore):
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS config(kind TEXT,id TEXT,data TEXT,PRIMARY KEY(kind,id));
        CREATE TABLE IF NOT EXISTS secrets(id TEXT PRIMARY KEY,value TEXT);
        CREATE TABLE IF NOT EXISTS messages(seq INTEGER PRIMARY KEY AUTOINCREMENT,gid TEXT,
          mid TEXT,uid TEXT,name TEXT,text TEXT,ts REAL,bot INTEGER, UNIQUE(gid,mid));
        CREATE TABLE IF NOT EXISTS seen(gid TEXT,mid TEXT,ts REAL,PRIMARY KEY(gid,mid));
        CREATE TABLE IF NOT EXISTS memory(id TEXT PRIMARY KEY,gid TEXT,uid TEXT,topic TEXT,
          text TEXT,sources TEXT,updated REAL,status TEXT,deleted INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS memory_cursor(gid TEXT PRIMARY KEY,seq INTEGER);
        CREATE TABLE IF NOT EXISTS memory_queue(seq INTEGER PRIMARY KEY,gid TEXT,
          mid TEXT,uid TEXT,name TEXT,text TEXT,ts REAL,bot INTEGER DEFAULT 0,UNIQUE(gid,mid));
        CREATE INDEX IF NOT EXISTS memory_queue_group ON memory_queue(gid,seq);
        CREATE TABLE IF NOT EXISTS memory_state(gid TEXT PRIMARY KEY,state TEXT,message TEXT,updated REAL);
        CREATE TABLE IF NOT EXISTS memory_scope_skip(gid TEXT,mid TEXT,PRIMARY KEY(gid,mid));
        CREATE TABLE IF NOT EXISTS memory_links(gid TEXT,mid TEXT,target_uid TEXT,role_name TEXT,
          PRIMARY KEY(gid,mid));
        CREATE TABLE IF NOT EXISTS memory_schema(key TEXT PRIMARY KEY,value TEXT);
        CREATE TABLE IF NOT EXISTS excluded(gid TEXT,mid TEXT,PRIMARY KEY(gid,mid));
        CREATE TABLE IF NOT EXISTS blocked(gid TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS sends(id INTEGER PRIMARY KEY AUTOINCREMENT,gid TEXT,
          round_id TEXT,part INTEGER,text TEXT,status TEXT,mid TEXT,ts REAL);
        CREATE TABLE IF NOT EXISTS logs(id INTEGER PRIMARY KEY AUTOINCREMENT,ts REAL,
          level TEXT,gid TEXT,message TEXT);
        CREATE INDEX IF NOT EXISTS msg_group ON messages(gid,seq);
        CREATE INDEX IF NOT EXISTS memory_group ON memory(gid,deleted);
        """)
        self.db.executescript(SCHEMA)
        if not self.get("role", "default"):
            self.save("role", Role())
        # Never replay a pending send after a crash.
        with self.lock, self.db:
            self.db.execute("UPDATE sends SET status='结果不明（上次退出）' WHERE status='发送中'")
            self.db.execute("INSERT OR IGNORE INTO blocked SELECT DISTINCT gid FROM sends WHERE status='结果不明（上次退出）'")
            # Additive upgrade: recover surviving unprocessed chat messages,
            # without importing excluded/deleted evidence or advancing progress.
            self.db.execute("""INSERT OR IGNORE INTO memory_queue
              SELECT m.* FROM messages m LEFT JOIN memory_cursor c ON c.gid=m.gid
              WHERE length(trim(m.text))>0 AND m.seq>COALESCE(c.seq,0)
              AND NOT EXISTS (SELECT 1 FROM memory_scope_skip s WHERE s.gid=m.gid AND s.mid=m.mid)
              AND NOT EXISTS (SELECT 1 FROM excluded e WHERE e.gid=m.gid AND e.mid=m.mid)""")
            # Earlier versions never judged the bot's own messages. Backfill
            # surviving bot evidence once, even if a member cursor passed it.
            # Keep exclusion markers and the existing cursor intact.
            if not self.db.execute("SELECT 1 FROM memory_schema WHERE key='include_bot_v1'").fetchone():
                self.db.execute("""INSERT OR IGNORE INTO memory_queue SELECT m.* FROM messages m
                  WHERE m.bot=1 AND length(trim(m.text))>0 AND NOT EXISTS
                  (SELECT 1 FROM excluded e WHERE e.gid=m.gid AND e.mid=m.mid)""")
                self.db.execute("INSERT INTO memory_schema VALUES('include_bot_v1','1')")
            if not self.db.execute("SELECT 1 FROM memory_schema WHERE key='member_profiles_v1'").fetchone():
                self.db.execute('''INSERT OR IGNORE INTO memory_queue SELECT m.* FROM messages m
                  WHERE length(trim(m.text))>0 AND NOT EXISTS
                  (SELECT 1 FROM excluded e WHERE e.gid=m.gid AND e.mid=m.mid)''')
                self.db.execute("INSERT INTO memory_schema VALUES('member_profiles_v1','1')")
            if not self.db.execute("SELECT 1 FROM memory_schema WHERE key='role_scope_v2'").fetchone():
                self.db.execute("""UPDATE member_profiles SET role_id=?,
                  status=CASE WHEN status='已更正' THEN status ELSE '待归属' END WHERE role_id=''""",(UNASSIGNED,))
                self.db.execute("INSERT INTO memory_schema VALUES('role_scope_v2','1')")
            if not self.db.execute("SELECT 1 FROM memory_schema WHERE key='episode_replies_v1'").fetchone():
                self.backfill_reply_evidence()
                self.db.execute("INSERT INTO memory_schema VALUES('episode_replies_v1','1')")
            self.repair_episode_replies()
            self.db.execute("UPDATE memory_state SET state='等待恢复',message='上次任务已停止，启动回复后继续判断' WHERE state IN ('正在判断','等待判断')")

    def close(self):
        self.db.close()

    def rows(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def get(self, kind, ident):
        rows = self.rows("SELECT data FROM config WHERE kind=? AND id=?", (kind, ident))
        return KINDS[kind](**json.loads(rows[0]["data"])) if rows else None

    def all(self, kind):
        return [KINDS[kind](**json.loads(r["data"])) for r in self.rows(
            "SELECT data FROM config WHERE kind=? ORDER BY rowid", (kind,))]

    def save(self, kind, obj, clear_long=False):
        if hasattr(obj, "validate"):
            obj.validate()
        ident = getattr(obj, "id", "main")
        with self.lock, self.db:
            old = self.get(kind, ident)
            if kind == "group" and old and old.role_id != obj.role_id:
                self.clear_recent(ident)
                if clear_long:
                    self.clear_memory(ident)
            if kind == 'group' and old and old.memory_scope != obj.memory_scope and obj.memory_scope == '仅机器人已回复':
                self.db.execute('''INSERT OR IGNORE INTO memory_scope_skip SELECT q.gid,q.mid FROM memory_queue q
                  WHERE q.gid=? AND q.bot=0 AND NOT EXISTS
                  (SELECT 1 FROM memory_reply_links r WHERE r.gid=q.gid AND r.reply_mid=q.mid)''',(ident,))
                self.db.execute('''DELETE FROM memory_queue WHERE gid=? AND bot=0 AND EXISTS
                  (SELECT 1 FROM memory_scope_skip s WHERE s.gid=memory_queue.gid AND s.mid=memory_queue.mid)''',(ident,))
            self.db.execute("INSERT OR REPLACE INTO config VALUES(?,?,?)", (
                kind, ident, json.dumps(asdict(obj), ensure_ascii=False)))

    def delete_config(self, kind, ident):
        if kind == "role" and ident == "default":
            raise ValueError("默认角色不能删除")
        field = "provider_id" if kind == "provider" else "role_id"
        if kind in ("provider", "role") and any(getattr(g, field) == ident for g in self.all("group")):
            raise ValueError("该配置仍被群使用，请先修改群配置")
        with self.lock, self.db:
            self.db.execute("DELETE FROM config WHERE kind=? AND id=?", (kind, ident))
            self.db.execute("DELETE FROM secrets WHERE id=?", (f"provider:{ident}",))

    def set_secret(self, ident, value):
        encrypted = protect(value)
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO secrets VALUES(?,?)", (ident, encrypted))

    def secret(self, ident):
        rows = self.rows("SELECT value FROM secrets WHERE id=?", (ident,))
        return unprotect(rows[0]["value"]) if rows else ""

    def export(self):
        return {kind: [asdict(o) for o in self.all(kind)] for kind in KINDS}

    def add_message(self, event, limit=100, remember=True, target_uid='', role_name='', reply_to=None,role_id=''):
        with self.lock, self.db:
            c = self.db.execute("INSERT OR IGNORE INTO seen VALUES(?,?,?)", (event["gid"], event["mid"], time.time()))
            if not c.rowcount:
                return False
            self.db.execute("INSERT OR IGNORE INTO messages(gid,mid,uid,name,text,ts,bot) VALUES(?,?,?,?,?,?,?)",
                            tuple(event[k] for k in ("gid", "mid", "uid", "name", "text", "ts", "bot")))
            if event['bot']:
                self.db.execute('INSERT OR REPLACE INTO memory_links VALUES(?,?,?,?)',
                                (event['gid'], event['mid'], str(target_uid), role_name))
                if reply_to and not reply_to.get('bot') and str(reply_to['uid']) == str(target_uid):
                    self.db.execute('INSERT OR REPLACE INTO memory_reply_links VALUES(?,?,?,?,?,?)',
                        (event['gid'],event['mid'],str(reply_to['mid']),str(reply_to['uid']),
                         reply_to.get('name',''),reply_to['text'][:2000]))
            if remember and event['text'].strip():
                self.db.execute("""INSERT OR IGNORE INTO memory_queue SELECT m.* FROM messages m
                  WHERE m.gid=? AND m.mid=? AND NOT EXISTS
                  (SELECT 1 FROM excluded e WHERE e.gid=m.gid AND e.mid=m.mid)""",
                  (event['gid'], event['mid']))
                if event['bot']:
                    self.remember_reply(event,target_uid,role_name,reply_to,role_id)
            elif event['text'].strip():
                self.db.execute('INSERT OR IGNORE INTO memory_scope_skip VALUES(?,?)',(event['gid'],event['mid']))
            self.db.execute("DELETE FROM messages WHERE gid=? AND seq NOT IN (SELECT seq FROM messages WHERE gid=? ORDER BY seq DESC LIMIT ?)",
                            (event["gid"], event["gid"], limit))
            self._prune_memory_links(event['gid'])
            self.db.execute("DELETE FROM seen WHERE ts<?", (time.time() - 7 * 86400,))
            return True

    def queue_replied_message(self, event):
        """Queue the actual target only after a reply was confirmed sent."""
        if not event.get('text','').strip():
            return
        with self.lock, self.db:
            gid, mid = event['gid'], event['mid']
            self.db.execute('''INSERT OR IGNORE INTO messages(gid,mid,uid,name,text,ts,bot)
                VALUES(?,?,?,?,?,?,0)''', (gid,mid,event['uid'],event['name'],event['text'],event['ts']))
            self.db.execute('DELETE FROM memory_scope_skip WHERE gid=? AND mid=?',(gid,mid))
            self.db.execute('''INSERT OR IGNORE INTO memory_queue SELECT m.* FROM messages m
                WHERE m.gid=? AND m.mid=? AND NOT EXISTS
                (SELECT 1 FROM excluded e WHERE e.gid=m.gid AND e.mid=m.mid)''',(gid,mid))

    def recent(self, gid, limit=100):
        return list(reversed(self.rows("SELECT * FROM messages WHERE gid=? ORDER BY seq DESC LIMIT ?", (gid, limit))))

    def clear_recent(self, gid):
        with self.lock, self.db:
            self.db.execute("DELETE FROM messages WHERE gid=?", (gid,))
            self.db.execute("DELETE FROM memory_cursor WHERE gid=?", (gid,))
            self.db.execute("DELETE FROM memory_queue WHERE gid=?", (gid,))
            self.db.execute('DELETE FROM memory_links WHERE gid=?', (gid,))
            self.db.execute('DELETE FROM memory_reply_links WHERE gid=?',(gid,))
            self.db.execute('DELETE FROM memory_reply_evidence WHERE gid=?',(gid,))
            self.memory_status(gid, '已清空', '近期记录和待判断消息已清空，已有长期记忆保留')

    def memory_batch(self, gid, every, force=False):
        count = self.rows('SELECT COUNT(*) AS n FROM memory_queue WHERE gid=?', (gid,))[0]['n']
        if not count or (not force and count < every):
            return []
        return self.rows('''SELECT q.*,COALESCE(l.target_uid,'') AS target_uid,
                           COALESCE(l.role_name,'') AS role_name,COALESCE(r.reply_mid,'') AS reply_mid,
                           COALESCE(r.reply_uid,'') AS reply_uid,COALESCE(r.reply_name,'') AS reply_name,
                           COALESCE(r.reply_text,'') AS reply_text,
                           COALESCE(e.role_id,'') AS reply_role_id FROM memory_queue q
                           LEFT JOIN memory_links l ON l.gid=q.gid AND l.mid=q.mid
                           LEFT JOIN memory_reply_links r ON r.gid=q.gid AND r.mid=q.mid
                           LEFT JOIN memory_reply_evidence e ON e.gid=q.gid AND e.mid=q.mid
                           WHERE q.gid=? ORDER BY q.seq LIMIT ?''',
                         (gid, min(200, max(1, every))))

    def recover_memory(self, gid):
        with self.lock, self.db:
            self.db.execute("""INSERT OR IGNORE INTO memory_queue SELECT m.* FROM messages m
              LEFT JOIN memory_cursor c ON c.gid=m.gid WHERE m.gid=?
              AND length(trim(m.text))>0 AND m.seq>COALESCE(c.seq,0)
              AND NOT EXISTS (SELECT 1 FROM memory_scope_skip s WHERE s.gid=m.gid AND s.mid=m.mid)
              AND NOT EXISTS (SELECT 1 FROM excluded e WHERE e.gid=m.gid AND e.mid=m.mid)""", (gid,))

    def memory_status(self, gid, state=None, message=''):
        if state is not None:
            with self.lock, self.db:
                self.db.execute('INSERT OR REPLACE INTO memory_state VALUES(?,?,?,?)',
                                (gid, state, message, time.time()))
        rows = self.rows('SELECT * FROM memory_state WHERE gid=?', (gid,))
        value = rows[0] if rows else {'state': '等待消息', 'message': '', 'updated': 0}
        value['pending'] = self.rows('SELECT COUNT(*) AS n FROM memory_queue WHERE gid=?', (gid,))[0]['n']
        value['pending_bot'] = self.rows('SELECT COUNT(*) AS n FROM memory_queue WHERE gid=? AND bot=1', (gid,))[0]['n']
        value['quotes_updated'] = self.rows('SELECT COALESCE(MAX(updated),0) AS ts FROM member_episodes WHERE gid=?',(gid,))[0]['ts']
        return value

    def _prune_memory_links(self, gid):
        self.db.execute('''DELETE FROM memory_reply_evidence WHERE gid=? AND NOT EXISTS
          (SELECT 1 FROM messages m WHERE m.gid=memory_reply_evidence.gid AND m.mid=memory_reply_evidence.mid)
          AND NOT EXISTS (SELECT 1 FROM memory_queue q WHERE q.gid=memory_reply_evidence.gid
            AND (q.mid=memory_reply_evidence.mid OR q.mid=memory_reply_evidence.reply_mid))''',(gid,))
        self.db.execute('''DELETE FROM memory_links WHERE gid=?
          AND NOT EXISTS (SELECT 1 FROM messages m WHERE m.gid=memory_links.gid AND m.mid=memory_links.mid)
          AND NOT EXISTS (SELECT 1 FROM memory_queue q WHERE q.gid=memory_links.gid AND q.mid=memory_links.mid)''', (gid,))
        self.db.execute('''DELETE FROM memory_reply_links WHERE gid=? AND NOT EXISTS
          (SELECT 1 FROM memory_links l WHERE l.gid=memory_reply_links.gid AND l.mid=memory_reply_links.mid)''',(gid,))

    def memories(self, gid, include_deleted=False, role_id=None):
        sql="SELECT m.*,COALESCE(s.role_id,?) AS role_scope FROM memory m LEFT JOIN memory_role_scope s ON s.memory_id=m.id WHERE m.gid=?"
        args=[UNASSIGNED,gid]
        if not include_deleted:sql+=' AND m.deleted=0'
        if role_id is not None:
            sql+=' AND s.role_id=?'
            args.append(role_id)
        return self.rows(sql+' ORDER BY m.updated DESC',tuple(args))

    def assign_memory_role(self,ident,role_id):
        with self.lock,self.db:
            self.db.execute('''INSERT INTO memory_role_scope VALUES(?,?)
              ON CONFLICT(memory_id) DO UPDATE SET role_id=excluded.role_id''',(ident,role_id))

    def merge_memories(self, gid, items, batch, strict=False, validate_only=False,role_id=None):
        allowed = {str(r["mid"]): r for r in batch if r['gid'] == gid}
        excluded = {r["mid"] for r in self.rows("SELECT mid FROM excluded WHERE gid=?", (gid,))}
        prepared = []
        skipped = 0
        reasons = {}
        for item in items:
            valid = isinstance(item, dict)
            text = item.get('text', '') if valid else ''
            raw_sources = item.get('sources', []) if valid else []
            if isinstance(raw_sources, (str, int)):
                raw_sources = [raw_sources]
            uid = str(item.get('uid', '')).strip() if valid else ''
            kind = item.get('kind', '') if valid else ''
            valid = valid and isinstance(text, str) and bool(text.strip()) and isinstance(raw_sources, list) and bool(raw_sources)
            sources = list(dict.fromkeys(str(x) for x in raw_sources)) if valid else []
            valid = valid and all(x in allowed for x in sources)
            if uid and valid:
                author = any(str(allowed[x]['uid']) == uid for x in sources)
                recipient = any(allowed[x].get('bot') and str(allowed[x].get('target_uid', '')) == uid for x in sources)
                valid = author or (kind == 'interaction' and recipient)
            if valid and kind == 'member':
                valid = bool(uid) and any(not allowed[x].get('bot') and str(allowed[x]['uid']) == uid for x in sources)
            if valid and kind == 'self':
                valid = bool(uid) and any(allowed[x].get('bot') and str(allowed[x]['uid']) == uid for x in sources)
            if valid and kind == 'shared':
                valid = not uid
            if valid and kind == 'interaction':
                valid = any(allowed[x].get('bot') for x in sources)
                if valid and uid:
                    valid = any((not allowed[x].get('bot') and str(allowed[x]['uid']) == uid)
                        or (allowed[x].get('bot') and str(allowed[x].get('target_uid', '')) == uid) for x in sources)
            if kind and kind not in ('member', 'self', 'shared', 'interaction'):
                valid = False
            if not valid:
                if strict:
                    raise ValueError('记忆内容、来源或成员格式不匹配，待判断消息已保留')
                skipped += 1
                reasons['普通记忆格式或来源不符'] = reasons.get('普通记忆格式或来源不符',0) + 1
                continue
            if any(x in excluded for x in sources):
                skipped += 1
                reasons['来源已被删除或更正'] = reasons.get('来源已被删除或更正',0) + 1
                continue
            topic = item.get('topic', '事实')
            if not isinstance(topic, str):
                if strict:
                    raise ValueError('记忆主题格式不正确，待判断消息已保留')
                skipped += 1
                reasons['普通记忆主题无效'] = reasons.get('普通记忆主题无效',0) + 1
                continue
            topic = topic.strip()[:100] or '事实'
            if kind == 'interaction':
                # Keep interaction claims visibly distinct from member facts.
                topic = (topic if topic.startswith('互动：') else '互动：' + topic)[:100]
                text = '机器人' + (f'与成员{uid}' if uid else '在本群') + '的互动记录：' + text.strip()
            prepared.append((text.strip()[:1000], uid, topic, sources))
        stats = {'saved': 0, 'merged': 0, 'skipped': skipped, 'skip_reasons':reasons}
        if validate_only:
            return stats
        with self.lock, self.db:
            for text, uid, topic, sources in prepared:
                scope = role_id if role_id is not None else UNASSIGNED
                candidates = [r for r in self.memories(gid) if r['role_scope']==scope and r["uid"] == uid and r["topic"] == topic]
                match = next((r for r in candidates if difflib.SequenceMatcher(None, r["text"], text).ratio() >= 0.82), None)
                if match:
                    merged = list(dict.fromkeys(json.loads(match["sources"]) + sources))
                    self.db.execute("UPDATE memory SET sources=?,updated=? WHERE id=?", (json.dumps(merged), time.time(), match["id"]))
                    stats['merged'] += 1
                else:
                    status = "待检查" if candidates else "正常"
                    if candidates:
                        self.db.executemany("UPDATE memory SET status='待检查' WHERE id=?", [(r["id"],) for r in candidates])
                    memory_id=uuid.uuid4().hex
                    self.db.execute("INSERT INTO memory VALUES(?,?,?,?,?,?,?,?,0)",
                                    (memory_id, gid, uid, topic, text, json.dumps(sources), time.time(), status))
                    if role_id is not None:
                        self.db.execute('INSERT INTO memory_role_scope VALUES(?,?)',(memory_id,role_id))
                    stats['saved'] += 1
            if allowed:
                seq = max(r['seq'] for r in allowed.values())
                self.db.execute("""INSERT INTO memory_cursor VALUES(?,?) ON CONFLICT(gid)
                  DO UPDATE SET seq=MAX(memory_cursor.seq,excluded.seq)""", (gid, seq))
                self.db.executemany('DELETE FROM memory_queue WHERE gid=? AND mid=?',
                                   [(gid, mid) for mid in allowed])
                self._prune_memory_links(gid)
        return stats

    def edit_memory(self, ident, text):
        if not text.strip():
            raise ValueError("记忆内容不能为空")
        with self.lock, self.db:
            row = self.rows("SELECT * FROM memory WHERE id=?", (ident,))[0]
            # Protect manual corrections from re-extraction from the same evidence.
            for mid in json.loads(row["sources"]):
                self.db.execute("INSERT OR IGNORE INTO excluded VALUES(?,?)", (row["gid"], str(mid)))
            self.db.execute("UPDATE memory SET text=?,status='已更正',updated=? WHERE id=?", (text[:1000], time.time(), ident))

    def delete_memory(self, ident):
        with self.lock, self.db:
            rows = self.rows("SELECT * FROM memory WHERE id=?", (ident,))
            if not rows:
                return
            row = rows[0]
            for mid in json.loads(row["sources"]):
                self.db.execute("INSERT OR IGNORE INTO excluded VALUES(?,?)", (row["gid"], str(mid)))
            self.db.execute("UPDATE memory SET deleted=1 WHERE id=?", (ident,))

    def clear_memory(self, gid):
        for table,kind in (('member_profiles','profile'),('member_episodes','episode')):
            for row in self.rows(f'SELECT id FROM {table} WHERE gid=? AND deleted=0',(gid,)):
                self.delete_personal(kind,row['id'])
        for row in self.memories(gid):
            self.delete_memory(row["id"])
        with self.lock, self.db:
            pending = self.rows('SELECT * FROM memory_queue WHERE gid=?', (gid,))
            rows = pending + self.recent(gid, 500)
            for r in rows:
                self.db.execute("INSERT OR IGNORE INTO excluded VALUES(?,?)", (gid, r["mid"]))
            self.db.execute('DELETE FROM memory_queue WHERE gid=?', (gid,))
            if rows:
                self.db.execute('INSERT INTO memory_cursor VALUES(?,?) ON CONFLICT(gid) DO UPDATE SET seq=MAX(memory_cursor.seq,excluded.seq)',
                                (gid, max(r['seq'] for r in rows)))
            self.memory_status(gid, '已清空', '长期记忆已清空，旧来源不会重新提炼')

    def send_start(self, gid, round_id, part, text):
        with self.lock, self.db:
            c = self.db.execute("INSERT INTO sends(gid,round_id,part,text,status,mid,ts) VALUES(?,?,?,?,?,?,?)",
                                (gid, round_id, part, text, "发送中", "", time.time()))
            return c.lastrowid

    def send_end(self, ident, status, mid=""):
        with self.lock, self.db:
            self.db.execute("UPDATE sends SET status=?,mid=? WHERE id=?", (status, mid, ident))

    def block_group(self, gid):
        with self.lock, self.db:
            self.db.execute("INSERT OR IGNORE INTO blocked VALUES(?)", (gid,))

    def unblock_group(self, gid):
        with self.lock, self.db:
            self.db.execute("DELETE FROM blocked WHERE gid=?", (gid,))
            self.db.execute("UPDATE sends SET status=status || '（已人工核对）' WHERE gid=? AND status IN ('结果不明（上次退出）','结果不明','结果不明（已停止）','失败')", (gid,))

    def log(self, level, gid, message):
        with self.lock, self.db:
            self.db.execute("INSERT INTO logs(ts,level,gid,message) VALUES(?,?,?,?)", (time.time(), level, gid, message))
            self.db.execute("DELETE FROM logs WHERE id < (SELECT COALESCE(MAX(id),0)-5000 FROM logs)")
