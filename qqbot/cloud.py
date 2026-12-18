"""Self-contained Windows deployment; no machine paths or login data in the archive."""
import ctypes
import json
import os
import secrets
import socket
import subprocess
import sys
import traceback
from pathlib import Path
from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel, QPushButton
from .config import Connection, KINDS


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.new')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    temp.replace(path)


def import_preset(store, path):
    path = Path(path)
    if not path.exists():
        return
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    for kind in ('provider', 'role', 'group'):
        for row in data.get(kind, []):
            # Only known configuration fields are accepted. Secrets and
            # connection details always originate on the destination machine.
            cls = KINDS[kind]
            obj = cls(**{k: v for k, v in row.items() if k in cls.__dataclass_fields__})
            store.save(kind, obj)


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def port_open(port):
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=0.1):
            return True
    except OSError:
        return False


def local_secret(store, ident):
    try:
        value = store.secret(ident)
    except (OSError, ValueError):
        value = ''
    if not value:
        value = secrets.token_urlsafe(32)
        store.set_secret(ident, value)
    return value


def create_controller(window, root, quiet=False):
    manifest = json.loads((Path(root) / 'cloud-package.json').read_text(encoding='utf-8-sig'))
    backend = manifest.get('backend', 'napcat')
    if backend == 'llbot':
        from .llbot import LLBotController
        return LLBotController(window, root, quiet)
    if backend != 'napcat':
        raise ValueError('无法识别 QQ 后端，请完整解压群伴安装包')
    return CloudController(window, root, quiet)


def prepare_runtime(root, data_dir, store):
    root, data_dir = Path(root), Path(data_dir)
    runtime = root / 'runtime'
    if not str(runtime).isascii():
        raise ValueError('内置 QQ 不支持中文路径。请将整个文件夹移到 D:\\QunBanCloud 等纯英文路径后再启动（包括上级目录）。')
    for name in ('node.exe', 'wrapper.node', 'index.js', 'napcat/napcat.mjs'):
        if not (runtime / name).is_file():
            raise ValueError('压缩包不完整，请完整解压后再启动：缺少 ' + name)
    # Each launch owns a fresh pair of loopback ports, avoiding an unrelated
    # QQ/NapCat installation on a cloud machine.
    ws_port = free_port()
    web_port = free_port()
    while web_port == ws_port:
        web_port = free_port()
    token = local_secret(store, 'onebot')
    web_token = local_secret(store, 'cloud-webui')
    config = runtime / 'napcat/config'
    base = {'network': {'httpServers': [], 'httpSseServers': [], 'httpClients': [],
        'websocketClients': [], 'plugins': [], 'websocketServers': [{
            'name': 'QunBanCloud', 'enable': True, 'host': '127.0.0.1', 'port': ws_port,
            'messagePostFormat': 'array', 'reportSelfMessage': False, 'token': token,
            'enableForcePushEvent': True, 'debug': False, 'heartInterval': 30000}]},
        'musicSignUrl': '', 'enableLocalFile2Url': False, 'parseMultMsg': False,
        'imageDownloadProxy': '', 'timeout': {'baseTimeout': 10000,
            'uploadSpeedKBps': 256, 'downloadSpeedKBps': 256, 'maxTimeout': 1800000}}
    write_json(config / 'onebot11.json', base)
    # NapCat prefers account-specific configuration after the first login.
    for path in config.glob('onebot11_*.json'):
        write_json(path, base)
    write_json(config / 'webui.json', {'host': '127.0.0.1', 'port': web_port,
        'token': web_token, 'loginRate': 10, 'autoLoginAccount': '', 'disableWebUI': False})
    store.save('connection', Connection(f'ws://127.0.0.1:{ws_port}'))
    write_json(data_dir / 'cloud-runtime.json', {'ws_port': ws_port, 'web_port': web_port})
    return runtime, ws_port, web_port


def start_node(runtime, log_path):
    env = os.environ.copy()
    for key in ('PYTHONHOME', 'PYTHONPATH', 'QT_QPA_PLATFORM', 'NAPCAT_PATCH_PACKAGE',
                'NAPCAT_LOAD_PATH', 'NAPCAT_INJECT_PATH', 'NAPCAT_MAIN_PATH',
                'WEBUI_TOKEN', 'NAPCAT_WEBUI_TOKEN',
                'ACCOUNT', 'QQ_ACCOUNT', 'NAPCAT_QUICK_PASSWORD', 'NAPCAT_QUICK_PASSWORD_MD5'):
        env.pop(key, None)
    # Don't expose a packaged Qt DLL directory to an independent Node runtime.
    frozen = bool(getattr(sys, 'frozen', False)) and os.name == 'nt'
    if frozen:
        set_directory = ctypes.windll.kernel32.SetDllDirectoryW
        set_directory.argtypes = [ctypes.c_wchar_p]
        set_directory.restype = ctypes.c_int
        set_directory(None)
    try:
        with open(log_path, 'ab', buffering=0) as log:
            return subprocess.Popen([str(runtime / 'node.exe'), str(runtime / 'index.js')],
                cwd=str(runtime), env=env, stdout=log, stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    finally:
        if frozen:
            set_directory(sys._MEIPASS)


def stop_node(process):
    if process is None or process.poll() is not None:
        return
    if os.name == 'nt':
        subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=subprocess.CREATE_NO_WINDOW, timeout=8)
    else:
        process.terminate()
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        process.kill()


class CloudController(QObject):
    def __init__(self, window, root, quiet=False):
        super().__init__(window)
        self.window, self.root, self.quiet = window, Path(root), quiet
        self.process = None
        self.failed = ''
        self.smoke_ready = False
        self.stopped = False
        self.started = False
        self.fetched = False
        self.qr_stamp = None
        self.dialog = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        window.runtime.state.connect(self.on_state)

    def start(self):
        if self.started or self.stopped:
            return
        self.started = True
        try:
            self.runtime_dir, _, self.web_port = prepare_runtime(self.root, self.window.data_dir, self.window.store)
            # The GUI knows its startup connection was generated for it.
            self.window.ws_url.setText(self.window.store.get('connection', 'main').url)
            self.qr_path = self.runtime_dir / 'napcat/cache/qrcode.png'
            old_stamp = self.qr_path.stat().st_mtime_ns if self.qr_path.exists() else None
            self.qr_stamp = old_stamp
            self.process = start_node(self.runtime_dir, self.window.data_dir / 'napcat-runtime.log')
            self.window.cloud_status.setText('云端一体版：正在启动内置 QQ，请稍候…')
            self.window.run(self.window.runtime.connect_bot())
            self.timer.start(1000)
        except Exception as exc:
            (self.window.data_dir / 'cloud-startup.txt').write_text(traceback.format_exc(), encoding='utf-8')
            self.failed = str(exc) if isinstance(exc, ValueError) else '内置 QQ 启动失败，请检查完整解压和目录写入权限'
            self.window.cloud_status.setText(self.failed)

    def poll(self):
        if self.stopped or not self.process:
            return
        if self.process.poll() is not None:
            self.failed = f'内置 QQ 已退出（代码 {self.process.returncode}）；请检查 data/napcat-runtime.log 后重新启动一体版'
            (self.window.data_dir / 'cloud-startup.txt').write_text(self.failed, encoding='utf-8')
            self.window.cloud_status.setText(self.failed)
            self.timer.stop()
            return
        if not self.qr_path.exists():
            return
        stamp = self.qr_path.stat().st_mtime_ns
        pixmap = QPixmap(str(self.qr_path))
        if pixmap.isNull():
            return
        self.smoke_ready = port_open(self.web_port)
        if stamp == self.qr_stamp:
            return
        self.qr_stamp = stamp
        self.window.cloud_status.setText('云端一体版：等待手机 QQ 扫码并确认登录')
        if not self.quiet:
            self.show_qr(pixmap)

    def show_qr(self, pixmap=None):
        if not self.started:
            return
        if not self.qr_path.exists():
            self.window.statusBar().showMessage('QQ 正在准备登录二维码，请稍候', 6000)
            return
        pixmap = pixmap or QPixmap(str(self.qr_path))
        if self.dialog is None:
            self.dialog = QDialog(self.window)
            self.dialog.setWindowTitle('QQ 扫码登录 · 群伴云端一体版')
            layout = QVBoxLayout(self.dialog)
            text = QLabel('请用手机 QQ 扫码，并在手机上确认登录机器人账号。\n登录成功后会自动连接并获取群列表。')
            text.setWordWrap(True)
            layout.addWidget(text)
            self.qr_label = QLabel()
            self.qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(self.qr_label)
            close = QPushButton('稍后扫码，先配置模型')
            close.clicked.connect(self.dialog.hide)
            layout.addWidget(close)
        self.qr_label.setPixmap(pixmap.scaled(320, 320, Qt.AspectRatioMode.KeepAspectRatio,
                                             Qt.TransformationMode.FastTransformation))
        self.dialog.show()
        self.dialog.raise_()

    def on_state(self, connected, message):
        if self.stopped or not self.started:
            return
        if connected:
            self.smoke_ready = True
            self.window.cloud_status.setText('云端一体版：QQ 已连接，连接设置已自动完成')
            if self.dialog:
                self.dialog.hide()
            if not self.fetched:
                self.window.run(self.window.runtime.bot.groups(), self.save_groups)

    def save_groups(self, groups):
        self.window.editors['group'].save_groups(groups)
        self.fetched = True

    def stop(self):
        if self.stopped:
            return
        self.stopped = True
        self.timer.stop()
        if self.dialog:
            self.dialog.hide()
        stop_node(self.process)
