from dataclasses import dataclass, field, asdict
from urllib.parse import urlsplit


@dataclass
class Provider:
    id: str = ""
    name: str = "新服务"
    base_url: str = "https://api.deepseek.com"
    model: str = ""
    timeout: int = 60
    temperature: float = 0.8
    max_tokens: int = 1500
    reasoning_api: str = '自动'
    reasoning_effort: str = '默认'
    structured_output: str = '自动'
    memory_tokens: int = 8192
    memory_reasoning_effort: str = '自动'
    token_parameter: str = '自动'

    def validate(self):
        u = urlsplit(self.base_url)
        if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password or u.query or u.fragment:
            raise ValueError("API 地址必须是 http(s) 基础地址，不能包含密码、查询参数或片段")
        if not self.model.strip():
            raise ValueError("请填写模型名称")
        if not 5 <= self.timeout <= 600 or not 0 <= self.temperature <= 2 or not 128 <= self.max_tokens <= 32768:
            raise ValueError("生成参数超出范围")
        if self.reasoning_api not in ('自动','OpenAI 兼容','DeepSeek','不发送'):
            raise ValueError('思考参数协议无效')
        if self.reasoning_effort not in ('默认','关闭','极低','低','中','高','超高','最大'):
            raise ValueError('思考强度无效')
        if self.structured_output not in ('自动','JSON 对象','仅提示词'):
            raise ValueError('结构化输出设置无效')
        if not 1024 <= self.memory_tokens <= 65536:
            raise ValueError('记忆输出预算须在1024～65536之间')
        if self.memory_reasoning_effort not in ('自动','跟随API','关闭','低','中','高','最大'):
            raise ValueError('记忆思考强度无效')
        if self.token_parameter not in ('自动','max_tokens','max_completion_tokens'):
            raise ValueError('输出预算参数名无效')


@dataclass
class Role:
    id: str = "default"
    name: str = "友好群友"
    prompt: str = "你是群里友好、有分寸的聊天伙伴。自然接话，不刷屏。"
    nickname: str = "小伴"
    tone: str = "自然、简洁"
    examples: str = ""

    def system(self):
        return f"{self.prompt}\n你的称呼：{self.nickname}\n语气：{self.tone}\n回复示例：\n{self.examples}"


@dataclass
class Group:
    id: str = ""
    name: str = ""
    enabled: bool = False
    provider_id: str = ""
    model: str = ""
    role_id: str = "default"
    automatic: bool = False
    mention: bool = True
    quote: bool = True
    keyword_enabled: bool = False
    keywords: list[str] = field(default_factory=list)
    member_enabled: bool = False
    members: list[str] = field(default_factory=list)
    activity: str = "中"
    aggregate_seconds: float = 3.0
    cooldown: float = 30.0
    auto_per_minute: int = 2
    queue_limit: int = 5
    recent_limit: int = 100
    context_chars: int = 16000
    memory_enabled: bool = True
    memory_mode: str = "智能判断"
    memory_scope: str = "全部聊天"
    memory_every: int = 50
    share_real_facts: bool = False
    max_parts: int = 3
    sentence_split: bool = True
    part_chars: int = 200
    delay_min: float = 1.0
    delay_max: float = 2.0

    def validate(self):
        if not self.id.isdigit():
            raise ValueError("群号必须为数字")
        if not self.delay_min <= self.delay_max:
            raise ValueError("最短发送间隔不能大于最长间隔")
        if self.activity not in ("低", "中", "高"):
            raise ValueError("活跃度无效")
        if self.memory_mode not in ("智能判断", "按条数"):
            raise ValueError("记忆判断方式无效")
        if self.memory_scope not in ("全部聊天", "仅机器人已回复"):
            raise ValueError("记忆素材范围无效")
        bounds = {"max_parts": (1, 5), "part_chars": (20, 2000), "queue_limit": (1, 20),
                  "recent_limit": (10, 500), "context_chars": (1000, 64000), "memory_every": (10, 200),
                  "cooldown": (0, 3600), "auto_per_minute": (1, 10), "aggregate_seconds": (0.1, 60),
                  "delay_min": (0, 60), "delay_max": (0, 60)}
        for key, (lo, hi) in bounds.items():
            if not lo <= getattr(self, key) <= hi:
                raise ValueError(f"{key} 超出范围 {lo}～{hi}")
        if any(not str(x).isdigit() for x in self.members):
            raise ValueError("指定成员 QQ 号必须为数字")


@dataclass
class Connection:
    url: str = "ws://127.0.0.1:3001"

    def validate(self):
        u = urlsplit(self.url)
        if u.scheme not in ("ws", "wss") or u.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("首版只支持本机 NapCat：ws://127.0.0.1:端口")
        if u.username or u.password or u.query or u.fragment:
            raise ValueError("连接地址不能包含令牌或账号；请在令牌框填写")


KINDS = {"provider": Provider, "role": Role, "group": Group, "connection": Connection}


def encode(obj):
    return asdict(obj)
