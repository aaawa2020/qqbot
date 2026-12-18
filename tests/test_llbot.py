import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import asyncio
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from qqbot.cloud import create_controller
from qqbot.llbot import (prepare_llbot, SetupRequired, auth_secret, read_settings,
    start_llbot, remove_runtime_secrets, redact, RestartBudget, LLBotController)
from qqbot.store import Store
from qqbot.onebot import OneBot
from qqbot.config import Group, Provider, Role


class FakeRuntime(QObject):
    state = Signal(bool, str)

    def __init__(self):
        super().__init__()
        self.bot = Mock(self_id='99')
        self.bot.groups = self.groups

    async def groups(self):
        return []

    async def connect_bot(self):
        return 'connecting'


class FakeWindow(QObject):
    def __init__(self, store, data_dir):
        super().__init__()
        self.store, self.data_dir = store, data_dir
        self.runtime = FakeRuntime()
        self.ws_url, self.cloud_status = Mock(), Mock()
        self.editors = {'group': Mock()}

    def run(self, coro, callback=None):
        coro.close()


class LLBotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.data = self.root / 'data'
        self.data.mkdir()
        self.store = Store(self.data / 'qunban.db')
        self.runtime = self.root / 'runtime-llbot'
        for name in ('LuckyLillia.exe', 'bin/llbot/node.exe', 'bin/llbot/llbot.js',
                     'bin/pmhq/pmhq.exe', 'bin/pmhq/pmhq.dll'):
            path = self.runtime / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'fixture')
        (self.runtime / 'bin/llbot/default_config.json').write_text('{}', encoding='utf-8')
        self.qq = self.root / 'QQ.exe'
        self.qq.touch()
        self.store.set_secret('llbot-auth', 'fixture-auth')
        self.find = patch('qqbot.llbot.find_qq', return_value=self.qq)
        self.find.start()

    def tearDown(self):
        self.find.stop()
        self.store.close()
        self.tmp.cleanup()

    def test_loopback_pairing_offline_filter_and_account_configs(self):
        account = self.runtime / 'bin/llbot/data/config_123.json'
        account.parent.mkdir()
        account.write_text('{}', encoding='utf-8')
        _, qq, ws, web = prepare_llbot(self.root, self.data, self.store)
        config = json.loads(account.read_text(encoding='utf-8'))
        ob = config['ob11']['connect'][0]
        self.assertEqual(qq, self.qq)
        self.assertEqual(ob['host'], '127.0.0.1')
        self.assertFalse(ob['reportOfflineMessage'])
        self.assertFalse(ob['reportSelfMessage'])
        self.assertEqual(ob['token'], self.store.secret('onebot'))
        self.assertEqual(config['webui']['port'], web)
        self.assertNotEqual(ws, web)
        self.assertEqual(self.store.get('connection', 'main').url, f'ws://127.0.0.1:{ws}')
        self.assertFalse(config['milky']['enable'])
        self.assertFalse(config['satori']['enable'])
        pmhq = json.loads((self.runtime / 'bin/pmhq/pmhq_config.json').read_text())
        self.assertFalse(pmhq['headless'])

    def test_secret_persisted_with_dpapi_and_transient_file_removed(self):
        prepare_llbot(self.root, self.data, self.store)
        auth = self.runtime / 'bin/llbot/data/auth_token.txt'
        self.assertEqual(auth.read_text(), 'fixture-auth')
        self.assertNotIn('fixture-auth', str(self.store.rows('SELECT * FROM secrets')))
        self.assertNotIn('fixture-auth', str(self.store.export()))
        remove_runtime_secrets(self.root)
        self.assertFalse(auth.exists())
        self.assertEqual(auth_secret(self.store), 'fixture-auth')

    def test_foreign_windows_auth_requires_reentry_not_random_replacement(self):
        with patch.object(self.store, 'secret', side_effect=OSError('foreign user')):
            self.assertEqual(auth_secret(self.store), '')
        self.assertEqual(self.store.secret('llbot-auth'), 'fixture-auth')

    def test_backend_swap_preserves_models_roles_history_and_provider_keys(self):
        self.store.save('provider', Provider(id='p', name='原服务', model='original-model'))
        self.store.save('role', Role(id='r', name='原角色', prompt='保留角色'))
        self.store.save('group', Group(id='100', name='原群', provider_id='p', role_id='r'))
        self.store.set_secret('provider:p', 'original-api-key')
        self.store.add_message({'gid':'100', 'mid':'1', 'uid':'20', 'name':'群友',
                                'text':'已有历史', 'ts':1, 'bot':0})
        self.store.merge_memories('100', [{'uid':'20', 'topic':'偏好', 'text':'喜欢咖啡',
            'sources':['1']}], self.store.recent('100'))
        before = self.store.rows('SELECT * FROM messages')
        memories = self.store.rows('SELECT * FROM memory')
        self.assertEqual(len(memories), 1)
        prepare_llbot(self.root, self.data, self.store)
        self.assertEqual(self.store.get('group', '100').role_id, 'r')
        self.assertEqual(self.store.get('provider', 'p').model, 'original-model')
        self.assertEqual(self.store.get('role', 'r').prompt, '保留角色')
        self.assertEqual(self.store.secret('provider:p'), 'original-api-key')
        self.assertEqual(self.store.rows('SELECT * FROM messages'), before)
        self.assertEqual(self.store.rows('SELECT * FROM memory'), memories)

    def test_missing_qq_or_auth_is_setup_required_and_does_not_start_child(self):
        with patch('qqbot.llbot.find_qq', return_value=None):
            with self.assertRaisesRegex(SetupRequired, '安装官方'):
                prepare_llbot(self.root, self.data, self.store)
        self.store.set_secret('llbot-auth', '')
        with self.assertRaisesRegex(SetupRequired, 'Auth Token'):
            prepare_llbot(self.root, self.data, self.store)

    def test_missing_backend_is_a_package_error(self):
        (self.runtime / 'bin/pmhq/pmhq.dll').unlink()
        with self.assertRaisesRegex(ValueError, '完整解压'):
            prepare_llbot(self.root, self.data, self.store)

    def test_launch_is_explicit_pmhq_and_scrubs_inherited_env(self):
        prepare_llbot(self.root, self.data, self.store)
        proc = Mock(stdout=io.BytesIO(b'auth_token=fixture-auth\n'), pid=44)
        with patch.dict(os.environ, {'NODE_OPTIONS': '--require=bad', 'AUTH_TOKEN': 'foreign',
                                     'NAPCAT_MAIN_PATH': 'foreign'}):
            with patch('qqbot.llbot.subprocess.Popen', return_value=proc) as spawn:
                start_llbot(self.runtime, self.qq, self.data, self.store)
                proc.log_thread.join(2)
        args, kwargs = spawn.call_args
        self.assertIn('--pmhq', args[0])
        self.assertNotIn('--headless', args[0])
        self.assertIn('--qq-path=' + str(self.qq), args[0])
        self.assertNotIn('AUTH_TOKEN', kwargs['env'])
        self.assertNotIn('NODE_OPTIONS', kwargs['env'])
        self.assertNotIn('NAPCAT_MAIN_PATH', kwargs['env'])
        self.assertNotIn('shell', kwargs)
        self.assertNotIn('fixture-auth', (self.data / 'llbot-runtime.log').read_text(encoding='utf-8'))

    def test_redacts_tokens_even_in_urls_and_bearer_headers(self):
        line = 'Bearer aaa token=bbb http://127.0.0.1/?token=ccc&x=1 fixture-secret'
        clean = redact(line, ['fixture-secret'])
        for secret in ('aaa', 'bbb', 'ccc', 'fixture-secret'):
            self.assertNotIn(secret, clean)
        self.assertIn('&x=1', clean)

    def test_restart_backoff_is_bounded_and_window_expires(self):
        b = RestartBudget()
        self.assertEqual([b.next_delay(t) for t in (0, 5, 20, 50)], [5, 15, 30, None])
        self.assertEqual(b.next_delay(700), 5)

    def test_controller_queues_restart_does_not_restart_after_exit(self):
        window = FakeWindow(self.store, self.data)
        controller = LLBotController(window, self.root, quiet=True)
        controller.started = True
        proc = Mock(returncode=3)
        proc.poll.return_value = 3
        controller.process = proc
        with patch('qqbot.llbot.time.monotonic', return_value=100):
            controller.poll()
        self.assertEqual(controller.restart_at, 105)
        with patch.object(controller, '_launch') as launch:
            controller.stop()
            with patch('qqbot.llbot.time.monotonic', return_value=106):
                controller.poll()
            launch.assert_not_called()

    def test_connection_recovery_does_not_reset_crash_budget_or_restart_online_child(self):
        window = FakeWindow(self.store, self.data)
        controller = LLBotController(window, self.root, quiet=True)
        controller.started = True
        controller.budget.next_delay(100)
        controller.on_state(True, 'ok')
        self.assertEqual(len(controller.budget.attempts), 1)
        controller.on_state(False, 'offline')
        controller.process = Mock()
        controller.process.poll.return_value = None
        with patch.object(controller, '_launch') as launch:
            controller.poll()
            launch.assert_not_called()
        self.assertIsNone(controller.restart_at)
        with patch('qqbot.llbot.stop_node'):
            controller.stop()

    def test_factory_selects_llbot_and_legacy_napcat(self):
        manifest = self.root / 'cloud-package.json'
        window = FakeWindow(self.store, self.data)
        manifest.write_text('{"backend":"llbot"}')
        controller = create_controller(window, self.root, True)
        self.assertIsInstance(controller, LLBotController)
        controller.stop()
        manifest.write_text('{}')
        with patch('qqbot.cloud.CloudController') as legacy:
            create_controller(window, self.root, True)
            legacy.assert_called_once_with(window, self.root, True)

    def test_initial_setup_shows_status_without_spawning(self):
        window = FakeWindow(self.store, self.data)
        controller = LLBotController(window, self.root, quiet=True)
        with patch('qqbot.llbot.find_qq', return_value=None), patch('qqbot.llbot.start_llbot') as spawn:
            controller.start()
            spawn.assert_not_called()
        self.assertTrue(controller.needs_setup)
        self.assertFalse(controller.failed)
        self.assertFalse(controller.smoke_ready)
        controller.stop()


class HeartbeatTests(unittest.IsolatedAsyncioTestCase):
    async def test_account_offline_and_online_heartbeat_update_state_and_drop_offline_events(self):
        states, events = [], []
        bot = OneBot(events.append, lambda *a: states.append(a))
        bot.self_id, bot.ready = '99', True
        async def frames():
            for data in (
                {'meta_event_type': 'heartbeat', 'status': {'online': False, 'good': True}},
                {'post_type':'message', 'message_type':'group', 'group_id':100, 'user_id':20,
                 'message_id':1, 'self_id':99, 'time':1, 'message':'old'},
                {'meta_event_type':'heartbeat', 'status':{'online':True, 'good':True}}):
                yield json.dumps(data)
        await bot._reader(frames())
        self.assertEqual([s[0] for s in states], [False, True])
        self.assertIn('账号已离线', states[0][1])
        self.assertTrue(bot.ready)
        self.assertEqual(events, [])
