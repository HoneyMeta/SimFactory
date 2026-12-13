"""软 PLC 的 S7 服务端（模式 E，6.0）：组态软件（WinCC、MCGS、触摸屏）按 S7-300/400 建连接、用绝对地址访问软 PLC。

PLC 块参数 s7_server: {port: 102, rack: 0, slot: 1, host: '0.0.0.0'}；空或 port 为 0 = 不开。只对内置软 PLC 生效（外接 PLC 本身就是真 PLC）。

映射（经典 S7comm，S7Face，devio/faces/s7.py）：
  - 带 %I / %Q / %M 地址的变量和程序里直接用的地址 → I / Q / M 区同一位置（%IX0.0 → I0.0，%QW2 → QW2，%MD10 → MD10）；
  - 全部全局变量（不含功能块实例、数组、STRING、LREAL）另外依次排进 DB1（非优化块的排法：BOOL 按位紧排，其余按字节、2 / 4 字节的对齐到偶数），
    排法见 layout()，GET /api/p/<厂>/cells/<块>/plc/s7server/layout.csv 下载给组态软件导入。
    7.0：项目里自己建了非优化的 DB1 时，这张表排到没用过的下一个 DB 号（layout_db()）；项目里的非优化 DB 按自己的号原样可读写。
同步：每次扫描后把 PLC 的 I / Q / M 字节映像、非优化 DB 和 DB1 表推进 S7 映像（I 区是 PLC 读到的输入映像）；客户端写了 Q / M / DB → 下一次
扫描前写进 PLC 内存（一次写入，程序还可以再改它，和真 PLC 一样）；客户端写 I 区会被下一次读输入覆盖（也和真 PLC 一样）。
有客户端连着时登记实时锁（devio/plantio.py）：组态软件连的是一台"真"PLC，不能让仿真忽快忽慢。
服务端只在运行中的工厂里开（PlantIO 管生命周期，见 PlantIO.s7_tick）；推演、实验里的工厂副本没有。
"""
from __future__ import annotations

import csv
import io
import logging

from ..devio.faces.s7 import S7Face, S7Memory
from ..i18n import _tr
from .compiler import tname
from .drivers.s7 import parse_addr
from .st import norm_addr

log = logging.getLogger('vfactory.plc')
DB = 1
SIZE_OF = {'BOOL': 'X', 'BYTE': 'B', 'SINT': 'B', 'USINT': 'B', 'CHAR': 'B', 'INT': 'W', 'UINT': 'W', 'WORD': 'W',
           'DINT': 'D', 'UDINT': 'D', 'DWORD': 'D', 'REAL': 'D', 'TIME': 'D'}
NBYTES = {'X': 0, 'B': 1, 'W': 2, 'D': 4}
DECODE_AS = {'INT': 'INT', 'DINT': 'DINT', 'TIME': 'DINT', 'REAL': 'REAL'}


def iec_to_s7(addr):
    """%IX0.0 → I0.0，%QW2 → QW2，%MD10 → MD10；不是 I / Q / M 或宽度是 L 时返回 ''。"""
    na = norm_addr(str(addr or ''))
    if not na:
        return ''
    _, area, size, n, bit = na
    if area not in ('I', 'Q', 'M') or size not in NBYTES:
        return ''
    return f'{area}{n}.{bit}' if size == 'X' else f'{area}{size}{n}'


class Entry:
    __slots__ = ('name', 'key', 'type', 'size', 's7', 'db', 'iec', 'comment', 'ro')

    def __init__(self, name, key, typ, size, s7='', db='', iec='', comment='', ro=False):
        self.name, self.key, self.type, self.size, self.s7, self.db, self.iec, self.comment = name, key, typ, size, s7, db, iec, comment
        self.ro = ro                                   # 常量：客户端写了也不进 PLC

    @property
    def dt(self):
        return DECODE_AS.get(self.type, 'UINT')

    def row(self):
        return {'name': self.name, 'type': self.type, 'db': self.db, 's7': self.s7, 'iec': self.iec, 'comment': self.comment}


def layout_db(prog):
    """变量表排进哪个 DB：一般是 DB1；项目里自己有非优化的 DB1 时用没用过的下一个号。"""
    own = {d['number'] for d in getattr(prog, 'dbs', None) or [] if not d.get('optimized')}
    if DB not in own:
        return DB
    return max(own) + 1


def layout(prog) -> list:
    """编译结果 → 映射表（Entry 列表，DB1 地址按声明顺序分配）。"""
    out, seen = [], set()
    byte, bit = 0, 0
    dbn = layout_db(prog)
    defs = prog.reg.defs if getattr(prog, 'reg', None) is not None else {}
    for s in prog.syms:
        t = tname(s.type) if not isinstance(s.type, tuple) else ''
        if s.implicit or s.type in defs or isinstance(s.type, tuple) or t not in SIZE_OF:
            continue                                   # 没声明的地址（implicit）在后面按 used_addrs 只排 I / Q / M
        size = SIZE_OF[t]
        if size == 'X':
            db = f'DB{dbn}.DBX{byte}.{bit}'
            bit += 1
            if bit == 8:
                byte, bit = byte + 1, 0
        else:
            if bit:
                byte, bit = byte + 1, 0
            n = NBYTES[size]
            if n > 1 and byte % 2:
                byte += 1
            db = f'DB{dbn}.DB{size}{byte}'
            byte += n
        s7 = iec_to_s7(s.addr or s.key)
        if s7 and NBYTES[parse_addr(s7)[4]] != NBYTES[size]:      # 地址宽度和类型不一致（例如 INT 放在 %IX）：只进 DB1
            s7 = ''
        out.append(Entry(s.name, s.key, t, size, s7, db, s.addr or '', s.comment or '', ro=bool(s.constant)))
        seen.add(s.key)
    for a, t in (prog.used_addrs or {}).items():                 # 程序里直接用的地址（没有声明变量）
        if a in seen:
            continue
        t = tname(t)
        s7 = iec_to_s7(a)
        if not s7 or t not in SIZE_OF:
            continue
        out.append(Entry(a, a, t, SIZE_OF[t], s7, '', a, ''))
    return out


def db_size(entries):
    end = 0
    for e in entries:
        if e.db:
            _a, _db, b, _bit, sz = parse_addr(e.db)
            end = max(end, b + max(1, NBYTES[sz]))
    return max(16, end + (end % 2))


def layout_csv(prog) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([_tr('名称'), _tr('类型'), _tr('DB 地址'), _tr('I/Q/M 地址'), _tr('IEC 地址'), _tr('说明')])
    for e in layout(prog):
        w.writerow([e.name, e.type, e.db, e.s7, e.iec, e.comment])
    return '﻿' + buf.getvalue()


class PlcS7Server:
    """一台软 PLC 的 S7 服务端。pull / push 由 PlcStation._scan 在扫描前后调用。"""

    def __init__(self, bid, port=102, rack=0, slot=1, host='0.0.0.0'):
        self.bid = bid
        self.key = (int(port), int(rack), int(slot), str(host))
        self.mem = S7Memory()
        self.face = S7Face(mem=self.mem, port=int(port), rack=int(rack), slot=int(slot), host=host, on_write=self._wrote)
        self.entries: list = []
        self.prog = None
        self.db = DB
        self.snap = None
        self.dirty = False
        self.error = ''
        self.started = False
        self.client_writes = 0

    async def start(self):
        try:
            await self.face.start()
            self.started = True
            self.error = ''
            log.info('PLC %s S7 server on %s:%s', self.bid, self.face.host, self.face.port)
        except OSError as e:
            self.error = f'{type(e).__name__}: {e}'
            log.warning('PLC %s S7 server failed: %s', self.bid, self.error)

    async def stop(self):
        self.started = False
        await self.face.stop()

    @property
    def clients(self):
        return self.face.clients if self.started else 0

    def _wrote(self, what):
        self.dirty = True
        self.client_writes += 1

    def _relayout(self, plc):
        if plc.prog is not self.prog:
            self.prog = plc.prog
            self.entries = layout(plc.prog) if plc.prog is not None else []
            for k in [k for k in self.mem.areas if k[0] == 0x84]:
                self.mem.areas.pop(k, None)
                if self.snap is not None:              # DB 换了排法，旧快照对不上；I / Q / M 按地址，客户端刚写的照样认
                    self.snap.pop(k, None)
            self.db = layout_db(plc.prog) if plc.prog is not None else DB
            self.mem.declare_db(self.db, db_size(self.entries))
            self.ro_bytes = set()                      # 常量占的 Q / M 字节：客户端写了也不进 PLC
            for e in self.entries:
                if e.ro and e.s7:
                    a, _db, b, _bit, sz = parse_addr(e.s7)
                    for i in range(max(1, NBYTES[sz])):
                        self.ro_bytes.add((a, b + i))

    def _changed(self, addr):
        a, db, byte, bit, size = parse_addr(addr)
        k = (a, db if a == 0x84 else 0)
        cur, old = self.mem.areas.get(k), (self.snap or {}).get(k)
        if cur is None or old is None:
            return False
        if size == 'X':
            return ((cur[byte] ^ old[byte]) >> bit) & 1 == 1
        n = NBYTES[size]
        return cur[byte:byte + n] != old[byte:byte + n]

    def pull(self, plc):
        """客户端写过的 Q / M / DB → PLC 内存（扫描前）。"""
        if not self.dirty or plc.prog is None or plc.mem is None:
            return
        self.dirty = False
        self._relayout(plc)
        if self.snap is None:
            return
        from .runtime import _coerce
        pm = plc.mem
        ro = getattr(self, 'ro_bytes', set())
        for k, cur in self.mem.areas.items():          # Q / M 和项目里的非优化 DB：按字节，客户端改了哪个字节就写哪个
            if k[0] == 0x81 or k == (0x84, self.db):
                continue
            old = self.snap.get(k)
            dst = pm.A.get(k)
            if old is None or dst is None or len(old) != len(cur):
                continue
            for i in range(min(len(cur), len(dst))):
                if cur[i] != old[i] and (k[0], i) not in ro:
                    dst[i] = cur[i]
        for e in self.entries:                         # DB1 表：按变量
            if e.ro or not e.db or not self._changed(e.db):
                continue
            try:
                v = self.mem.get(e.db, e.dt)
                plc._poke(e.key, _coerce(e.type, v))
            except (TypeError, ValueError, KeyError):
                pass

    def push(self, plc):
        """PLC 内存 → S7 映像（扫描后），并记下快照（下次 pull 比较哪些是客户端改的）。"""
        if plc.prog is None or plc.mem is None:
            return
        self._relayout(plc)
        pm, prog = plc.mem, plc.prog
        for k, b in pm.A.items():                      # I / Q / M 字节映像和非优化 DB 原样
            if k == (0x84, self.db):
                continue
            dst = self.mem.areas.get(k)
            if dst is None or len(dst) != len(b):
                self.mem.areas[k] = dst = bytearray(len(b))
            dst[:] = b
        for e in self.entries:
            if not e.db:
                continue
            x = prog.get(pm, e.key)
            if x is None:
                continue
            try:
                self.mem.set(e.db, e.dt if e.type != 'BOOL' else 'BOOL', x)
            except (TypeError, ValueError, OverflowError):
                pass
        self.snap = {k: bytes(b) for k, b in self.mem.areas.items()}

    def view(self):
        return {'port': self.face.port, 'host': self.face.host, 'rack': self.face.rack, 'slot': self.face.slot, 'started': self.started,
                'error': self.error, 'clients': self.clients, 'entries': len(self.entries), 'reads': self.face.reads, 'writes': self.client_writes}


def config_of(station):
    """PLC 块的 s7_server 参数 → (port, rack, slot, host) 或 None。"""
    c = station.cfg.get('s7_server')
    if not isinstance(c, dict) or c.get('enabled') is False:
        return None
    try:
        port = int(c.get('port') or 0)
    except (TypeError, ValueError):
        return None
    if port <= 0:
        return None
    return port, int(c.get('rack') or 0), int(c.get('slot') if c.get('slot') not in (None, '') else 1), str(c.get('host') or '0.0.0.0')


def of(station):
    """运行中工厂里这台 PLC 的 S7 服务端；副本、没开时 None。"""
    from .. import devio
    pio = devio.of(station.plant)
    s7 = getattr(pio, 's7', None) if pio is not None else None
    return s7.get(station.id) if s7 else None
