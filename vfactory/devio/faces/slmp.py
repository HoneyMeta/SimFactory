"""三菱 SLMP（MC 协议 3E 帧，二进制）服务端面孔 + 共用的编解码（驱动 builtin/slmp.py 也用）。

支持：批量读 0401（子命令 0000 字单位 / 0001 位单位）、批量写 1401（同上）。
软元件：位 X Y M L B F SM，字 D W R ZR SD。X / Y / B / W 的编号：xy_octal=False（默认，Q / L / iQ-R 写法）按十六进制；
FX5U 系列的 X / Y 是八进制，配置 xy_octal=True。32 位值低字在前（D100 低 16 位、D101 高 16 位，三菱习惯）。
地址写法：M100、X1F、D200、D200.3（字的位）、W10。
"""
from __future__ import annotations

import re
import struct

from ...i18n import _tr
from .base import TcpFace

CODES = {'X': 0x9C, 'Y': 0x9D, 'M': 0x90, 'L': 0x92, 'F': 0x93, 'B': 0xA0, 'SM': 0x91, 'D': 0xA8, 'W': 0xB4, 'R': 0xAF, 'ZR': 0xB0, 'SD': 0xA9}
BITDEV = {'X', 'Y', 'M', 'L', 'F', 'B', 'SM'}
HEXDEV = {'X', 'Y', 'B', 'W'}
_ADDR = re.compile(r'^(SM|SD|ZR|[XYMLFBDWR])([0-9A-F]+)(?:\.([0-9A-F]))?$', re.I)
WIDE = {'DINT', 'UDINT', 'DWORD', 'REAL'}


def parse(addr, xy_octal=False):
    """→ (软元件, 编号, 字内位或 None)。"""
    m = _ADDR.match(str(addr or '').strip().upper())
    if not m:
        raise ValueError(_tr('SLMP 地址写法不对：{a}（例：X0、Y10、M100、D200、D200.3、W1F）', a=addr))
    dev, num, bit = m.group(1), m.group(2), m.group(3)
    base = 8 if (xy_octal and dev in ('X', 'Y')) else 16 if dev in HEXDEV else 10
    try:
        n = int(num, base)
    except ValueError:
        raise ValueError(_tr('SLMP 地址 {a} 的编号不对（{dev} 是 {b} 进制）', a=addr, dev=dev, b=base))
    if bit is not None:
        if dev in BITDEV:
            raise ValueError(_tr('位软元件 {a} 不能再取位', a=addr))
        bit = int(bit, 16)
    return dev, n, bit


def words_of(t, v):
    t = t.upper()
    if t == 'REAL':
        lo, hi = struct.unpack('<HH', struct.pack('<f', float(v or 0)))
        return [lo, hi]
    if t in WIDE:
        x = int(v or 0) & 0xFFFFFFFF
        return [x & 0xFFFF, x >> 16]
    return [int(v or 0) & 0xFFFF]


def value_of(t, ws):
    t = t.upper()
    if t == 'REAL':
        return struct.unpack('<f', struct.pack('<HH', ws[0] & 0xFFFF, ws[1] & 0xFFFF))[0]
    if t in WIDE:
        x = (ws[0] & 0xFFFF) | ((ws[1] & 0xFFFF) << 16)
        return x - (1 << 32) if t == 'DINT' and x >= 1 << 31 else x
    x = ws[0] & 0xFFFF
    return x - 65536 if t in ('INT',) and x > 32767 else x


def width(t):
    return 2 if t.upper() in WIDE else 1


class SlmpMemory:
    def __init__(self, size=65536):
        self.bits = {d: bytearray(size) for d in BITDEV}
        self.words = {d: [0] * size for d in CODES if d not in BITDEV}
        self.size = size

    def read_bits(self, dev, n, cnt):
        return list(self.bits[dev][n:n + cnt])

    def write_bits(self, dev, n, vals):
        for i, v in enumerate(vals):
            self.bits[dev][n + i] = 1 if v else 0

    def read_words(self, dev, n, cnt):
        if dev in BITDEV:                        # 位软元件按字读：16 位一组
            out = []
            for k in range(cnt):
                w = 0
                for b in range(16):
                    if self.bits[dev][n + k * 16 + b]:
                        w |= 1 << b
                out.append(w)
            return out
        return list(self.words[dev][n:n + cnt])

    def write_words(self, dev, n, vals):
        if dev in BITDEV:
            for k, w in enumerate(vals):
                for b in range(16):
                    self.bits[dev][n + k * 16 + b] = (w >> b) & 1
            return
        for i, v in enumerate(vals):
            self.words[dev][n + i] = v & 0xFFFF


class SlmpFace(TcpFace):
    proto = 'slmp'

    def __init__(self, mem: SlmpMemory | None = None, port=5007, xy_octal=False, **kw):
        super().__init__(port=port, **kw)
        self.mem = mem or SlmpMemory()
        self.xy_octal = xy_octal

    def get(self, addr, dtype='BOOL'):
        dev, n, bit = parse(addr, self.xy_octal)
        if dev in BITDEV:
            return bool(self.mem.bits[dev][n])
        if bit is not None:
            return bool((self.mem.words[dev][n] >> bit) & 1)
        return value_of(dtype, self.mem.read_words(dev, n, width(dtype)))

    def set(self, addr, dtype, value):
        dev, n, bit = parse(addr, self.xy_octal)
        if dev in BITDEV:
            self.mem.bits[dev][n] = 1 if value else 0
        elif bit is not None:
            w = self.mem.words[dev][n]
            self.mem.words[dev][n] = (w | (1 << bit)) if value else (w & ~(1 << bit) & 0xFFFF)
        else:
            self.mem.write_words(dev, n, words_of(dtype, value))

    async def handle(self, reader, writer):
        codes = {v: k for k, v in CODES.items()}
        while True:
            hdr = await reader.readexactly(9)
            if hdr[:2] != b'\x50\x00':
                return
            ln = struct.unpack('<H', hdr[7:9])[0]
            body = await reader.readexactly(ln)
            self._tr('rx', hdr + body)
            cmd, sub = struct.unpack('<HH', body[2:6])
            data = body[6:]
            end, out = 0, b''
            try:
                if cmd not in (0x0401, 0x1401) or sub not in (0, 1):
                    end = 0xC059
                else:
                    num = int.from_bytes(data[0:3], 'little')
                    dev = codes.get(data[3])
                    cnt = struct.unpack('<H', data[4:6])[0]
                    if dev is None:
                        end = 0xC05C
                    elif cnt == 0 or num + cnt * (16 if (sub == 0 and dev in BITDEV) else 1) > self.mem.size:
                        end = 0xC056
                    elif cmd == 0x0401 and sub == 1:
                        vals = self.mem.read_bits(dev, num, cnt) if dev in BITDEV else [((self.mem.words[dev][num + i // 16] >> (i % 16)) & 1) for i in range(cnt)]
                        bs = bytearray((cnt + 1) // 2)
                        for i, v in enumerate(vals):
                            if v:
                                bs[i // 2] |= 0x10 if i % 2 == 0 else 0x01
                        out = bytes(bs)
                        self.reads += 1
                    elif cmd == 0x0401:
                        out = b''.join(struct.pack('<H', w) for w in self.mem.read_words(dev, num, cnt))
                        self.reads += 1
                    elif sub == 1:
                        raw = data[6:]
                        vals = [((raw[i // 2] >> (4 if i % 2 == 0 else 0)) & 1) for i in range(cnt)]
                        if dev in BITDEV:
                            self.mem.write_bits(dev, num, vals)
                        else:
                            end = 0xC059
                        self.wrote((dev, num))
                    else:
                        raw = data[6:6 + cnt * 2]
                        self.mem.write_words(dev, num, [struct.unpack('<H', raw[i * 2:i * 2 + 2])[0] for i in range(cnt)])
                        self.wrote((dev, num))
            except (IndexError, struct.error):
                end, out = 0xC061, b''
            resp_tail = struct.pack('<H', end) + (out if end == 0 else bytes([hdr[2], hdr[3], hdr[4], hdr[5], hdr[6]]) + body[2:6])
            resp = b'\xD0\x00' + hdr[2:7] + struct.pack('<H', len(resp_tail)) + resp_tail
            await self.reply(writer, resp)
