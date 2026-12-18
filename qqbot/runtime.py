import asyncio
import threading
import sys
import traceback
from pathlib import Path
from PySide6.QtCore import QObject, Signal
from .model import ModelClient
from .onebot import OneBot
from .engine import Engine
from .config import Connection
from .api_debug import api_call


class Runtime(QObject):
    state = Signal(bool, str)
    notice = Signal(str)
    completed = Signal(object, object, object)
    initialized = Signal()
    startup_failed = Signal(str)
    api_trace = Signal(object)

    def __init__(self, store, data_dir=None):
        super().__init__()
        self.store = store
        self.booted = threading.Event()
        self.connection_task = None
        self.model = ModelClient(self.api_trace.emit)
        self.bot = OneBot(lambda e: self.engine.event(e), self.on_state)
        self.engine = None
        self.loop = None
        self.startup_error = ""
        self.stage = "等待后台线程"
        self.data_dir = Path(data_dir) if data_dir else None
        self._closing = threading.Event()
        self._thread = None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self.run, name="QunBan-Engine", daemon=True)
        self._thread.start()

    def diagnostics(self):
        details = "消息引擎启动阶段：" + self.stage + "\n"
        if self._thread and self._thread.ident:
            frame = sys._current_frames().get(self._thread.ident)
            if frame is not None:
                details += "".join(traceback.format_stack(frame))
        self._write_diagnostic(details)
        return self.stage

    def _write_diagnostic(self, details):
        if self.data_dir:
            try:
                (self.data_dir / "engine-startup.txt").write_text(details, encoding="utf-8")
            except OSError:
                pass

    def run(self):
        try:
            self.stage = "创建本机异步事件循环"
            self.loop = asyncio.new_event_loop()
            if self._closing.is_set():
                return
            asyncio.set_event_loop(self.loop)
            self.stage = "读取消息引擎状态"
            self.engine = Engine(self.store, self.model, self.bot, self.notice.emit)
            if self._closing.is_set():
                return
            self.stage = "启动事件循环"
            self.loop.call_soon(self._mark_ready)
            self.loop.run_forever()
        except Exception as exc:
            self.startup_error = f"{self.stage}失败（{type(exc).__name__}）"
            self._write_diagnostic(traceback.format_exc())
            if not self._closing.is_set():
                self.startup_failed.emit(self.startup_error)
        finally:
            if self.loop is not None and not self.loop.is_closed():
                self.loop.close()

    def _mark_ready(self):
        if self._closing.is_set():
            self.loop.stop()
            return
        self.stage = "就绪"
        self.booted.set()
        self.initialized.emit()

    def on_state(self, connected, message):
        if not connected and self.engine is not None:
            self.engine.disconnected()
        elif connected and self.engine is not None:
            self.engine.schedule_all_memory()
        self.state.emit(connected, message)

    def submit(self, coro, callback=None):
        if not self.booted.is_set() or self._closing.is_set() or self.loop is None or not self.loop.is_running():
            coro.close()
            self.completed.emit(callback, None, self.startup_error or "消息引擎仍在启动，请稍后再试")
            return None
        future = asyncio.run_coroutine_threadsafe(coro, self.loop)
        def done(f):
            try:
                result = f.result()
                self.completed.emit(callback, result, None)
            except Exception as exc:
                # Raw networking errors may contain credentials; expose only trusted errors.
                from .model import ModelError
                message = str(exc) if isinstance(exc, (ModelError, ValueError)) else "操作未完成，请检查配置与连接"
                self.completed.emit(callback, None, message)
        future.add_done_callback(done)
        return future

    async def connect_bot(self):
        c = self.store.get("connection", "main") or Connection()
        c.validate()
        token = self.store.secret("onebot")
        if not token:
            raise ValueError("请先保存 OneBot 访问令牌")
        if self.connection_task:
            self.connection_task.cancel()
            await asyncio.gather(self.connection_task, return_exceptions=True)
        self.connection_task = asyncio.create_task(self.bot.run(c, token))
        return "正在连接 QQ 后端"

    async def control(self, action, gid=""):
        if action == "start":
            self.engine.start()
        elif action == "resume_group":
            self.engine.resume_group(gid)
        else:
            self.engine.stop("紧急停止" if action == "emergency" else "已暂停")
        return "操作完成"

    async def trial(self, provider, role, text):
        from .model import split_reply, reply_instructions
        key = self.store.secret("provider:" + provider.id)
        with api_call('角色试聊'):
            raw = await self.model.complete(provider, key, [
                {"role": "system", "content": role.system() + reply_instructions()},
                {"role": "user", "content": text}])
        return "\n\n".join(split_reply(raw))

    async def judge_memory(self, gid):
        return await self.engine.judge_memory(gid)

    async def rebuild_personal(self, gid):
        return await self.engine.rebuild_personal(gid)

    async def memory_config_changed(self, gid):
        task = self.engine.memory_tasks.get(gid)
        if task and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        g = self.store.get('group', gid)
        if g and g.enabled and g.memory_enabled:
            self.engine.schedule_memory(g)
        return '记忆配置已应用'

    async def shutdown(self):
        self.engine.stop("程序退出")
        current = asyncio.current_task()
        tasks = [t for t in asyncio.all_tasks() if t is not current]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.model.close()

    def finish(self):
        self._closing.set()
        # A stalled OS loop initialization must not freeze the UI or prevent
        # process exit. A daemon worker can finish cleanup when the OS returns.
        if self.booted.is_set() and self.loop and self.loop.is_running():
            future = asyncio.run_coroutine_threadsafe(self.shutdown(), self.loop)
            try:
                future.result(timeout=15)
            except Exception:
                future.cancel()
            finally:
                self.loop.call_soon_threadsafe(self.loop.stop)
        if self._thread:
            self._thread.join(timeout=0.1 if not self.booted.is_set() else 2)
        return not self._thread or not self._thread.is_alive()
