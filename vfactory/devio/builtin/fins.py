"""欧姆龙 FINS 驱动（FINS/UDP 或 FINS/TCP，端口 9600）：CP1、CJ2、CS1、NJ/NX（NJ/NX 要在 CPU 里开 FINS 并给变量分配 D/W 区地址）。

地址：D100、D100.05（字的位）、W10、W10.03、H5、CIO20、20.07（不写区名 = CIO）。32 位值低字在前。
UDP：目标节点号默认取 PLC IP 的最后一段，源节点号默认取本机 IP 的最后一段（欧姆龙"自动生成 IP 地址表"的通常做法）。
TCP：节点号由握手自动分配，不用填。
注意：FINS 没有可放心依赖的独立开源实现，本驱动只和按公开手册写的设备面孔、字节向量做过验证，还没在实体 PLC 上验证（首次真机联调清单里有这一项）。
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket
import struct

from ...i18n import _tr
from ..driver import Driver
from ..faces.fins import BIT_CODE, WORD_CODE, parse, value_of, width, words_of
from ..registry import register
from ._util import HOST, merge_spans, port

END = {(0x01, 0x01): '本地节点不在网络里', (0x01, 0x03): '通信控制器错误', (0x02, 0x01): '目标节点不在网络里（检查节点号）', (0x04, 0x01): '命令不支持',
       (0x10, 0x01): '命令太长', (0x11, 0x01): '区域代码不对', (0x11, 0x03): '地址超出范围', (0x21, 0x01): '只读区不能写',
       (0x21, 0x07): 'CPU 运行状态不允许写入'}


def _last_octet(ip):
    try:
        a = ipaddress.ip_address(ip)
        return int(str(a).split('.')[-1]) if a.version == 4 else 0
    except ValueError:
        return 0


class _Udp(asyncio.DatagramProtocol):
    def __init__(self):
        self.waiters = {}
        self.tr = None
        self.lost = None

    def connection_made(self, tr):
        self.tr = tr

    def datagram_received(self, data, addr):
        if len(data) >= 10:
            f = self.waiters.pop(data[9], None)
            if f is not None and not f.done():
                f.set_result(data)

    def error_received(self, exc):
        self.lost = exc

    def connection_lost(self, exc):
        self.lost = exc or ConnectionError('closed')


class FinsDriver(Driver):
    type = 'fins'
    label = '欧姆龙 FINS（UDP / TCP）'
    DEFAULT_PORT = 9600
    CAPS = {'read', 'write', 'trace'}
    CONFIG_SCHEMA = {'type': 'object', 'required': ['host'], 'properties': {
        'host': HOST, 'port': port(9600),
        'transport': {'type': 'string', 'title': '传输方式', 'enum': ['udp', 'tcp'], 'default': 'udp'},
        'dest_node': {'type': 'integer', 'title': 'PLC 节点号（UDP，0 = 取 IP 最后一段）', 'default': 0, 'minimum': 0, 'maximum': 254},
        'src_node': {'type': 'integer', 'title': '本机节点号（UDP，0 = 取本机 IP 最后一段）', 'default': 0, 'minimum': 0, 'maximum': 254}}}
    ADDRESS_HELP = 'D100  D100.05  W10  W10.03  H5  CIO20  20.07'

    @classmethod
    def check_address(cls, address, dtype):
        try:
            area, n, bit = parse(address)
        except ValueError as e:
            return str(e)
        if bit is not None and dtype != 'BOOL':
            return _tr('{a} 是位地址，类型要用 BOOL', a=address)
        if dtype == 'STRING':
            return _tr('FINS 驱动不支持 STRING')
        return ''

    async def open(self):
        host, p = self.host_port(9600)
        self.sid = 0
        self.lock = asyncio.Lock()
        self.udp = str(self.config.get('transport') or 'udp').lower() != 'tcp'
        loop = asyncio.get_running_loop()
        if self.udp:
            self.trp, self.proto = await loop.create_datagram_endpoint(_Udp, remote_addr=(host, p))
            local = self.trp.get_extra_info('sockname')[0]
            self.da1 = int(self.config.get('dest_node') or 0) or _last_octet(self._ip(host))
            self.sa1 = int(self.config.get('src_node') or 0) or _last_octet(local) or 0xEF
        else:
            self.r, self.w = await asyncio.wait_for(asyncio.open_connection(host, p), self.timeout())
            req = b'FINS' + struct.pack('>IIII', 12, 0, 0, 0)
            self.w.write(req)
            await self.w.drain()
            self.tr('tx', req)
            hdr = await asyncio.wait_for(self.r.readexactly(16), self.timeout())
            if hdr[:4] != b'FINS':
                raise ConnectionError(_tr('收到的不是 FINS/TCP 应答'))
            ln, cmd, err = struct.unpack('>III', hdr[4:16])
            body = await asyncio.wait_for(self.r.readexactly(ln - 8), self.timeout())
            self.tr('rx', hdr + body)
            if err:
                raise ConnectionError(_tr('FINS/TCP 握手被拒，错误码 {e}（节点号重复或连接数满）', e=err))
            self.sa1, self.da1 = struct.unpack('>II', body[:8])

    @staticmethod
    def _ip(host):
        try:
            return socket.gethostbyname(host)
        except OSError:
            return host

    async def close(self):
        if getattr(self, 'udp', True):
            t = getattr(self, 'trp', None)
            if t is not None:
                t.close()
            self.trp = None
        else:
            w = getattr(self, 'w', None)
            if w is not None:
                try:
                    w.close()
                except Exception:                    # noqa: BLE001
                    pass
            self.w = None

    async def _cmd(self, mrc, src, params):
        async with self.lock:
            self.sid = (self.sid + 1) & 0xFF
            frame = bytes([0x80, 0, 2, 0, self.da1 & 0xFF, 0, 0, self.sa1 & 0xFF, 0, self.sid, mrc, src]) + params
            if self.udp:
                if self.proto.lost is not None:
                    raise ConnectionError(str(self.proto.lost))
                fut = asyncio.get_running_loop().create_future()
                self.proto.waiters[self.sid] = fut
                self.trp.sendto(frame)
                self.tr('tx', frame)
                try:
                    resp = await asyncio.wait_for(fut, self.timeout())
                except asyncio.TimeoutError:
                    self.proto.waiters.pop(self.sid, None)
                    raise ConnectionError(_tr('PLC 没有应答（检查 IP、节点号、防火墙）'))
            else:
                pkt = b'FINS' + struct.pack('>III', 8 + len(frame), 2, 0) + frame
                self.w.write(pkt)
                await self.w.drain()
                self.tr('tx', pkt)
                raw = b''
                while True:
                    hdr = await asyncio.wait_for(self.r.readexactly(16), self.timeout())
                    ln, cmd, err = struct.unpack('>III', hdr[4:16])
                    body = await asyncio.wait_for(self.r.readexactly(ln - 8), self.timeout())
                    if err:
                        raise ConnectionError(_tr('FINS/TCP 错误码 {e}', e=err))
                    if len(body) >= 10 and body[9] == self.sid:
                        resp, raw = body, hdr + body
                        break
            self.tr('rx', resp if self.udp else raw)          # TCP：记整帧（含 FINS/TCP 头），报文查看和 pcap 才对得上
        if len(resp) < 14:
            raise ConnectionError(_tr('FINS 应答太短'))
        main, sub = resp[12] & 0x7F, resp[13] & 0x3F
        if main or sub:
            raise ValueError(_tr('PLC 返回错误 {m:02X}{s:02X}（{t}）', m=main, s=sub, t=_tr(END[(main, sub)]) if (main, sub) in END else _tr('见 FINS 结束代码表')))
        return resp[14:]

    async def define(self, tags):
        errs = await super().define(tags)
        self.addr, items = {}, []
        for t in tags:
            if t.name in errs:
                continue
            area, n, bit = parse(t.address)
            self.addr[t.name] = (area, n, bit)
            if t.readable:
                items.append((area, n, 1 if (bit is not None or t.dtype == 'BOOL') else width(t.dtype), t.name))
        self.spans = merge_spans(items, gap=16, maxlen=480)
        return errs

    async def poll(self):
        out = []
        for area, s, n, names in self.spans:
            try:
                raw = await self._cmd(1, 1, bytes([WORD_CODE[area]]) + struct.pack('>HBH', s, 0, n))
            except ValueError as e:
                self.sink.log('error', str(e))
                out.extend((name, None, 'bad', None) for name in names)
                continue
            words = [struct.unpack('>H', raw[i * 2:i * 2 + 2])[0] for i in range(n)]
            for name in names:
                _, a, bit = self.addr[name]
                t = self.tags[name]
                if bit is not None or t.dtype == 'BOOL':
                    out.append((name, bool((words[a - s] >> (bit or 0)) & 1), 'good', None))
                else:
                    out.append((name, value_of(t.dtype, words[a - s:a - s + width(t.dtype)]), 'good', None))
        return out

    async def write(self, items):
        errs = {}
        for name, v in items:
            area, n, bit = self.addr[name]
            t = self.tags[name]
            try:
                if bit is not None or t.dtype == 'BOOL':
                    await self._cmd(1, 2, bytes([BIT_CODE[area]]) + struct.pack('>HBH', n, bit or 0, 1) + bytes([1 if v else 0]))
                else:
                    ws = words_of(t.dtype, v)
                    await self._cmd(1, 2, bytes([WORD_CODE[area]]) + struct.pack('>HBH', n, 0, len(ws)) + b''.join(struct.pack('>H', x & 0xFFFF) for x in ws))
            except ValueError as e:
                errs[name] = str(e)
        return errs


register(FinsDriver, 'builtin')
