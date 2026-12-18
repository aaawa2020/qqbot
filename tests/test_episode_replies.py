import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from qqbot.config import Role,Group,Provider
from qqbot.store import Store
from qqbot.engine import Engine
from test_core import event,FakeBot,FakeModel
from test_personal import output


def episode(mid='m1',bots=None):
    return {'uid':'20','member_mid':mid,'bot_mids':bots or [],'meaning':'一次值得记住的互动'}


class EpisodeReplyStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'quotes.db'
        self.store=Store(self.path)
        self.store.save('role',Role(id='r',name='角色甲'))
        self.member=event('m1',text='下次还一起聊天吗')
        self.store.add_message(self.member)

    def tearDown(self):
        self.store.close();self.tmp.cleanup()

    def reply(self,mid='b1',text='好呀，下次继续',member=None,role='r',limit=100):
        member=member or self.member
        self.store.add_message(dict(event(mid,uid='99',text=text),bot=1),limit=limit,
            target_uid=member['uid'],role_name='角色甲',reply_to=member,role_id=role)

    def select(self,mid='m1',bots=None):
        return self.store.apply_personal_memory('100','r',output(episodes=[episode(mid,bots)]),
            self.store.memory_batch('100',50,force=True))

    def quotes(self):
        return json.loads(self.store.episodes('100','r','20')[0]['bot_messages'])

    def test_model_omits_bot_ids_but_all_confirmed_parts_are_saved_in_order(self):
        for i in range(8):self.reply('b'+str(i),'分条回应'+str(i))
        self.select()
        self.assertEqual([r['text'] for r in self.quotes()],['分条回应'+str(i) for i in range(8)])
        self.assertEqual(len(json.loads(self.store.episodes('100','r')[0]['sources'])),9)

    def test_late_reply_appends_to_existing_episode_and_survives_restart_without_duplicate(self):
        self.select()
        self.assertEqual(self.quotes(),[])
        cursor=self.store.rows("SELECT seq FROM memory_cursor WHERE gid='100'")[0]['seq']
        self.reply()
        note=self.store.episodes('100','r')[0]['note']
        self.assertEqual(self.quotes()[0]['text'],'好呀，下次继续')
        self.store.close();self.store=Store(self.path)
        self.assertEqual(len(self.quotes()),1)
        self.assertEqual(self.store.episodes('100','r')[0]['note'],note)
        self.assertEqual(self.store.rows("SELECT seq FROM memory_cursor WHERE gid='100'")[0]['seq'],cursor)

    def test_bot_only_batch_with_member_snapshot_can_create_complete_dialogue(self):
        self.store.merge_memories('100',[],self.store.memory_batch('100',1))
        self.reply(limit=1)
        self.assertEqual([r['mid'] for r in self.store.recent('100')],['b1'])
        self.select()
        row=self.store.episodes('100','r')[0]
        self.assertEqual(row['member_text'],self.member['text'])
        self.assertEqual(self.quotes()[0]['text'],'好呀，下次继续')

    def test_proof_remains_while_member_pending_even_if_bot_batch_processed_and_pruned(self):
        self.reply()
        batch=self.store.memory_batch('100',50,force=True)
        self.store.merge_memories('100',[],[r for r in batch if r['bot']])
        self.store.add_message(event('noise'),limit=1)
        self.assertTrue(self.store.rows("SELECT * FROM memory_reply_evidence WHERE mid='b1'"))
        self.select()
        self.assertEqual(self.quotes()[0]['text'],'好呀，下次继续')
        self.assertEqual(self.store.rows("SELECT * FROM memory_reply_evidence WHERE mid='b1'"),[])
        self.assertEqual(self.quotes()[0]['text'],'好呀，下次继续')

    def test_same_person_other_message_or_role_is_not_attached_and_renaming_is_safe(self):
        other=event('m2',text='另一个问题')
        self.store.add_message(other)
        self.reply('other-mid',member=other)
        self.reply('other-role',role='other-role')
        self.reply('right')
        self.store.save('role',Role(id='r',name='已改名'))
        self.select()
        self.assertEqual([r['mid'] for r in self.quotes()],['right'])

    def test_model_explicitly_cites_other_role_reply_is_skipped(self):
        self.reply(role='other-role')
        stats=self.select(bots=['b1'])
        self.assertEqual(stats['skipped'],1)
        self.assertEqual(self.store.episodes('100','r'),[])

    def test_upgrade_backfills_blank_episode_only_from_exact_old_links(self):
        self.reply()
        self.select()
        with self.store.db:
            self.store.db.execute("UPDATE member_episodes SET bot_messages='[]',sources='[\"m1\"]'")
            self.store.db.execute('DELETE FROM memory_reply_evidence')
            self.store.db.execute("DELETE FROM memory_schema WHERE key='episode_replies_v1'")
        cursor=self.store.rows('SELECT seq FROM memory_cursor')[0]['seq']
        self.store.close();self.store=Store(self.path)
        self.assertEqual(self.quotes()[0]['text'],'好呀，下次继续')
        self.assertEqual(self.store.rows('SELECT seq FROM memory_cursor')[0]['seq'],cursor)

    def test_ambiguous_old_role_name_does_not_create_a_guessed_quote(self):
        self.store.save('role',Role(id='other',name='角色甲'))
        self.reply(role='')
        self.select()
        self.assertEqual(self.quotes(),[])
        self.store.queue_personal_review('100')
        stats=self.select(bots=['b1'])
        self.assertEqual(stats['skipped'],1)
        self.assertEqual(self.quotes(),[])

    def test_deletion_and_manual_correction_sources_are_respected(self):
        self.select()
        row=self.store.episodes('100','r')[0]
        self.store.edit_personal('episode',row['id'],'人工确认的记忆意义')
        self.reply()
        self.assertEqual(self.quotes(),[])
        self.assertEqual(self.store.episodes('100','r')[0]['note'],'人工确认的记忆意义')
        self.store.delete_personal('episode',row['id'])
        self.reply('b2')
        self.select()
        self.assertEqual(self.store.episodes('100','r'),[])

    def test_clear_recent_keeps_copied_quotes_and_removes_auxiliary_proof(self):
        self.reply();self.select()
        expected=self.quotes()
        self.store.clear_recent('100')
        self.assertEqual(self.store.rows('SELECT * FROM memory_reply_evidence'),[])
        self.assertEqual(self.quotes(),expected)


class EmptyBotIdsModel(FakeModel):
    async def complete(self,p,key,messages,max_tokens=None):
        if '长期记忆整理员' in messages[0]['content']:
            data=json.loads(messages[1]['content'])['待判断消息']
            member=next((r for r in data if not r['bot']),None)
            return json.dumps(output(episodes=[episode(member['mid'])] if member else []))
        return await super().complete(p,key,messages,max_tokens)


class LateReplyEngineTests(unittest.IsolatedAsyncioTestCase):
    async def test_acknowledged_split_replies_fill_episode_after_initial_judgement(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp)/'engine.db')
            store.save('provider',Provider(id='p',model='fake'))
            store.set_secret('provider:p','fake-key')
            store.save('group',Group(id='100',enabled=True,provider_id='p',delay_min=0,delay_max=0))
            bot=FakeBot();bot.gate=asyncio.Event()
            engine=Engine(store,EmptyBotIdsModel(),bot)
            with patch('qqbot.engine.MEMORY_WAIT',0):
                engine.start()
                try:
                    engine.event(event('m1',ats=['99']))
                    for _ in range(200):
                        if store.episodes('100','default'):break
                        await asyncio.sleep(.001)
                    self.assertEqual(json.loads(store.episodes('100','default')[0]['bot_messages']),[])
                    bot.gate.set()
                    for _ in range(200):
                        await asyncio.sleep(.001)
                        if not engine.workers and not engine.memory_tasks:break
                    quotes=json.loads(store.episodes('100','default')[0]['bot_messages'])
                    self.assertEqual([r['text'] for r in quotes],['你好呀','今天怎么样？'])
                    self.assertEqual(store.memory_status('100')['pending'],0)
                finally:
                    tasks=list(engine.workers.values())+list(engine.memory_tasks.values())
                    engine.stop();await asyncio.gather(*tasks,return_exceptions=True)
                    store.close()


if __name__=='__main__':unittest.main()
