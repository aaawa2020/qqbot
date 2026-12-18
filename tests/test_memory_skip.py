import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from qqbot.config import Group,Provider
from qqbot.engine import Engine
from qqbot.model import ModelError,memory_result
from qqbot.store import Store
from test_core import FakeBot,event
from test_personal import output,profile


class SkipItemTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'skip.db'
        self.store=Store(self.path)
        self.member=event('m1')
        self.store.add_message(self.member)
        self.store.add_message(dict(event('b1',uid='99'),bot=1),target_uid='20',role_name='角色',reply_to=self.member,role_id='r')
        self.batch=self.store.memory_batch('100',50,force=True)

    def tearDown(self):
        self.store.close();self.tmp.cleanup()

    def test_mixed_invalid_items_do_not_block_valid_profiles_episodes_and_legacy_memory(self):
        result=output([profile(uid='30'),profile(),None,profile(sources=['missing'])],
            [{'uid':'30','member_mid':'m1','bot_mids':['b1'],'meaning':'错误成员'},
             {'uid':'20','member_mid':'m1','bot_mids':['b1'],'meaning':'正确配对'},
             {'uid':'20','member_mid':'m1','bot_mids':['missing'],'meaning':'错误回复'}],
            [{'uid':'30','text':'错误归属','sources':['m1']},
             {'uid':'20','text':'有效旧格式','sources':['m1']}])
        stats=self.store.apply_personal_memory('100','r',result,self.batch)
        self.assertEqual((stats['profiles'],stats['episodes'],stats['saved'],stats['skipped']),(1,1,1,6))
        self.assertEqual(sum(stats['skip_reasons'].values()),6)
        self.assertEqual(self.store.memory_status('100')['pending'],0)
        self.assertEqual(self.store.profiles('100','r','30'),[])
        self.assertEqual(self.store.episodes('100','r')[0]['member_text'],self.member['text'])

    def test_all_invalid_items_advance_persisted_cursor_without_deleting_chat_or_old_memories(self):
        self.store.merge_memories('100',[{'text':'原有记忆','sources':['m1']}],self.batch,role_id='r')
        self.store.queue_personal_review('100')
        bad=output([profile(uid='30')],[{'uid':'30','member_mid':'m1','bot_mids':[],'meaning':'错'}],
                   [{'text':'无来源','sources':[]}])
        stats=self.store.apply_personal_memory('100','r',bad,self.batch)
        self.assertEqual(stats['skipped'],3)
        self.store.close();self.store=Store(self.path)
        self.store.recover_memory('100')
        self.assertEqual(self.store.memory_status('100')['pending'],0)
        self.assertEqual(len(self.store.recent('100')),2)
        self.assertEqual([r['text'] for r in self.store.memories('100')],['原有记忆'])

    def test_non_object_siblings_are_validated_individually_not_as_a_broken_batch(self):
        result=memory_result(json.dumps(output([None,profile()],episodes=[7],memories=['bad'])))
        stats=self.store.apply_personal_memory('100','r',result,self.batch)
        self.assertEqual(stats['profiles'],1)
        self.assertEqual(stats['skipped'],3)
        self.assertEqual(self.store.memory_status('100')['pending'],0)


class SequenceMemoryModel:
    def __init__(self,first):
        self.first=first
        self.batches=[]
        self.gate=None

    async def complete_memory(self,provider,key,messages,notify=None):
        batch=json.loads(messages[1]['content'])['待判断消息']
        self.batches.append(batch)
        if self.gate:await self.gate.wait()
        if len(self.batches)==1:
            if isinstance(self.first,Exception):raise self.first
            return self.first
        row=batch[0]
        return json.dumps(output([profile(uid=row['uid'],sources=[row['mid']])]))


class SkipQueueTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'queue.db'
        self.store=Store(self.path)
        self.store.save('provider',Provider(id='p',model='test'))
        self.store.set_secret('provider:p','not-a-real-key')
        self.g=Group(id='100',enabled=True,provider_id='p',context_chars=32000)
        self.store.save('group',self.g)
        self.model=SequenceMemoryModel(json.dumps(output([profile(uid='30',sources=['m0'])])))
        self.bot=FakeBot()
        self.engine=Engine(self.store,self.model,self.bot)
        self.wait=patch('qqbot.engine.MEMORY_WAIT',0);self.wait.start()
        self.engine.start()

    async def asyncTearDown(self):
        tasks=list(self.engine.memory_tasks.values())
        self.engine.stop();await asyncio.gather(*tasks,return_exceptions=True)
        self.wait.stop();self.store.close();self.tmp.cleanup()

    def enqueue(self,prefix='m'):
        for i in range(25):self.store.add_message(event(prefix+str(i)))

    def assert_drained(self):
        self.assertEqual([len(batch) for batch in self.model.batches],[20,5])
        self.assertEqual(self.store.memory_status('100')['pending'],0)
        self.assertEqual(len(self.store.profiles('100','default')),1)
        self.assertEqual(self.bot.sent,[])
        self.assertTrue(any('跳过' in row['message'] for row in self.store.rows('SELECT * FROM logs')))

    async def test_invalid_attribution_does_not_stop_later_batch_in_same_worker(self):
        self.enqueue()
        await self.engine.judge_memory('100')
        self.assert_drained()

    async def test_completely_unparseable_result_skips_prefix_and_continues(self):
        self.model.first='not a memory result'
        self.enqueue()
        await self.engine.judge_memory('100')
        self.assert_drained()

    async def test_content_failures_continue_after_bounded_model_attempts(self):
        for kind in ('empty','reasoning_only','length','refusal','shape','format'):
            with self.subTest(kind=kind):
                self.store.clear_recent('100')
                self.model.batches=[]
                self.model.first=ModelError('不可用的最终内容',kind)
                self.enqueue(kind+'-')
                await self.engine.judge_memory('100')
                self.assert_drained()

    async def test_service_failure_retains_backlog_and_does_not_loop_or_send(self):
        self.model.first=ModelError('HTTP 429：额度不足')
        self.enqueue()
        await self.engine.judge_memory('100')
        self.assertEqual(len(self.model.batches),1)
        self.assertEqual(self.store.memory_status('100')['pending'],25)
        self.assertEqual(self.store.memory_status('100')['state'],'判断失败')
        self.assertEqual(self.store.profiles('100','default'),[])
        self.assertEqual(self.bot.sent,[])

    async def test_late_content_failure_after_stop_cannot_consume_batch(self):
        self.model.first=ModelError('只返回思考','reasoning_only')
        self.model.gate=asyncio.Event()
        self.enqueue()
        task=asyncio.create_task(self.engine.extract_memory(self.g,self.store.memory_batch('100',20,force=True)))
        while not self.model.batches:await asyncio.sleep(0)
        self.engine.stop()
        self.model.gate.set()
        self.assertFalse(await task)
        self.assertEqual(self.store.memory_status('100')['pending'],25)


if __name__=='__main__':unittest.main()
