"""HTTP / JSON 驱动：视觉系统、检测仪、机器人控制器、MES 网关一类"有个 Web 接口"的设备。

读：每个周期 GET 一次"读取地址"，返回 JSON；点位地址是 JSON 路径（result.ok、items[0].code、temp）。
写：往"写入地址"（留空 = 读取地址）POST 一个 JSON 对象 {"路径": 值, …}。接口不是这个样子的设备，用适配器 SDK 写一个转换（几十行）。
"""
from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request

from ...i18n import _tr
from ..driver import Driver
from ..faces.http import jget, path_parts
from ..registry import register


class HttpDriver(Driver):
    type = 'http'
    label = 'HTTP / JSON'
    CAPS = {'read', 'write', 'trace'}
    CONFIG_SCHEMA = {'type': 'object', 'required': ['url'], 'properties': {
        'url': {'type': 'string', 'title': '读取地址', 'default': 'http://192.168.0.10/values', 'x-order': 1},
        'write_url': {'type': 'string', 'title': '写入地址（留空 = 读取地址）'},
        'write_method': {'type': 'string', 'title': '写入方法', 'enum': ['POST', 'PUT'], 'default': 'POST'},
        'token': {'type': 'string', 'title': '访问令牌（可选，作为 Authorization: Bearer 发送）', 'x-secret': True},
        'poll_ms': {'type': 'integer', 'title': '轮询周期 (ms)', 'default': 500, 'minimum': 50, 'maximum': 60000}}}
    ADDRESS_HELP = 'JSON 路径：temp  result.ok  items[0].code'

    @classmethod
    def check_address(cls, address, dtype):
        try:
            path_parts(address)
        except ValueError as e:
            return str(e)
        return ''

    def _req(self, url, method='GET', body=None):
        if not str(url).lower().startswith(('http://', 'https://')):
            raise ValueError(_tr('地址要以 http:// 或 https:// 开头'))
        h = {'Accept': 'application/json'}
        if body is not None:
            h['Content-Type'] = 'application/json'
        if self.config.get('token'):
            h['Authorization'] = 'Bearer ' + str(self.config['token'])
        req = urllib.request.Request(url, data=body, method=method, headers=h)
        with urllib.request.urlopen(req, timeout=self.timeout()) as r:   # noqa: S310 地址已过 VF_DEVIO_ALLOW 检查
            return r.status, r.read(4 * 1024 * 1024)

    async def open(self):
        self.url = str(self.config.get('url') or '').strip()
        await self.poll_doc()

    async def poll_doc(self):
        self.tr('tx', f'GET {self.url}')
        try:
            st, data = await asyncio.to_thread(self._req, self.url)
        except urllib.error.HTTPError as e:
            raise ConnectionError(_tr('设备返回 HTTP {c}', c=e.code))
        except urllib.error.URLError as e:
            raise ConnectionError(str(e.reason))
        self.tr('rx', data[:4096])
        try:
            return json.loads(data.decode('utf-8') or 'null')
        except (ValueError, UnicodeDecodeError):
            raise ValueError(_tr('设备返回的不是 JSON'))

    async def poll(self):
        doc = await self.poll_doc()
        out = []
        for t in self.tags.values():
            if not t.readable:
                continue
            v = jget(doc, t.address)
            out.append((t.name, v, 'good' if v is not None else 'bad', None))
        return out

    async def write(self, items):
        url = str(self.config.get('write_url') or '').strip() or self.url
        body = json.dumps({self.tags[n].address: v for n, v in items}, ensure_ascii=False).encode()
        self.tr('tx', f'{self.config.get("write_method") or "POST"} {url} '.encode() + body)
        try:
            st, data = await asyncio.to_thread(self._req, url, str(self.config.get('write_method') or 'POST'), body)
            self.tr('rx', data[:4096])
        except urllib.error.HTTPError as e:
            return {n: _tr('设备返回 HTTP {c}', c=e.code) for n, _ in items}
        return {}


register(HttpDriver, 'builtin')
