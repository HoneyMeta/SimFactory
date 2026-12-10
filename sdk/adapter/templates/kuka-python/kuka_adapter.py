# Copyright 2026 蜂元科技（郑州）有限责任公司
# SPDX-License-Identifier: Apache-2.0
"""模板，未验证（没有真机 / 厂商授权）：通过 KUKAVARPROXY（机器人控制柜上的 TCP 服务，默认端口 7000）读写 KUKA KRC 的全局变量。

报文格式按 KUKAVARPROXY 的公开描述自己实现（大端）：
    请求：消息号(2) 内容长度(2) 模式(1: 0 读 / 1 写) 变量名长度(2) 变量名 [值长度(2) 值]      —— 内容长度 = 模式之后的字节数
    应答：消息号(2) 内容长度(2) 模式(1) 值长度(2) 值 状态(3)；常见实现里末尾 00 01 01 表示成功（未在真机核对）
值都是 KRL 文本：TRUE / FALSE、123、1.5、{E6POS: X 10.0, ...}。

    python kuka_adapter.py                       # stdio（SimFactory 拉起）
"""
import asyncio
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'python'))
from simfactory_adapter import Adapter, Driver  # noqa: E402


class KukaVarProxy(Driver):
    type = 'kuka_varproxy'
    label = 'KUKA 机器人（KUKAVARPROXY 变量）'
    caps = ['read', 'write', 'trace']
    config_schema = {'type': 'object', 'required': ['host'], 'properties': {
        'host': {'type': 'string', 'title': '控制柜 IP'},
        'port': {'type': 'integer', 'title': '端口', 'default': 7000},
        'timeout_ms': {'type': 'integer', 'title': '超时 (ms)', 'default': 2000},
        'poll_ms': {'type': 'integer', 'title': '轮询周期 (ms)', 'default': 200}}}
    address_help = 'KRL 全局变量名，如 $OV_PRO、$IN[1]、$OUT[5]、MY_FLAG（自定义变量要在 $config.dat 里声明）'
    tag_templates = [{'address': '$OV_PRO', 'dtype': 'INT', 'access': 'r', 'label': '程序倍率 %'},
                     {'address': '$OUT[1]', 'dtype': 'BOOL', 'access': 'r', 'label': '输出 1（只读看）'}]

    async def open(self, config):
        self.timeout = float(config.get('timeout_ms') or 2000) / 1000
        self.reader, self.writer = await asyncio.wait_for(
            asyncio.open_connection(str(config['host']), int(config.get('port') or 7000)), self.timeout)
        self.msg_id = 0
        self.lock = asyncio.Lock()                   # 一次只有一个请求在路上

    async def _request(self, name, value=None):
        """发一个读 / 写请求，返回应答里的值文本；连接出错就抛异常（SDK 会重连）。"""
        var = name.encode('ascii')
        body = struct.pack('>BH', 0 if value is None else 1, len(var)) + var
        if value is not None:
            val = value.encode('ascii')
            body += struct.pack('>H', len(val)) + val
        async with self.lock:
            self.msg_id = (self.msg_id + 1) & 0xFFFF
            msg = struct.pack('>HH', self.msg_id, len(body)) + body
            self.trace('tx', msg, f'{"read" if value is None else "write"} {name}')
            self.writer.write(msg)
            await self.writer.drain()
            head = await asyncio.wait_for(self.reader.readexactly(4), self.timeout)
            rid, length = struct.unpack('>HH', head)
            rest = await asyncio.wait_for(self.reader.readexactly(length), self.timeout)
            self.trace('rx', head + rest, name)
        if rid != self.msg_id or len(rest) < 6:
            raise ConnectionError(f'unexpected reply for {name}')
        (vlen,) = struct.unpack('>H', rest[1:3])
        text = rest[3:3 + vlen].decode('ascii', 'replace')
        ok = rest[-3:] == b'\x00\x01\x01'          # TODO 在真机上核对状态字节
        if not ok:
            raise ValueError(f'{name}: proxy reported an error')
        return text

    @staticmethod
    def parse(dtype, text):
        t = text.strip()
        if dtype == 'BOOL':
            return t.upper() == 'TRUE'
        if dtype in ('INT', 'DINT', 'SINT', 'LINT'):
            return int(float(t))
        if dtype in ('REAL', 'LREAL'):
            return float(t)
        return t                                     # STRING / 结构体：原样给文本

    @staticmethod
    def format(dtype, v):
        if dtype == 'BOOL' or isinstance(v, bool):
            return 'TRUE' if v else 'FALSE'
        return str(v)

    async def read(self, tags):
        out = {}
        for n, t in tags.items():
            try:
                out[n] = self.parse(t.dtype, await self._request(t.address.strip()))
            except ValueError:                       # 变量名不对 / 值解析不了：这个点 bad
                out[n] = (None, 'bad')
        return out                                   # 网络错误（ConnectionError、超时）直接抛：SDK 报 offline 并重连

    async def write(self, items):
        out = {}
        for n, v in items:
            t = self.tags[n]
            try:
                await self._request(t.address.strip(), self.format(t.dtype, v))
                out[n] = ''
            except ValueError as e:
                out[n] = str(e)
        return out

    async def close(self):
        w = getattr(self, 'writer', None)
        if w is not None:
            w.close()
            self.writer = None


if __name__ == '__main__':
    Adapter('kuka-varproxy', 'KUKA KUKAVARPROXY 适配器', '0.1.0').add(KukaVarProxy).run()
