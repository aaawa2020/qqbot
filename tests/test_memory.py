import asyncio
import json
import tempfile
import time
import unittest
from collections import deque
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from qqbot.config import Group, Provider, Role
from qqbot.engine import Engine
from qqbot.model import memory_items, ModelError
from qqbot.store import Store


def member(mid, text='我喜欢咖啡', bot=0, uid='20'):
    return {'gid':'100', 'mid':str(mid), 'uid':'99' if bot else uid,
            'self_id':'99', 'name':'成员', 'text':text, 'ts':time.time(),
            'bot':bot, 'ats':[], 'quotes':[]}


class MemoryParsingTests(unittest.TestCase):
    def test_json_fence_explanation_and_completed_reasoning_are_accepted(self):
        value = {'memories':[{'uid':'20', 'text':'喜欢咖啡', 'sources':['1']}]}
        for text in (json.dumps(value), '```json\n'+json.dumps(value)+'\n```',
                     '以下是结果：\n'+json.dumps(value)+'\n整理完成',
                     '<think>hidden</think>'+json.dumps(value)):
            self.assertEqual(memory_items(text), value['memories'])

    def test_empty_array_is_valid_but_reply_envelope_and_truncation_are_not(self):
        self.assertEqual(memory_items('{"memories":[]}'), [])
        self.assertEqual(memory_items('[]'), [])
        for text in ('{}', '{"messages":["你好"]}', '{"memories":[]',
                     '{"memories":[{"text":"fact","sources":[]} ]',
                     '<think>unfinished', '{"memories":"none"}'):
            with self.assertRaises(ValueError, msg=text):
                memory_items(text)


class MemoryQueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)/'memory.db'
        self.store = Store(self.path)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def reopen(self):
        self.store.close()
        self.store = Store(self.path)

    def test_three_bot_bubbles_do_not_prevent_threshold_or_lose_evidence(self):
        for n in range(80):
            self.store.add_message(member(n))
            for i in range(3):
                self.store.add_message(member(f'b{n}-{i}', '收到', bot=1))
        self.assertEqual(len([r for r in self.store.recent('100') if not r['bot']]), 25)
        self.assertEqual(self.store.memory_status('100')['pending'], 320)
        self.assertEqual(self.store.memory_status('100')['pending_bot'], 240)
        batch = self.store.memory_batch('100', 50)
        self.assertEqual(len(batch), 50)
        self.assertEqual(batch[0]['mid'], '0')
        self.reopen()
        self.assertEqual(self.store.memory_status('100')['pending'], 320)
        self.assertFalse(self.store.add_message(member(0)))

    def test_invalid_sources_or_wrong_author_keep_whole_batch_and_cursor(self):
        self.store.add_message(member(1))
        self.store.add_message(member(2, uid='30'))
        batch = self.store.memory_batch('100', 2)
        for items in ([{'uid':'20','text':'喜欢咖啡','sources':['missing']}],
                      [{'uid':'30','text':'喜欢咖啡','sources':['1']}],
                      [{'uid':'20','text':'喜欢咖啡','sources':['1']}, {'text':'bad','sources':[]} ]):
            with self.assertRaises(ValueError):
                self.store.merge_memories('100', items, batch, strict=True)
            self.assertEqual(self.store.memories('100'), [])
            self.assertEqual(self.store.memory_status('100')['pending'], 2)
            self.assertEqual(self.store.rows('SELECT * FROM memory_cursor'), [])

    def test_upgrade_recovers_only_unprocessed_surviving_member_messages(self):
        for i in range(5):
            self.store.add_message(member(i))
        self.store.merge_memories('100', [], self.store.memory_batch('100', 2), strict=True)
        with self.store.db:
            self.store.db.execute('DROP TABLE memory_queue')
            self.store.db.execute('DROP TABLE memory_state')
        self.reopen()
        self.assertEqual([r['mid'] for r in self.store.memory_batch('100', 50, force=True)], ['2','3','4'])

    def test_clear_memory_excludes_pending_evidence_after_restart(self):
        for i in range(15):
            self.store.add_message(member(i), limit=10)
        self.store.clear_memory('100')
        self.reopen()
        self.store.recover_memory('100')
        self.assertEqual(self.store.memory_status('100')['pending'], 0)
        self.assertEqual(len(self.store.rows('SELECT * FROM excluded WHERE gid=?', ('100',))), 15)

    def test_clear_recent_discards_backlog_but_preserves_saved_memory(self):
        self.store.add_message(member(1))
        batch = self.store.memory_batch('100', 1)
        self.store.merge_memories('100', [{'uid':'20','text':'喜欢咖啡','sources':['1']}], batch)
        self.store.add_message(member(2))
        self.store.clear_recent('100')
        self.reopen()
        self.assertEqual(self.store.memory_status('100')['pending'], 0)
        self.assertEqual(len(self.store.memories('100')), 1)


class ChoosingModel:
    def __init__(self):
        self.calls = []
        self.responses = deque()
        self.gate = None

    async def complete(self, provider, key, messages, max_tokens=None):
        payload = json.loads(messages[1]['content'])
        self.calls.append((provider, messages, payload))
        if self.gate:
            await self.gate.wait()
        if self.responses:
            result = self.responses.popleft()
            if isinstance(result, Exception):
                raise result
            return result
        row = payload['待判断消息'][0]
        return json.dumps({'memories':[{'uid':row['uid'], 'topic':'事实'+row['mid'],
            'text':row['text'], 'sources':[row['mid']]}]}, ensure_ascii=False)


class NoSendingBot:
    ready = True
    self_id = '99'

    async def send(self, *args):
        raise AssertionError('memory tasks must not send QQ messages')


class IntelligentMemoryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)/'memory.db'
        self.store = Store(self.path)
        self.store.save('provider', Provider(id='p', model='test-model'))
        self.store.set_secret('provider:p', 'test-key')
        self.g = Group(id='100', name='test', enabled=True, provider_id='p', recent_limit=10)
        self.store.save('group', self.g)
        self.model = ChoosingModel()
        self.bot = NoSendingBot()
        self.engine = Engine(self.store, self.model, self.bot)
        self.wait_patch = patch('qqbot.engine.MEMORY_WAIT', 0)
        self.wait_patch.start()
        self.engine.start()

    async def asyncTearDown(self):
        tasks = list(self.engine.memory_tasks.values())
        self.engine.stop()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.wait_patch.stop()
        self.store.close()
        self.tmp.cleanup()

    async def finish(self):
        tasks = list(self.engine.memory_tasks.values())
        if tasks:
            await asyncio.gather(*tasks)

    async def wait_calls(self, count):
        for _ in range(100):
            if len(self.model.calls) >= count:
                return
            await asyncio.sleep(.001)
        self.fail('Memory model was not called')

    async def test_ai_selects_from_first_message_without_fifty_message_threshold(self):
        self.engine.event(member(1))
        await self.finish()
        self.assertEqual(len(self.model.calls), 1)
        self.assertEqual(self.store.memories('100')[0]['text'], '我喜欢咖啡')
        self.assertEqual(self.store.memory_status('100')['pending'], 0)
        self.assertIn('新增 1', self.store.memory_status('100')['message'])

    async def test_ai_can_reject_smalltalk_without_creating_filler_memory(self):
        self.model.responses.append('{"memories":[]}')
        self.engine.event(member(1, '哈哈'))
        await self.finish()
        self.assertEqual(self.store.memories('100'), [])
        self.assertEqual(self.store.memory_status('100')['pending'], 0)
        self.assertIn('没有值得长期保存', self.store.memory_status('100')['message'])
        self.engine.event(member(2, '我们约好下周继续讨论这个项目'))
        await self.finish()
        self.assertEqual(len(self.store.memories('100')), 1)

    async def test_bad_output_is_reported_as_skipped_and_next_message_is_judged(self):
        self.model.responses.append('{"messages":["普通回复"]}')
        self.engine.event(member(1))
        await self.finish()
        self.assertEqual(self.store.memory_status('100')['pending'], 0)
        self.assertEqual(self.store.memory_status('100')['state'], '已跳过')
        self.assertTrue(self.store.rows('SELECT * FROM memory_cursor'))
        self.engine.event(member(2))
        await self.finish()
        self.assertEqual(len(self.store.memories('100')), 1)
        self.assertEqual(self.store.memory_status('100')['pending'], 0)

    async def test_model_error_is_visible_and_evidence_survives(self):
        self.model.responses.append(ModelError('HTTP 429：请求过于频繁或额度不足'))
        self.engine.event(member(1))
        await self.finish()
        self.assertIn('HTTP 429', self.store.memory_status('100')['message'])
        self.assertEqual(self.store.memory_status('100')['pending'], 1)

    async def test_count_mode_still_reaches_threshold_with_only_ten_recent_rows(self):
        g = replace(self.g, memory_mode='按条数')
        self.store.save('group', g)
        for i in range(49):
            self.engine.event(member(i))
        await asyncio.sleep(0)
        self.assertEqual(self.model.calls, [])
        self.engine.event(member(49))
        await self.finish()
        judged = [r['mid'] for _, _, data in self.model.calls for r in data['待判断消息']]
        self.assertEqual(judged, [str(i) for i in range(50)])
        self.assertTrue(all(len(data['待判断消息']) <= 20 for _, _, data in self.model.calls))
        self.assertEqual(self.store.memory_status('100')['pending'], 0)

    async def test_new_messages_during_judgement_are_not_stranded(self):
        self.model.gate = asyncio.Event()
        self.engine.event(member(1))
        await self.wait_calls(1)
        self.engine.event(member(2, '第二个需要记住的事实'))
        self.model.gate.set()
        await self.finish()
        self.assertEqual(len(self.model.calls), 2)
        self.assertEqual(self.store.memory_status('100')['pending'], 0)
        self.assertEqual(len(self.store.memories('100')), 2)

    async def test_cancellation_keeps_pending_and_start_resumes_without_new_event(self):
        self.model.gate = asyncio.Event()
        self.engine.event(member(1))
        await self.wait_calls(1)
        tasks = list(self.engine.memory_tasks.values())
        self.engine.stop()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.assertEqual(self.store.memories('100'), [])
        self.assertEqual(self.store.memory_status('100')['pending'], 1)
        self.model.gate = None
        self.engine.start()
        await self.finish()
        self.assertEqual(len(self.store.memories('100')), 1)

    async def test_long_backlog_is_chunked_without_skipping_later_messages(self):
        self.store.save('group', replace(self.g, memory_mode='按条数', memory_every=10, context_chars=2000))
        for i in range(10):
            self.model.responses.append('{"memories":[]}')
            self.engine.event(member(i, '长' * 1500))
        await self.finish()
        judged = [r['mid'] for _, _, data in self.model.calls for r in data['待判断消息']]
        self.assertEqual(judged, [str(i) for i in range(10)])
        self.assertEqual(self.store.memory_status('100')['pending'], 0)

    async def test_existing_memories_are_supplied_for_ai_deduplication(self):
        self.engine.event(member(1))
        await self.finish()
        self.engine.event(member(2))
        await self.finish()
        memories = self.model.calls[-1][2]['已有长期记忆']
        self.assertEqual(memories[0]['text'], '我喜欢咖啡')

    async def test_legacy_group_defaults_to_intelligent_mode(self):
        with self.store.db:
            raw = json.loads(self.store.rows("SELECT data FROM config WHERE kind='group'")[0]['data'])
            raw.pop('memory_mode')
            self.store.db.execute("UPDATE config SET data=? WHERE kind='group'", (json.dumps(raw),))
        self.assertEqual(self.store.get('group', '100').memory_mode, '智能判断')
        self.engine.event(member(1))
        await self.finish()
        self.assertEqual(len(self.store.memories('100')), 1)

    async def test_disabled_memory_does_not_call_ai(self):
        self.store.save('group', replace(self.g, memory_enabled=False))
        self.engine.event(member(1))
        await self.finish()
        self.assertEqual(self.model.calls, [])
