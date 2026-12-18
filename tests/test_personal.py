import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from qqbot.store import Store
from qqbot.config import Group,Provider
from qqbot.engine import Engine
from qqbot.model import memory_result
from test_core import FakeBot,event


def output(profiles=None,episodes=None,memories=None):
    return {'profiles':profiles or [],'episodes':episodes or [],'memories':memories or []}


def profile(uid='20',dimension='我的印象',text='我目前觉得他爱开玩笑，相处轻松',sources=None):
    return {'uid':uid,'dimension':dimension,'text':text,'sources':sources or ['m1']}


class PersonalStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'test.db'
        self.store=Store(self.path)
        self.m1=dict(event('m1',text='我喜欢跟你开玩笑'),name='甲')
        self.m2=dict(event('m2',uid='30',text='我更喜欢认真讨论'),name='乙')
        for m,mid in ((self.m1,'b1'),(self.m2,'b2')):
            self.store.add_message(m)
            self.store.add_message(dict(event(mid,uid='99',text='我记住啦，下次继续聊'),bot=1),
                target_uid=m['uid'],role_name='角色甲',reply_to=m,role_id='r')
        self.batch=self.store.memory_batch('100',50,force=True)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def apply(self,profiles=None,episodes=None,role='r'):
        return self.store.apply_personal_memory('100',role,output(profiles,episodes),self.batch)

    def test_profiles_are_qq_bound_and_subjective_dimensions_are_labelled(self):
        self.apply([profile(),profile(dimension='我和他的关系',text='我们像能互相接梗的熟人')])
        rows=self.store.profiles('100','r','20')
        self.assertEqual(len(rows),2)
        self.assertTrue(all(r['uid']=='20' and r['name']=='甲' for r in rows))
        self.assertTrue(any(r['text'].startswith('我的主观印象：') for r in rows))
        self.assertTrue(any(r['text'].startswith('我的关系感受：') for r in rows))
        self.assertEqual(self.store.profiles('100','r','30'),[])

    def test_evolving_impression_updates_one_slot_instead_of_append_or_conflict(self):
        self.apply([profile()])
        old=self.store.profiles('100','r','20')[0]
        self.store.add_message(event('m3',text='这次我想认真说'))
        self.batch=self.store.memory_batch('100',1)
        self.apply([profile(text='他通常爱打趣，但认真说话时我会收起玩笑',sources=['m3'])])
        rows=self.store.profiles('100','r','20')
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['id'],old['id'])
        self.assertEqual(rows[0]['status'],'正常')
        self.assertIn('认真说话',rows[0]['text'])
        self.assertEqual(set(json.loads(rows[0]['sources'])),{'m1','m3'})

    def test_all_profile_dimensions_are_role_specific_by_default(self):
        self.apply([profile(dimension='事实与偏好',text='喜欢开玩笑'),profile(dimension='我和他的关系')])
        other=self.store.profiles('100','different-role','20')
        self.assertEqual(other,[])

    def test_other_person_or_bot_assertion_cannot_supply_member_fact(self):
        for p in (profile(uid='30'),profile(sources=['b1']),
                  profile(dimension='事实与偏好',sources=['b1']),profile(uid='99')):
            stats=self.apply([p])
            self.assertEqual(stats['skipped'],1)
        self.assertEqual(self.store.profiles('100','r'),[])
        self.assertEqual(self.store.memory_status('100')['pending'],0)
        self.assertTrue(self.store.rows('SELECT * FROM memory_cursor'))

    def test_episodes_store_verbatim_quotes_and_correct_reply(self):
        self.apply(episodes=[{'uid':'20','member_mid':'m1','bot_mids':['b1'],
            'meaning':'第一次互相接梗，后续可以轻松回应','member_text':'模型伪造的引文'}])
        row=self.store.episodes('100','r','20')[0]
        self.assertEqual(row['member_text'],self.m1['text'])
        self.assertEqual(json.loads(row['bot_messages'])[0]['text'],'我记住啦，下次继续聊')
        self.assertEqual(row['uid'],'20')

    def test_mismatched_episode_is_skipped_without_blocking_valid_profiles(self):
        stats=self.apply([profile()],episodes=[{'uid':'20','member_mid':'m1','bot_mids':['b2'],'meaning':'错误配对'}])
        self.assertEqual(stats['skipped'],1)
        self.assertEqual(len(self.store.profiles('100','r')),1)
        self.assertEqual(self.store.episodes('100','r'),[])
        self.assertEqual(self.store.memory_status('100')['pending'],0)
        self.assertTrue(self.store.rows('SELECT * FROM memory_cursor'))

    def test_old_unlinked_reply_is_not_guessed_into_a_quote_pair(self):
        with self.store.db:
            self.store.db.execute("DELETE FROM memory_reply_links WHERE mid='b1'")
        self.batch=self.store.memory_batch('100',50,force=True)
        self.apply([profile()],episodes=[{'uid':'20','member_mid':'m1','bot_mids':['b1'],'meaning':'旧配对不确定'}])
        self.assertTrue(self.store.profiles('100','r','20'))
        self.assertEqual(self.store.episodes('100','r'),[])

    def test_reply_snapshot_preserves_who_said_what_after_original_row_pruned(self):
        self.store.merge_memories('100',[],self.batch)
        self.store.add_message(event('late-bot',uid='99',text='我答应陪你继续聊')|{'bot':1},
            limit=1,target_uid='20',role_name='角色甲',reply_to=self.m1,role_id='r')
        self.batch=self.store.memory_batch('100',50,force=True)
        self.apply([profile()],episodes=[{'uid':'20','member_mid':'m1','bot_mids':['late-bot'],'meaning':'我们的约定'}])
        self.assertEqual(self.store.episodes('100','r','20')[0]['member_text'],self.m1['text'])

    def test_manual_correction_is_locked_until_explicitly_unlocked(self):
        self.apply([profile()])
        row=self.store.profiles('100','r','20')[0]
        self.store.edit_personal('profile',row['id'],'我更愿意认真听他说')
        self.store.add_message(event('m3'))
        self.batch=self.store.memory_batch('100',1)
        self.apply([profile(text='新判断',sources=['m3'])])
        self.assertEqual(self.store.profiles('100','r','20')[0]['text'],'我更愿意认真听他说')
        self.store.unlock_profile(row['id'])
        self.apply([profile(text='在更正基础上新的认识',sources=['m3'])])
        self.assertIn('新的认识',self.store.profiles('100','r','20')[0]['text'])

    def test_deleted_sources_do_not_recreate_profile_but_new_evidence_can(self):
        self.apply([profile()])
        row=self.store.profiles('100','r','20')[0]
        self.store.delete_personal('profile',row['id'])
        self.apply([profile()])
        self.assertEqual(self.store.profiles('100','r','20'),[])
        self.store.add_message(event('m3'))
        self.batch=self.store.memory_batch('100',1)
        self.apply([profile(text='根据新互动形成的印象',sources=['m3'])])
        self.assertEqual(len(self.store.profiles('100','r','20')),1)

    def test_clear_long_memory_clears_profiles_episodes_and_prevents_old_rebuild(self):
        self.apply([profile()],episodes=[{'uid':'20','member_mid':'m1','bot_mids':['b1'],'meaning':'重要互动'}])
        self.store.clear_memory('100')
        self.store.queue_personal_review('100')
        self.assertEqual(self.store.profiles('100','r'),[])
        self.assertEqual(self.store.episodes('100','r'),[])
        self.assertEqual(self.store.memory_status('100')['pending'],0)

    def test_upgrade_requeues_available_processed_evidence_once_without_reset_cursor(self):
        self.store.merge_memories('100',[],self.batch)
        cursor=self.store.rows('SELECT seq FROM memory_cursor')[0]['seq']
        with self.store.db:
            self.store.db.execute("DELETE FROM memory_schema WHERE key='member_profiles_v1'")
            self.store.db.execute("INSERT INTO excluded VALUES('100','m1')")
        self.store.close()
        self.store=Store(self.path)
        self.assertEqual(self.store.memory_status('100')['pending'],3)
        self.assertEqual(self.store.rows('SELECT seq FROM memory_cursor')[0]['seq'],cursor)
        batch=self.store.memory_batch('100',50,force=True)
        self.store.merge_memories('100',[],batch)
        self.store.close()
        self.store=Store(self.path)
        self.assertEqual(self.store.memory_status('100')['pending'],0)

    def test_portrait_json_only_is_valid_but_malformed_arrays_are_rejected(self):
        raw='整理结果：'+json.dumps({'profiles':[profile()]},ensure_ascii=False)
        self.assertEqual(memory_result(raw)['profiles'][0]['uid'],'20')
        for raw in ('{"profiles":"bad"}','{"profiles":[],"episodes":"bad"}','{}'):
            with self.assertRaises(ValueError):
                memory_result(raw)


class PortraitModel:
    def __init__(self):
        self.reply_requests=[]
        self.judgements=[]

    async def complete(self,provider,key,messages,max_tokens=None):
        if '长期记忆整理员' not in messages[0]['content']:
            self.reply_requests.append(messages)
            return '{"messages":["我懂啦，会认真记住我们说过的话"]}'
        data=json.loads(messages[1]['content'])
        self.judgements.append(data)
        human=next((r for r in data['待判断消息'] if not r['bot']),None)
        if not human:
            return json.dumps(output())
        uid,mid=human['uid'],human['mid']
        bots=[r['mid'] for r in data['待判断消息'] if r['bot'] and r['reply_mid']==mid]
        return json.dumps(output([profile(uid=uid,sources=[mid])],
            [{'uid':uid,'member_mid':mid,'bot_mids':bots,'meaning':'我开始了解他的说话方式'}]),ensure_ascii=False)


class PersonalEngineTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.tmp.name)/'test.db')
        self.store.save('provider',Provider(id='p',model='test'))
        self.store.set_secret('provider:p','key')
        self.g=Group(id='100',name='群',enabled=True,provider_id='p',delay_min=0,delay_max=0)
        self.store.save('group',self.g)
        self.model,self.bot=PortraitModel(),FakeBot()
        self.engine=Engine(self.store,self.model,self.bot)
        self.wait=patch('qqbot.engine.MEMORY_WAIT',0)
        self.wait.start()
        self.engine.start()

    async def asyncTearDown(self):
        tasks=list(self.engine.workers.values())+list(self.engine.memory_tasks.values())+list(self.engine.aggregators.values())
        self.engine.stop()
        await asyncio.gather(*tasks,return_exceptions=True)
        self.wait.stop()
        self.store.close()
        self.tmp.cleanup()

    async def finish(self):
        for _ in range(20):
            await asyncio.sleep(0)
            tasks=list(self.engine.workers.values())+list(self.engine.memory_tasks.values())
            if not tasks:return
            await asyncio.gather(*tasks)
        self.fail('Tasks did not finish')

    async def test_reply_receives_person_profile_and_who_said_what_episode(self):
        self.engine.event(event('m1',text='我很喜欢跟你开玩笑',ats=['99']))
        await self.finish()
        self.assertEqual(len(self.store.profiles('100','default','20')),1)
        episode=self.store.episodes('100','default','20')[0]
        self.assertEqual(episode['member_text'],'我很喜欢跟你开玩笑')
        self.assertTrue(json.loads(episode['bot_messages']))
        self.engine.event(event('m2',text='还记得我吗',ats=['99']))
        await self.finish()
        prompt=self.model.reply_requests[-1][1]['content']
        self.assertIn('当前聊天对象的专属档案',prompt)
        self.assertIn('我很喜欢跟你开玩笑',prompt)
        self.assertIn('我当时的回复',prompt)
        self.assertIn('已有成员档案',self.model.judgements[-1])

    async def test_current_member_profile_wins_over_shared_summary_flood_and_other_member(self):
        ev=event('m1')
        self.store.add_message(ev)
        batch=self.store.memory_batch('100',1)
        self.store.apply_personal_memory('100','default',output([profile(text='甲的专属印象')]),batch)
        other=event('m30',uid='30')
        self.store.add_message(other)
        other_batch=self.store.memory_batch('100',1)
        self.store.apply_personal_memory('100','default',output([profile(uid='30',text='乙的专属印象',sources=['m30'])]),other_batch)
        for i in range(30):
            self.store.merge_memories('100',[{'uid':'','topic':str(i),'text':'笼统剧情'+str(i),'sources':['m1']}],batch)
        job=self.engine.snapshot(self.g,ev,'@机器人')
        data=json.loads(self.engine.memory_context(job))
        self.assertEqual(data[0]['category'],'当前聊天对象的专属档案')
        text=json.dumps(data,ensure_ascii=False)
        self.assertIn('甲的专属印象',text)
        self.assertNotIn('乙的专属印象',text)
        self.assertLessEqual(text.count('笼统剧情'),2)

    async def test_rebuild_processes_old_retained_words_without_deleting_legacy(self):
        ev=event('m1',text='旧聊天里我说过我喜欢打趣')
        self.store.add_message(ev)
        batch=self.store.memory_batch('100',1)
        self.store.merge_memories('100',[{'uid':'','topic':'旧剧情','text':'旧汇总仍保留','sources':['m1']}],batch)
        await self.engine.rebuild_personal('100')
        self.assertTrue(self.store.profiles('100','default','20'))
        self.assertEqual(self.store.memories('100')[0]['text'],'旧汇总仍保留')

    async def test_cancelled_late_model_result_cannot_write_member_profile(self):
        entered,release=asyncio.Event(),asyncio.Event()
        original=self.model.complete
        async def delayed(*args,**kwargs):
            entered.set()
            try:
                await release.wait()
            except asyncio.CancelledError:
                await release.wait()
            return await original(*args,**kwargs)
        self.model.complete=delayed
        self.engine.event(event('m1'))
        await asyncio.wait_for(entered.wait(),2)
        cancellation=asyncio.create_task(self.engine.cancel_group('100'))
        await asyncio.sleep(0)
        release.set()
        await cancellation
        self.assertEqual(self.store.profiles('100','default'),[])
