"""欧姆龙 FINS 服务端面孔（FINS/TCP，端口 9600；同时听 UDP 9600）+ 共用编解码（驱动 builtin/fins.py 也用）。

支持：节点地址握手（TCP）、内存区读 0101、内存区写 0102；字区 CIO / W / H / D（A 区只读不做），位访问（D100.05）。
地址写法：D100、D100.05、W10、W10.03、H5、CIO20、20.07（不写区名 = CIO）。32 位值低字在前（欧姆龙习惯）。
注意：FINS 没有可放心依赖的独立开源实现，本面孔只用按公开手册写的字节向量交叉验证（tests/faces_cross.py）。
"""
from __future__ import annotations

import asyncio
import re
import struct

from ...i18n import _tr
from .base import TcpFace

WORD_CODE = {'CIO': 0xB0, 'W': 0xB1, 'H': 0xB2, 'D': 0x82}
BIT_CODE = {'CIO': 0x30, 'W': 0x31, 'H': 0x32, 'D': 0x02}
_ADDR = re.compile(r'^(CIO|DM|D|W|H|WR|HR)?\s*(\d+)(?:\.(\d{1,2}))?$', re.I)
WIDE = {'DINT', 'UDINT', 'DWORD', 'REAL'}


def parse(addr):
    m = _ADDR.match(str(addr or '').strip().upper())
    if not m:
        raise ValueError(_tr('FINS 地址写法不对：{a}（例：D100、D100.05、W10.03、H5、CIO20.07）', a=addr))
    area = {'DM': 'D', 'WR': 'W', 'HR': 'H', None: 'CIO', '': 'CIO'}.get(m.group(1), m.group(1))
    n = int(m.group(2))
    bit = int(m.group(3)) if m.group(3) is not None else None
    if bit is not None and bit > 15:
        raise ValueError(_tr('FINS 位号只能是 00–15：{a}', a=addr))
    return area, n, bit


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
    return x - 65536 if t == 'INT' and x > 32767 else x


def width(t):
    return 2 if t.upper() in WIDE else 1


class FinsMemory:
    def __init__(self, size=32768):
        self.size = size
        self.areas = {a: [0] * size for a in WORD_CODE}

    def read(self, area, n, cnt):
        return self.areas[area][n:n + cnt]

    def write(self, area, n, vals):
        for i, v in enumerate(vals):
            self.areas[area][n + i] = v & 0xFFFF


def frame_header(icf, dna, da1, da2, sna, sa1, sa2, sid):
    return bytes([icf, 0, 2, dna, da1, da2, sna, sa1, sa2, sid])


class FinsFace(TcpFace):
    proto = 'fins'

    def __init__(self, mem: FinsMemory | None = None, port=9600, node=1, udp=True, **kw):
        super().__init__(port=port, **kw)
        self.mem = mem or FinsMemory()
        self.node = node
        self.udp = udp
        self._next_client = 0x80
        self.udp_tr = None

    def get(self, addr, dtype='BOOL'):
        area, n, bit = parse(addr)
        if bit is not None or dtype.upper() == 'BOOL':
            return bool((self.mem.areas[area][n] >> (bit or 0)) & 1)
        return value_of(dtype, self.mem.read(area, n, width(dtype)))

    def set(self, addr, dtype, value):
        area, n, bit = parse(addr)
        if bit is not None or dtype.upper() == 'BOOL':
            w = self.mem.areas[area][n]
            b = bit or 0
            self.mem.areas[area][n] = (w | (1 << b)) if value else (w & ~(1 << b) & 0xFFFF)
        else:
            self.mem.write(area, n, words_of(dtype, value))

    async def start(self):
        await super().start()
        if self.udp:
            loop = asyncio.get_running_loop()
            face = self

            class P(asyncio.DatagramProtocol):
                def connection_made(self, tr):
                    self.tr = tr

                def datagram_received(self, data, addr):
                    resp = face.command(data)
                    if resp is not None and not face.fault.get('drop'):
                        self.tr.sendto(resp, addr)
            try:
                self.udp_tr, _ = await loop.create_datagram_endpoint(P, local_addr=(self.host, self.port))
            except OSError:
                self.udp_tr = None
        return self

    async def stop(self):
        if self.udp_tr is not None:
            self.udp_tr.close()
        await super().stop()

    def command(self, f: bytes):
        """一帧 FINS 命令 → 应答帧（UDP 和 TCP 共用）。"""
        if len(f) < 12:
            return None
        icf, dna, da1, da2, sna, sa1, sa2, sid = f[0], f[3], f[4], f[5], f[6], f[7], f[8], f[9]
        mrc, src = f[10], f[11]
        p = f[12:]
        head = frame_header(0xC0, sna, sa1, sa2, dna, da1, da2, sid) + bytes([mrc, src])
        try:
            if (mrc, src) not in ((1, 1), (1, 2)):
                return head + b'\x04\x01'
            code = p[0]
            n = struct.unpack('>H', p[1:3])[0]
            bit = p[3]
            cnt = struct.unpack('>H', p[4:6])[0]
            words = {v: k for k, v in WORD_CODE.items()}
            bits = {v: k for k, v in BIT_CODE.items()}
            if code in words:
                area = words[code]
                if cnt == 0 or n + cnt > self.mem.size:
                    return head + b'\x11\x03'
                if src == 1:
                    self.reads += 1
                    return head + b'\x00\x00' + b''.join(struct.pack('>H', w) for w in self.mem.read(area, n, cnt))
                data = p[6:6 + cnt * 2]
                self.mem.write(area, n, [struct.unpack('>H', data[i * 2:i * 2 + 2])[0] for i in range(cnt)])
                self.wrote((area, n))
                return head + b'\x00\x00'
            if code in bits:
                area = bits[code]
                if bit > 15 or cnt == 0 or n >= self.mem.size:
                    return head + b'\x11\x03'
                out = b''
                for i in range(cnt):
                    w, b = n + (bit + i) // 16, (bit + i) % 16
                    if src == 1:
                        out += bytes([(self.mem.areas[area][w] >> b) & 1])
                    else:
                        v = p[6 + i]
                        cur = self.mem.areas[area][w]
                        self.mem.areas[area][w] = (cur | (1 << b)) if v else (cur & ~(1 << b) & 0xFFFF)
                if src == 2:
                    self.wrote((area, n))
                else:
                    self.reads += 1
                return head + b'\x00\x00' + out
            return head + b'\x11\x01'
        except (IndexError, struct.error):
            return head + b'\x10\x01'

    async def handle(self, reader, writer):
        while True:
            hdr = await reader.readexactly(8)
            if hdr[:4] != b'FINS':
                return
            ln = struct.unpack('>I', hdr[4:8])[0]
            body = await reader.readexactly(ln)
            self._tr('rx', hdr + body)
            cmd = struct.unpack('>I', body[0:4])[0]
            if cmd == 0:                                   # 节点地址请求
                client = struct.unpack('>I', body[8:12])[0] if len(body) >= 12 else 0
                if client == 0:
                    client = self._next_client
                    self._next_client = 0x80 if self._next_client >= 0xFE else self._next_client + 1
                out = struct.pack('>IIII', 1, 0, client, self.node)
                await self.reply(writer, b'FINS' + struct.pack('>I', len(out)) + out)
            elif cmd == 2:
                resp = self.command(body[8:])
                if resp is not None:
                    out = struct.pack('>II', 2, 0) + resp
                    await self.reply(writer, b'FINS' + struct.pack('>I', len(out)) + out)
            else:
                out = struct.pack('>II', 3, 3)
                await self.reply(writer, b'FINS' + struct.pack('>I', len(out)) + out)
