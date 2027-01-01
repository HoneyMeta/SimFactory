"""西门子 S7 驱动（经典 S7comm，自带实现，不依赖 snap7）。

S7-1200/1500：博途里打开"允许来自远程对象的 PUT/GET 通信访问"，只能访问"非优化"的 DB（取消"优化的块访问"）；优化块请走 OPC UA。
实体 PLC 的 I 区每周期被硬件刷新，往 I 区写只对没有硬件模块的地址有效；稳妥的做法是用 M 区或 DB 区。
S7-200 SMART / LOGO! 要填 TSAP（local_tsap / remote_tsap，十六进制，如 0x0200 / 0x0201），本版没有给预设值（没在真机上验证）。
"""
from __future__ import annotations

import asyncio
import struct
import time

from ...i18n import _tr
from ...plc.drivers.s7 import RET, SIZE, S7Client, S7Error, decode, encode, parse_addr
from ..driver import Driver
from ..registry import register
from ._util import HOST, merge_spans, port

STATE_EVERY_S = 1.0             # how often the run / stop state of the CPU is asked for
RESPLIT_S = 10.0                # an unreadable group of points is tried point by point again after this time
ANSWERS: set = set()            # (host, port) of devices that have answered a state request
MUTE: dict = {}                 # (host, port) → do not ask before this time: the device let the request run into a time-out
MUTE_S = 600.0
WIDTH_OK = {'X': ('BOOL',), 'B': ('BYTE', 'USINT', 'SINT'), 'W': ('INT', 'UINT', 'WORD'), 'D': ('DINT', 'UDINT', 'DWORD', 'REAL')}


class _TClient(S7Client):
    def __init__(self, drv, **kw):
        super().__init__(**kw)
        self.drv = drv

    async def _send_raw(self, payload):
        frame = struct.pack('>BBH', 3, 0, len(payload) + 4) + payload
        self.w.write(frame)
        await self.w.drain()
        self.drv.tr('tx', frame)

    async def _recv_raw(self):
        hdr = await asyncio.wait_for(self.r.readexactly(4), self.timeout)
        if hdr[0] != 3:
            raise S7Error(_tr('收到的不是 ISO-on-TCP 报文'))
        n = struct.unpack('>H', hdr[2:4])[0]
        body = await asyncio.wait_for(self.r.readexactly(n - 4), self.timeout)
        self.drv.tr('rx', hdr + body)
        return body


class S7Driver(Driver):
    type = 's7'
    label = '西门子 S7（S7-1200/1500 PUT/GET、S7-300/400）'
    DEFAULT_PORT = 102
    CAPS = {'read', 'write', 'trace'}
    CONFIG_SCHEMA = {'type': 'object', 'required': ['host'], 'properties': {
        'host': HOST, 'port': port(102),
        'rack': {'type': 'integer', 'title': '机架号', 'default': 0, 'minimum': 0, 'maximum': 7, 'description': 'S7-1200/1500/300 一般是 0'},
        'slot': {'type': 'integer', 'title': '槽号', 'default': 1, 'minimum': 0, 'maximum': 31, 'description': 'S7-1200/1500 是 1，S7-300 是 2'},
        'local_tsap': {'type': 'string', 'title': '本地 TSAP（可选）', 'description': '十六进制，如 0x0100；S7-200 SMART / LOGO! 才需要'},
        'remote_tsap': {'type': 'string', 'title': '远端 TSAP（可选）'}}}
    ADDRESS_HELP = 'I0.0  Q0.1  M10.2  MB5  MW10  MD20  DB1.DBX0.0  DB1.DBB0  DB1.DBW2  DB1.DBD4（REAL 用 DBD）'

    @classmethod
    def check_address(cls, address, dtype):
        try:
            a, db, byte, bit, size = parse_addr(address)
        except ValueError as e:
            return str(e)
        if dtype not in WIDTH_OK[size]:
            return _tr('{a} 的宽度和类型 {t} 不匹配（位地址配 BOOL，B 配 BYTE，W 配 INT/WORD，D 配 DINT/REAL）', a=address, t=dtype)
        return ''

    async def open(self):
        host, p = self.host_port(102)
        kw = dict(host=host, port=p, rack=int(self.config.get('rack') or 0), slot=int(self.config.get('slot') if self.config.get('slot') not in (None, '') else 1),
                  timeout=self.timeout())
        if self.config.get('local_tsap'):
            kw['local_tsap'] = int(str(self.config['local_tsap']), 0)
        if self.config.get('remote_tsap'):
            kw['remote_tsap'] = int(str(self.config['remote_tsap']), 0)
        self.peer = (host, p)
        self.ask_state, self.state_t = time.monotonic() >= MUTE.get(self.peer, 0.0), 0.0
        self.client = _TClient(self, **kw)
        await self.client.connect()

    async def close(self):
        c = getattr(self, 'client', None)
        if c is not None:
            await c.close()
        self.client = None

    async def define(self, tags):
        errs = await super().define(tags)
        self.addr, items = {}, []
        for t in tags:
            if t.name in errs:
                continue
            self.addr[t.name] = parse_addr(t.address)
            if t.readable:
                items.append(t.name)
        self.blocks = self._merge(items)
        self.lost = []                               # groups that could not be read: [block, when to try them point by point again]
        return errs

    def _span(self, name):
        a = self.addr[name]
        return (a[0], a[1]), a[2], max(1, SIZE[a[4]]), name

    def _merge(self, names):
        return merge_spans([self._span(n) for n in names], gap=16, maxlen=200)

    async def _read(self, blocks):
        return await self.client.read_multi([(k[0], k[1], s, n) for k, s, n, _ in blocks], strict=False)

    async def _state(self):
        """Run / stop state of the CPU. In STOP the PLC still answers reads, but its values are frozen."""
        now = time.monotonic()
        if not self.ask_state or now - self.state_t < STATE_EVERY_S:
            return
        self.state_t = now
        try:
            st = await self.client.cpu_state()
        except S7Error:                              # answered, but does not know the request (S7-200 SMART, gateways, soft PLCs)
            self.ask_state = self.peer in ANSWERS
            return
        except asyncio.TimeoutError:                 # no answer at all: a late one would be taken for the next reply, so reconnect
            if self.peer not in ANSWERS:
                MUTE[self.peer] = now + MUTE_S
            raise
        ANSWERS.add(self.peer)
        self.halted = _tr('PLC 停机了（{s}）：读到的值不会更新，也不会执行写下去的命令', s=st) if st in ('STOP', 'HOLD') else ''

    async def poll(self):
        await self._state()
        now, out, again = time.monotonic(), [], []
        blocks, lost = self.blocks, self.lost
        res = await self._read(blocks + [g[0] for g in lost]) if blocks or lost else []
        self.blocks, self.lost = [], []
        for b, buf in zip(blocks, res):
            if isinstance(buf, Exception):
                again += b[3]
            else:
                self.blocks.append(b)
                out += self._values(b, buf)
        for g, buf in zip(lost, res[len(blocks):]):
            if not isinstance(buf, Exception):       # readable again
                self.blocks.append(g[0])
                out += self._values(g[0], buf)
            elif now >= g[1] and len(g[0][3]) > 1:
                again += g[0][3]
            else:
                self.lost.append(g)
                out += [(n, None, 'bad', None) for n in g[0][3]]
        return out + await self._one_by_one(again) if again else out

    async def _one_by_one(self, names):
        """Points of a group that could not be read (no such DB, past its end, …): read each one alone, so that only the bad ones are marked.
        The bad ones then share one read again; it is taken apart anew every RESPLIT_S."""
        out, good, bad = [], [], []
        for b, buf in zip(singles := [(k, s, n, [name]) for k, s, n, name in map(self._span, names)], await self._read(singles)):
            if isinstance(buf, Exception):
                bad.append(b[3][0])
                out += self.bad(b[3], str(buf))
            else:
                good.append(b[3][0])
                out += self._values(b, buf)
        self.blocks += self._merge(good)
        self.lost += [[b, time.monotonic() + RESPLIT_S] for b in self._merge(bad)]
        return out

    def _values(self, block, buf):
        (_k, s, _n, names), out = block, []
        self.fine(names)
        for name in names:
            t = self.tags[name]
            _a, _db, byte, bit, size = self.addr[name]
            off = byte - s
            if size == 'X':
                out.append((name, bool((buf[off] >> bit) & 1), 'good', None))
            else:
                v = decode(t.dtype, size, buf[off:off + SIZE[size]])
                if t.dtype == 'SINT' and v > 127:
                    v -= 256
                out.append((name, v, 'good', None))
        return out

    async def write(self, items):
        batch, bad = [], {}
        for name, v in items:
            a, db, byte, bit, size = self.addr[name]
            t = self.tags[name]
            if size == 'X':
                batch.append((a, db, byte, bit, b'\x01' if v else b'\x00'))
            else:
                batch.append((a, db, byte, None, encode(t.dtype, size, v)))
        await self.client.write_multi(batch, bad)
        return {items[k][0]: e for k, e in bad.items()}


register(S7Driver, 'builtin')
__all__ = ['S7Driver', 'RET']
