import asyncio
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from qqbot.config import Group, Provider
from qqbot.engine import Engine
from qqbot.onebot import DeliveryUnknown
from qqbot.store import Store
from test_core import FakeBot, event


class ConversationModel:
    def __init__(self):
        self.memory_payloads = []
        self.reply = '{"messages":["我答应下次继续陪你讨论这个项目"]}'
        self.memory_kind = 'interaction'

    async def complete(self, provider, key, messages, max_tokens=None):
        if '长期记忆整理员' not in messages[0]['content']:
            return self.reply
        data = json.loads(messages[1]['content'])
        self.memory_payloads.append(data)
        bots = [r for r in data['待判断消息'] if r['bot']]
        if not bots:
            return '{"memories":[]}'
        bot = bots[0]
        owner = bot['uid'] if self.memory_kind == 'self' else bot['target_uid']
        return json.dumps({'memories':[{'kind':self.memory_kind, 'uid':owner,
            'topic':'项目约定', 'text':'机器人答应下次继续讨论项目，尚未履行',
            'sources':[bot['mid']]}]}, ensure_ascii=False)


class SelfMemoryEngineTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name)/'memory.db')
        self.store.save('provider', Provider(id='p', model='test-model'))
        self.store.set_secret('provider:p','test-key')
        self.g = Group(id='100', name='测试群', enabled=True, provider_id='p',
                       delay_min=0, delay_max=0)
        self.store.save('group',self.g)
        self.model, self.bot = ConversationModel(), FakeBot()
        self.engine = Engine(self.store,self.model,self.bot)
        self.wait = patch('qqbot.engine.MEMORY_WAIT',0)
        self.wait.start()
        self.engine.start()

    async def asyncTearDown(self):
        tasks = list(self.engine.workers.values()) + list(self.engine.memory_tasks.values())
        self.engine.stop()
        await asyncio.gather(*tasks,return_exceptions=True)
        self.wait.stop()
        self.store.close()
        self.tmp.cleanup()

    async def finish(self):
        for _ in range(20):
            await asyncio.sleep(0)
            tasks = list(self.engine.workers.values()) + list(self.engine.memory_tasks.values())
            if not tasks:
                return
            await asyncio.gather(*tasks)
        self.fail('Conversation did not finish')

    async def test_confirmed_reply_is_evidence_with_role_recipient_and_member_interaction(self):
        self.engine.event(event(ats=['99']))
        await self.finish()
        bots = [r for p in self.model.memory_payloads for r in p['待判断消息'] if r['bot']]
        self.assertEqual(len(bots),1)
        self.assertEqual(bots[0]['mid'],'b1')
        self.assertEqual(bots[0]['speaker'],'机器人')
        self.assertEqual(bots[0]['target_uid'],'20')
        self.assertEqual(bots[0]['role_name'],'友好群友')
        memory = self.store.memories('100')[0]
        self.assertEqual(memory['uid'],'20')
        self.assertIn('机器人与成员20的互动记录',memory['text'])
        self.assertEqual(json.loads(memory['sources']),['b1'])

    async def test_self_memory_uses_bot_qq_and_is_labelled_when_retrieved(self):
        self.model.memory_kind = 'self'
        self.engine.event(event(ats=['99']))
        await self.finish()
        self.assertEqual(self.store.memories('100')[0]['uid'],'99')
        # Automatic aggregation snapshots use stored rows without self_id.
        stored_event = self.store.recent('100')[0]
        job = self.engine.snapshot(self.g,stored_event,'自动理解')
        result = json.loads(self.engine.memory_context(job))
        self.assertEqual(result[0]['owner'],'机器人')

    async def test_platform_self_echo_does_not_reply_or_queue_twice(self):
        self.engine.event(event(ats=['99']))
        await self.finish()
        before = len(self.model.memory_payloads)
        self.engine.event(event('b1',uid='99',text='我答应下次继续陪你讨论这个项目',ats=['99']))
        await self.finish()
        self.assertEqual(len(self.bot.sent),1)
        self.assertEqual(len(self.model.memory_payloads),before)
        self.assertEqual(self.store.memory_status('100')['pending'],0)

    async def test_unknown_delivery_is_not_remembered_as_spoken(self):
        self.bot.fail = DeliveryUnknown('not confirmed')
        self.engine.event(event(ats=['99']))
        await self.finish()
        self.assertFalse(any(r['bot'] for p in self.model.memory_payloads for r in p['待判断消息']))
        self.assertEqual(self.store.rows('SELECT * FROM messages WHERE bot=1'),[])
        self.assertEqual(self.store.memories('100'),[])

    async def test_stopping_unconfirmed_send_does_not_create_self_evidence(self):
        self.bot.gate = asyncio.Event()
        self.engine.event(event(ats=['99']))
        for _ in range(100):
            if self.store.rows('SELECT id FROM sends'):
                break
            await asyncio.sleep(.001)
        self.assertTrue(self.store.rows('SELECT id FROM sends'))
        tasks = list(self.engine.workers.values()) + list(self.engine.memory_tasks.values())
        self.engine.stop()
        await asyncio.gather(*tasks,return_exceptions=True)
        self.assertEqual(self.store.rows('SELECT * FROM memory_queue WHERE bot=1'),[])
        self.assertEqual(self.store.rows('SELECT * FROM messages WHERE bot=1'),[])

    async def test_memory_disabled_does_not_queue_own_replies(self):
        self.store.save('group',replace(self.g,memory_enabled=False))
        self.engine.event(event(ats=['99']))
        await self.finish()
        self.assertEqual(len(self.bot.sent),1)
        self.assertEqual(self.model.memory_payloads,[])
        self.assertEqual(self.store.memory_status('100')['pending'],0)


class SelfEvidenceStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)/'memory.db'
        self.store = Store(self.path)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def bot_message(self, mid='b1', target='20', limit=100):
        row = dict(event(mid,uid='99',text='我答应继续讨论项目'),bot=1)
        self.store.add_message(row,limit,target_uid=target,role_name='角色甲')
        return row

    def test_bot_claim_cannot_become_member_fact_or_wrong_recipient_interaction(self):
        self.bot_message()
        batch = self.store.memory_batch('100',1)
        for kind,uid in (('member','20'),('member','99'),('self','20'),('interaction','30')):
            with self.assertRaises(ValueError):
                self.store.merge_memories('100',[{'kind':kind,'uid':uid,'text':'喜欢咖啡',
                                                  'sources':['b1']}],batch,strict=True)
        self.assertEqual(self.store.memory_status('100')['pending'],1)
        self.assertEqual(self.store.memories('100'),[])
        self.store.merge_memories('100',[{'kind':'interaction','uid':'20','topic':'约定',
            'text':'机器人说过会继续讨论项目','sources':['b1']}],batch,strict=True)
        self.assertEqual(self.store.memories('100')[0]['uid'],'20')

    def test_unknown_recipient_in_old_bot_message_is_not_inferred(self):
        self.bot_message(target='')
        batch = self.store.memory_batch('100',1)
        with self.assertRaises(ValueError):
            self.store.merge_memories('100',[{'kind':'interaction','uid':'20','text':'机器人向20承诺',
                                              'sources':['b1']}],batch,strict=True)

    def test_old_bot_evidence_backfills_once_without_resetting_member_progress(self):
        self.store.add_message(event('m1'))
        self.bot_message()
        self.bot_message('excluded-bot')
        self.store.add_message(event('m2'))
        cursor = self.store.rows("SELECT seq FROM messages WHERE mid='m2'")[0]['seq']
        with self.store.db:
            self.store.db.execute('DELETE FROM memory_queue')
            self.store.db.execute('INSERT INTO memory_cursor VALUES(?,?)',('100',cursor))
            self.store.db.execute('INSERT INTO excluded VALUES(?,?)',('100','excluded-bot'))
            self.store.db.execute("DELETE FROM memory_schema WHERE key='include_bot_v1'")
        self.store.close()
        self.store = Store(self.path)
        batch = self.store.memory_batch('100',50,force=True)
        self.assertEqual([r['mid'] for r in batch],['b1'])
        self.store.merge_memories('100',[],batch,strict=True)
        self.assertEqual(self.store.rows('SELECT seq FROM memory_cursor')[0]['seq'],cursor)
        self.store.close()
        self.store = Store(self.path)
        self.assertEqual(self.store.memory_status('100')['pending'],0)

    def test_bot_metadata_survives_recent_pruning_until_judged_then_is_cleaned(self):
        for i in range(20):
            self.bot_message(str(i),limit=10)
        self.store.close()
        self.store = Store(self.path)
        batch = self.store.memory_batch('100',50,force=True)
        self.assertEqual(len(batch),20)
        self.assertTrue(all(r['bot'] and r['target_uid']=='20' and r['role_name']=='角色甲' for r in batch))
        self.store.merge_memories('100',[],batch,strict=True)
        self.assertEqual(len(self.store.rows('SELECT * FROM memory_links')),10)
        self.store.clear_recent('100')
        self.assertEqual(self.store.rows('SELECT * FROM memory_links'),[])
