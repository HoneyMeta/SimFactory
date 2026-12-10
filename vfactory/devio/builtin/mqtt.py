"""MQTT 驱动（客户端，订阅推送型）：连现场的 Broker（EMQX、Mosquitto、网关自带的），国产网关、ESP32、Node-RED 发上来的数据都能接。

地址：主题，或者"主题#JSON 路径"（消息是 JSON 对象时取其中一项），例：line1/temp、line1/status#motor.run、gw/01/data#values[2]。
值：消息体是 JSON 就按 JSON 解析（数字、true/false、字符串），否则按文本。
写：往"<主题><写入后缀>"发布（默认 /set），消息体是 JSON 值；地址带 # 时发 {"路径": 值}。
"""
from __future__ import annotations

import asyncio
import json
import uuid

from ...i18n import _tr
from ..driver import Driver
from ..faces.http import jget, jset
from ..registry import register
from ._util import HOST, port


def split(addr):
    a = str(addr or '').strip()
    topic, _, path = a.partition('#')
    return topic.strip(), path.strip()


class MqttDriver(Driver):
    type = 'mqtt'
    label = 'MQTT（订阅 Broker）'
    DEFAULT_PORT = 1883
    PUSH = True
    CAPS = {'read', 'write', 'subscribe', 'trace'}
    CONFIG_SCHEMA = {'type': 'object', 'required': ['host'], 'properties': {
        'host': HOST, 'port': port(1883),
        'username': {'type': 'string', 'title': '用户名（可选）'},
        'password': {'type': 'string', 'title': '密码', 'x-secret': True},
        'client_id': {'type': 'string', 'title': '客户端 ID（留空自动生成）'},
        'qos': {'type': 'integer', 'title': 'QoS', 'enum': [0, 1], 'default': 0},
        'write_suffix': {'type': 'string', 'title': '写入主题后缀', 'default': '/set'},
        'retain_write': {'type': 'boolean', 'title': '写入用保留消息', 'default': False}}}
    ADDRESS_HELP = '主题，或 主题#JSON路径：line1/temp  line1/status#motor.run  gw/01/data#values[2]'

    @classmethod
    def check_address(cls, address, dtype):
        topic, path = split(address)
        if not topic:
            return _tr('主题不能为空')
        if '+' in topic or topic.endswith('#'):
            return _tr('点位地址要写具体主题，不能用通配符')
        if path:
            from ..faces.http import path_parts
            try:
                path_parts(path)
            except ValueError as e:
                return str(e)
        return ''

    async def open(self):
        from amqtt.client import MQTTClient
        host, p = self.host_port(1883)
        cid = str(self.config.get('client_id') or '').strip() or f'simfactory-{uuid.uuid4().hex[:8]}'
        self.client = MQTTClient(client_id=cid, config={'auto_reconnect': False, 'keep_alive': 30})
        cred = ''
        if self.config.get('username'):
            from urllib.parse import quote
            cred = quote(str(self.config['username']), safe='') + ':' + quote(str(self.config.get('password') or ''), safe='') + '@'
        self.tr('tx', f'CONNECT mqtt://{host}:{p}')
        await self.client.connect(f'mqtt://{cred}{host}:{p}/')
        self.task = None
        self.dead = None
        self.last = {}

    async def close(self):
        self.closing = True
        t = getattr(self, 'task', None)
        if t is not None:
            t.cancel()
        c = getattr(self, 'client', None)
        if c is not None:
            try:
                await asyncio.wait_for(c.disconnect(), 2)
            except Exception:                        # noqa: BLE001
                pass
        self.client = None

    async def define(self, tags):
        errs = await super().define(tags)
        self.subs = {}
        for t in tags:
            if t.name in errs or not t.readable:
                continue
            topic, path = split(t.address)
            self.subs.setdefault(topic, []).append((t.name, path))
        q = int(self.config.get('qos') or 0)
        if self.subs:
            await self.client.subscribe([(tp, q) for tp in self.subs])
        self.task = asyncio.get_running_loop().create_task(self._rx())
        return errs

    async def _rx(self):
        try:
            while True:
                msg = await self.client.deliver_message()
                if msg is None:
                    continue
                raw = bytes(msg.data or b'')
                self.tr('rx', f'{msg.topic} {raw[:512].decode("utf-8", "replace")}')
                try:
                    doc = json.loads(raw.decode('utf-8') or 'null')
                except (ValueError, UnicodeDecodeError):
                    doc = raw.decode('utf-8', 'replace')
                out = []
                for name, path in self.subs.get(msg.topic, ()):
                    v = jget(doc, path) if path else doc
                    if path and v is None:
                        out.append((name, None, 'bad', None))
                    else:
                        out.append((name, v, 'good', None))
                        self.last[name] = v
                if out:
                    self.sink.push(out)
        except asyncio.CancelledError:
            if getattr(self, 'closing', False):
                raise
            self.dead = _tr('Broker 断开了连接')          # 客户端库在断线时取消了内部的收消息任务
        except Exception as e:                       # noqa: BLE001
            self.dead = e

    async def poll(self):
        if self.dead is not None:
            raise ConnectionError(_tr('和 Broker 的连接断了：{e}', e=self.dead))
        if self.task is not None and self.task.done():
            raise ConnectionError(_tr('和 Broker 的连接断了'))
        ev = getattr(self.client, '_connected_state', None)
        if isinstance(ev, asyncio.Event) and not ev.is_set():
            raise ConnectionError(_tr('和 Broker 的连接断了'))
        # 连接还在：最近收到的值仍是"当前值"（推送型设备只在变化时发），刷新接收时间防止被判成陈旧
        return [(n, v, 'good', None) for n, v in self.last.items()]

    async def write(self, items):
        errs = {}
        suffix = str(self.config.get('write_suffix') if self.config.get('write_suffix') is not None else '/set')
        q = int(self.config.get('qos') or 0)
        retain = bool(self.config.get('retain_write'))
        for name, v in items:
            topic, path = split(self.tags[name].address)
            body = v
            if path:
                body = {}
                jset(body, path, v)
            data = json.dumps(body, ensure_ascii=False).encode()
            try:
                await self.client.publish(topic + suffix, data, qos=q, retain=retain)
                self.tr('tx', f'{topic + suffix} {data.decode()}')
            except Exception as e:                   # noqa: BLE001
                errs[name] = str(e) or type(e).__name__
        return errs


register(MqttDriver, 'builtin')
