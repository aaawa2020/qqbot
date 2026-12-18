import asyncio
import json
import unittest
import httpx
from qqbot.model import ModelClient,ModelError
from qqbot.config import Provider
from qqbot.api_debug import api_call,safe_trace,TraceHistory,expanded_prompts,expanded_response


class ApiDebugTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.events=[];self.client=ModelClient(self.events.append)
        self.p=Provider(model='fake-model')

    async def asyncTearDown(self):await self.client.close()

    def mock(self,handler):self.client.client=httpx.AsyncClient(transport=httpx.MockTransport(handler))

    async def test_request_visible_before_return_and_actual_payload_unchanged(self):
        gate=asyncio.Event();received=[]
        async def handler(req):
            received.append(req)
            await gate.wait()
            return httpx.Response(200,json={'choices':[{'message':{'content':'真实返回'}}],'usage':{'total_tokens':12}})
        self.mock(handler)
        task=asyncio.create_task(self.client.complete(self.p,'secret-123',[{'role':'user','content':'hello secret-123'}]))
        await asyncio.sleep(0)
        self.assertEqual(len(self.events),1)
        self.assertEqual(self.events[0]['phase'],'start')
        self.assertNotIn('secret-123',json.dumps(self.events))
        self.assertIn('secret-123',received[0].content.decode())
        self.assertEqual(received[0].headers['Authorization'],'Bearer secret-123')
        gate.set();self.assertEqual(await task,'真实返回')
        self.assertEqual(self.events[-1]['status_code'],200)
        self.assertIn('usage',self.events[-1]['response_text'])
        self.assertGreaterEqual(self.events[-1]['elapsed_ms'],0)

    async def test_error_body_visible_but_key_is_hidden(self):
        self.mock(lambda req:httpx.Response(401,text='{"error":"bad secret-123"}'))
        with self.assertRaises(ModelError):await self.client.complete(self.p,'secret-123',[])
        self.assertEqual(self.events[-1]['status'],'HTTP 401')
        self.assertEqual(self.events[-1]['response_text'],'{"error":"bad ***"}')

    async def test_non_json_response_is_available_for_diagnosis(self):
        self.mock(lambda req:httpx.Response(200,text='<html>service unavailable</html>'))
        with self.assertRaises(ModelError):await self.client.complete(self.p,'secret-123',[])
        self.assertIn('<html>',self.events[-1]['response_text'])

    async def test_timeout_and_cancel_have_terminal_status(self):
        async def timeout(req):raise httpx.ReadTimeout('do not expose secret-123')
        self.mock(timeout)
        with self.assertRaises(ModelError):await self.client.complete(self.p,'secret-123',[])
        self.assertEqual(self.events[-1]['status'],'请求超时')
        self.assertNotIn('secret',json.dumps(self.events))
        async def wait(req):await asyncio.Event().wait()
        await self.client.close();self.mock(wait)
        task=asyncio.create_task(self.client.complete(self.p,'secret-123',[]))
        await asyncio.sleep(0);task.cancel()
        with self.assertRaises(asyncio.CancelledError):await task
        self.assertEqual(self.events[-1]['status'],'已取消')

    async def test_context_isolated_between_concurrent_groups(self):
        self.mock(lambda req:httpx.Response(200,json={'choices':[{'message':{'content':'ok'}}]}))
        async def run(kind,gid):
            with api_call(kind,gid):
                await asyncio.sleep(0)
                await self.client.complete(self.p,'secret-123',[])
        await asyncio.gather(run('群聊回复','100'),run('长期记忆整理','200'))
        self.assertEqual([(e['kind'],e['gid']) for e in self.events if e['phase']=='start'],[('群聊回复','100'),('长期记忆整理','200')])
        await self.client.test(self.p,'secret-123')
        self.assertEqual(self.events[-2]['kind'],'连接测试')

    async def test_memory_repair_is_two_distinct_requests_with_immutable_payloads(self):
        count=0
        async def handler(req):
            nonlocal count
            count+=1
            text='not-json' if count==1 else '{"profiles":[],"episodes":[],"memories":[]}'
            return httpx.Response(200,json={'choices':[{'message':{'content':text}}]})
        self.mock(handler)
        with api_call('长期记忆整理','100'):
            await self.client.complete_memory(self.p,'secret-123',[{'role':'system','content':'JSON'}])
        starts=[e for e in self.events if e['phase']=='start']
        self.assertEqual(len(starts),2)
        self.assertNotEqual(starts[0]['id'],starts[1]['id'])
        self.assertEqual(len(json.loads(starts[0]['request_text'])['messages']),1)
        self.assertEqual(len(json.loads(starts[1]['request_text'])['messages']),2)
        self.assertEqual([e['gid'] for e in starts],['100','100'])

    async def test_trace_consumer_failure_never_breaks_model_request(self):
        self.client.on_trace=lambda e:(_ for _ in ()).throw(RuntimeError('widget closed'))
        self.mock(lambda req:httpx.Response(200,json={'choices':[{'message':{'content':'ok'}}]}))
        self.assertEqual(await self.client.complete(self.p,'secret-123',[]),'ok')


class ApiDebugDataTests(unittest.TestCase):
    def test_redaction_precedes_truncation_and_handles_escaped_secret(self):
        event=safe_trace({'request_text':'x'*99990+'secret-123'+'y'*100,'response_text':'secret-123'},'secret-123')
        self.assertNotIn('secret-123',json.dumps(event))
        self.assertIn('已截断',event['request_text'])
        self.assertEqual(safe_trace({'response_text':'a"b\\c'},'a"b\\c')['response_text'],'***')

    def test_bounded_history_and_clear_ignore_late_responses(self):
        h=TraceHistory(max_count=2,max_chars=1000)
        for ident in ('1','2','3'):h.update({'id':ident,'phase':'start','request_text':'a'})
        self.assertEqual(list(h.entries),['2','3'])
        self.assertFalse(h.update({'id':'1','phase':'end'}))
        self.assertTrue(h.update({'id':'3','phase':'end','response_text':'b'}))
        h.clear();self.assertEqual(h.total,0)
        self.assertFalse(h.update({'id':'3','phase':'end'}))
        h=TraceHistory(max_chars=250)
        for ident in ('1','2','3'):h.update({'id':ident,'phase':'start','request_text':'a'*100})
        self.assertEqual(len(h.entries),1)

    def test_prompt_and_response_expansion_preserve_content(self):
        record={'request_text':json.dumps({'messages':[{'role':'system','content':'角色\n规则'},{'role':'user','content':'聊天'}]}),
                'response_text':json.dumps({'choices':[{'finish_reason':'stop','message':{'content':'最终回答','reasoning_content':'服务返回的思考'}}],'usage':{'total_tokens':20}})}
        self.assertIn('[1] system\n角色\n规则',expanded_prompts(record))
        self.assertIn('最终回答',expanded_response(record))
        self.assertIn('服务返回的思考',expanded_response(record))
        self.assertIn('20',expanded_response(record))
        self.assertIn('等待',expanded_response({'phase':'start'}))
