"""HTTP 设备面孔：GET /values 返回 JSON（嵌套对象），POST /values 用 {"路径": 值} 写。路径写法 a.b.c、a.list[0].x。

只做最小的 HTTP/1.1（一次请求一个连接也行，支持 keep-alive）；视觉系统、检测仪、机器人 Web 接口一类设备都是这个样子。
"""
from __future__ import annotations

import json
import re

from ...i18n import _tr
from .base import TcpFace

_SEG = re.compile(r'([^.\[\]]+)|\[(\d+)\]')


def path_parts(p):
    out = []
    for m in _SEG.finditer(str(p or '')):
        out.append(m.group(1) if m.group(1) is not None else int(m.group(2)))
    if not out:
        raise ValueError(_tr('JSON 路径写法不对：{p}（例：result.ok、items[0].code）', p=p))
    return out


def jget(doc, p):
    cur = doc
    for k in path_parts(p):
        if isinstance(k, int):
            if not isinstance(cur, list) or k >= len(cur):
                return None
            cur = cur[k]
        else:
            if not isinstance(cur, dict) or k not in cur:
                return None
            cur = cur[k]
    return cur


def jset(doc, p, v):
    parts = path_parts(p)
    cur = doc
    for i, k in enumerate(parts[:-1]):
        nxt = parts[i + 1]
        if isinstance(k, int):
            while len(cur) <= k:
                cur.append([] if isinstance(nxt, int) else {})
            cur = cur[k]
        else:
            if k not in cur or not isinstance(cur[k], (dict, list)):
                cur[k] = [] if isinstance(nxt, int) else {}
            cur = cur[k]
    k = parts[-1]
    if isinstance(k, int):
        while len(cur) <= k:
            cur.append(None)
    cur[k] = v


class HttpFace(TcpFace):
    proto = 'http'

    def __init__(self, port=8080, path='/values', **kw):
        super().__init__(port=port, **kw)
        self.doc: dict = {}
        self.path = path

    def get(self, addr, dtype='BOOL'):
        return jget(self.doc, addr)

    def set(self, addr, dtype, value):
        jset(self.doc, addr, value)

    async def handle(self, reader, writer):
        while True:
            line = await reader.readline()
            if not line:
                return
            try:
                method, target, _ = line.decode('latin-1').split(' ', 2)
            except ValueError:
                return
            headers = {}
            while True:
                h = await reader.readline()
                if h in (b'\r\n', b'\n', b''):
                    break
                k, _, v = h.decode('latin-1').partition(':')
                headers[k.strip().lower()] = v.strip()
            body = b''
            n = int(headers.get('content-length') or 0)
            if n:
                body = await reader.readexactly(n)
            self._tr('rx', line + body)
            status, out = 200, b''
            path = target.split('?', 1)[0]
            if path != self.path:
                status, out = 404, b'{"error":"not found"}'
            elif method == 'GET':
                self.reads += 1
                out = json.dumps(self.doc, ensure_ascii=False).encode()
            elif method in ('POST', 'PUT'):
                try:
                    upd = json.loads(body or b'{}')
                    for k, v in (upd or {}).items():
                        jset(self.doc, k, v)
                    self.wrote(list(upd))
                    out = b'{"ok":true}'
                except (ValueError, AttributeError) as e:
                    status, out = 400, json.dumps({'error': str(e)}).encode()
            else:
                status, out = 405, b'{"error":"method"}'
            reason = {200: 'OK', 400: 'Bad Request', 404: 'Not Found', 405: 'Method Not Allowed'}[status]
            resp = (f'HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\nContent-Length: {len(out)}\r\n'
                    f'Connection: {"close" if headers.get("connection", "").lower() == "close" else "keep-alive"}\r\n\r\n').encode() + out
            await self.reply(writer, resp)
            if headers.get('connection', '').lower() == 'close':
                return
