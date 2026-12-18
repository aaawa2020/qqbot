import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
import time
import threading
import asyncio
from unittest.mock import patch
import unittest
from pathlib import Path
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from qqbot.config import Group, Provider, Role
from qqbot.store import Store
from qqbot.gui import Window


class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "gui.db")
        self.store.save("provider", Provider(id="p", name="测试服务", model="test-model"))
        self.window = Window(self.store, Path(self.tmp.name))
        self.window.show()
        self.wait_until(lambda: self.window.runtime.booted.is_set())

    def wait_until(self, predicate, timeout=5):
        deadline = time.monotonic() + timeout
        while not predicate() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.app.processEvents()
        self.assertTrue(predicate())

    def tearDown(self):
        self.window.quit_app()
        self.window.deleteLater()
        self.app.processEvents()
        self.tmp.cleanup()

    def test_seven_tabs_and_edit_group_roundtrip(self):
        self.assertEqual(self.window.tabs.count(), 7)
        editor = self.window.editors["group"]
        editor.show_form(Group(id="100", name="测试群", provider_id="p"))
        editor.form.controls["enabled"].setChecked(True)
        editor.form.controls["automatic"].setChecked(True)
        editor.form.controls["keywords"].setPlainText("小伴\n帮忙")
        editor.save()
        g = self.store.get("group", "100")
        self.assertTrue(g.enabled)
        self.assertTrue(g.automatic)
        self.assertEqual(g.keywords, ["小伴", "帮忙"])

    def test_role_editor_and_trial_choices(self):
        editor = self.window.editors["role"]
        editor.show_form(Role(id="teacher", name="老师", prompt="耐心解释问题"))
        editor.form.controls["nickname"].setText("林老师")
        editor.save()
        self.assertEqual(self.store.get("role", "teacher").nickname, "林老师")
        self.assertEqual(editor.trial_provider.currentData(), "p")

    def test_memory_page_can_query_without_network(self):
        page = self.window.tabs.widget(4)
        page.gid.setText("100")
        page.refresh()
        self.assertEqual(page.table.rowCount(), 0)
        self.assertEqual(page.recent.toPlainText(), "")

    def test_memory_progress_and_new_ai_results_appear_without_reopening_page(self):
        page = self.window.tabs.widget(4)
        page.gid.setText('100')
        self.window.tabs.setCurrentIndex(4)
        page.refresh()
        self.store.add_message({'gid':'100','mid':'m1','uid':'20','name':'成员',
                                'text':'喜欢咖啡','ts':time.time(),'bot':0})
        self.window.refresh_logs()
        self.assertIn('待判断 1 条', page.progress.text())
        batch = self.store.memory_batch('100', 1)
        self.store.merge_memories('100', [{'uid':'20','topic':'偏好','text':'喜欢咖啡','sources':['m1']}], batch)
        self.store.memory_status('100', '判断完成', '长期记忆判断完成：新增 1 条')
        self.window.refresh_logs()
        self.assertEqual(page.table.rowCount(), 1)
        self.assertIn('新增 1 条', page.progress.text())

    def test_memory_mode_defaults_to_ai_and_can_save_count_mode(self):
        editor = self.window.editors['group']
        editor.show_form(Group(id='100', name='测试群', provider_id='p'))
        mode = editor.form.controls['memory_mode']
        self.assertEqual(mode.currentData(), '智能判断')
        mode.setCurrentIndex(mode.findData('按条数'))
        editor.save()
        self.wait_until(lambda: self.store.get('group', '100') is not None)
        self.assertEqual(self.store.get('group', '100').memory_mode, '按条数')

    def test_provider_reasoning_options_save_without_changing_model(self):
        editor=self.window.editors['provider']
        editor.show_form(self.store.get('provider','p'))
        for key,value in (('reasoning_api','DeepSeek'),('reasoning_effort','高'),
                          ('memory_reasoning_effort','低'),('structured_output','JSON 对象'),('token_parameter','max_tokens')):
            combo=editor.form.controls[key]
            combo.setCurrentIndex(combo.findData(value))
        editor.form.controls['memory_tokens'].setValue(16384)
        editor.save()
        p=self.store.get('provider','p')
        self.assertEqual((p.reasoning_api,p.reasoning_effort,p.memory_reasoning_effort),('DeepSeek','高','低'))
        self.assertEqual(p.memory_tokens,16384)
        self.assertEqual(p.model,'test-model')

    def test_old_unassigned_profile_is_visible_and_can_be_explicitly_assigned(self):
        from qqbot.personal import UNASSIGNED
        self.store.save('group',Group(id='100',name='群',provider_id='p'))
        self.store.add_message({'gid':'100','mid':'m','uid':'20','name':'甲','text':'角色喜欢鱼','ts':time.time(),'bot':0})
        self.store.apply_personal_memory('100','default',{'profiles':[{'uid':'20','dimension':'事实与偏好',
            'text':'角色喜欢鱼','sources':['m']}],'episodes':[],'memories':[]},self.store.memory_batch('100',1))
        with self.store.lock,self.store.db:
            self.store.db.execute('UPDATE member_profiles SET role_id=?,status=?',(UNASSIGNED,'待归属'))
        page=self.window.tabs.widget(4)
        page.gid.setText('100');page.refresh()
        self.assertEqual(page.profile_table.rowCount(),0)
        self.assertEqual(page.unassigned_table.rowCount(),1)
        page.tabs.setCurrentIndex(3);page.unassigned_table.selectRow(0)
        page.assign_role()
        self.assertEqual(page.unassigned_table.rowCount(),0)
        self.assertEqual(page.profile_table.rowCount(),1)
        self.assertEqual(self.store.profiles('100','other-role'),[])

    def test_personal_memory_page_shows_member_profile_and_verbatim_dialogue(self):
        self.store.save('group',Group(id='100',name='群',provider_id='p'))
        person={'gid':'100','mid':'m','uid':'20','name':'小林','text':'我喜欢和你打趣','ts':time.time(),'bot':0}
        self.store.add_message(person)
        self.store.add_message(dict(person,mid='b',uid='99',name='小伴',text='我也喜欢接你的梗',bot=1),
            target_uid='20',role_name='友好群友',reply_to=person)
        self.store.apply_personal_memory('100','default',{'profiles':[{'uid':'20','dimension':'我的印象',
            'text':'我觉得他爱开玩笑，跟他相处轻松','sources':['m']}],
            'episodes':[{'uid':'20','member_mid':'m','bot_mids':['b'],'meaning':'我们开始有了互相接梗的默契'}],
            'memories':[]},self.store.memory_batch('100',50,force=True))
        page=self.window.tabs.widget(4)
        page.gid.setText('100')
        page.uid.setText('20')
        page.refresh()
        self.assertEqual(page.tabs.tabText(0),'成员档案')
        self.assertEqual(page.profile_table.rowCount(),1)
        self.assertEqual(page.episode_table.rowCount(),1)
        page.tabs.setCurrentIndex(1)
        page.episode_table.selectRow(0)
        self.app.processEvents()
        self.assertIn('小林（20）对我说：我喜欢和你打趣',page.detail.toPlainText())
        self.assertIn('我也喜欢接你的梗',page.detail.toPlainText())

    def test_empty_episode_explains_missing_quote_and_late_reply_refreshes_while_ai_busy(self):
        self.store.save('group',Group(id='100',name='群',provider_id='p'))
        person={'gid':'100','mid':'m','uid':'20','name':'小林','text':'下次继续聊吗','ts':time.time(),'bot':0}
        self.store.add_message(person)
        self.store.apply_personal_memory('100','default',{'profiles':[],'memories':[],
            'episodes':[{'uid':'20','member_mid':'m','bot_mids':[],'meaning':'约好下次聊天'}]},
            self.store.memory_batch('100',50,force=True))
        page=self.window.tabs.widget(4)
        self.window.tabs.setCurrentIndex(4)
        page.gid.setText('100');page.refresh()
        self.assertIn('暂无可核对',page.episode_table.item(0,2).text())
        self.store.memory_status('100','正在判断','仍在整理')
        self.store.add_message(dict(person,mid='b',uid='99',name='小伴',text='好呀，下次继续',bot=1),
            target_uid='20',role_name='友好群友',role_id='default',reply_to=person)
        self.window.refresh_logs()
        self.assertEqual(page.episode_table.item(0,2).text(),'好呀，下次继续')
        page.tabs.setCurrentIndex(1);page.episode_table.selectRow(0);self.app.processEvents()
        self.assertIn('好呀，下次继续',page.detail.toPlainText())

    def test_api_debug_receives_background_request_before_response(self):
        import httpx
        async def handler(req):
            await asyncio.sleep(.15)
            return httpx.Response(200,json={'choices':[{'message':{'content':'模拟返回'}}]})
        self.window.runtime.model.client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
        page=self.window.api_debug_page
        self.assertEqual(self.window.tabs.tabText(6),'API 调试')
        self.window.run(self.window.runtime.model.test(Provider(model='fake-model'),'fake-key'))
        self.wait_until(lambda:bool(page.history.entries))
        self.assertEqual(page.table.item(0,1).text(),'连接测试')
        self.assertIn('连接成功',page.views[0].toPlainText())
        self.wait_until(lambda:next(iter(page.history.entries.values()))['phase']=='end')
        self.assertEqual(page.table.item(0,4).text(),'HTTP 200')
        self.assertIn('模拟返回',page.views[2].toPlainText())
        self.assertNotIn('fake-key',page.views[1].toPlainText()+page.views[3].toPlainText())

    def test_api_debug_filters_pause_clear_and_keeps_selection(self):
        import json
        page=self.window.api_debug_page
        def start(ident,gid):
            return {'id':ident,'phase':'start','ts':time.time(),'kind':'群聊回复','gid':gid,
                'model':'fake','url':'https://example.invalid/chat/completions','method':'POST','status':'等待返回',
                'request_text':json.dumps({'messages':[{'role':'user','content':'测试提示词'}]}),'response_text':''}
        page.receive(start('a','100'));page.follow.setChecked(False)
        page.receive(start('b','200'))
        self.assertEqual(page.selected_id,'a')
        page.group.setText('200');self.assertEqual(page.table.rowCount(),1)
        self.assertEqual(page.selected_id,'b')
        page.capture.setChecked(False)
        page.receive(start('c','200'));self.assertNotIn('c',page.history.entries)
        page.receive({'id':'b','phase':'end','status':'HTTP 200','response_text':'raw-return','elapsed_ms':22})
        self.assertEqual(page.views[3].toPlainText(),'raw-return')
        with patch('qqbot.api_debug_gui.QApplication.clipboard') as clipboard:
            page.copy('response_text');clipboard.return_value.setText.assert_called_once_with('raw-return')
        page.clear();page.receive({'id':'b','phase':'end','status':'HTTP 200'})
        self.assertEqual(page.table.rowCount(),0)
        self.assertEqual(page.views[3].toPlainText(),'')

    def test_start_and_stop_bridge(self):
        self.window.control("start")
        for _ in range(100):
            self.app.processEvents()
            time.sleep(0.01)
            if self.window.runtime.engine.active:
                break
        self.assertTrue(self.window.runtime.engine.active)
        self.window.control("emergency")
        for _ in range(100):
            self.app.processEvents()
            time.sleep(0.01)
            if not self.window.runtime.engine.active:
                break
        self.assertFalse(self.window.runtime.engine.active)

    def populate_logs(self):
        self.window.timer.stop()
        self.window.tabs.setCurrentIndex(5)
        for i in range(90):
            self.store.log("信息", "100", f"日志 {i}：检查滚动位置")
            sid = self.store.send_start("100", str(i), 1, f"消息 {i}")
            self.store.send_end(sid, "成功", str(i))
        self.window.refresh_logs()
        self.app.processEvents()

    def test_log_timer_preserves_bottom_and_text_selection(self):
        self.populate_logs()
        for view in (self.window.log_view, self.window.send_view):
            bar = view.verticalScrollBar()
            self.assertGreater(bar.maximum(), 10)
            cursor = view.textCursor()
            cursor.setPosition(5)
            cursor.setPosition(20, cursor.MoveMode.KeepAnchor)
            view.setTextCursor(cursor)
            selected = view.textCursor().selectedText()
            bar.setValue(bar.maximum())
            bottom = bar.value()
            for _ in range(3):
                self.window.refresh_logs()
                bar.triggerAction(bar.SliderAction.SliderSingleStepAdd)
                self.app.processEvents()
                self.assertEqual(bar.value(), bottom)
                self.assertEqual(view.textCursor().selectedText(), selected)

    def test_new_log_preserves_scroll_and_filter_resets(self):
        self.populate_logs()
        log_bar = self.window.log_view.verticalScrollBar()
        send_bar = self.window.send_view.verticalScrollBar()
        log_bar.setValue(12)
        send_bar.setValue(send_bar.maximum())
        self.store.log("信息", "100", "新增日志")
        self.store.send_start("100", "new", 1, "新增发送记录")
        self.window.refresh_logs()
        self.app.processEvents()
        self.assertEqual(log_bar.value(), 12)
        self.assertEqual(send_bar.value(), send_bar.maximum())
        self.window.log_filter.setText("100")
        self.window.refresh_logs()
        self.assertEqual(log_bar.value(), 0)
        self.assertEqual(send_bar.value(), 0)

    def startup_window(self, folder):
        store = Store(folder / "startup.db")
        store.save("provider", Provider(id="p", model="test-model"))
        return Window(store, folder), store

    def test_slow_start_over_eight_seconds_keeps_ui_responsive(self):
        factory = asyncio.new_event_loop
        gate = threading.Event()
        def delayed_loop():
            gate.wait()
            return factory()
        folder = Path(self.tmp.name)
        with patch("qqbot.runtime.asyncio.new_event_loop", side_effect=delayed_loop):
            started = time.monotonic()
            window, store = self.startup_window(folder)
            self.assertLess(time.monotonic() - started, 2)
            try:
                window.show()
                ticks = []
                from PySide6.QtCore import QTimer
                timer = QTimer(window)
                timer.timeout.connect(lambda: ticks.append(1))
                timer.start(50)
                deadline = time.monotonic() + 8.2
                while time.monotonic() < deadline:
                    self.app.processEvents()
                    time.sleep(0.02)
                self.assertGreater(len(ticks), 30)
                self.assertFalse(window.runtime.booted.is_set())
                # Slow initialization does not construct the HTTP client either.
                self.assertIsNone(window.runtime.model._client)
                gate.set()
                self.wait_until(lambda: window.runtime.booted.is_set())
                self.assertIn("就绪", window.engine_state.text())
            finally:
                gate.set()
                window.quit_app()
                window.deleteLater()
                self.app.processEvents()

    def test_failed_start_shows_diagnostic_without_crashing_window(self):
        with patch("qqbot.runtime.Engine", side_effect=RuntimeError("test init failure")):
            window, store = self.startup_window(Path(self.tmp.name))
            try:
                self.wait_until(lambda: "启动失败" in window.engine_state.text())
                self.assertIn("启动失败", window.engine_state.text())
                self.assertEqual(window.tabs.count(), 7)
                self.assertIn("test init failure", (Path(self.tmp.name) / "engine-startup.txt").read_text(encoding="utf-8"))
            finally:
                window.quit_app()
                window.deleteLater()
                self.app.processEvents()

    def test_exit_while_loop_initialization_is_stalled(self):
        factory = asyncio.new_event_loop
        gate = threading.Event()
        def delayed_loop():
            gate.wait()
            return factory()
        with patch("qqbot.runtime.asyncio.new_event_loop", side_effect=delayed_loop):
            window, store = self.startup_window(Path(self.tmp.name))
            try:
                started = time.monotonic()
                window.quit_app()
                self.assertLess(time.monotonic() - started, 1)
                gate.set()
                window.runtime._thread.join(3)
                self.assertFalse(window.runtime._thread.is_alive())
                self.assertFalse(window.runtime.booted.is_set())
            finally:
                gate.set()
                window.runtime._thread.join(3)
                store.close()
                window.deleteLater()
                self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
