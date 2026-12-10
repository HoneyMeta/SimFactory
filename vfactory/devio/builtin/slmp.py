"""三菱 SLMP / MC 协议 3E 帧（二进制，TCP）驱动：iQ-R、iQ-F（FX5U）、Q、L 系列内置以太网口。

PLC 侧（GX Works3）：以太网配置里加一个"SLMP 连接设备"，协议 TCP，记下端口号；"运行中写入"要允许。
地址：位 X Y M L F B SM，字 D W R ZR SD，字的位 D200.3。X/Y/B/W 编号默认十六进制（Q/L/iQ-R），FX5U 的 X/Y 是八进制，打开"X/Y 八进制"。
32 位值（DINT/REAL）低字在前：D100 是低 16 位、D101 是高 16 位。
注意：本驱动用开源客户端 pymcprotocol 和自带的 SLMP 设备面孔交叉验证过（tests/faces_cross.py、tests/devio_drivers.py），还没在实体 PLC 上验证。
"""
from __future__ import annotations

import asyncio
import struct

from ...i18n import _tr
from ..driver import Driver
from ..faces.slmp import BITDEV, CODES, parse, value_of, width, words_of
from ..registry import register
from ._util import HOST, merge_spans, port

END = {0xC051: '一次读写的点数超限', 0xC056: '地址超出范围', 0xC059: '命令或子命令不支持', 0xC05C: '软元件代码不对', 0xC061: '请求数据长度不对',
       0x4031: '软元件编号超出范围', 0xC05B: 'CPU 不允许运行中写入（检查"运行中写入"设置）', 0x4013: 'CPU 运行中不能写入'}


class SlmpDriver(Driver):
    type = 'slmp'
    label = '三菱 SLMP / MC 3E（iQ-R、iQ-F、Q、L）'
    DEFAULT_PORT = 5007
    CAPS = {'read', 'write', 'trace'}
    CONFIG_SCHEMA = {'type': 'object', 'required': ['host'], 'properties': {
        'host': HOST, 'port': port(5007),
        'xy_octal': {'type': 'boolean', 'title': 'X/Y 编号用八进制（FX5U）', 'default': False},
        'network': {'type': 'integer', 'title': '网络号', 'default': 0, 'minimum': 0, 'maximum': 239},
        'station': {'type': 'integer', 'title': '站号（PC 号）', 'default': 255, 'minimum': 0, 'maximum': 255}}}
    ADDRESS_HELP = 'X0  Y10  M100  L5  B1F  D200  D200.3（字的第 3 位）  W1A  R0  ZR100  SM400  SD210'

    @classmethod
    def check_address(cls, address, dtype):
        try:
            dev, n, bit = parse(address, False)
        except ValueError as e:
            return str(e)
        if (dev in BITDEV or bit is not None) and dtype != 'BOOL':
            return _tr('{a} 是位地址，类型要用 BOOL', a=address)
        if dtype == 'STRING':
            return _tr('SLMP 驱动不支持 STRING')
        return ''

    async def open(self):
        host, p = self.host_port(5007)
        self.r, self.w = await asyncio.wait_for(asyncio.open_connection(host, p), self.timeout())
        self.lock = asyncio.Lock()
        self.octal = bool(self.config.get('xy_octal'))

    async def close(self):
        w = getattr(self, 'w', None)
        if w is not None:
            try:
                w.close()
            except Exception:                        # noqa: BLE001
                pass
        self.w = None

    async def _req(self, cmd, sub, data):
        net = int(self.config.get('network') or 0)
        st = self.config.get('station')
        st = 255 if st in (None, '') else int(st)
        body = struct.pack('<HHH', 0x0010, cmd, sub) + data
        frame = b'\x50\x00' + bytes([net, st]) + struct.pack('<H', 0x03FF) + b'\x00' + struct.pack('<H', len(body)) + body
        async with self.lock:
            self.w.write(frame)
            await self.w.drain()
            self.tr('tx', frame)
            hdr = await asyncio.wait_for(self.r.readexactly(9), self.timeout())
            if hdr[:2] != b'\xD0\x00':
                raise ConnectionError(_tr('收到的不是 SLMP 3E 应答'))
            ln = struct.unpack('<H', hdr[7:9])[0]
            rest = await asyncio.wait_for(self.r.readexactly(ln), self.timeout())
            self.tr('rx', hdr + rest)
        end = struct.unpack('<H', rest[:2])[0]
        if end:
            raise ValueError(_tr('PLC 返回错误 0x{e:04X}（{m}）', e=end, m=_tr(END[end]) if end in END else _tr('见 PLC 手册的 SLMP 结束代码表')))
        return rest[2:]

    @staticmethod
    def _dev(dev, n, cnt):
        return n.to_bytes(3, 'little') + bytes([CODES[dev]]) + struct.pack('<H', cnt)

    async def define(self, tags):
        errs = await super().define(tags)
        self.octal = bool(self.config.get('xy_octal'))
        self.addr, items = {}, []
        for t in tags:
            if t.name in errs:
                continue
            try:
                dev, n, bit = parse(t.address, self.octal)
            except ValueError as e:
                errs[t.name] = str(e)
                continue
            self.addr[t.name] = (dev, n, bit)
            if not t.readable:
                continue
            if dev in BITDEV:
                items.append(((dev, 'b'), n, 1, t.name))
            else:
                items.append(((dev, 'w'), n, 1 if bit is not None else width(t.dtype), t.name))
        self.spans = merge_spans(items, gap=16, maxlen=480)
        return errs

    async def poll(self):
        out = []
        for (dev, kind), s, n, names in self.spans:
            try:
                if kind == 'b':
                    raw = await self._req(0x0401, 1, self._dev(dev, s, n))
                    bits = [(raw[i // 2] >> (4 if i % 2 == 0 else 0)) & 1 for i in range(n)]
                else:
                    raw = await self._req(0x0401, 0, self._dev(dev, s, n))
                    words = [struct.unpack('<H', raw[i * 2:i * 2 + 2])[0] for i in range(n)]
            except ValueError as e:
                self.sink.log('error', str(e))
                out.extend((name, None, 'bad', None) for name in names)
                continue
            for name in names:
                d, a, bit = self.addr[name]
                if kind == 'b':
                    out.append((name, bool(bits[a - s]), 'good', None))
                elif bit is not None:
                    out.append((name, bool((words[a - s] >> bit) & 1), 'good', None))
                else:
                    out.append((name, value_of(self.tags[name].dtype, words[a - s:a - s + width(self.tags[name].dtype)]), 'good', None))
        return out

    async def write(self, items):
        errs = {}
        for name, v in items:
            dev, n, bit = self.addr[name]
            t = self.tags[name]
            try:
                if dev in BITDEV:
                    await self._req(0x1401, 1, self._dev(dev, n, 1) + bytes([0x10 if v else 0x00]))
                elif bit is not None:                       # 字的位：读-改-写
                    raw = await self._req(0x0401, 0, self._dev(dev, n, 1))
                    w = struct.unpack('<H', raw[:2])[0]
                    w = (w | (1 << bit)) if v else (w & ~(1 << bit) & 0xFFFF)
                    await self._req(0x1401, 0, self._dev(dev, n, 1) + struct.pack('<H', w))
                else:
                    ws = words_of(t.dtype, v)
                    await self._req(0x1401, 0, self._dev(dev, n, len(ws)) + b''.join(struct.pack('<H', x & 0xFFFF) for x in ws))
            except ValueError as e:
                errs[name] = str(e)
        return errs


register(SlmpDriver, 'builtin')
