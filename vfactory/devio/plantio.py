"""PlantIO：一台运行中工厂（PlantRuntime）和现场连接之间的桥。

- 设备块（models/realdev.py）经它找到自己的连接（块参数 conns / conn，或工位 slot → 工位表），并独占（一个连接同一时刻只属于一个工厂实例）；
- 所有写入经它进安全闸（safety.Gate）；
- 实时锁：有实体设备在线（或外接 PLC 连上、实体 HMI 连入）时工厂固定 1×、不追赶墙钟、不许调速（server.set_sim / sim_loop 看 locked）；
- 主程序侧看门狗：工厂暂停、仿真循环卡顿超过 0.5 s → 有写许可的连接写安全值。
"""
from __future__ import annotations

import hashlib
import json
import logging
import time

from ..i18n import _tr
from .safety import Gate

log = logging.getLogger('vfactory.devio')


class PlantIO:
    def __init__(self, rt):
        from . import site
        self.rt = rt
        self.plant = rt.plant
        self.pid = rt.pid
        self.site = site()
        self.site.ensure()
        self.gate = Gate(self)
        self.claims: dict = {}                       # 连接 → 设备块编号
        self.locks: set = set()
        self.slip_s = 0.0
        self._paused_safe = False
        self._last_tick = time.perf_counter()
        self._deny_seen: dict = {}
        self.s7: dict = {}                           # PLC 块编号 → 软 PLC 的 S7 服务端（plc/s7server.py）
        self._sim_dc: set = set()                    # 已经为"模拟断线"写过安全值的 (连接, 规则编号)
        self._drop_last: dict = {}
        self._s7_t = 0.0
        self.closed = False

    # ---------------- 连接
    def bench(self, slot):
        for b in self.site.benches or []:
            if b.get('id') == slot:
                return b
        return None

    def slot_of(self, block):
        """块参数 slot：'auto' / 空 = 看教学层给这台工厂分的工位（沙箱）；否则就是工位编号。"""
        s = str(block.cfg.get('slot') or '').strip()
        if s in ('', 'auto', 'bench'):
            from .. import plugins
            return plugins.first('devio.slot_for', self.pid, default='')   # 实训版：工位分配
        return s

    def resolve(self, block) -> dict:
        """块的各通道 → 连接编号（还没检查在不在线）。"""
        cfg = block.cfg
        out = {}
        slot = self.slot_of(block)
        if slot:
            b = self.bench(slot)
            if b is not None:
                out.update(b.get('conns') or {})
        if isinstance(cfg.get('conns'), dict):
            out.update({k: v for k, v in cfg['conns'].items() if v})
        if cfg.get('conn'):
            out['main'] = cfg['conn']
        return out

    def claim(self, block, conn_id):
        """→ (连接或 None, 说明)。"""
        if self.closed:
            return None, _tr('工厂已停止')
        c = self.site.get(conn_id)
        if c is None:
            return None, _tr('没有连接 {c}（在"设备接入"里先建）', c=conn_id)
        if c.owner and c.owner != self.pid and not self._owner_gone(c.owner):
            return None, _tr('连接 {c} 正被工厂 {o} 使用', c=conn_id, o=c.owner)
        c.owner = self.pid
        self.claims[conn_id] = block.id
        return c, ''

    def _owner_gone(self, pid):
        mgr = getattr(self.rt, 'mgr', None)
        if mgr is None:
            return False
        live = set((getattr(mgr, 'rts', None) or {}).keys()) | set((getattr(mgr, 'sandboxes', None) or {}).keys())
        return pid not in live

    def release(self, block_id=None, conn_id=None):
        for cid, bid in list(self.claims.items()):
            if (block_id is None or bid == block_id) and (conn_id is None or cid == conn_id):
                c = self.site.get(cid)
                if c is not None and c.owner == self.pid:
                    if self.gate.permits.get(cid) is not None:
                        c.safe_state(_tr('工厂释放连接'))
                    c.owner = None
                self.gate.permits.pop(cid, None)
                self.claims.pop(cid, None)

    def claimed(self):
        return list(self.claims)

    def program_hash(self, conn):
        """控制这个连接所属设备块的 PLC 程序指纹（写许可绑定程序：改了程序要重新授权）。"""
        bid = self.claims.get(conn.id)
        st = self.plant.find(bid) if bid else None
        if st is None:
            return ''
        progs = []
        try:
            from ..plc.station import controllers
            for p in controllers(st):
                pr = getattr(getattr(p, 'plc', None), 'prog', None)      # 7.0 多块项目：整个项目（改了任何块都要重新授权）
                prog = (pr.program if getattr(pr, 'legacy', True) else pr.project) if pr is not None else None
                prog = prog or p.cfg.get('program')
                progs.append(prog)
        except Exception:                            # noqa: BLE001
            return ''
        return hashlib.sha1(json.dumps(progs, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]

    # ---------------- 写
    def write(self, conn, name, value, source='plc', user='', block=''):
        verdict, why = self.gate.check(conn, name, value, source, user)
        if verdict == 'allow':
            errs = conn.enqueue([(name, value)], None)
            if errs.get(name):
                verdict, why = 'deny', errs[name]
            else:
                self.gate.note_written(conn, name)
                old = conn.read(name).v
                self.gate.record({'event': 'write', 'conn': conn.id, 'tag': name, 'old': old, 'new': value, 'source': source, 'user': user,
                                  'block': block, 'result': 'queued'})
                return verdict, ''
        if verdict == 'shadow':
            last = self._deny_seen.get(('s', conn.id, name))
            if last is None or last[0] != value:
                self._deny_seen[('s', conn.id, name)] = (value, time.time())
                self.gate.shadow.append({'t': round(time.time(), 3), 'conn': conn.id, 'tag': name, 'value': value, 'source': source, 'why': why,
                                         'block': block})
            return verdict, why
        key = ('d', conn.id, name, why)
        last = self._deny_seen.get(key)
        if last is None or time.time() - last[1] > 5:
            self._deny_seen[key] = (value, time.time())
            self.gate.record({'event': 'deny', 'conn': conn.id, 'tag': name, 'new': value, 'source': source, 'user': user, 'block': block, 'reason': why})
        return 'deny', why

    # ---------------- 实时锁
    @property
    def locked(self):
        return bool(self.locks)

    def lock(self, key, on=True):
        key = tuple(key) if isinstance(key, (list, tuple)) else (key,)
        was = self.locked
        if on:
            self.locks.add(key)
        else:
            self.locks.discard(key)
        p = self.plant
        if self.locked:
            if p.clock != 'realtime' or p.speed != 1.0:
                p.clock, p.speed = 'realtime', 1.0
            if not was:
                try:
                    p.log('PLANT', 'info', _tr('有实体设备在线：实时运行，速度固定 1×'))
                except Exception:                    # noqa: BLE001
                    pass
        elif was:
            try:
                p.log('PLANT', 'info', _tr('实体设备都已断开：可以调速了'))
            except Exception:                        # noqa: BLE001
                pass

    def brief(self):
        """工厂快照里的一行（界面顶栏：实时锁、一键停写）。没用到连接、也没上锁 → None。"""
        if not self.claims and not self.locks:
            return None
        now = time.time()
        return {'locked': self.locked, 'conns': len(self.claims), 'online': sum(1 for cid in self.claims if (self.site.get(cid) is not None
                                                                                                          and self.site.get(cid).state in ('online', 'degraded'))),
                'permits': sum(1 for p in self.gate.permits.values() if p.until > now), 'stopped': len(self.gate.stopped),
                'estop': any(self.gate._estop_on.values()), 'slip_s': round(self.slip_s, 2)}

    def lock_view(self):
        return {'locked': self.locked, 'by': [list(k) for k in sorted(self.locks, key=str)], 'slip_s': round(self.slip_s, 2)}

    # ---------------- 看门狗（泵每周期调）
    def tick(self):
        now = time.perf_counter()
        stall = now - self._last_tick > 0.5
        self._last_tick = now
        self.gate.watch()
        paused = bool(getattr(self.plant, 'paused', False))
        if (paused or stall) and not self._paused_safe:
            for cid in list(self.gate.permits):
                c = self.site.get(cid)
                if c is not None:
                    c.safe_state(_tr('工厂暂停') if paused else _tr('仿真循环卡顿'))
            self._paused_safe = paused
        elif not paused:
            self._paused_safe = False
        try:
            self.s7_tick(now)
        except Exception:                                    # noqa: BLE001 S7 服务端出错不能拖垮看门狗
            log.exception('s7 server tick')
        from .. import plugins
        plugins.call('devio.tick', self, now)                # 实训版：工位到期收回、排队递补、接线检查

    # ---------------- 南向故障注入（6.0 WP11，comm.py 的规则，协议名 devio）
    # 只改仿真侧（设备块、软 PLC、外接 PLC 映射）看到的值和状态，从不为了制造故障去写设备。规则的设备 = 用这条连接的块，点位 = 连接里的点名。
    def _fault(self, block, name):
        rs = getattr(self.plant, 'comm_rules', None)
        if not rs or not any(r.get('protocol') == 'devio' for r in rs):
            return None
        from .. import comm
        return comm.rule_for(self.plant, 'devio', block or '', name or '')

    def state_of(self, conn, block=''):
        """仿真侧看到的连接状态：连接在线，但这个块（或整厂）注入了整条断开 → offline。
        第一次看到这条规则、而这条连接有写许可时，把实体设备写成安全值：仿真侧不再控制它了，不能让输送线没人管地转着
        （这是安全动作，不是制造故障）；没有写许可时什么也不写。"""
        s = conn.state
        if s not in ('online', 'degraded'):
            return s
        r = self._fault(block, '')
        if r is None or r.get('mode') != 'disconnect' or r.get('tag'):
            return s
        k = (conn.id, r.get('id'))
        if k not in self._sim_dc:
            self._sim_dc.add(k)
            if conn.id not in self.gate.permits:     # 没有写许可：仿真侧本来就写不下去，设备保持原样，一个字节也不写
                return 'offline'
            try:
                conn.safe_state(_tr('故障注入：模拟断线'))
            except Exception:                                # noqa: BLE001
                log.exception('safe state on simulated disconnect')
        return 'offline'

    def read(self, conn, name, block=''):
        """连接里一个点在仿真侧看到的值（按故障规则变换过的 TagValue 副本）。"""
        tv = conn.read(name)
        r = self._fault(block, name)
        if r is None:
            return tv
        m = r.get('mode')
        if m in ('bad', 'disconnect'):
            tv.q = 'bad'
            return tv
        if tv.q not in ('good', 'uncertain') or tv.v is None:
            return tv
        from .. import comm
        key = f'devio/{block}/{conn.id}/{name}'
        if m == 'drop':
            last = self._drop_last.get(key)
            if last is not None and comm.dropped(r):
                tv.v = last
            else:
                self._drop_last[key] = tv.v
            return tv
        tv.v = comm.view(self.plant, r, key, tv.v, _kind(conn.tags.get(name)))
        return tv

    def faults(self):
        from .. import comm
        return [{**comm.public(r), 'desc': comm.describe(r)} for r in getattr(self.plant, 'comm_rules', None) or [] if r.get('protocol') == 'devio']

    def s7_tick(self, now=None):
        """软 PLC 的 S7 服务端：按 PLC 块参数 s7_server 开 / 关（每 0.5 s 看一次），有客户端连着时登记实时锁。"""
        now = time.perf_counter() if now is None else now
        if now - self._s7_t >= 0.5:
            self._s7_t = now
            from ..plc import s7server
            from ..plc.runtime import PlcRuntime
            want, sts = {}, {}
            for st in list((getattr(self.plant, 'stations', None) or {}).values()):
                if getattr(st, 'kind', '') == 'plc' and isinstance(getattr(st, 'plc', None), PlcRuntime):
                    k = s7server.config_of(st)
                    if k is not None:
                        want[st.id], sts[st.id] = k, st
            for bid, srv in list(self.s7.items()):
                if want.get(bid) != srv.key:
                    self.s7.pop(bid)
                    self.lock(('s7srv', bid), False)
                    _spawn(srv.stop())
            for bid, k in want.items():
                if bid not in self.s7:
                    srv = s7server.PlcS7Server(bid, *k)
                    try:
                        srv.push(sts[bid].plc)      # 开端口之前先有映像（客户端在第一次扫描前写的也不会丢）
                    except Exception:                                # noqa: BLE001
                        pass
                    self.s7[bid] = srv
                    _spawn(srv.start())
        for bid, srv in self.s7.items():
            on = srv.clients > 0
            if on != (('s7srv', bid) in self.locks):
                self.lock(('s7srv', bid), on)

    def status(self):
        out = {'locked': self.lock_view(), 'gate': self.gate.view(), 'conns': {}, 'faults': self.faults()}
        for cid, bid in self.claims.items():
            c = self.site.get(cid)
            if c is not None:
                out['conns'][cid] = {'block': bid, **c.public(values=True)}
        return out

    def close(self):
        if self.closed:
            return
        for srv in list(self.s7.values()):
            _spawn(srv.stop())
        self.s7.clear()
        self.release()
        self.locks.clear()
        self.closed = True


def _spawn(coro):
    """泵里（同步代码）起一个协程；没有事件循环时（离线脚本）直接丢掉。"""
    import asyncio
    try:
        return asyncio.get_running_loop().create_task(coro)
    except RuntimeError:
        coro.close()
        return None


def _kind(td):
    """点的类型 → comm.view 的 dtype（bool / int / float / str）。"""
    t = (getattr(td, 'dtype', '') or '').upper()
    if t == 'BOOL':
        return 'bool'
    if t in ('REAL', 'LREAL', 'FLOAT', 'DOUBLE'):
        return 'float'
    if t in ('STRING', 'STR', 'TEXT', ''):
        return 'str'
    return 'int'
