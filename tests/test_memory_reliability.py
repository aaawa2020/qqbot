import asyncio
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
import httpx
from qqbot.config import Provider,Group,Role
from qqbot.model import ModelClient,ModelError,memory_result
from qqbot.engine import Engine
from qqbot.store import Store
from qqbot.personal import UNASSIGNED
from test_core import event,FakeBot,FakeModel


def response(content=None,reasoning=None,finish='stop'):
    message={'content':content}
    if reasoning is not None:message['reasoning_content']=reasoning
    return httpx.Response(200,json={'choices':[{'message':message,'finish_reason':finish}]})

EMPTY=json.dumps({'profiles':[],'episodes':[],'memories':[]})


class ReasoningAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client=ModelClient()
        self.seen=[]
        self.p=Provider(id='p',model='original-user-model',base_url='https://api.deepseek.com')

    async def asyncTearDown(self):
        await self.client.close()

    def mock(self,responses):
        async def handler(request):
            self.seen.append(json.loads(request.content))
            return responses.pop(0)
        self.client.client=httpx.AsyncClient(transport=httpx.MockTransport(handler))

    async def test_deepseek_memory_uses_low_thinking_json_and_separate_budget(self):
        self.mock([response(EMPTY)])
        await self.client.complete_memory(self.p,'key',[{'role':'system','content':'JSON'}])
        body=self.seen[0]
        self.assertEqual(body['model'],'original-user-model')
        self.assertEqual(body['thinking'],{'type':'enabled'})
        self.assertEqual(body['reasoning_effort'],'low')
        self.assertEqual(body['max_tokens'],8192)
        self.assertEqual(body['response_format'],{'type':'json_object'})
        self.assertNotIn('temperature',body)

    async def test_chat_and_memory_thinking_are_independently_configured(self):
        p=replace(self.p,reasoning_effort='最大',memory_reasoning_effort='关闭')
        self.mock([response('hi'),response(EMPTY)])
        await self.client.complete(p,'key',[{'role':'user','content':'hi'}])
        await self.client.complete_memory(p,'key',[{'role':'system','content':'JSON'}])
        self.assertEqual(self.seen[0]['reasoning_effort'],'max')
        self.assertEqual(self.seen[1]['thinking'],{'type':'disabled'})
        self.assertNotIn('reasoning_effort',self.seen[1])

    async def test_openai_official_uses_completion_budget_and_supported_effort_field(self):
        p=replace(self.p,base_url='https://api.openai.com/v1',reasoning_effort='高')
        self.mock([response('hi')])
        await self.client.complete(p,'key',[{'role':'user','content':'hi'}])
        self.assertEqual(self.seen[0]['reasoning_effort'],'high')
        self.assertEqual(self.seen[0]['max_completion_tokens'],1500)
        self.assertNotIn('max_tokens',self.seen[0])
        self.assertNotIn('thinking',self.seen[0])

    async def test_generic_old_config_does_not_receive_unrequested_reasoning_or_json(self):
        p=replace(self.p,base_url='https://example.test/v1')
        self.mock([response(EMPTY)])
        await self.client.complete_memory(p,'key',[{'role':'system','content':'JSON'}])
        for key in ('thinking','reasoning_effort','response_format'):
            self.assertNotIn(key,self.seen[0])

    async def test_empty_reasoning_only_retries_once_without_forwarding_thought_text(self):
        self.mock([response(None,'PRIVATE-THOUGHT'),response(EMPTY)])
        result=await self.client.complete_memory(self.p,'key',[{'role':'system','content':'JSON'}])
        self.assertEqual(memory_result(result)['profiles'],[])
        self.assertEqual(len(self.seen),2)
        self.assertNotIn('PRIVATE-THOUGHT',json.dumps(self.seen))

    async def test_think_tags_are_not_copied_to_format_repair(self):
        self.mock([response('<think>PRIVATE-THOUGHT</think>格式错了'),response(EMPTY)])
        await self.client.complete_memory(self.p,'key',[{'role':'system','content':'JSON'}])
        self.assertEqual(len(self.seen),2)
        self.assertNotIn('PRIVATE-THOUGHT',json.dumps(self.seen))

    async def test_truncated_budget_is_explicit_and_not_retried_endlessly(self):
        self.mock([response(None,'PRIVATE-THOUGHT',finish='length')])
        with self.assertRaisesRegex(ModelError,'输出预算') as error:
            await self.client.complete_memory(self.p,'key',[{'role':'system','content':'JSON'}])
        self.assertEqual(error.exception.kind,'length')
        self.assertEqual(len(self.seen),1)
        self.assertNotIn('PRIVATE',str(error.exception))

    async def test_invalid_json_is_repaired_once_and_invalid_repeat_is_reported(self):
        self.mock([response('这不是JSON'),response(EMPTY)])
        await self.client.complete_memory(self.p,'key',[{'role':'system','content':'JSON'}])
        self.assertEqual(len(self.seen),2)
        await self.client.close()
        self.mock([response('{}'),response('{"wrong":[]}')])
        with self.assertRaisesRegex(ModelError,'两次返回'):
            await self.client.complete_memory(self.p,'key',[{'role':'system','content':'JSON'}])
        self.assertEqual(len(self.seen),4)

    async def test_auto_json_parameter_negotiation_is_bounded_and_cached(self):
        p=replace(self.p,base_url='https://relay.example/v1',reasoning_api='OpenAI 兼容')
        unsupported=httpx.Response(400,json={'error':{'param':'response_format','message':'unsupported'}})
        self.mock([unsupported,response(EMPTY),response(EMPTY)])
        await self.client.complete_memory(p,'key',[{'role':'system','content':'JSON'}])
        await self.client.complete_memory(p,'key',[{'role':'system','content':'JSON'}])
        self.assertIn('response_format',self.seen[0])
        self.assertNotIn('response_format',self.seen[1])
        self.assertNotIn('response_format',self.seen[2])

    async def test_http_auth_or_rate_errors_do_not_trigger_format_retry(self):
        self.mock([httpx.Response(429,json={'error':{'message':'key-must-not-leak'}})])
        with self.assertRaises(ModelError) as error:
            await self.client.complete_memory(self.p,'key',[{'role':'system','content':'JSON'}])
        self.assertEqual(len(self.seen),1)
        self.assertNotIn('key-must-not-leak',str(error.exception))

    async def test_parser_supports_wrappers_but_never_salvages_partial_inner_json(self):
        self.assertEqual(memory_result('解释：{"data":{"成员档案":[],"关键互动":[],"长期记忆":[]}}')['profiles'],[])
        for text in ('{"data":{"profiles":[]}', '{"profiles":[],"episodes":[{"x":1}]'):
            with self.assertRaises(ValueError):memory_result(text)


class ScopeIsolationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'scope.db'
        self.store=Store(self.path)
        self.store.add_message(event('m1',text='我的角色喜欢吃鱼'))
        self.batch=self.store.memory_batch('100',1)

    def tearDown(self):
        self.store.close();self.tmp.cleanup()

    def result(self,scope='shared_real',evidence_type='real_explicit'):
        return {'profiles':[{'uid':'20','dimension':'事实与偏好','text':'角色喜欢鱼',
            'scope':scope,'evidence_type':evidence_type,'sources':['m1']}],'episodes':[],'memories':[]}

    def test_even_claimed_real_fact_is_not_shared_without_explicit_opt_in(self):
        self.store.apply_personal_memory('100','role-a',self.result(),self.batch)
        self.assertEqual(self.store.profiles('100','role-b',include_shared=True),[])
        self.assertEqual(self.store.profiles('100','role-a')[0]['role_id'],'role-a')

    def test_explicit_sharing_requires_both_group_permission_and_real_evidence_flag(self):
        self.store.apply_personal_memory('100','role-a',self.result(evidence_type='role_or_uncertain'),self.batch,share_real_facts=True)
        self.assertEqual(self.store.profiles('100','role-b',include_shared=True),[])
        self.store.apply_personal_memory('100','role-a',self.result(),self.batch,share_real_facts=True)
        self.assertEqual(self.store.profiles('100','role-b'),[])
        self.assertEqual(len(self.store.profiles('100','role-b',include_shared=True)),1)

    def test_old_ambiguous_shared_profiles_are_quarantined_not_assigned_or_deleted(self):
        self.store.apply_personal_memory('100','role-a',self.result(),self.batch,share_real_facts=True)
        with self.store.db:self.store.db.execute("DELETE FROM memory_schema WHERE key='role_scope_v2'")
        self.store.close();self.store=Store(self.path)
        self.assertEqual(self.store.profiles('100','role-a',include_shared=True),[])
        old=self.store.unassigned_profiles('100')[0]
        self.assertEqual(old['role_id'],UNASSIGNED)
        self.store.assign_profile_role(old['id'],'role-a')
        self.assertEqual(self.store.profiles('100','role-a')[0]['status'],'已更正')
        self.assertEqual(self.store.profiles('100','role-b'),[])

    def test_legacy_and_new_raw_memories_do_not_leak_to_another_role(self):
        item={'uid':'20','topic':'角色爱好','text':'角色甲喜欢鱼','sources':['m1']}
        self.store.merge_memories('100',[item],self.batch)
        self.assertEqual(self.store.memories('100',role_id='role-a'),[])
        self.store.merge_memories('100',[item],self.batch,role_id='role-a')
        self.store.merge_memories('100',[dict(item,text='角色乙喜欢茶')],self.batch,role_id='role-b')
        self.assertEqual(self.store.memories('100',role_id='role-a')[0]['text'],'角色甲喜欢鱼')
        self.assertEqual(self.store.memories('100',role_id='role-b')[0]['text'],'角色乙喜欢茶')


class ReliableMemoryEngineTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.tmp.name)/'engine.db')
        self.p=Provider(id='p',model='same-model',base_url='https://api.deepseek.com')
        self.store.save('provider',self.p);self.store.set_secret('provider:p','key')
        self.g=Group(id='100',name='群',enabled=True,provider_id='p')
        self.store.save('group',self.g)
        self.client=ModelClient();self.seen=[]
        self.engine=Engine(self.store,self.client,FakeBot())
        self.engine.start()

    async def asyncTearDown(self):
        tasks=list(self.engine.workers.values())+list(self.engine.memory_tasks.values())
        self.engine.stop();await asyncio.gather(*tasks,return_exceptions=True)
        await self.client.close();self.store.close();self.tmp.cleanup()

    async def test_http_memory_format_repair_commits_valid_role_bound_profile(self):
        replies=[response('不合格结果'),response(json.dumps({'profiles':[{'uid':'20','dimension':'事实与偏好',
            'text':'角色喜欢鱼','sources':['m1']}],'episodes':[],'memories':[]}))]
        async def handler(req):
            self.seen.append(json.loads(req.content));return replies.pop(0)
        self.client.client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
        self.store.add_message(event('m1'))
        await self.engine.judge_memory('100')
        self.assertEqual(len(self.seen),2)
        self.assertEqual(self.store.memory_status('100')['pending'],0)
        self.assertEqual(self.store.profiles('100','default')[0]['role_id'],'default')
        self.assertEqual(self.store.profiles('100','other'),[])

    async def test_two_empty_responses_skip_batch_and_never_store_thinking(self):
        async def handler(req):return response(None,'PRIVATE-THOUGHT')
        self.client.client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
        self.store.add_message(event('m1'))
        await self.engine.judge_memory('100')
        self.assertEqual(self.store.memory_status('100')['pending'],0)
        self.assertEqual(self.store.memory_status('100')['state'],'已跳过')
        self.assertEqual(self.store.profiles('100','default'),[])
        self.assertNotIn('PRIVATE',json.dumps(self.store.rows('SELECT * FROM logs')))

    async def test_late_old_character_reply_is_not_added_to_new_character_context(self):
        self.engine.model=FakeModel();self.engine.bot.gate=asyncio.Event()
        self.store.save('group',replace(self.g,memory_enabled=False,delay_min=0,delay_max=0))
        self.engine.event(event('m1',ats=['99']))
        for _ in range(100):
            if self.store.rows('SELECT id FROM sends'):break
            await asyncio.sleep(.001)
        self.store.save('role',Role(id='new-role'))
        self.store.save('group',replace(self.g,role_id='new-role',memory_enabled=False,delay_min=0,delay_max=0))
        self.engine.bot.gate.set()
        await asyncio.gather(*list(self.engine.workers.values()))
        self.assertEqual(self.store.recent('100'),[])
        self.assertTrue(self.store.rows("SELECT * FROM sends WHERE status='成功'"))
