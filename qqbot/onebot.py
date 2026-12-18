import asyncio
import html
import json
import re
import time
import uuid
from websockets.asyncio.client import connect


class DeliveryUnknown(Exception):
    pass


class ActionFailed(Exception):
    pass


def normalize(event):
    if event.get("post_type") != "message" or event.get("message_type") != "group":
        return None
    if any(event.get(k) is None for k in ("group_id", "user_id", "message_id", "self_id", "time")):
        return None
    segments = event.get("message", [])
    if isinstance(segments, str):
        segments = [{"type": "text", "data": {"text": p}} if not p.startswith("[CQ:") else
                    {"type": p[4:].split(",", 1)[0], "data": dict(re.findall(r"(\w+)=([^,\]]*)", p))}
                    for p in re.split(r"(\[CQ:[^\]]+\])", segments) if p]
    if not isinstance(segments, list):
        return None
    texts, ats, quotes = [], [], []
    for s in segments:
        d = s.get("data", {})
        if s.get("type") == "text":
            texts.append(html.unescape(str(d.get("text", ""))).replace("&#91;", "[").replace("&#93;", "]"))
        elif s.get("type") == "at":
            ats.append(str(d.get("qq", "")))
        elif s.get("type") == "reply":
            quotes.append(str(d.get("id", "")))
    sender = event.get("sender") or {}
    return {"gid": str(event["group_id"]), "mid": str(event["message_id"]),
            "uid": str(event["user_id"]), "self_id": str(event["self_id"]),
            "name": str(sender.get("card") or sender.get("nickname") or event["user_id"]),
            "text": "".join(texts).strip(), "ts": float(event["time"]),
            "bot": 0, "ats": ats, "quotes": quotes}


class OneBot:
    def __init__(self, on_event, on_state):
        self.on_event, self.on_state = on_event, on_state
        self.ws = None
        self.pending = {}
        self.ready = False
        self.self_id = ""
        self.connected_at = float("inf")

    async def run(self, connection, token):
        connection.validate()
        if not token:
            raise ValueError("请先配置 OneBot 访问令牌")
        delay = 1
        while True:
            try:
                async with connect(connection.url, additional_headers={"Authorization": "Bearer " + token},
                                   proxy=None, open_timeout=10, ping_interval=20, ping_timeout=20, max_size=2**22) as ws:
                    self.ws = ws
                    self.self_id = ''
                    self.connected_at = time.time()
                    reader = asyncio.create_task(self._reader(ws))
                    try:
                        login = await self.call("get_login_info")
                        self.self_id = str(login["user_id"])
                        if not self.self_id.isdigit() or int(self.self_id) <= 0:
                            raise ActionFailed('QQ 尚未登录')
                        self.ready = True
                        self.on_state(True, "已连接 QQ " + self.self_id)
                        delay = 1
                        await reader
                    finally:
                        reader.cancel()
                        await asyncio.gather(reader, return_exceptions=True)
            except asyncio.CancelledError:
                raise
            except Exception:
                self.on_state(False, "QQ 后端连接中断，正在重试（检查后端、端口与令牌）")
            finally:
                self.ready = False
                self.ws = None
                for future in list(self.pending.values()):
                    if not future.done():
                        future.set_exception(DeliveryUnknown("连接中断，操作结果不明"))
                self.pending.clear()
                self.on_state(False, "QQ 已断开")
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)

    async def _reader(self, ws):
        async for raw in ws:
            try:
                data = json.loads(raw)
                if "echo" in data:
                    future = self.pending.get(str(data["echo"]))
                    if future and not future.done():
                        if data.get("status") == "ok" and data.get("retcode", 0) == 0:
                            future.set_result(data.get("data") or {})
                        else:
                            future.set_exception(ActionFailed(f"OneBot 操作失败，代码 {data.get('retcode', '未知')}"))
                elif data.get('meta_event_type') == 'heartbeat':
                    status = data.get('status') or {}
                    if status.get('online') is False or status.get('good') is False:
                        if self.ready:
                            self.ready = False
                            self.on_state(False, 'QQ 账号已离线，后端连接仍在；请检查 QQ 登录状态')
                    elif status.get('online') is True and self.self_id and not self.ready:
                        self.connected_at = time.time()
                        self.ready = True
                        self.on_state(True, 'QQ 已恢复在线 ' + self.self_id)
                elif self.ready:
                    ev = normalize(data)
                    # Discard history/replayed events from before the current connection.
                    if ev and ev["ts"] >= int(self.connected_at) and ev["uid"] != self.self_id:
                        self.on_event(ev)
            except (ValueError, TypeError, KeyError, AttributeError):
                continue

    async def call(self, action, params=None):
        if self.ws is None:
            raise DeliveryUnknown("QQ 未连接")
        echo = uuid.uuid4().hex
        future = asyncio.get_running_loop().create_future()
        self.pending[echo] = future
        try:
            await self.ws.send(json.dumps({"action": action, "params": params or {}, "echo": echo}))
            return await asyncio.wait_for(future, 15)
        except asyncio.CancelledError:
            raise
        except ActionFailed:
            raise
        except Exception:
            raise DeliveryUnknown("OneBot 操作未获得确认，未自动重试") from None
        finally:
            self.pending.pop(echo, None)
            if not future.done():
                future.cancel()

    async def groups(self):
        return await self.call("get_group_list")

    async def send(self, gid, text):
        data = await self.call("send_group_msg", {"group_id": int(gid),
            "message": [{"type": "text", "data": {"text": text}}]})
        if "message_id" not in data:
            raise DeliveryUnknown("缺少发送确认消息 ID")
        return str(data["message_id"])
