import asyncio
import json
import unittest
from dataclasses import replace
import test_core
from test_core import event
from qqbot.onebot import ActionFailed


class MemoryScopeTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = test_core.EngineTests.asyncSetUp
    asyncTearDown = test_core.EngineTests.asyncTearDown
    drain = test_core.EngineTests.drain
    async def test_only_confirmed_reply_is_queued_and_survives_restart(self):
        self.store.save('group', replace(self.g, memory_enabled=True, memory_scope='仅机器人已回复', memory_mode='按条数', memory_every=200))
        self.engine.event(event('unrelated', text='普通聊天'))
        self.engine.event(event('target', text='请帮我', ats=['99']))
        await self.drain()
        pending = self.store.memory_batch('100', 200, force=True)
        self.assertEqual({r['mid'] for r in pending}, {'target','b1','b2'})
        self.store.recover_memory('100')
        self.assertEqual({r['mid'] for r in self.store.memory_batch('100',200,force=True)}, {'target','b1','b2'})
        self.store.close()
        from qqbot.store import Store
        self.store = Store(self.tmp.name + '/test.db')
        self.engine.store = self.store
        self.assertEqual({r['mid'] for r in self.store.memory_batch('100',200,force=True)}, {'target','b1','b2'})

    async def test_failed_send_does_not_qualify(self):
        self.store.save('group', replace(self.g,memory_enabled=True,memory_scope='仅机器人已回复',memory_mode='按条数',memory_every=200))
        self.bot.fail = ActionFailed('failed')
        self.engine.event(event('target',ats=['99']))
        await self.drain()
        self.assertEqual(self.store.memory_batch('100',200,force=True), [])

    async def test_switch_discards_unreplied_pending_without_erasing_memories(self):
        old=replace(self.g,memory_enabled=True,memory_mode='按条数',memory_every=200)
        self.store.save('group',old)
        self.engine.event(event('unrelated'))
        self.engine.event(event('target',ats=['99']))
        await self.drain()
        new=replace(old,memory_scope='仅机器人已回复')
        self.store.save('group',new)
        self.store.recover_memory('100')
        self.assertEqual({r['mid'] for r in self.store.memory_batch('100',200,force=True)}, {'target','b1','b2'})
        await self.engine.extract_memory(new,self.store.memory_batch('100',200,force=True))
        payload=json.loads(self.model.calls[-1][2][1]['content'])
        self.assertEqual(payload['仅辅助理解的近期聊天'],[])
        self.assertNotIn('unrelated',str(payload['待判断消息']))
        self.store.queue_personal_review('100')
        self.assertNotIn('unrelated', {r['mid'] for r in self.store.memory_batch('100',200,force=True)})
