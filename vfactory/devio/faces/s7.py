"""S7 服务端面孔（经典 S7comm，ISO-on-TCP 102）。

支持：COTP 连接请求 / 确认、通讯设置（协商 PDU）、读变量、写变量（多项）；位、字节、字、双字、实数，I / Q / M / DBn 区。
不支持：S7comm-plus（S7-1200/1500 的符号访问）、块上传下载、SZL 诊断（回"功能不支持"）。
组态软件（WinCC、触摸屏）按 S7-300/400 建连接、用绝对地址即可访问。

内存：S7Memory 按 (区代码, DB 号) 存字节；DB 要先声明（declare_db）才存在，读不存在的 DB 返回 0x0A"对象不存在"，和真 PLC 一样。
"""
from __future__ import annotations

import asyncio
import struct

from ...plc.drivers.s7 import AREA, SIZE, decode, encode, parse_addr
from .base import TcpFace

TS_BYTES = {1: 1, 2: 1, 3: 1, 4: 2, 5: 2, 6: 4, 7: 4, 8: 4, 0x1C: 2, 0x1D: 2}
AREA_SIZE = {0x81: 1024, 0x82: 1024, 0x83: 8192}


class S7Error(Exception):
    def __init__(self, code):
        super().__init__(hex(code))
        self.code = code


class S7Memory:
    def __init__(self, dbs=None, db_size=1024):
        self.areas: dict = {(a, 0): bytearray(n) for a, n in AREA_SIZE.items()}
        self.db_size = db_size
        for d in dbs or ():
            self.declare_db(d)

    def declare_db(self, db, size=None):
        key = (0x84, int(db))
        if key not in self.areas:
            self.areas[key] = bytearray(size or self.db_size)
        return self.areas[key]

    def _buf(self, area, db):
        b = self.areas.get((area, db if area == 0x84 else 0))
        if b is None:
            raise S7Error(0x0A)
        return b

    def read(self, area, db, start, n) -> bytes:
        b = self._buf(area, db)
        if start < 0 or start + n > len(b):
            raise S7Error(0x05)
        return bytes(b[start:start + n])

    def write(self, area, db, start, data):
        b = self._buf(area, db)
        if start < 0 or start + len(data) > len(b):
            raise S7Error(0x05)
        b[start:start + len(data)] = data

    def write_bit(self, area, db, byte, bit, v):
        b = self._buf(area, db)
        if byte < 0 or byte >= len(b):
            raise S7Error(0x05)
        if v:
            b[byte] |= 1 << bit
        else:
            b[byte] &= ~(1 << bit) & 0xFF

    # 按地址字符串读写（实训台、软 PLC 映射用）
    def get(self, addr, dtype='BOOL'):
        a, db, byte, bit, size = parse_addr(addr)
        if a == 0x84:
            self.declare_db(db)
        if size == 'X':
            return bool((self.read(a, db, byte, 1)[0] >> bit) & 1)
        return decode(dtype.upper(), size, self.read(a, db, byte, SIZE[size]))

    def set(self, addr, dtype, value):
        a, db, byte, bit, size = parse_addr(addr)
        if a == 0x84:
            self.declare_db(db)
        if size == 'X':
            self.write_bit(a, db, byte, bit, bool(value))
        else:
            self.write(a, db, byte, encode(dtype.upper(), size, value))


class S7Face(TcpFace):
    proto = 's7'

    def __init__(self, mem: S7Memory | None = None, port=102, rack=0, slot=1, pdu=480, **kw):
        super().__init__(port=port, **kw)
        self.mem = mem or S7Memory()
        self.rack, self.slot = rack, slot
        self.max_pdu = pdu
        self.on_read = None

    def get(self, addr, dtype='BOOL'):
        return self.mem.get(addr, dtype)

    def set(self, addr, dtype, value):
        self.mem.set(addr, dtype, value)

    async def handle(self, reader, writer):
        pdu = self.max_pdu
        while True:
            hdr = await reader.readexactly(4)
            if hdr[0] != 3:
                return
            n = struct.unpack('>H', hdr[2:4])[0]
            body = await reader.readexactly(n - 4)
            self._tr('rx', hdr + body)
            if len(body) < 2:
                return
            typ = body[1]
            if typ == 0xE0:                                    # COTP CR → CC（参数原样回）
                params = body[7:]
                cc = bytes([len(body) - 1, 0xD0, body[4], body[5], 0x00, 0x01, 0x00]) + params
                await self.reply(writer, struct.pack('>BBH', 3, 0, len(cc) + 4) + cc, 'COTP CC')
                continue
            if typ != 0xF0 or len(body) < 3:
                continue
            s7 = body[3:]
            if len(s7) < 10 or s7[0] != 0x32:
                return
            ros = s7[1]
            ref = struct.unpack('>H', s7[4:6])[0]
            plen, dlen = struct.unpack('>HH', s7[6:10])
            params = s7[10:10 + plen]
            data = s7[10 + plen:10 + plen + dlen]
            if ros != 1 or not params:
                await self._send(writer, ref, b'', b'', err=(0x81, 0x04), ros=7 if ros == 7 else 3, func=params[:1] if params else b'\x00')
                continue
            fn = params[0]
            if fn == 0xF0:
                want = struct.unpack('>H', params[6:8])[0] if len(params) >= 8 else 240
                pdu = max(240, min(want, self.max_pdu))
                await self._send(writer, ref, bytes([0xF0, 0, 0, 1, 0, 1]) + struct.pack('>H', pdu), b'', text=f'setup pdu={pdu}')
            elif fn == 0x04:
                await self._read(writer, ref, params)
            elif fn == 0x05:
                await self._write(writer, ref, params, data)
            else:
                await self._send(writer, ref, params[:2], b'', err=(0x81, 0x04))

    async def _send(self, writer, ref, params, data, err=(0, 0), ros=3, func=None, text=''):
        hdr = struct.pack('>BBHHHH', 0x32, ros, 0, ref, len(params), len(data)) + bytes(err)
        s7 = hdr + params + data
        out = bytes([2, 0xF0, 0x80]) + s7
        await self.reply(writer, struct.pack('>BBH', 3, 0, len(out) + 4) + out, text)

    @staticmethod
    def _items(params):
        cnt = params[1]
        out, pos = [], 2
        for _ in range(cnt):
            it = params[pos:pos + 12]
            pos += 12
            if len(it) < 12 or it[0] != 0x12:
                out.append(None)
                continue
            ts = it[3]
            count, db = struct.unpack('>HH', it[4:8])
            area = it[8]
            addr = int.from_bytes(it[9:12], 'big')
            out.append((ts, count, db, area, addr))
        return out

    async def _read(self, writer, ref, params):
        items = self._items(params)
        data = b''
        for k, it in enumerate(items):
            if it is None:
                part = bytes([0x05, 0x00, 0, 0])
            else:
                ts, count, db, area, addr = it
                try:
                    if ts == 1:
                        v = (self.mem.read(area, db, addr >> 3, 1)[0] >> (addr & 7)) & 1
                        part = bytes([0xFF, 0x03]) + struct.pack('>H', 1) + bytes([v])
                    else:
                        nb = TS_BYTES.get(ts)
                        if nb is None:
                            raise S7Error(0x06)
                        nb *= count
                        b = self.mem.read(area, db, addr >> 3, nb)
                        part = bytes([0xFF, 0x04]) + struct.pack('>H', nb * 8) + b
                except S7Error as e:
                    part = bytes([e.code, 0x00, 0, 0])
            if k < len(items) - 1 and len(part) % 2:
                part += b'\x00'
            data += part
        self.reads += 1
        await self._send(writer, ref, bytes([0x04, len(items)]), data, text=f'read {len(items)} items')

    async def _write(self, writer, ref, params, data):
        items = self._items(params)
        codes, pos = [], 0
        for k, it in enumerate(items):
            if pos + 4 > len(data):
                codes.append(0x05)
                continue
            ts_d = data[pos + 1]
            ln = struct.unpack('>H', data[pos + 2:pos + 4])[0]
            nb = (ln + 7) // 8 if ts_d in (3, 4, 5) else ln
            val = data[pos + 4:pos + 4 + nb]
            pos += 4 + nb + (nb % 2 if k < len(items) - 1 else 0)
            if it is None:
                codes.append(0x05)
                continue
            ts, count, db, area, addr = it
            try:
                if ts == 1:
                    self.mem.write_bit(area, db, addr >> 3, addr & 7, bool(val[0] & 1) if val else False)
                else:
                    self.mem.write(area, db, addr >> 3, val)
                codes.append(0xFF)
                self.wrote((area, db, addr >> 3))
            except S7Error as e:
                codes.append(e.code)
        await self._send(writer, ref, bytes([0x05, len(items)]), bytes(codes), text=f'write {len(items)} items')


def area_code(name):
    return AREA[name.upper()]


__all__ = ['S7Face', 'S7Memory', 'S7Error', 'area_code', 'asyncio']
