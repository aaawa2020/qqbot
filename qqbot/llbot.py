"""Managed LLBot/PMHQ backend. User login and activation remain interactive."""
import ctypes
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QFileDialog, QCheckBox)

from .cloud import free_port, local_secret, port_open, stop_node, write_json
from .config import Connection


class SetupRequired(ValueError):
    pass


def read_settings(data_dir):
    path = Path(data_dir) / 'llbot-settings.json'
    if not path.exists():
        return {'qq_path': '', 'auto_restart': True, 'quick_login': ''}
    value = json.loads(path.read_text(encoding='utf-8-sig'))
    return {k: value.get(k, default) for k, default in
            (('qq_path', ''), ('auto_restart', True), ('quick_login', ''))}


def find_qq(configured=''):
    if configured and Path(configured).is_file():
        return Path(configured).resolve()
    candidates = []
    if os.name == 'nt':
        import winreg
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            for key in (r'SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\QQ',
                        r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\QQ'):
                try:
                    with winreg.OpenKey(hive, key) as handle:
                        uninstall, _ = winreg.QueryValueEx(handle, 'UninstallString')
                        candidates.append(Path(uninstall.strip('"')).parent / 'QQ.exe')
                except OSError:
                    pass
    for env in ('ProgramFiles', 'ProgramFiles(x86)', 'LOCALAPPDATA'):
        if os.environ.get(env):
            candidates.append(Path(os.environ[env]) / 'Tencent/QQNT/QQ.exe')
    return next((p.resolve() for p in candidates if p.is_file()), None)


def auth_secret(store):
    try:
        return store.secret('llbot-auth')
    except (OSError, ValueError):
        return ''


def prepare_llbot(root, data_dir, store):
    root, data_dir = Path(root), Path(data_dir)
    runtime = root / 'runtime-llbot'
    for name in ('LuckyLillia.exe', 'bin/llbot/node.exe', 'bin/llbot/llbot.js',
                 'bin/llbot/default_config.json', 'bin/pmhq/pmhq.exe', 'bin/pmhq/pmhq.dll'):
        if not (runtime / name).is_file():
            raise ValueError('LLBot 文件缺失，请完整解压新版安装包：' + name)
    settings = read_settings(data_dir)
    qq = find_qq(settings['qq_path'])
    if not qq:
        raise SetupRequired('请先安装官方 64 位 QQ，再打开“QQ 后端设置 / 登录”。')
    auth = auth_secret(store)
    if not auth:
        raise SetupRequired('请在“QQ 后端设置 / 登录”填写 LLBot 官网领取的 Auth Token。')
    ws_port, web_port = free_port(), free_port()
    while ws_port == web_port:
        web_port = free_port()
    token = local_secret(store, 'onebot')
    web_token = local_secret(store, 'llbot-webui')
    llbot = runtime / 'bin/llbot'
    config = json.loads((llbot / 'default_config.json').read_text(encoding='utf-8-sig'))
    config.update({'webui': {'enable': True, 'host': '127.0.0.1', 'port': web_port},
        'ob11': {'enable': True, 'connect': [{'type': 'ws', 'enable': True,
            'host': '127.0.0.1', 'port': ws_port, 'heartInterval': 15000, 'token': token,
            'reportSelfMessage': False, 'reportOfflineMessage': False,
            'messageFormat': 'array', 'debug': False}]},
        'log': True, 'logLevel': 'info', 'enableLocalFile2Url': False})
    config['milky'] = dict(config.get('milky', {}), enable=False)
    config['satori'] = dict(config.get('satori', {}), enable=False)
    write_json(llbot / 'default_config.json', config)
    backend_data = llbot / 'data'
    backend_data.mkdir(exist_ok=True)
    for path in backend_data.glob('config_*.json'):
        write_json(path, config)
    # The official launcher requires a token file. The persistent source is
    # DPAPI-protected; materialize only while running, remove on explicit exit.
    (backend_data / 'auth_token.txt').write_text(auth, encoding='utf-8')
    (backend_data / 'webui_token.txt').write_text(web_token, encoding='utf-8')
    pmhq_config = runtime / 'bin/pmhq/pmhq_config.json'
    pmhq = json.loads(pmhq_config.read_text(encoding='utf-8-sig')) if pmhq_config.exists() else {}
    pmhq['headless'] = False
    write_json(pmhq_config, pmhq)
    store.save('connection', Connection(f'ws://127.0.0.1:{ws_port}'))
    write_json(data_dir / 'cloud-runtime.json', {'backend': 'llbot', 'ws_port': ws_port,
                                              'web_port': web_port})
    return runtime, qq, ws_port, web_port


def redact(line, secrets):
    for secret in sorted((x for x in secrets if x), key=len, reverse=True):
        line = line.replace(secret, '[已隐藏]')
    return re.sub(r'(?i)(Bearer\s+|(?:auth[_-]?token|access[_-]?token|token)\s*[=:]\s*)[^\s&"\']+',
                  r'\1[已隐藏]', line)


def _capture(stream, log_path, secrets):
    try:
        with stream:
            for raw in iter(stream.readline, b''):
                line = redact(raw.decode('utf-8', errors='replace'), secrets)
                if log_path.exists() and log_path.stat().st_size > 5 * 1024 * 1024:
                    log_path.replace(log_path.with_suffix('.previous.log'))
                with log_path.open('a', encoding='utf-8') as log:
                    log.write(line)
    except OSError:
        pass


def start_llbot(runtime, qq, data_dir, store):
    env = os.environ.copy()
    for name in tuple(env):
        if name.startswith(('NAPCAT_', 'LL_', 'PYTHON', 'QT_', 'NODE_')) or name in (
                'ACCOUNT', 'QQ_ACCOUNT', 'WEBUI_TOKEN', 'AUTH_TOKEN', 'CDN', 'PROTOCOL'):
            env.pop(name, None)
    settings = read_settings(data_dir)
    args = [str(runtime / 'LuckyLillia.exe'), '--pmhq', '--qq-path=' + str(qq)]
    quick = str(settings.get('quick_login', ''))
    if quick.isdigit():
        args.append('--qq=' + quick)
    frozen = bool(getattr(sys, 'frozen', False)) and os.name == 'nt'
    if frozen:
        set_directory = ctypes.windll.kernel32.SetDllDirectoryW
        set_directory.argtypes = [ctypes.c_wchar_p]
        set_directory.restype = ctypes.c_int
        set_directory(None)
    try:
        proc = subprocess.Popen(args, cwd=str(runtime), env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    finally:
        if frozen:
            set_directory(sys._MEIPASS)
    secrets = [auth_secret(store), store.secret('onebot'), store.secret('llbot-webui')]
    proc.log_thread = threading.Thread(target=_capture, args=(proc.stdout,
        Path(data_dir) / 'llbot-runtime.log', secrets), daemon=True, name='LLBot-log')
    proc.log_thread.start()
    return proc


def remove_runtime_secrets(root):
    for name in ('auth_token.txt', 'webui_token.txt'):
        path = Path(root) / 'runtime-llbot/bin/llbot/data' / name
        path.unlink(missing_ok=True)


class RestartBudget:
    """Three recovery attempts per ten minutes, independent of brief reconnects."""
    def __init__(self):
        self.attempts = []

    def next_delay(self, now):
        self.attempts = [t for t in self.attempts if now - t < 600]
        if len(self.attempts) >= 3:
            return None
        delay = (5, 15, 30)[len(self.attempts)]
        self.attempts.append(now)
        return delay


class LLBotController(QObject):
    def __init__(self, window, root, quiet=False):
        super().__init__(window)
        self.window, self.root, self.quiet = window, Path(root), quiet
        self.started = self.stopped = self.smoke_ready = self.needs_setup = False
        self.failed = ''
        self.process = None
        self.dialog = None
        self.fetched = self.fetching = self.connected = False
        self.qr_stamp = None
        self.restart_at = None
        self.budget = RestartBudget()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        window.runtime.state.connect(self.on_state)

    def status(self, text):
        self.window.cloud_status.setText('LLBot：' + text)

    def start(self):
        if self.stopped or self.started:
            return
        self.started = True
        self.needs_setup = False
        self.failed = ''
        try:
            self.runtime_dir, self.qq, _, self.web_port = prepare_llbot(
                self.root, self.window.data_dir, self.window.store)
            self.qr_path = self.runtime_dir / 'bin/llbot/data/temp/login-qrcode.png'
            self.qr_stamp = self.qr_path.stat().st_mtime_ns if self.qr_path.exists() else None
            self.window.ws_url.setText(self.window.store.get('connection', 'main').url)
            self._launch()
            self.timer.start(1000)
        except SetupRequired as exc:
            self.started = False
            self.needs_setup = True
            self.status(str(exc))
            if not self.quiet:
                self.show_qr()
        except Exception:
            self.started = False
            self.failed = '后端启动失败，请检查完整解压、目录权限和 QQ 安装路径。'
            self.status(self.failed)
            remove_runtime_secrets(self.root)

    def _launch(self):
        self.process = start_llbot(self.runtime_dir, self.qq, self.window.data_dir, self.window.store)
        self.connected = self.fetched = self.fetching = self.smoke_ready = False
        self.status('正在启动官方 QQ；请在 QQ 窗口扫码登录。')
        self.window.run(self.window.runtime.connect_bot())

    def poll(self):
        if self.stopped:
            return
        now = time.monotonic()
        if self.restart_at is not None:
            if now >= self.restart_at:
                self.restart_at = None
                try:
                    self._launch()
                except Exception:
                    self._schedule_restart(now)
            return
        if self.process is None:
            return
        if self.process.poll() is not None:
            code = self.process.returncode
            self.process = None
            self.smoke_ready = False
            self.window.store.log('警告', '', f'LLBot 后端退出，代码 {code}')
            self._schedule_restart(now)
            return
        # A listening WebUI alone is not proof of a logged-in QQ connection.
        if not self.connected:
            self.status('后端运行中，等待 QQ 登录或重新连接；可打开后端设置检查。')
        if self.connected and not self.fetched and not self.fetching:
            self.fetching = True
            self.window.run(self.window.runtime.bot.groups(), self.save_groups)
            QTimer.singleShot(15000, self._allow_fetch_retry)
        if getattr(self, 'qr_path', None) and self.qr_path.exists():
            stamp = self.qr_path.stat().st_mtime_ns
            if stamp != self.qr_stamp:
                self.qr_stamp = stamp
                if self.dialog:
                    pixmap = QPixmap(str(self.qr_path))
                    if not pixmap.isNull():
                        self.qr_label.setPixmap(pixmap.scaledToWidth(260))

    def _allow_fetch_retry(self):
        self.fetching = False

    def _schedule_restart(self, now):
        if self.stopped:
            return
        enabled = read_settings(self.window.data_dir)['auto_restart']
        delay = self.budget.next_delay(now) if enabled else None
        if delay is None:
            self.failed = '后端已停止；自动恢复已暂停。请检查 llbot-runtime.log、授权状态和 QQ，再手动启动。'
            self.status(self.failed)
            self.timer.stop()
            remove_runtime_secrets(self.root)
            return
        self.status(f'后端已退出，{delay} 秒后自动重启（10 分钟内最多 3 次）。')
        self.restart_at = now + delay

    def on_state(self, connected, message):
        if self.stopped or not self.started:
            return
        self.connected = connected
        if connected:
            self.smoke_ready = True
            self.failed = ''
            self.status('QQ 已连接，群伴连接设置已自动完成。')
            self_id = str(self.window.runtime.bot.self_id)
            if self_id.isdigit():
                settings = read_settings(self.window.data_dir)
                settings['quick_login'] = self_id
                write_json(self.window.data_dir / 'llbot-settings.json', settings)
            if self.dialog:
                self.dialog.hide()
        else:
            self.smoke_ready = False
            self.status('QQ 连接中断，正在重连；需要确认登录时请查看 QQ 窗口。')

    def save_groups(self, groups):
        if self.stopped:
            return
        self.window.editors['group'].save_groups(groups)
        self.fetched, self.fetching = True, False

    def show_qr(self):
        if self.dialog is None:
            self._build_dialog()
        if not self.qq_path.text():
            qq = find_qq()
            if qq:
                self.qq_path.setText(str(qq))
        self.dialog.show()
        self.dialog.raise_()

    def _build_dialog(self):
        self.dialog = QDialog(self.window)
        self.dialog.setWindowTitle('LLBot 后端设置 / QQ 登录')
        self.dialog.resize(650, 480)
        layout = QVBoxLayout(self.dialog)
        info = QLabel('1. 安装官方 64 位 QQ。\n2. 到 LLBot 官网领取 Auth Token，在下方填写。\n3. 点击保存并启动，在 QQ 窗口用手机扫码。\nAuth Token 用于 LLBot 服务授权，与模型 API 密钥不同。')
        info.setWordWrap(True)
        layout.addWidget(info)
        row = QHBoxLayout()
        install = QPushButton('安装官方 QQ')
        install.clicked.connect(self.install_qq)
        row.addWidget(install)
        auth = QPushButton('打开 LLBot 授权官网')
        auth.clicked.connect(lambda: QDesktopServices.openUrl(QUrl('https://auth.luckylillia.com')))
        row.addWidget(auth)
        layout.addLayout(row)
        form = QFormLayout()
        settings = read_settings(self.window.data_dir)
        self.qq_path = QLineEdit(settings['qq_path'])
        path_row = QHBoxLayout()
        path_row.addWidget(self.qq_path)
        browse = QPushButton('选择 QQ.exe')
        browse.clicked.connect(self.choose_qq)
        path_row.addWidget(browse)
        form.addRow('QQ 程序路径', path_row)
        self.auth_input = QLineEdit()
        self.auth_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.auth_input.setPlaceholderText('填写新 Auth Token；留空保留已保存的令牌')
        form.addRow('LLBot Auth Token', self.auth_input)
        self.auto_restart = QCheckBox('后端退出后自动恢复（10 分钟最多 3 次）')
        self.auto_restart.setChecked(bool(settings['auto_restart']))
        form.addRow(self.auto_restart)
        layout.addLayout(form)
        self.setup_status = QLabel('令牌已保存。' if auth_secret(self.window.store) else '尚未保存 LLBot Auth Token。')
        self.setup_status.setWordWrap(True)
        layout.addWidget(self.setup_status)
        self.qr_label = QLabel('登录二维码将显示在 QQ 窗口；后端生成二维码时也会显示在这里。')
        self.qr_label.setWordWrap(True)
        layout.addWidget(self.qr_label)
        launch = QPushButton('保存并启动 / 重启后端')
        launch.clicked.connect(self.save_and_start)
        layout.addWidget(launch)
        close = QPushButton('稍后配置')
        close.clicked.connect(self.dialog.hide)
        layout.addWidget(close)

    def choose_qq(self):
        path, _ = QFileDialog.getOpenFileName(self.dialog, '选择官方 QQ.exe', '', 'QQ 程序 (QQ.exe)')
        if path:
            self.qq_path.setText(path)

    def install_qq(self):
        installer = self.root / 'installers/QQ-Setup-x64.exe'
        if installer.is_file():
            # Interactive installation is initiated explicitly by the user.
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(installer)))
        else:
            QDesktopServices.openUrl(QUrl('https://im.qq.com/pcqq/index.shtml'))
        self.setup_status.setText('请完成 QQ 安装，然后点击“保存并启动”；程序会自动查找 QQ。')

    def save_and_start(self):
        try:
            qq = find_qq(self.qq_path.text().strip())
            if not qq:
                raise ValueError('未找到 QQ.exe，请先完成安装或选择 QQ 程序路径。')
            settings = read_settings(self.window.data_dir)
            settings.update(qq_path=str(qq), auto_restart=self.auto_restart.isChecked())
            token = self.auth_input.text().strip()
            if token:
                self.window.store.set_secret('llbot-auth', token)
                self.auth_input.clear()
            if not auth_secret(self.window.store):
                raise ValueError('请先到 LLBot 官网领取 Auth Token 并填写。')
            write_json(self.window.data_dir / 'llbot-settings.json', settings)
            self.timer.stop()
            self.restart_at = None
            stop_node(self.process)
            self.process = None
            self.started = False
            self.budget = RestartBudget()
            self.start()
            self.setup_status.setText(self.failed or '设置已保存。请在 QQ 窗口扫码登录。')
        except Exception as exc:
            self.setup_status.setText(str(exc) if isinstance(exc, ValueError) else '保存失败，请检查目录权限。')

    def stop(self):
        if self.stopped:
            return
        self.stopped = True
        self.timer.stop()
        self.restart_at = None
        if self.dialog:
            self.dialog.hide()
        try:
            stop_node(self.process)
        finally:
            thread = getattr(self.process, 'log_thread', None)
            if thread:
                thread.join(timeout=1)
            remove_runtime_secrets(self.root)
