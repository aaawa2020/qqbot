"""Member-centred memories with attributable, verbatim interaction evidence."""
import json
import time
import uuid

DIMENSIONS = ('事实与偏好', '我的印象', '我和他的关系', '相处方式', '重要记忆点')
UNASSIGNED = '__unassigned_role_v2__'
SCHEMA = '''
CREATE TABLE IF NOT EXISTS member_profiles(id TEXT PRIMARY KEY,gid TEXT,uid TEXT,name TEXT,
 role_id TEXT,dimension TEXT,text TEXT,sources TEXT,updated REAL,status TEXT,deleted INTEGER DEFAULT 0,
 UNIQUE(gid,uid,role_id,dimension));
CREATE TABLE IF NOT EXISTS member_episodes(id TEXT PRIMARY KEY,gid TEXT,uid TEXT,name TEXT,
 role_id TEXT,member_mid TEXT,member_text TEXT,bot_messages TEXT,note TEXT,sources TEXT,
 updated REAL,status TEXT,deleted INTEGER DEFAULT 0,UNIQUE(gid,uid,role_id,member_mid));
CREATE TABLE IF NOT EXISTS memory_reply_links(gid TEXT,mid TEXT,reply_mid TEXT,reply_uid TEXT,
 reply_name TEXT,reply_text TEXT,PRIMARY KEY(gid,mid));
CREATE TABLE IF NOT EXISTS memory_role_scope(memory_id TEXT PRIMARY KEY,role_id TEXT);
CREATE TABLE IF NOT EXISTS memory_reply_evidence(gid TEXT,mid TEXT,role_id TEXT,target_uid TEXT,
 role_name TEXT,reply_mid TEXT,reply_name TEXT,reply_text TEXT,text TEXT,ts REAL,seq INTEGER,
 PRIMARY KEY(gid,mid));
CREATE INDEX IF NOT EXISTS reply_evidence_target ON memory_reply_evidence(gid,role_id,target_uid,reply_mid);
'''


def evidence(gid, batch):
    known = {str(r['mid']): dict(r) for r in batch if r['gid'] == gid}
    for row in batch:
        if row['gid'] != gid or not row.get('bot') or not row.get('reply_mid') or not row.get('reply_text'):
            continue
        if not row.get('target_uid') or row['target_uid'] != row.get('reply_uid'):
            continue
        known.setdefault(str(row['reply_mid']), {'mid':str(row['reply_mid']), 'gid':gid,
            'uid':row['reply_uid'], 'name':row.get('reply_name',''), 'text':row['reply_text'],
            'bot':0, 'verified_reply':True})
    return known


class PersonalStore:
    def reply_role(self,role_id='',role_name=''):
        if role_id:return str(role_id)
        matches=[r.id for r in self.all('role') if r.name==role_name]
        return matches[0] if len(matches)==1 else ''

    def remember_reply(self,row,target_uid,role_name,reply_to,role_id=''):
        """Called only for bot messages already confirmed by the send path."""
        if not reply_to or reply_to.get('bot') or str(reply_to['uid'])!=str(target_uid):return
        role_id=self.reply_role(role_id,role_name)
        seq=self.rows('SELECT seq FROM messages WHERE gid=? AND mid=?',(row['gid'],row['mid']))
        if not seq:return
        self.db.execute('INSERT OR IGNORE INTO memory_reply_evidence VALUES(?,?,?,?,?,?,?,?,?,?,?)',
            (row['gid'],row['mid'],role_id,str(target_uid),role_name,str(reply_to['mid']),
             reply_to.get('name',''),reply_to['text'][:2000],row['text'],row['ts'],seq[0]['seq']))
        if role_id:self.repair_episode_replies(row['gid'],role_id,str(target_uid),str(reply_to['mid']))

    def backfill_reply_evidence(self):
        # Old releases have the exact member snapshot but only a role name.
        # Recover a role only when that name uniquely identifies a saved role.
        rows=self.rows('''SELECT m.*,l.target_uid,l.role_name,r.reply_mid,r.reply_uid,r.reply_name,r.reply_text
          FROM (SELECT * FROM memory_queue UNION SELECT * FROM messages) m
          JOIN memory_links l ON l.gid=m.gid AND l.mid=m.mid
          JOIN memory_reply_links r ON r.gid=m.gid AND r.mid=m.mid
          WHERE m.bot=1 AND l.target_uid=r.reply_uid''')
        for row in rows:
            role_id=self.reply_role(role_name=row['role_name'])
            self.db.execute('INSERT OR IGNORE INTO memory_reply_evidence VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                (row['gid'],row['mid'],role_id,row['target_uid'],row['role_name'],row['reply_mid'],
                 row['reply_name'],row['reply_text'],row['text'],row['ts'],row['seq']))

    def verified_episode_replies(self,gid,role_id,uid,mid):
        return self.rows('''SELECT e.* FROM memory_reply_evidence e WHERE e.gid=? AND e.role_id=?
          AND e.target_uid=? AND e.reply_mid=? AND NOT EXISTS
          (SELECT 1 FROM excluded x WHERE x.gid=e.gid AND (x.mid=e.mid OR x.mid=e.reply_mid))
          ORDER BY e.seq''',(gid,role_id,uid,mid))

    @staticmethod
    def merge_episode_quotes(previous,replies):
        merged={r['mid']:r for r in previous}
        for row in replies:
            merged[row['mid']]={'mid':row['mid'],'text':row['text'],'role':row['role_name'],
                                'seq':row['seq'],'ts':row['ts']}
        return sorted(merged.values(),key=lambda r:r.get('seq',-1))

    def repair_episode_replies(self,gid=None,role_id=None,uid=None,mid=None):
        """Fill confirmed quotes without re-running AI or rewriting the note."""
        sql='SELECT * FROM member_episodes WHERE deleted=0'
        args=[]
        for field,value in (('gid',gid),('role_id',role_id),('uid',uid),('member_mid',mid)):
            if value is not None:sql+=f' AND {field}=?';args.append(value)
        repaired=0
        for episode in self.rows(sql,tuple(args)):
            replies=self.verified_episode_replies(episode['gid'],episode['role_id'],episode['uid'],episode['member_mid'])
            if not replies:continue
            previous=json.loads(episode['bot_messages'])
            quotes=self.merge_episode_quotes(previous,replies)
            sources=list(dict.fromkeys(json.loads(episode['sources'])+[r['mid'] for r in replies]))
            if previous==quotes and json.loads(episode['sources'])==sources:continue
            self.db.execute('UPDATE member_episodes SET bot_messages=?,sources=?,updated=? WHERE id=?',
                (json.dumps(quotes,ensure_ascii=False),json.dumps(sources),time.time(),episode['id']))
            repaired+=1
        return repaired

    def profiles(self, gid, role_id, uid='', include_shared=False):
        return self.rows('''SELECT * FROM member_profiles WHERE gid=? AND deleted=0
          AND ''' + ("(role_id='' OR role_id=?)" if include_shared else 'role_id=?')
          + (' AND uid=?' if uid else '') + ' ORDER BY uid,dimension',
          (gid,role_id,uid) if uid else (gid,role_id))

    def unassigned_profiles(self,gid,uid=''):
        return self.profiles(gid,UNASSIGNED,uid)

    def assign_profile_role(self,ident,role_id):
        if not role_id or role_id == UNASSIGNED:
            raise ValueError('请选择正常角色')
        with self.lock,self.db:
            rows=self.rows('SELECT * FROM member_profiles WHERE id=? AND role_id=?',(ident,UNASSIGNED))
            if not rows:return
            row=rows[0]
            current=self.rows('''SELECT id FROM member_profiles WHERE gid=? AND uid=? AND role_id=? AND dimension=?''',
                             (row['gid'],row['uid'],role_id,row['dimension']))
            if current:
                raise ValueError('当前角色已有这一分类，请核对并手动编辑，避免覆盖')
            self.db.execute("UPDATE member_profiles SET role_id=?,status='已更正',updated=? WHERE id=?",(role_id,time.time(),ident))

    def episodes(self, gid, role_id, uid='', limit=100):
        return self.rows('''SELECT * FROM member_episodes WHERE gid=? AND role_id=? AND deleted=0'''
          + (' AND uid=?' if uid else '') + ' ORDER BY updated DESC LIMIT ?',
          (gid,role_id,uid,limit) if uid else (gid,role_id,limit))

    def queue_personal_review(self, gid):
        with self.lock, self.db:
            group = self.get('group', gid)
            if group and group.memory_scope == '仅机器人已回复':
                self.db.execute('''INSERT OR IGNORE INTO memory_queue SELECT m.* FROM messages m
                  WHERE m.gid=? AND length(trim(m.text))>0
                  AND (m.bot=1 OR EXISTS (SELECT 1 FROM memory_reply_links r
                        WHERE r.gid=m.gid AND r.reply_mid=m.mid))
                  AND NOT EXISTS (SELECT 1 FROM memory_scope_skip s WHERE s.gid=m.gid AND s.mid=m.mid)
                  AND NOT EXISTS (SELECT 1 FROM excluded e WHERE e.gid=m.gid AND e.mid=m.mid)''',(gid,))
                return
            self.db.execute('''INSERT OR IGNORE INTO memory_queue SELECT m.* FROM messages m
              WHERE m.gid=? AND length(trim(m.text))>0 AND NOT EXISTS
              (SELECT 1 FROM excluded e WHERE e.gid=m.gid AND e.mid=m.mid)''',(gid,))

    def apply_personal_memory(self, gid, role_id, result, batch, share_real_facts=False):
        # Reject unverifiable items individually so one bad attribution cannot
        # keep the entire queue prefix pending forever.
        known = evidence(gid,batch)
        excluded = {r['mid'] for r in self.rows('SELECT mid FROM excluded WHERE gid=?',(gid,))}
        prepared, events = [], []
        skipped = 0
        reasons = {}
        def skip(reason):
            nonlocal skipped
            skipped += 1
            reasons[reason] = reasons.get(reason,0) + 1
        for item in result['profiles']:
            if not isinstance(item,dict):
                skip('档案格式不完整')
                continue
            uid, dimension, text = str(item.get('uid','')).strip(), item.get('dimension'), item.get('text')
            sources = item.get('sources',[])
            if not uid or dimension not in DIMENSIONS or not isinstance(text,str) or not text.strip():
                skip('档案QQ、分类或内容无效')
                continue
            if not isinstance(sources,list) or not sources or not all(str(s) in known for s in sources):
                skip('档案缺少可核对来源')
                continue
            sources = list(dict.fromkeys(str(s) for s in sources))
            own = [known[s] for s in sources if not known[s].get('bot') and str(known[s]['uid']) == uid]
            directed = [known[s] for s in sources if known[s].get('bot') and known[s].get('target_uid') == uid
                        and str(known[s]['uid']) != uid]
            if not own and (dimension in ('事实与偏好','我的印象') or not directed):
                skip('档案身份与发言来源不符')
                continue
            if any(s in excluded for s in sources):
                skip('来源已被删除或更正')
                continue
            name = own[-1].get('name','') if own else directed[-1].get('reply_name','')
            # Classification is not evidence that an item belongs to real life.
            # Sharing requires both the explicit group opt-in and a model flag.
            shared = (share_real_facts and dimension == '事实与偏好' and item.get('scope') == 'shared_real'
                      and item.get('evidence_type') == 'real_explicit')
            scope = '' if shared else role_id
            text = text.strip()[:800]
            prefix = {'我的印象':'我的主观印象：','我和他的关系':'我的关系感受：'}.get(dimension,'')
            if prefix and not text.startswith(prefix):
                text = prefix + text
            prepared.append((uid,name,scope,dimension,text,sources))
        for item in result['episodes']:
            if not isinstance(item,dict):
                skip('关键互动格式不完整')
                continue
            uid, mid, note = str(item.get('uid','')), str(item.get('member_mid','')), item.get('meaning','')
            bots = item.get('bot_mids',[])
            if mid not in known or known[mid].get('bot') or str(known[mid]['uid']) != uid:
                skip('关键互动成员原话不匹配')
                continue
            if not isinstance(bots,list) or not isinstance(note,str) or not note.strip():
                skip('关键互动格式不完整')
                continue
            bots = list(dict.fromkeys(str(s) for s in bots))
            mismatch = ''
            for bot_mid in bots:
                row = known.get(bot_mid,{})
                observed_role=row.get('reply_role_id') or self.reply_role(role_name=row.get('role_name',''))
                if observed_role!=role_id:
                    mismatch = '关键互动回复角色无法确认或不符'
                    break
                if not row.get('bot') or row.get('target_uid') != uid:
                    mismatch = '关键互动回复对象不明'
                    break
                if row.get('reply_mid') and row['reply_mid'] != mid:
                    mismatch = '关键互动回复与原话不对应'
                    break
            if mismatch:
                skip(mismatch)
                continue
            if any(not known[s].get('reply_mid') for s in bots):
                # Old recipient-only metadata cannot prove which sentence was
                # answered. Keep portraits, omit this unverified quote pairing.
                skip('旧回复缺少原话配对')
                continue
            sources = [mid] + bots
            if any(s in excluded for s in sources):
                skip('来源已被删除或更正')
                continue
            quote = known[mid]['text'][:1500]
            replies = [{'mid':s,'text':known[s]['text'][:1500], 'role':known[s].get('role_name','')} for s in bots]
            # The model chooses which interaction matters; the program chooses
            # all confirmed quotes for that exact member message and role.
            matched=self.verified_episode_replies(gid,role_id,uid,mid)
            replies=self.merge_episode_quotes(replies,matched)
            sources=list(dict.fromkeys(sources+[r['mid'] for r in matched]))
            events.append((uid,known[mid].get('name',''),mid,quote,replies,note.strip()[:500],sources))
        profile_count, episode_count, locked = 0, 0, 0
        with self.lock, self.db:
            for uid,name,scope,dimension,text,sources in prepared:
                old = self.rows('''SELECT * FROM member_profiles WHERE gid=? AND uid=? AND role_id=? AND dimension=?''',
                                (gid,uid,scope,dimension))
                if old and old[0]['status'] == '已更正' and not old[0]['deleted']:
                    locked += 1
                    continue
                prior = json.loads(old[0]['sources']) if old and not old[0]['deleted'] else []
                merged = list(dict.fromkeys(prior+sources))[-100:]
                self.db.execute('''INSERT INTO member_profiles VALUES(?,?,?,?,?,?,?,?,?,?,0)
                  ON CONFLICT(gid,uid,role_id,dimension) DO UPDATE SET
                  name=CASE WHEN excluded.name='' THEN member_profiles.name ELSE excluded.name END,text=excluded.text,
                  sources=excluded.sources,updated=excluded.updated,status='正常',deleted=0''',
                  (uuid.uuid4().hex,gid,uid,name,scope,dimension,text,json.dumps(merged),time.time(),'正常'))
                profile_count += 1
            for uid,name,mid,quote,replies,note,sources in events:
                old = self.rows('SELECT * FROM member_episodes WHERE gid=? AND uid=? AND role_id=? AND member_mid=?',
                                (gid,uid,role_id,mid))
                if old and old[0]['status'] == '已更正' and not old[0]['deleted']:
                    locked += 1
                    continue
                previous = json.loads(old[0]['bot_messages']) if old and not old[0]['deleted'] else []
                merged_replies = {r['mid']:r for r in previous+replies}
                prior = json.loads(old[0]['sources']) if old and not old[0]['deleted'] else []
                sources = list(dict.fromkeys(prior+sources))[-100:]
                self.db.execute('''INSERT INTO member_episodes VALUES(?,?,?,?,?,?,?,?,?,?,?,?,0)
                  ON CONFLICT(gid,uid,role_id,member_mid) DO UPDATE SET name=excluded.name,
                  bot_messages=excluded.bot_messages,note=excluded.note,sources=excluded.sources,
                  updated=excluded.updated,status='正常',deleted=0''',
                  (uuid.uuid4().hex,gid,uid,name,role_id,mid,quote,json.dumps(list(merged_replies.values()),ensure_ascii=False),
                   note,json.dumps(sources),time.time(),'正常'))
                episode_count += 1
            # This final transaction commits both portraits and legacy memories,
            # and then consumes the batch, including rejected suggestions.
            stats = self.merge_memories(gid,result['memories'],batch,role_id=role_id)
        stats.update(profiles=profile_count,episodes=episode_count,locked=locked)
        stats['skipped'] += skipped
        for reason,count in reasons.items():
            stats['skip_reasons'][reason] = stats['skip_reasons'].get(reason,0) + count
        return stats

    def edit_personal(self, kind, ident, text):
        table, field = ('member_profiles','text') if kind == 'profile' else ('member_episodes','note')
        if not text.strip():
            raise ValueError('内容不能为空')
        with self.lock,self.db:
            rows = self.rows(f'SELECT * FROM {table} WHERE id=?',(ident,))
            if not rows:
                return
            row = rows[0]
            for mid in json.loads(row['sources']):
                self.db.execute('INSERT OR IGNORE INTO excluded VALUES(?,?)',(row['gid'],mid))
            self.db.execute(f"UPDATE {table} SET {field}=?,status='已更正',updated=? WHERE id=?",
                            (text.strip()[:800],time.time(),ident))

    def delete_personal(self, kind, ident):
        table = 'member_profiles' if kind == 'profile' else 'member_episodes'
        with self.lock,self.db:
            rows = self.rows(f'SELECT * FROM {table} WHERE id=?',(ident,))
            if rows:
                for mid in json.loads(rows[0]['sources']):
                    self.db.execute('INSERT OR IGNORE INTO excluded VALUES(?,?)',(rows[0]['gid'],mid))
                self.db.execute(f'UPDATE {table} SET deleted=1 WHERE id=?',(ident,))

    def unlock_profile(self, ident):
        with self.lock,self.db:
            self.db.execute("UPDATE member_profiles SET status='正常',updated=? WHERE id=?",(time.time(),ident))
