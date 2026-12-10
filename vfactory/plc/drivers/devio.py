"""外接 PLC 经设备接入层（vfactory/devio）：设备接入的任何驱动都能当外接 PLC 的通讯（模式 B 硬件在环、A2 动作镜像）。

配置（ExternalPlc.cfg，protocol: devio）二选一：
  {driver: s7 | modbus_tcp | modbus_rtu | opcua | slmp | fins | mqtt | http | serial_text | 插件 / 适配器的驱动,
   config: {host, port, …驱动参数}, template?: 设备模板, channel?: 通道, mapping?: [{name: I/O 名, addr: 地址或模板点名}]}
      本块自己的连接（不进现场配置）。有模板时按点名对：I/O 名 = 模板点名（或模板点的 io 字段），地址、类型取模板的；
      没有模板时 mapping 里逐点写设备地址。
  {conn: 现场连接编号, mapping?: [{name, addr: 连接里的点名}]}
      用"设备接入"里已有的连接（共用，由现场配置启停）。

方向（以 PLC 为准，和其它外接协议一样）：I/O 表里 dir=in 的点（虚拟传感器）写到 PLC，dir=out 的点（PLC 输出）从 PLC 读。
所以本块自己的连接里，模板中"软件只读"的传感器点在这里是写，"软件写"的命令点在这里是读——实训台上的 PLC 把它们当输入映像 / 输出用
（虚拟实训台 role plc 就是这样）。监视模式（monitor）一律只读：读 PLC 输出驱动虚拟执行器，读 PLC 输入和虚拟传感器比较（Deviation）。

安全：模式 B 写的是 PLC 的输入映像（M / DB 区），实体输出由 PLC 自己的程序决定；外接配置只有老师 / 管理员能改（plc/api.py::put_ext），
地址要过白名单（VF_DEVIO_ALLOW），禁用进程内驱动（VF_DEVIO_INPROC=0）时只能用适配器的驱动。现场连接是只读（ro）时只能做监视。
"""
from __future__ import annotations

from ...devio import model as M
from ...i18n import _tr

LIVE = ('online', 'degraded')


class DevioDriver:
    def __init__(self, ext, ctx):
        from ...devio import hub, registry
        self.ext, self.ctx = ext, ctx or {}
        cfg = ext.cfg
        self.monitor = bool(ext.monitor)
        self.shared = None
        self.conn = None
        self._sent: dict = {}
        self._epoch = -1
        maddr = {m['name']: str(m.get('addr') or '').strip() for m in ext.mapping}
        ins = [e for e in ext.io if e.get('dir') == 'in' and e.get('name')]
        outs = [e for e in ext.io if e.get('dir') == 'out' and e.get('name')]
        self.in_names, self.out_names = [], []
        if cfg.get('conn'):
            from ... import devio
            self.shared = str(cfg['conn'])
            self.names = {}                                   # I/O 名 → 连接点名
            c = devio.site().get(self.shared)
            for e in ins + outs:
                a = maddr.get(e['name']) or e['name']
                self.names[e['name']] = a
            if c is not None:
                bad = [a for a in self.names.values() if a not in c.tags]
                if bad:
                    raise ValueError(_tr('现场连接 {c} 没有这些点：{b}', c=self.shared, b=_tr('、').join(bad[:8])))
                unread = [self.names[e['name']] for e in outs + (ins if self.monitor else []) if not c.tags[self.names[e['name']]].readable]
                if unread:
                    raise ValueError(_tr('这些点在连接 {c} 里读不到（PLC 的输出要读回来）：{b}', c=self.shared, b=_tr('、').join(unread[:8])))
                if not self.monitor:
                    if c.access != 'rw':
                        raise ValueError(_tr('现场连接 {c} 是只读的：只能做监视（monitor），或请管理员改成可写', c=self.shared))
                    ro = [self.names[e['name']] for e in ins if not c.tags[self.names[e['name']]].writable]
                    if ro:
                        raise ValueError(_tr('这些点在连接 {c} 里不能写（传感器要写到 PLC）：{b}', c=self.shared, b=_tr('、').join(ro[:8])))
            self.in_names = [e['name'] for e in ins]
            self.out_names = [e['name'] for e in outs]
            return
        drv = str(cfg.get('driver') or '').strip()
        if not drv:
            raise ValueError(_tr('devio 外接 PLC 要选驱动（driver）或现场连接（conn）'))
        registry.ensure()
        cls = registry.get(drv)
        if cls is None:
            raise ValueError(_tr('驱动 {d} 不可用（没装、加载失败或适配器不在线）', d=drv))
        if not getattr(cls, 'REMOTE', False) and not hub.inproc_allowed():
            raise ValueError(_tr('这台服务器禁用了进程内驱动（VF_DEVIO_INPROC=0），请经适配器或边缘代理接入'))
        config = dict(cfg.get('config') or {})
        tdefs = {}
        if cfg.get('template'):
            tpl = M.template(cfg['template'])
            if tpl is None:
                raise ValueError(_tr('没有设备模板 {t}', t=cfg['template']))
            ch = M.channel(tpl, cfg.get('channel') or 'main')
            if ch is None:
                raise ValueError(_tr('模板 {t} 没有通道 {c}', t=cfg['template'], c=cfg.get('channel') or 'main'))
            config = {**(ch.get('defaults') or {}), **config}
            for td in ch['tags']:
                tdefs.setdefault(td.name, td)
                tdefs.setdefault(td.twin_io, td)
        why = hub.host_allowed(hub.config_host(config)) if not getattr(cls, 'REMOTE', False) else ''
        if why:
            raise ValueError(why)
        tags, errs = [], []
        for e in ins + outs:
            nm = e['name']
            a = maddr.get(nm) or (nm if tdefs else '')
            write = e['dir'] == 'in' and not self.monitor
            if tdefs:
                td = tdefs.get(a)
                if td is None:
                    continue                                  # 模板里没有这个点：这一路不接（I/O 表可能比实训台多）
                d = td.to_dict()
                d.update(name=nm, access='w' if write else 'r', internal=False, role='', io='', safe=None, limits=None)
            else:
                if not a:
                    errs.append(_tr('{n} 没填地址', n=nm))
                    continue
                d = {'name': nm, 'address': a, 'dtype': (e.get('type') or 'BOOL').upper(), 'access': 'w' if write else 'r'}
            if hasattr(cls, 'check_address'):
                er = cls.check_address(d['address'], d.get('dtype') or 'BOOL')
                if er:
                    errs.append(f'{nm}: {er}')
                    continue
            tags.append(d)
            (self.in_names if e['dir'] == 'in' else self.out_names).append(nm)
        if errs:
            raise ValueError(_tr('；').join(errs[:8]))
        if not tags:
            raise ValueError(_tr('映射表里一路都没接上'))
        cid = f"extplc-{self.ctx.get('pid', '')}-{self.ctx.get('bid', '')}"
        self.conn = hub.Connection(None, {'id': cid, 'driver': drv, 'config': config, 'tags': tags, 'access': 'rw', 'channel': 'main'})
        self.names = {n: n for n in self.in_names + self.out_names}

    # ---------------- 生命周期
    def _c(self):
        if self.shared:
            from ... import devio
            return devio.site().get(self.shared)
        return self.conn

    async def start(self):
        if self.monitor:
            from ..external import Deviation
            self.ext.deviation = Deviation([n for n in self.in_names])
        if self.conn is not None:
            await self.conn.start()

    async def stop(self):
        if self.conn is not None:
            await self.conn.stop()
        self.ext.realtime_lock(self.ctx, False)

    # ---------------- 每次 PLC 扫描（仿真侧）
    def _pio(self):
        rt = self.ctx.get('rt') if isinstance(self.ctx, dict) else None
        if rt is None:
            return None
        from ... import devio
        return devio.of(getattr(rt, 'plant', None))

    def on_scan(self):
        ext, c = self.ext, self._c()
        st = ext.status
        pio, bid = self._pio(), (self.ctx.get('bid', '') if isinstance(self.ctx, dict) else '')
        rd = (lambda name: pio.read(c, name, bid)) if pio is not None else (lambda name: c.read(name))
        live = c is not None and (pio.state_of(c, bid) if pio is not None else c.state) in LIVE      # 南向故障注入：模拟断线也算断
        if live != st.get('connected'):
            st['connected'] = live
            st['since'] = c.since if live else None
            ext.realtime_lock(self.ctx, live)
        if c is None:
            st['error'] = _tr('现场连接 {c} 不存在', c=self.shared)
            return
        st['error'] = c.last_error
        st['polls'], st['errors'], st['last_ms'] = c.stats['polls'], c.stats['errors'], c.stats['last_ms']
        st['p95_ms'] = c.stats.get('p95_ms', 0.0)
        st['peer'] = c.label() if self.shared else ext.endpoint()
        if not live:
            return
        if not self.monitor:
            if c.epoch != self._epoch:
                self._sent.clear()                            # 重新上线：传感器全部重写一遍
                self._epoch = c.epoch
            items = []
            for n in self.in_names:
                v = ext.inputs.get(n)
                if v is None or self._sent.get(n) == v:
                    continue
                items.append((self.names[n], v))
                self._sent[n] = v
            if items:
                errs = c.enqueue(items)
                if errs:
                    st['error'] = next(iter(errs.values()))
                for k in errs:
                    for n in self.in_names:
                        if self.names[n] == k:
                            self._sent.pop(n, None)
        for n in self.out_names:
            tv = rd(self.names[n])
            if tv.q in ('good', 'uncertain') and tv.v is not None:
                ext.set_output(n, tv.v)
        if self.monitor and ext.deviation is not None:
            real = {}
            for n in self.in_names:
                tv = rd(self.names[n])
                if tv.q in ('good', 'uncertain'):
                    real[n] = tv.v
            ext.deviation.update({**ext.inputs, **(getattr(ext, '_raw_in', None) or {})}, real, ext._clock)

