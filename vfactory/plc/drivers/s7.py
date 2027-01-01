"""西门子 S7 外接驱动：自带最小 S7comm 客户端（ISO-on-TCP，端口 102），不依赖 snap7（LGPL 动态库）。

支持：COTP 连接（rack/slot）、通讯设置（协商 PDU）、读写 I/Q/M/DB 区（位、字节、字、双字，多项合并请求）、
读系统状态表（SZL：CPU 订货号、固件版本、运行状态，连接测试用）。
协议 plcsim（7.0）也用这个驱动：PLCSIM Advanced 的 S7-1500 实例（通讯方式 TCP/IP）就是网上的一台 S7 PLC；
实例的 I 区可以写，写进去的值不会被冲掉，所以传感器直接写 I、执行器读 Q。
plcsim 下 REAL 类型的 I/O 可以映射到字地址（IW/QW）：按模拟量满量程 27648 换算（默认 0~27648 ↔ 0~100，I/O 里的 scale 可改）。
地址写法（博途风格，也接受德文 E/A）：I0.0  Q0.1  M10.2  IB0  IW64  ID0  QW64  MW10  MD20  DB1.DBX0.0  DB1.DBB0  DB1.DBW2  DB1.DBD4
类型：BOOL ↔ 位；INT ↔ 字（16 位有符号）；DINT ↔ 双字；REAL ↔ 双字（IEEE754）。字节序大端（和 S7 一致）。
限制：
  - S7-1200/1500 要在博途里打开"允许来自远程对象的 PUT/GET 通信访问"，并且只能访问"非优化"的 DB（取消"优化的块访问"）；
  - 实体 PLC 的输入区 I 每个周期被硬件输入刷新，往 I 区写只对没有硬件模块的地址有效；PLCSIM Advanced 可以写 I 区。
    稳妥的做法是传感器映射到 M 区或 DB 区，在 PLC 程序里使用；
  - 只用了 S7comm（经典协议），不支持 S7comm-plus 的加密访问，不支持 S7-200/LOGO 的 TSAP 变体以外的自定义 TSAP（可在配置里填 local_tsap / remote_tsap）。
"""
from ...i18n import _tr
import asyncio
import re
import struct
import time

from ..external import PollingDriver

from ..addr import AREA, SIZE, decode, encode, parse_s7 as parse_addr  # noqa: E402,F401  shared with the soft PLC image (7.0)

RET = {0xFF: '成功', 0x01: '硬件错误', 0x03: '没有访问权限（检查 PUT/GET 设置）', 0x05: '地址超出范围', 0x06: '数据类型不支持', 0x07: '数据类型不一致',
       0x0A: '对象不存在（DB 不存在或是优化访问的 DB）'}


class S7Error(Exception):
    pass


class S7Refused(S7Error):
    """The whole request was turned down (error class in the header), not a single item: nothing works on this connection."""


class S7Client:
    def __init__(self, host, port=102, rack=0, slot=1, timeout=3.0, local_tsap=0x0100, remote_tsap=None):
        self.host, self.port, self.rack, self.slot, self.timeout = host, port, rack, slot, timeout
        self.local_tsap = local_tsap
        self.remote_tsap = remote_tsap if remote_tsap is not None else (0x0100 | (rack * 0x20 + slot))
        self.r = self.w = None
        self.pdu = 240
        self.ref = 0

    async def connect(self):
        self.r, self.w = await asyncio.wait_for(asyncio.open_connection(self.host, self.port), self.timeout)
        lt, rt = self.local_tsap, self.remote_tsap
        cotp = bytes([0x11, 0xE0, 0, 0, 0, 1, 0, 0xC0, 1, 0x0A, 0xC1, 2, lt >> 8, lt & 0xFF, 0xC2, 2, rt >> 8, rt & 0xFF])
        try:
            await self._send_raw(cotp)
            resp = await self._recv_raw()
            if len(resp) < 2 or resp[1] != 0xD0:
                raise S7Error(_tr('PLC 拒绝了连接（检查 rack/slot：S7-1200/1500 是 0/1，S7-300 是 0/2）'))
            params = bytes([0xF0, 0, 0, 1, 0, 1]) + struct.pack('>H', 960)
            r = await self._job(params, b'')
        except asyncio.TimeoutError:
            raise
        except (OSError, EOFError) as e:             # the port is open, but the PLC hangs up during the handshake
            raise S7Error(_tr('连上后对方马上断开：可能是机架 / 槽号不对（S7-1200/1500 是 0/1，S7-300 是 0/2），也可能是 PLC 的连接数用完了')) from e
        p = r['params']
        if len(p) >= 8:
            self.pdu = struct.unpack('>H', p[6:8])[0]

    async def close(self):
        if self.w is not None:
            try:
                self.w.close()
            except Exception:
                pass
        self.r = self.w = None

    async def _send_raw(self, payload):
        self.w.write(struct.pack('>BBH', 3, 0, len(payload) + 4) + payload)
        await self.w.drain()

    async def _recv_raw(self):
        hdr = await asyncio.wait_for(self.r.readexactly(4), self.timeout)
        if hdr[0] != 3:
            raise S7Error(_tr('收到的不是 ISO-on-TCP 报文'))
        n = struct.unpack('>H', hdr[2:4])[0]
        return await asyncio.wait_for(self.r.readexactly(n - 4), self.timeout)

    async def _job(self, params, data):
        self.ref = (self.ref + 1) & 0xFFFF
        s7 = struct.pack('>BBHHHH', 0x32, 1, 0, self.ref, len(params), len(data)) + params + data
        await self._send_raw(bytes([2, 0xF0, 0x80]) + s7)
        resp = await self._recv_raw()
        if len(resp) < 3 or resp[1] != 0xF0:
            raise S7Error(_tr('收到的不是 COTP 数据报文'))
        s = resp[3:]
        if len(s) < 12 or s[0] != 0x32:
            raise S7Error(_tr('收到的不是 S7 报文'))
        rosctr = s[1]
        if rosctr not in (2, 3):
            raise S7Error(_tr('S7 应答类型不对：{rosctr}', rosctr=rosctr))
        plen, dlen = struct.unpack('>HH', s[6:10])
        ec, eco = s[10], s[11]
        if (ec, eco) == (0x81, 0x04) and params[:1] in (b'\x04', b'\x05'):
            raise S7Refused(_tr('PLC 不允许读写（0x81 0x04）：在 CPU 属性的"连接机制"里打开"允许来自远程对象的 PUT/GET 通信访问"，再下载一次'))
        if ec or eco:
            raise S7Refused(_tr('S7 错误 class=0x{ec:02X} code=0x{eco:02X}', ec=ec, eco=eco))
        return {'params': s[12:12 + plen], 'data': s[12 + plen:12 + plen + dlen]}

    @staticmethod
    def _item(area, db, start_bit, count, tsize):
        return bytes([0x12, 0x0A, 0x10, tsize]) + struct.pack('>HH', count, db) + bytes([area]) + (start_bit & 0xFFFFFF).to_bytes(3, 'big')

    async def read_multi(self, reqs, strict=True):
        """reqs [(区, DB, 起始字节, 字节数)] → [bytes]。按 PDU 大小分批。strict=False：读不了的那一项放一个 S7Error，其余照常返回。"""
        out = []
        i = 0
        while i < len(reqs):
            batch, size = [], 0
            while i < len(reqs) and len(batch) < 18:
                a, db, st, n = reqs[i]
                if n + 5 + size + 19 > self.pdu and batch:
                    break
                if n + 18 > self.pdu:
                    raise S7Error(_tr('一次读取 {n} 字节超过 PDU 大小 {pdu}，请缩小地址范围', n=n, pdu=self.pdu))
                batch.append(reqs[i])
                size += n + 5
                i += 1
            params = bytes([4, len(batch)]) + b''.join(self._item(a, db, st * 8, n, 0x02) for a, db, st, n in batch)
            r = await self._job(params, b'')
            d = r['data']
            pos = 0
            for k, (a, db, st, n) in enumerate(batch):
                if pos + 4 > len(d):
                    raise S7Error(_tr('读应答长度不对'))
                rc, ts = d[pos], d[pos + 1]
                ln = struct.unpack('>H', d[pos + 2:pos + 4])[0]
                if rc != 0xFF:
                    e = S7Error(_tr('读 {v}{st} 失败：{get}', v=_area_name(a, db), st=st, get=ret_text(rc, a)))
                    if strict:
                        raise e
                    out.append(e)
                    pos += 4                         # a refused item has no data
                    continue
                nb = ln // 8 if ts in (4, 5) else max(1, (ln + 7) // 8) if ts == 3 else ln
                out.append(bytes(d[pos + 4:pos + 4 + nb]))
                pos += 4 + nb + (nb % 2 if k < len(batch) - 1 else 0)
        return out

    async def write_multi(self, items, errors=None):
        """items [(区, DB, 起始字节, 位或None, bytes)]，位写入时 bytes 是 b'\\x00'/b'\\x01'。
        每个报文最多 10 项，全部报文都会发出去：一项被拒不影响其他项。errors 给一个字典时填 {第几项: 错误}，不给就在最后抛第一个错误。"""
        i, bad = 0, {} if errors is None else errors
        while i < len(items):
            first, batch = i, items[i:i + 10]
            i += 10
            params = bytes([5, len(batch)])
            data = b''
            for k, (a, db, st, bit, val) in enumerate(batch):
                if bit is not None:
                    params += self._item(a, db, st * 8 + bit, 1, 0x01)
                    part = bytes([0, 3]) + struct.pack('>H', 1) + val[:1]
                else:
                    params += self._item(a, db, st * 8, len(val), 0x02)
                    part = bytes([0, 4]) + struct.pack('>H', len(val) * 8) + val
                if k < len(batch) - 1 and len(part) % 2:
                    part += b'\x00'
                data += part
            r = await self._job(params, data)
            d = r['data']
            for k, (a, db, st, bit, val) in enumerate(batch):
                if k < len(d) and d[k] != 0xFF:
                    bad[first + k] = _tr('写 {v}{st}{v2} 失败：{get}', v=_area_name(a, db), st=st, v2="." + str(bit) if bit is not None else "",
                                         get=ret_text(d[k], a))
        if bad and errors is None:
            raise S7Error(next(iter(bad.values())))

    async def read_szl(self, szl_id, index=0):
        """读系统状态表（userdata 报文，功能组 4 子功能 1）→ [每条记录的 bytes]。只取第一包（订货号、运行状态都在第一包里）。"""
        self.ref = (self.ref + 1) & 0xFFFF
        params = bytes([0x00, 0x01, 0x12, 0x04, 0x11, 0x44, 0x01, 0x00])
        data = bytes([0xFF, 0x09]) + struct.pack('>HHH', 4, szl_id, index)
        await self._send_raw(bytes([2, 0xF0, 0x80]) + struct.pack('>BBHHHH', 0x32, 7, 0, self.ref, len(params), len(data)) + params + data)
        resp = await self._recv_raw()
        s = resp[3:]
        if len(resp) < 3 or resp[1] != 0xF0 or len(s) < 10 or s[0] != 0x32 or s[1] != 7:
            raise S7Error(_tr('读系统状态表 {id} 失败：应答不对', id=f'{szl_id:04X}'))
        plen, dlen = struct.unpack('>HH', s[6:10])
        par, d = s[10:10 + plen], s[10 + plen:10 + plen + dlen]
        if len(par) >= 12 and (par[10] or par[11]):
            raise S7Error(_tr('读系统状态表 {id} 失败：错误码 0x{c}', id=f'{szl_id:04X}', c=f'{par[10]:02X}{par[11]:02X}'))
        if len(d) < 12 or d[0] != 0xFF:
            raise S7Error(_tr('读系统状态表 {id} 失败：{get}', id=f'{szl_id:04X}', get=RET.get(d[0], hex(d[0])) if d else '-'))
        size, n = struct.unpack('>HH', d[8:12])
        return [bytes(d[12 + i * size:12 + (i + 1) * size]) for i in range(n) if size and 12 + (i + 1) * size <= len(d)]

    async def cpu_state(self):
        """运行状态（SZL 0x0424）：RUN / STOP / STARTUP / HOLD / 0x..；应答里没有就返回 ''。"""
        recs = await self.read_szl(0x0424, 0)
        if not recs or len(recs[0]) < 4:
            return ''
        b = recs[0][3]
        mode = b & 0x0F
        return 'RUN' if mode == 8 else 'STOP' if 1 <= mode <= 4 else 'STARTUP' if 5 <= mode <= 7 else 'HOLD' if mode == 10 else f'0x{b:02X}'

    async def cpu_info(self):
        """CPU 订货号、固件版本（SZL 0x0011）和运行状态（SZL 0x0424）。读不到的项不报错，记在 *_error 里。"""
        info = {}
        try:
            for r in await self.read_szl(0x0011, 0):
                if len(r) < 28:
                    continue
                idx = struct.unpack('>H', r[:2])[0]
                if idx == 1:
                    info['order'] = r[2:22].decode('ascii', 'replace').strip()
                elif idx == 7 and r[24:25] == b'V':
                    info['firmware'] = f'V{r[25]}.{r[26]}.{r[27]}'
        except (S7Error, asyncio.TimeoutError, OSError) as e:
            info['order_error'] = str(e) or type(e).__name__
        try:
            st = await self.cpu_state()
            if st:
                info['state'] = st
        except (S7Error, asyncio.TimeoutError, OSError) as e:
            info['state_error'] = str(e) or type(e).__name__
        return info


def ret_text(code, area=None):
    """Return code of one item in words. An optimised DB answers "address out of range", so that cause is named too."""
    if code == 0x05 and area == AREA['DB']:
        return _tr('地址超出范围，或者这个 DB 开着"优化的块访问"')
    return _tr(RET[code]) if code in RET else hex(code)


def _area_name(a, db):
    return {0x81: 'I', 0x82: 'Q', 0x83: 'M'}.get(a, f'DB{db}.')


ANALOG_RAW = (0, 27648)          # 西门子模拟量满量程
ANALOG_ENG = (0.0, 100.0)        # plcsim 下 REAL 映射到字地址时默认的工程量范围


def _scale_of(m, protocol):
    """REAL 映射到字地址时的换算 (raw0, raw1, eng0, eng1)；不需要换算 → None。"""
    sc = m.get('scale') if isinstance(m.get('scale'), dict) else None
    if sc is None and protocol != 'plcsim':
        return None
    sc = sc or {}
    try:
        r0, r1 = (float(x) for x in (sc.get('raw') or ANALOG_RAW)[:2])
        e0, e1 = (float(x) for x in (sc.get('eng') or ANALOG_ENG)[:2])
    except (TypeError, ValueError):
        raise ValueError(_tr('{name} 的换算范围写错了（scale 里写 raw: [0, 27648] 和 eng: [下限, 上限]）', name=m.get('name')))
    if r1 == r0 or e1 == e0:
        raise ValueError(_tr('{name} 的换算范围上下限不能相等', name=m.get('name')))
    return (r0, r1, e0, e1)


def _blocks(items):
    """[(区, DB, 起始字节, 字节数)] → 按 (区, DB) 合并成连续字节块（空隙不超过 16 字节、每块不超过 200 字节）。"""
    out, by = [], {}
    for a, db, byte, n in items:
        by.setdefault((a, db), []).append((byte, byte + max(1, n)))
    for (a, db), rs in by.items():
        rs.sort()
        s, e = rs[0]
        for x, y in rs[1:]:
            if x <= e + 16 and y - s <= 200:
                e = max(e, y)
            else:
                out.append((a, db, s, e - s))
                s, e = x, y
        out.append((a, db, s, e - s))
    return out


def connect_hint(protocol, host, port, err):
    """连不上时的提示：PLCSIM Advanced 和实体 PLC 各说各的检查项。"""
    what = _tr('连接 {host}:{port} 超时', host=host, port=port) if isinstance(err, asyncio.TimeoutError) else _tr('连不上 {host}:{port}（{err}）', host=host, port=port, err=str(err) or type(err).__name__)
    if protocol == 'plcsim':
        return what + _tr('。请检查：仿真器里的实例已上电；实例的通讯方式是 TCP/IP（单适配器，选那台电脑的网卡），不是本机虚拟网卡；实例的 IP 和这里填的一样；这台服务器能 ping 通那台电脑。')
    return what + _tr('。请检查 PLC 的电源、网线和 IP 地址，以及这台服务器能不能 ping 通 PLC。')


class S7Driver(PollingDriver):
    def __init__(self, ext, ctx):
        super().__init__(ext, ctx)
        c = ext.cfg
        ep = str(c.get('endpoint') or c.get('host') or '127.0.0.1')
        host, _, port = ep.partition(':')
        self.client_args = dict(host=host, port=int(port or 102), rack=int(c.get('rack') or 0), slot=int(c.get('slot') if c.get('slot') is not None else 1))
        if c.get('local_tsap'):
            self.client_args['local_tsap'] = int(str(c['local_tsap']), 0)
        if c.get('remote_tsap'):
            self.client_args['remote_tsap'] = int(str(c['remote_tsap']), 0)
        self.writes, self.reads = [], []
        for m in ext.mapping:
            a, db, byte, bit, size = parse_addr(m['addr'])
            t = (m.get('type') or 'BOOL').upper()
            sc = _scale_of(m, ext.protocol) if t == 'REAL' and size == 'W' else None
            if (size == 'X') != (t == 'BOOL') or (t == 'REAL' and size == 'W' and sc is None):
                raise ValueError(_tr('{name} 是 {t}，地址 {addr} 的宽度不匹配（布尔量用位地址，数值用 W/D）', name=m["name"], t=t, addr=m["addr"]))
            (self.writes if m['dir'] == 'in' else self.reads).append((m['name'], t, a, db, byte, bit, size, sc))
        # 读：按 (区, DB) 合并成连续字节块
        self.read_blocks = _blocks([(a, db, byte, SIZE[size]) for _n, _t, a, db, byte, _b, size, _s in self.reads])
        self.client = None
        self.ext.status['peer'] = f"{host}:{self.client_args['port']} rack {self.client_args['rack']} slot {self.client_args['slot']}"

    async def open_client(self, timeout=None):
        """连上并协商好的 S7Client；连不上时报带检查项的错。"""
        args = dict(self.client_args)
        if timeout:
            args['timeout'] = timeout
        cl = S7Client(**args)
        try:
            await cl.connect()
        except (OSError, asyncio.TimeoutError) as e:
            await cl.close()
            raise S7Error(connect_hint(self.ext.protocol, args['host'], args['port'], e)) from e
        except BaseException:
            await cl.close()
            raise
        return cl

    async def connect(self):
        self.client = await self.open_client()

    async def close(self):
        if self.client is not None:
            await self.client.close()
            self.client = None

    async def exchange(self):
        ext = self.ext
        items = []
        for name, t, a, db, byte, bit, size, sc in self.writes:
            v = ext.inputs.get(name)
            if size == 'X':
                items.append((a, db, byte, bit, b'\x01' if v else b'\x00'))
            elif sc:
                r0, r1, e0, e1 = sc
                raw = round(((float(v or 0) - e0) / (e1 - e0)) * (r1 - r0) + r0)
                items.append((a, db, byte, None, encode('INT', 'W', min(32767, max(-32768, raw)))))
            else:
                items.append((a, db, byte, None, encode(t, size, v)))
        if items and not ext.monitor:
            await self.client.write_multi(items)
        if self.read_blocks:
            data = await self.client.read_multi(self.read_blocks)
            for (a, db, s, n), buf in zip(self.read_blocks, data):
                for name, t, a2, db2, byte, bit, size, sc in self.reads:
                    if a2 == a and db2 == db and s <= byte < s + n:
                        off = byte - s
                        if size == 'X':
                            ext.set_output(name, bool((buf[off] >> bit) & 1))
                        elif sc:
                            r0, r1, e0, e1 = sc
                            raw = decode('INT', 'W', buf[off:off + 2])
                            ext.set_output(name, (raw - r0) / (r1 - r0) * (e1 - e0) + e0)
                        else:
                            ext.set_output(name, decode(t, size, buf[off:off + SIZE[size]]))

    async def probe(self, timeout=3.0):
        """连接测试（不写任何东西）：连接用时、PDU、CPU 订货号/固件/运行状态；映射里的每个地址按块读一遍，读不了的列出来。"""
        t0 = time.perf_counter()
        out = {'ok': False, 'peer': self.ext.status['peer'], 'problems': []}
        cl = None
        try:
            cl = await self.open_client(timeout)
            out['connect_ms'] = round((time.perf_counter() - t0) * 1000, 1)
            out['pdu'] = cl.pdu
            out.update(await cl.cpu_info())
            blocks = self.read_blocks + _blocks([(a, db, byte, SIZE[size]) for _n, _t, a, db, byte, _b, size, _s in self.writes])
            for blk in blocks:
                try:
                    await cl.read_multi([blk])
                except S7Error as e:
                    out['problems'].append(str(e))
            out['ok'] = not out['problems']
        except (S7Error, OSError, asyncio.TimeoutError) as e:
            out['error'] = str(e) or type(e).__name__
        finally:
            if cl is not None:
                await cl.close()
        out['ms'] = round((time.perf_counter() - t0) * 1000, 1)
        return out
