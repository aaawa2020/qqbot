"""Ephemeral, bounded API diagnostics and task-local call labels."""
import json
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar

CALL_CONTEXT=ContextVar('api_call_context',default={'kind':'其他调用','gid':''})
TEXT_LIMIT=100000


@contextmanager
def api_call(kind,gid=''):
    token=CALL_CONTEXT.set({'kind':kind,'gid':str(gid)})
    try:yield
    finally:CALL_CONTEXT.reset(token)


def safe_trace(event,key):
    # Diagnostics are separate from the actual payload; never mutate requests.
    serialized=json.dumps(event,ensure_ascii=False)
    if key:serialized=serialized.replace(json.dumps(key,ensure_ascii=False)[1:-1],'***')
    value=json.loads(serialized)
    for field in ('request_text','response_text'):
        if len(value.get(field,''))>TEXT_LIMIT:
            value[field]=value[field][:TEXT_LIMIT]+'\n[调试显示已截断，原始请求/响应处理不受影响]'
    return value


class TraceHistory:
    def __init__(self,max_count=100,max_chars=2000000):
        self.entries=OrderedDict()
        self.max_count,self.max_chars=max_count,max_chars
        self.sizes={}
        self.total=0

    def update(self,event):
        ident=event['id']
        if event['phase']!='start' and ident not in self.entries:return False
        previous=self.entries.get(ident,{})
        record=dict(previous,**event)
        self.total-=self.sizes.get(ident,0)
        self.entries[ident]=record
        self.sizes[ident]=len(json.dumps(record,ensure_ascii=False))
        self.total+=self.sizes[ident]
        while len(self.entries)>1 and (len(self.entries)>self.max_count or self.total>self.max_chars):
            old,_=self.entries.popitem(last=False)
            self.total-=self.sizes.pop(old)
        return True

    def clear(self):
        self.entries.clear();self.sizes.clear();self.total=0


def expanded_prompts(record):
    try:body=json.loads(record.get('request_text',''))
    except (ValueError,TypeError):return '请求内容过长或不完整，请查看“请求 JSON”。'
    messages=body.get('messages',[]) if isinstance(body,dict) else []
    if not messages:return '这次调用没有聊天提示词，例如获取模型列表。'
    return '\n\n'.join(f"[{i+1}] {m.get('role','未知角色')}\n{m.get('content','')}" for i,m in enumerate(messages) if isinstance(m,dict))


def expanded_response(record):
    raw=record.get('response_text','')
    if not raw:return '等待 API 返回内容…' if record.get('phase')=='start' else '本次没有收到响应正文。'
    try:data=json.loads(raw)
    except (ValueError,TypeError):return raw
    if not isinstance(data,dict):return raw
    parts=[]
    for i,choice in enumerate(data.get('choices',[]) if isinstance(data.get('choices'),list) else []):
        if not isinstance(choice,dict):continue
        msg=choice.get('message') or {}
        if not isinstance(msg,dict):continue
        parts.append(f"候选 {i+1} 结束原因：{choice.get('finish_reason','未提供')}")
        for field,label in (('content','最终回答'),('reasoning_content','API 返回的思考内容'),('reasoning','API 返回的思考内容'),('refusal','拒绝说明')):
            if msg.get(field) is not None:
                value=msg[field]
                parts.append(label+'：\n'+(value if isinstance(value,str) else json.dumps(value,ensure_ascii=False,indent=2)))
    if data.get('usage') is not None:parts.append('用量信息：\n'+json.dumps(data['usage'],ensure_ascii=False,indent=2))
    return '\n\n'.join(parts) if parts else raw
