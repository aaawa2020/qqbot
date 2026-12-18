import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from qqbot.cloud import prepare_runtime, import_preset, start_node, stop_node, local_secret
from qqbot.store import Store


class CloudTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'cloud portable folder'
        self.data = self.root / 'data'
        self.data.mkdir(parents=True)
        self.store = Store(self.data / 'test.db')
        for name in ('node.exe', 'index.js', 'wrapper.node', 'napcat/napcat.mjs'):
            p = self.root / 'runtime' / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b'fixture')

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_fresh_cloud_automatically_pairs_local_ports_and_token(self):
        runtime, ws_port, web_port = prepare_runtime(self.root, self.data, self.store)
        self.assertNotEqual(ws_port, web_port)
        config = json.loads((runtime / 'napcat/config/onebot11.json').read_text(encoding='utf-8'))
        server = config['network']['websocketServers'][0]
        self.assertEqual(server['host'], '127.0.0.1')
        self.assertEqual(server['token'], self.store.secret('onebot'))
        self.assertEqual(self.store.get('connection', 'main').url, f'ws://127.0.0.1:{ws_port}')
        self.assertTrue(server['enable'])
        web = json.loads((runtime / 'napcat/config/webui.json').read_text(encoding='utf-8'))
        self.assertEqual(web['host'], '127.0.0.1')
        self.assertNotEqual(server['token'], web['token'])

    def test_restart_keeps_secret_and_updates_account_specific_configuration(self):
        runtime, _, _ = prepare_runtime(self.root, self.data, self.store)
        token = self.store.secret('onebot')
        account = runtime / 'napcat/config/onebot11_123456.json'
        account.write_text('{}', encoding='utf-8')
        _, port, _ = prepare_runtime(self.root, self.data, self.store)
        cfg = json.loads(account.read_text(encoding='utf-8'))
        self.assertEqual(cfg['network']['websocketServers'][0]['port'], port)
        self.assertEqual(cfg['network']['websocketServers'][0]['token'], token)

    def test_foreign_windows_secret_is_replaced_locally(self):
        with patch.object(self.store, 'secret', side_effect=OSError('different Windows user')):
            new_token = local_secret(self.store, 'onebot')
        self.assertTrue(new_token)
        self.assertEqual(self.store.secret('onebot'), new_token)

    def test_missing_runtime_has_readable_error(self):
        (self.root / 'runtime/wrapper.node').unlink()
        with self.assertRaisesRegex(ValueError, '完整解压'):
            prepare_runtime(self.root, self.data, self.store)

    def test_non_ascii_native_runtime_path_has_actionable_error(self):
        with self.assertRaisesRegex(ValueError, '纯英文路径'):
            prepare_runtime(self.root / '中文路径', self.data, self.store)

    def test_preset_restores_settings_but_cannot_import_keys_or_connections(self):
        preset = {'provider': [{'id': 'p', 'name': '服务', 'model': 'test', 'api_key': 'not-imported'}],
                  'role': [{'id': 'r', 'name': '朋友', 'prompt': '自然聊天'}],
                  'group': [{'id': '123', 'name': '群', 'provider_id': 'p', 'role_id': 'r', 'automatic': True}],
                  'secrets': [{'id': 'provider:p', 'value': 'not-imported'}],
                  'connection': [{'url': 'ws://wrong-host:1234'}]}
        path = self.root / 'preset.json'
        path.write_text(json.dumps(preset), encoding='utf-8')
        import_preset(self.store, path)
        self.assertEqual(self.store.get('group', '123').role_id, 'r')
        self.assertTrue(self.store.get('group', '123').automatic)
        self.assertEqual(self.store.get('provider', 'p').model, 'test')
        self.assertEqual(self.store.secret('provider:p'), '')
        self.assertIsNone(self.store.get('connection', 'main'))

    def test_child_launch_uses_portable_paths_and_no_saved_login_environment(self):
        with patch.dict(os.environ, {'ACCOUNT': '1234', 'NAPCAT_QUICK_PASSWORD': 'fixture', 'PYTHONPATH': 'fixture'}):
            with patch('qqbot.cloud.subprocess.Popen') as popen:
                start_node(self.root / 'runtime', self.data / 'runtime.log')
        args, kwargs = popen.call_args
        self.assertEqual(args[0][0], str(self.root / 'runtime/node.exe'))
        self.assertNotIn('shell', kwargs)
        self.assertNotIn('ACCOUNT', kwargs['env'])
        self.assertNotIn('NAPCAT_QUICK_PASSWORD', kwargs['env'])
        self.assertNotIn('PYTHONPATH', kwargs['env'])

    def test_stop_only_terminates_owned_process_tree(self):
        proc = Mock()
        proc.poll.return_value = None
        proc.pid = 12345
        with patch('qqbot.cloud.subprocess.run') as run:
            stop_node(proc)
        self.assertEqual(run.call_args.args[0], ['taskkill', '/PID', '12345', '/T', '/F'])


if __name__ == '__main__':
    unittest.main()
