import asyncio
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from dataclasses import replace
from unittest.mock import patch
import httpx
from qqbot.config import Provider, Role, Group, Connection
from qqbot.store import Store
from qqbot.secrets import protect, unprotect
from qqbot.model import ModelClient, ModelError, split_reply
from qqbot.engine import Engine
from qqbot.onebot import normalize, DeliveryUnknown, ActionFailed, OneBot
from websockets.asyncio.server import serve


def event(mid="1", gid="100", text="你好", uid="20", ats=None):
    return {"gid": gid, "mid": mid, "uid": uid, "self_id": "99", "name": "成员", "text": text,
            "ts": time.time(), "bot": 0, "ats": ats or [], "quotes": []}


class FakeModel:
    def __init__(self):
        self.calls = []
        self.gate = None
        self.verdict = True
        self.reply = '{"messages":["你好呀","今天怎么样？"]}'

    async def complete(self, p, key, messages, max_tokens=None):
        self.calls.append((p, key, messages))
        if self.gate:
            await self.gate.wait()
        if "判断是否适合" in messages[0]["content"]:
            return json.dumps({"reply": self.verdict})
        if "长期记忆整理员" in messages[0]["content"]:
            return '{"memories":[]}'
        return self.reply


class FakeBot:
    ready = True
    self_id = "99"
    def __init__(self):
        self.sent = []
        self.fail = None
        self.gate = None

    async def send(self, gid, text):
        if self.gate:
            await self.gate.wait()
        if self.fail:
            raise self.fail
        self.sent.append((gid, text))
        return "b" + str(len(self.sent))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "test.db"
        self.store = Store(self.path)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_dpapi_roundtrip_and_no_plaintext_export(self):
        self.store.set_secret("provider:p", "secret-123")
        self.assertEqual(self.store.secret("provider:p"), "secret-123")
        self.assertNotIn("secret-123", json.dumps(self.store.export()))
        self.assertNotIn("secret-123", self.store.rows("SELECT value FROM secrets")[0]["value"])

    def test_memory_merge_conflict_tombstone_and_restart(self):
        ev = event()
        self.store.add_message(ev)
        batch = self.store.recent("100")
        item = {"uid": "20", "topic": "饮品偏好", "text": "喜欢喝咖啡", "sources": ["1"]}
        self.store.merge_memories("100", [item, item], batch)
        self.assertEqual(len(self.store.memories("100")), 1)
        self.store.merge_memories("100", [dict(item, text="讨厌喝咖啡，只喝热茶")], batch)
        self.assertEqual({m["status"] for m in self.store.memories("100")}, {"待检查"})
        for m in self.store.memories("100"):
            self.store.delete_memory(m["id"])
        self.store.merge_memories("100", [item], batch)
        self.assertEqual(self.store.memories("100"), [])
        self.store.close()
        self.store = Store(self.path)
        self.store.merge_memories("100", [item], batch)
        self.assertEqual(self.store.memories("100"), [])

    def test_edit_protects_manual_correction(self):
        self.store.add_message(event())
        batch = self.store.recent("100")
        item = {"uid": "20", "topic": "爱好", "text": "游泳", "sources": ["1"]}
        self.store.merge_memories("100", [item], batch)
        m = self.store.memories("100")[0]
        self.store.edit_memory(m["id"], "跑步")
        self.store.merge_memories("100", [item], batch)
        self.assertEqual([r["text"] for r in self.store.memories("100")], ["跑步"])

    def test_memory_sources_must_exist_and_group_isolated(self):
        self.store.add_message(event())
        self.store.merge_memories("100", [{"text": "invented", "sources": ["fake"]}], self.store.recent("100"))
        self.assertEqual(self.store.memories("100"), [])
        self.store.merge_memories("100", [{"text": "fact", "sources": ["1"]}], self.store.recent("100"))
        self.assertEqual(len(self.store.memories("100")), 1)
        self.assertEqual(self.store.memories("200"), [])

    def test_role_change_clears_recent_model_change_preserves(self):
        g = Group(id="100")
        self.store.save("group", g)
        self.store.add_message(event())
        self.store.save("group", replace(g, model="new"))
        self.assertEqual(len(self.store.recent("100")), 1)
        self.store.save("group", replace(g, role_id="new"))
        self.assertEqual(self.store.recent("100"), [])
        self.assertFalse(self.store.add_message(event()))

    def test_message_retention_and_dedupe(self):
        for i in range(120):
            self.store.add_message(event(str(i)), 100)
        self.assertEqual(len(self.store.recent("100", 500)), 100)
        self.assertFalse(self.store.add_message(event("0")))

    def test_crash_send_is_unknown_not_replayed(self):
        self.store.send_start("100", "round", 1, "hi")
        self.store.close()
        self.store = Store(self.path)
        self.assertIn("结果不明", self.store.rows("SELECT * FROM sends")[0]["status"])
        self.assertEqual(self.store.rows("SELECT gid FROM blocked"), [{"gid": "100"}])
        self.store.unblock_group("100")
        self.store.close()
        self.store = Store(self.path)
        self.assertEqual(self.store.rows("SELECT gid FROM blocked"), [])


class ParsingTests(unittest.TestCase):
    def test_sentence_mode_splits_json_single_item_and_plain_paragraph(self):
        paragraph = '今天过得怎么样？我刚忙完。终于可以休息啦！'
        expected = ['今天过得怎么样？', '我刚忙完。', '终于可以休息啦！']
        self.assertEqual(split_reply(paragraph), expected)
        self.assertEqual(split_reply(json.dumps({'messages': [paragraph]})), expected)

    def test_sentence_mode_never_recombines_existing_bubbles(self):
        raw = json.dumps({'messages': ['一', '二', '三', '四']})
        self.assertEqual(split_reply(raw, max_parts=2), ['一', '二', '三', '四'])

    def test_paragraph_mode_preserves_previous_count_behavior(self):
        raw = json.dumps({'messages': ['第一句。第二句。', '三', '四']})
        self.assertEqual(split_reply(raw, max_parts=2, sentence_split=False), ['第一句。第二句。', '三\n四'])

    def test_sentence_mode_keeps_urls_code_decimals_and_abbreviations(self):
        code = '```python\nprint("Hi!")\nvalue = 3.14\n```'
        raw = '打开 https://example.com/v1?q=3.14 。\n' + code + '\n然后试试。'
        self.assertEqual(split_reply(raw), ['打开 https://example.com/v1?q=3.14 。', code, '然后试试。'])
        self.assertEqual(split_reply('Dr. Smith uses 3.14. Next step!'), ['Dr. Smith uses 3.14.', 'Next step!'])

    def test_reply_envelope_recovery_does_not_send_json_syntax(self):
        raw = '下面是回复：```json\n{"messages":["好呀。明天见！"]}\n```'
        self.assertEqual(split_reply(raw), ['好呀。', '明天见！'])
        self.assertEqual(split_reply('{"messages":"好呀。再聊。"}'), ['好呀。', '再聊。'])

    def test_long_chat_clause_splits_without_dropping_content(self):
        text = '甲' * 35 + '，' + '乙' * 35 + '，' + '丙' * 35
        parts = split_reply(text)
        self.assertEqual(len(parts), 3)
        self.assertEqual(''.join(parts), text)

    def test_split_json_and_fallback_no_loss(self):
        self.assertEqual(split_reply('```json\n{"messages":["a","b"]}\n```'), ["a", "b"])
        self.assertEqual(split_reply("普通文本"), ["普通文本"])
        text = "甲" * 50 + "。" + "乙" * 70
        parts = split_reply(json.dumps({"messages": [text]}), 3, 30)
        self.assertEqual("".join(parts), text)
        self.assertTrue(all(len(p) <= 30 for p in parts))

    def test_thoughts_and_empty_parts_filtered(self):
        self.assertEqual(split_reply('<think>private</think>{"messages":["", "你好"]}'), ["你好"])
        self.assertEqual(split_reply('<think>unfinished'), [])

    def test_normalize_array_and_cq(self):
        raw = {"post_type": "message", "message_type": "group", "group_id": 100, "user_id": 20,
               "self_id": 99, "message_id": 1, "time": int(time.time()), "message": "[CQ:at,qq=99]你好[CQ:reply,id=7]"}
        ev = normalize(raw)
        self.assertEqual(ev["ats"], ["99"])
        self.assertEqual(ev["quotes"], ["7"])
        self.assertEqual(ev["text"], "你好")
        raw["message"] = [{"type": "text", "data": {"text": "[CQ:at,qq=123]"}}]
        self.assertEqual(normalize(raw)["ats"], [])

    def test_connection_local_only(self):
        for url in ("ws://example.com:3001", "http://localhost", "ws://localhost:3?token=secret"):
            with self.assertRaises(ValueError):
                Connection(url).validate()
        Connection().validate()


class EngineTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "test.db")
        self.p = Provider(id="p", model="model-a")
        self.store.save("provider", self.p)
        self.store.set_secret("provider:p", "key")
        self.g = Group(id="100", name="测试群", enabled=True, provider_id="p", delay_min=0, delay_max=0, memory_enabled=False)
        self.store.save("group", self.g)
        self.model, self.bot = FakeModel(), FakeBot()
        self.engine = Engine(self.store, self.model, self.bot)
        self.engine.start()

    async def asyncTearDown(self):
        tasks = list(self.engine.workers.values()) + list(self.engine.aggregators.values()) + list(self.engine.memory_tasks.values())
        self.engine.stop()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.store.close()
        self.tmp.cleanup()

    async def drain(self):
        await asyncio.sleep(0)
        tasks = list(self.engine.workers.values()) + list(self.engine.aggregators.values())
        if tasks:
            await asyncio.gather(*tasks)
        tasks = list(self.engine.workers.values())
        if tasks:
            await asyncio.gather(*tasks)

    async def test_disabled_unlisted_and_self_ignored(self):
        self.engine.event(event(gid="200"))
        self.engine.event(event(uid="99"))
        self.assertEqual(self.store.recent("100"), [])
        self.assertEqual(self.store.recent("200"), [])

    async def test_explicit_and_deduped_ordered_send(self):
        ev = event(ats=["99"])
        self.engine.event(ev)
        self.engine.event(ev)
        await self.drain()
        self.assertEqual(self.bot.sent, [("100", "你好呀"), ("100", "今天怎么样？")])
        self.assertEqual(len(self.model.calls), 1)
        self.assertTrue(all(r["status"] == "成功" for r in self.store.rows("SELECT * FROM sends")))

    async def test_each_consecutive_round_splits_with_existing_history_and_legacy_config(self):
        # Simulate an existing cloud database created before sentence_split.
        with self.store.lock, self.store.db:
            raw = json.loads(self.store.rows("SELECT data FROM config WHERE kind='group' AND id='100'")[0]['data'])
            raw.pop('sentence_split', None)
            self.store.db.execute("UPDATE config SET data=? WHERE kind='group' AND id='100'", (json.dumps(raw),))
        replies = [
            ('{"messages":["第一句。第二句！第三句？"]}', ['第一句。', '第二句！', '第三句？']),
            ('这是第二轮。它也有两句话。', ['这是第二轮。', '它也有两句话。']),
            ('{"messages":["第三轮第一句。","第三轮第二句。","第三轮第三句。"]}', ['第三轮第一句。', '第三轮第二句。', '第三轮第三句。']),
        ]
        for i, (reply, expected) in enumerate(replies):
            self.model.reply = reply
            previous = len(self.bot.sent)
            self.engine.event(event(str(i), ats=['99']))
            await self.drain()
            self.assertEqual([text for _, text in self.bot.sent[previous:]], expected)
            self.assertIn('messages', self.model.calls[-1][2][0]['content'])
        self.assertTrue(any(r['bot'] for r in self.store.recent('100')))

    async def test_all_explicit_rules(self):
        g = replace(self.g, keyword_enabled=True, keywords=["帮助"], member_enabled=True, members=["30"])
        self.assertEqual(self.engine.explicit(g, event(text="需要帮助")), "关键词")
        self.assertEqual(self.engine.explicit(g, event(uid="30")), "指定成员")
        sid = self.store.send_start("100", "r", 1, "hi")
        self.store.send_end(sid, "成功", "q")
        ev = event()
        ev["quotes"] = ["q"]
        self.assertEqual(self.engine.explicit(g, ev), "引用机器人")
        self.assertEqual(self.engine.explicit(replace(g, quote=False), ev), "")

    async def test_auto_off_records_without_calling(self):
        self.engine.event(event())
        await self.drain()
        self.assertEqual(self.model.calls, [])
        self.assertEqual(len(self.store.recent("100")), 1)

    async def test_auto_judgement_cooldown_and_explicit_bypass(self):
        self.store.save("group", replace(self.g, automatic=True, aggregate_seconds=0.1))
        self.engine.event(event())
        await self.drain()
        self.assertEqual(len(self.bot.sent), 2)
        self.engine.event(event("2"))
        await self.drain()
        self.assertEqual(len(self.bot.sent), 2)
        self.engine.event(event("3", ats=["99"]))
        await self.drain()
        self.assertEqual(len(self.bot.sent), 4)

    async def test_auto_false_stays_quiet(self):
        self.store.save("group", replace(self.g, automatic=True, aggregate_seconds=0.1))
        self.model.verdict = False
        self.engine.event(event())
        await self.drain()
        self.assertEqual(self.bot.sent, [])

    async def test_queue_busy_and_snapshot(self):
        self.store.save("group", replace(self.g, queue_limit=1))
        self.model.gate = asyncio.Event()
        self.engine.event(event("1", ats=["99"]))
        await asyncio.sleep(0)
        self.engine.event(event("2", ats=["99"]))
        self.engine.event(event("3", ats=["99"]))
        self.assertEqual(len(self.engine.queues["100"]), 1)
        self.assertTrue(self.store.rows("SELECT * FROM logs WHERE level='繁忙'"))
        self.store.save("provider", replace(self.p, model="model-b"))
        self.model.gate.set()
        await self.drain()
        self.assertEqual({call[0].model for call in self.model.calls}, {"model-a"})
        self.engine.event(event("4", ats=["99"]))
        await self.drain()
        self.assertEqual(self.model.calls[-1][0].model, "model-b")

    async def test_group_isolation_and_different_models(self):
        self.store.save("role", Role(id="r2", name="老师", prompt="你是一位老师"))
        self.store.save("group", replace(self.g, id="200", model="model-b", role_id="r2"))
        self.engine.event(event("1", ats=["99"]))
        self.engine.event(event("2", gid="200", ats=["99"], text="另一个群"))
        await self.drain()
        calls = {c[0].model: c[2] for c in self.model.calls}
        self.assertNotIn("另一个群", json.dumps(calls["model-a"], ensure_ascii=False))
        self.assertIn("老师", calls["model-b"][0]["content"])

    async def test_emergency_during_generation_no_late_send(self):
        self.model.gate = asyncio.Event()
        self.engine.event(event(ats=["99"]))
        await asyncio.sleep(0)
        tasks = list(self.engine.workers.values())
        self.engine.stop("紧急停止")
        self.model.gate.set()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.assertEqual(self.bot.sent, [])
        self.engine.start()
        self.engine.event(event("2", ats=["99"]))
        await self.drain()
        self.assertEqual(len(self.bot.sent), 2)

    async def test_emergency_during_interval_stops_remaining_parts(self):
        self.store.save("group", replace(self.g, delay_min=1, delay_max=1))
        self.engine.event(event(ats=["99"]))
        await asyncio.sleep(0.02)
        tasks = list(self.engine.workers.values())
        self.engine.stop("紧急停止")
        await asyncio.gather(*tasks, return_exceptions=True)
        self.assertEqual(len(self.bot.sent), 1)

    async def test_unknown_send_blocks_no_retry_then_manual_resume(self):
        self.bot.fail = DeliveryUnknown("timeout")
        self.engine.event(event(ats=["99"]))
        await self.drain()
        self.assertIn("100", self.engine.blocked)
        self.assertEqual(len(self.store.rows("SELECT * FROM sends")), 1)
        self.bot.fail = None
        self.engine.event(event("2", ats=["99"]))
        await self.drain()
        self.assertEqual(self.bot.sent, [])
        self.engine.resume_group("100")
        self.engine.event(event("3", ats=["99"]))
        await self.drain()
        self.assertEqual(len(self.bot.sent), 2)

    async def test_disconnect_drops_pending_answer(self):
        self.model.gate = asyncio.Event()
        self.engine.event(event(ats=["99"]))
        await asyncio.sleep(0)
        tasks = list(self.engine.workers.values())
        self.engine.disconnected()
        self.model.gate.set()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.assertEqual(self.bot.sent, [])
        self.assertTrue(self.engine.active)

    async def test_group_cancel_does_not_stop_other_groups(self):
        self.model.gate = asyncio.Event()
        self.store.save("group", replace(self.g, id="200"))
        self.engine.event(event("1", ats=["99"]))
        self.engine.event(event("2", gid="200", ats=["99"]))
        await asyncio.sleep(0)
        await self.engine.cancel_group("100")
        self.model.gate.set()
        await self.drain()
        self.assertEqual([gid for gid, _ in self.bot.sent], ["200", "200"])

    async def test_memory_extraction_threshold_and_persistence(self):
        g = replace(self.g, memory_enabled=True, memory_every=10, memory_mode='按条数')
        self.store.save("group", g)
        for i in range(10):
            self.engine.event(event(str(i), text="我喜欢咖啡"))
        task = self.engine.memory_tasks["100"]
        await task
        self.assertEqual(len(self.model.calls), 1)
        self.assertEqual(self.store.memory_batch("100", 10), [])

    async def test_auto_queue_aggregation_keeps_latest_snapshot(self):
        self.model.gate = asyncio.Event()
        self.engine.event(event("1", ats=["99"]))
        await asyncio.sleep(0)
        self.store.add_message(event("2", text="第二条"))
        self.engine.enqueue(self.g, event("2"), "自动理解")
        self.store.add_message(event("3", text="第三条"))
        self.engine.enqueue(self.g, event("3"), "自动理解")
        self.assertEqual(len(self.engine.queues["100"]), 1)
        self.assertEqual(self.engine.queues["100"][0].event["mid"], "3")
        self.model.gate.set()
        await self.drain()


class AdapterTests(unittest.IsolatedAsyncioTestCase):
    async def test_model_start_and_close_do_not_initialize_network_client(self):
        with patch("qqbot.model.httpx.AsyncClient", side_effect=RuntimeError("should be lazy")):
            client = ModelClient()
            self.assertIsNone(client._client)
            await client.close()

    async def test_http_protocol_errors_and_models(self):
        client = ModelClient()
        seen = []
        async def handler(req):
            seen.append(req)
            if req.url.path.endswith("/models"):
                return httpx.Response(200, json={"data": [{"id": "x"}]})
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok", "reasoning_content": "private"}}]})
        await client.client.aclose()
        client.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        p = Provider(model="x", base_url="https://example.test/v1")
        self.assertEqual(await client.models(replace(p, model=""), "secret"), ["x"])
        self.assertEqual(await client.complete(p, "secret", [{"role": "user", "content": "hi"}]), "ok")
        self.assertEqual(seen[-1].url.path, "/v1/chat/completions")
        self.assertEqual(seen[-1].headers["Authorization"], "Bearer secret")
        await client.client.aclose()
        client.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(401, text="secret-leak")))
        with self.assertRaises(ModelError) as ctx:
            await client.complete(p, "secret", [])
        self.assertNotIn("secret", str(ctx.exception))
        await client.close()

    async def test_real_websocket_actions_and_events(self):
        received, actions, connected = [], [], asyncio.Event()
        async def server(ws):
            self.assertEqual(ws.request.headers["Authorization"], "Bearer token")
            async for raw in ws:
                req = json.loads(raw)
                actions.append(req)
                action = req["action"]
                data = {"user_id": 99} if action == "get_login_info" else ([{"group_id": 100, "group_name": "测试"}] if action == "get_group_list" else {"message_id": 88})
                await ws.send(json.dumps({"status": "ok", "retcode": 0, "data": data, "echo": req["echo"]}))
                if action == "get_group_list":
                    for stamp in (int(time.time()) - 120, int(time.time())):
                        await ws.send(json.dumps({"post_type": "message", "message_type": "group", "group_id": 100,
                            "user_id": 20, "self_id": 99, "message_id": stamp, "time": stamp,
                            "message": [{"type": "text", "data": {"text": "hello"}}]}))
        bot = OneBot(received.append, lambda ok, _: connected.set() if ok else None)
        async with serve(server, "127.0.0.1", 0) as srv:
            port = srv.sockets[0].getsockname()[1]
            task = asyncio.create_task(bot.run(Connection(f"ws://127.0.0.1:{port}"), "token"))
            try:
                await asyncio.wait_for(connected.wait(), 3)
                self.assertEqual((await bot.groups())[0]["group_id"], 100)
                self.assertEqual(await bot.send("100", "[CQ:at,qq=123]"), "88")
                await asyncio.sleep(0.02)
                self.assertEqual(len(received), 1)
                self.assertIsInstance(actions[-1]["params"]["message"], list)
                self.assertEqual(actions[-1]["params"]["message"][0]["type"], "text")
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)


if __name__ == "__main__":
    unittest.main()
