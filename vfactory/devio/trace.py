"""报文记录：每条连接一个环形缓冲。默认关，打开后 10 分钟自动关（避免长期占内存、拖慢通讯）。

内置驱动在收发处调用 Driver.tr()；适配器用 SDAP 的 trace 消息上报。条目：(墙钟秒, tx|rx, bytes|None, 文本)。
解码文本由驱动给（"读 DB100.DBB0 共 2 字节"）；这里另外对 S7 / Modbus TCP / FINS / SLMP 的帧做一层粗解码，给报文查看器的"协议讲解"栏用。
导出：CSV，或 pcap（以太网 + IPv4 + TCP 外壳，端口按协议：S7 102、Modbus TCP 502、FINS 9600、SLMP 5007；FINS/UDP 用 UDP 外壳），
Wireshark 能按协议解析。别的协议（Modbus RTU、串口、HTTP、MQTT、OPC UA 的文本记录）放在没有登记解析器的端口上，Wireshark 当原始数据显示，
不会被错当成 Modbus TCP / HTTP 解析而报畸形。
"""
from __future__ import annotations

import struct
import time
from collections import deque

from ..i18n import _tr

AUTO_OFF_S = 600.0
PORTS = {'s7': 102, 'modbus_tcp': 502, 'fins': 9600, 'slmp': 5007}
RAW_PORTS = {'modbus_rtu': 40502, 'serial_text': 40001, 'http': 40080, 'mqtt': 41883, 'opcua': 44840}
RAW_PORT = 40999


class Trace:
    def __init__(self, size=2000, proto=''):
        self.buf = deque(maxlen=size)
        self.proto = proto                       # 连接的驱动类型（s7 / modbus_tcp / …）：协议讲解、pcap 端口默认按它
        self.on_until = 0.0
        self.seq = 0

    @property
    def on(self):
        return time.time() < self.on_until

    def enable(self, on=True, seconds=AUTO_OFF_S):
        self.on_until = time.time() + float(seconds) if on else 0.0

    def add(self, direction, data, text=''):
        if not self.on:
            return
        self.seq += 1
        b = data if isinstance(data, (bytes, bytearray)) else None
        if b is None and data is not None and not text:
            text = str(data)
        self.buf.append((time.time(), direction, bytes(b) if b is not None else None, str(text or ''), self.seq))

    def items(self, since=0, limit=500, proto=''):
        proto = proto or self.proto
        out = []
        for t, d, b, txt, seq in self.buf:
            if seq <= since:
                continue
            out.append({'seq': seq, 't': round(t, 3), 'dir': d, 'hex': b.hex(' ') if b is not None else '', 'len': len(b) if b is not None else 0,
                        'text': txt, 'explain': explain(proto, b) if b is not None else ''})
        return out[-limit:]

    def csv(self, proto=''):
        proto = proto or self.proto
        import csv
        import io
        f = io.StringIO()
        w = csv.writer(f)
        w.writerow(['time', 'dir', 'len', 'hex', 'text', 'explain'])
        for it in self.items(limit=10 ** 6, proto=proto):
            w.writerow([time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(it['t'])) + f".{int(it['t'] * 1000) % 1000:03d}", it['dir'], it['len'],
                        it['hex'], it['text'], it['explain']])
        return f.getvalue()

    def pcap(self, proto='') -> bytes:
        """二进制帧 → pcap（DLT_EN10MB）。主程序 10.0.0.1:随机端口 ⇄ 设备 10.0.0.2:协议端口；TCP 序号按字节累计。"""
        proto = proto or self.proto
        port = PORTS.get(proto) or RAW_PORTS.get(proto, RAW_PORT)
        out = [struct.pack('<IHHiIII', 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1)]
        seq = {'tx': 1000, 'rx': 50000}
        ident = 0
        for t, d, b, txt, _ in self.buf:
            if b is None:
                continue
            tx = d == 'tx'
            src, dst = (b'\x0a\x00\x00\x01', b'\x0a\x00\x00\x02') if tx else (b'\x0a\x00\x00\x02', b'\x0a\x00\x00\x01')
            sp, dp = (49152, port) if tx else (port, 49152)
            ident = (ident + 1) & 0xFFFF
            if proto == 'fins' and bytes(b[:4]) != b'FINS':           # FINS/UDP：没有 FINS/TCP 头，用 UDP 外壳
                tcp, ipp = struct.pack('>HHHH', sp, dp, 8 + len(b), 0) + bytes(b), 17
            else:
                s, a = seq['tx' if tx else 'rx'], seq['rx' if tx else 'tx']
                seq['tx' if tx else 'rx'] += len(b)
                tcp, ipp = struct.pack('>HHIIBBHHH', sp, dp, s, a, 0x50, 0x18, 65535, 0, 0) + bytes(b), 6
            ip = struct.pack('>BBHHHBBH4s4s', 0x45, 0, 20 + len(tcp), ident, 0x4000, 64, ipp, 0, src, dst)
            ip = ip[:10] + struct.pack('>H', _csum(ip)) + ip[12:]
            eth = (b'\x02\x00\x00\x00\x00\x02' if tx else b'\x02\x00\x00\x00\x00\x01') + (b'\x02\x00\x00\x00\x00\x01' if tx else b'\x02\x00\x00\x00\x00\x02') + b'\x08\x00'
            frame = eth + ip + tcp
            out.append(struct.pack('<IIII', int(t), int((t % 1) * 1e6), len(frame), len(frame)) + frame)
        return b''.join(out)


def _csum(b):
    if len(b) % 2:
        b += b'\x00'
    s = sum(struct.unpack('>%dH' % (len(b) // 2), b))
    s = (s >> 16) + (s & 0xFFFF)
    s += s >> 16
    return (~s) & 0xFFFF


S7_FN = {0x04: '读变量', 0x05: '写变量', 0xF0: '通讯设置', 0x00: '诊断'}
MB_FN = {1: '读线圈', 2: '读离散输入', 3: '读保持寄存器', 4: '读输入寄存器', 5: '写单个线圈', 6: '写单个寄存器', 15: '写多个线圈', 16: '写多个寄存器'}


def explain(proto, b) -> str:
    """一行协议讲解（教学用，不求完整）。"""
    try:
        if proto == 's7' and len(b) >= 7 and b[0] == 3:
            if b[5] in (0xE0, 0xD0):
                return 'TPKT + COTP ' + (_tr('连接请求 CR') if b[5] == 0xE0 else _tr('连接确认 CC'))
            if len(b) >= 19 and b[7] == 0x32:
                ros = {1: _tr('请求'), 2: _tr('应答'), 3: _tr('应答（带数据）'), 7: _tr('用户数据')}.get(b[8], hex(b[8]))
                fn = b[17] if len(b) > 17 else 0
                plen = struct.unpack('>H', b[13:15])[0]
                return _tr('TPKT + COTP DT + S7 {ros}：{fn}，参数 {plen} 字节，PDU 引用 {pdu}', ros=ros, fn=S7_FN.get(fn, hex(fn)), plen=plen,
                           pdu=struct.unpack('>H', b[11:13])[0])
        if proto in ('modbus_tcp', 'modbus') and len(b) >= 8:
            tid, pid, ln, unit, fn = struct.unpack('>HHHBB', b[:8])
            err = fn & 0x80
            s = _tr('MBAP 事务 {tid} 站号 {unit} 功能码 {fn}（{name}）', tid=tid, unit=unit, fn=fn & 0x7F, name=MB_FN.get(fn & 0x7F, '?'))
            if err and len(b) >= 9:
                s += _tr(' 异常码 {code}', code=f'{b[8]:02d}')
            elif len(b) >= 12 and fn in (1, 2, 3, 4) and ln == 6:
                start, count = struct.unpack('>HH', b[8:12])
                s += _tr(' 起始 {start} 数量 {count}', start=start, count=count)
            return s
        if proto == 'modbus_rtu' and len(b) >= 4:
            return _tr('RTU 站号 {unit} 功能码 {fn}（{name}）CRC {crc}', unit=b[0], fn=b[1] & 0x7F, name=MB_FN.get(b[1] & 0x7F, '?'),
                       crc=f'{b[-2]:02x}{b[-1]:02x}')
        if proto == 'fins' and len(b) >= 12 and b[:4] != b'FINS':
            mrc, src = b[10], b[11]
            what = {(1, 1): _tr('读内存区'), (1, 2): _tr('写内存区')}.get((mrc, src), _tr('其它'))
            s = _tr('FINS/UDP {kind} 目标节点 {dst} 源节点 {node} SID {sid} → FINS 命令 {cmd}（{what}）',
                    kind=_tr('应答') if b[0] & 0x40 else _tr('命令'), dst=b[4], node=b[7], sid=b[9], cmd=f'{mrc:02X}{src:02X}', what=what)
            if b[0] & 0x40 and len(b) >= 14:
                s += _tr(' 结束码 {code}', code=f'{b[12]:02X}{b[13]:02X}')
            return s
        if proto == 'fins' and len(b) >= 16 and b[:4] == b'FINS':
            cmd = struct.unpack('>I', b[8:12])[0]
            if cmd in (0, 1):
                return _tr('FINS/TCP 节点地址{kind}', kind=_tr('请求') if cmd == 0 else _tr('应答'))
            if len(b) >= 28:
                mrc, src = b[26], b[27]
                what = {(1, 1): _tr('读内存区'), (1, 2): _tr('写内存区')}.get((mrc, src), _tr('其它'))
                return _tr('FINS/TCP 帧 → FINS 命令 {cmd}（{what}）', cmd=f'{mrc:02X}{src:02X}', what=what)
        if proto == 'slmp' and len(b) >= 11:
            if b[:2] == b'\x50\x00':
                cmd, sub = struct.unpack('<HH', b[11:15]) if len(b) >= 15 else (0, 0)
                what = {0x0401: _tr('批量读'), 0x1401: _tr('批量写')}.get(cmd, _tr('其它'))
                return _tr('SLMP 3E 请求 命令 {cmd} 子命令 {sub}（{what}）', cmd=f'{cmd:04X}', sub=f'{sub:04X}', what=what)
            if b[:2] == b'\xD0\x00':
                end = struct.unpack('<H', b[9:11])[0]
                return _tr('SLMP 3E 应答 结束码 {end}（{state}）', end=f'{end:04X}', state=_tr('正常') if end == 0 else _tr('异常'))
    except Exception:                                # noqa: BLE001
        return ''
    return ''
