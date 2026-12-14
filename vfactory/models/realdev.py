"""实体设备块（6.0）：工厂模型里代表实体设备、实训台的块。点表来自设备模板（devio/model.py），经现场连接（devio/hub.py）读写。

  device        RealDevice   模式 C：软 PLC 经信号线控制实体设备；连接不在线、工厂副本（推演、实验、预热缓存）、预热期间
                             跑虚拟替身（模板 twin.cell 的控制单元场景），点质量 sim
  shadow        Shadow       模式 A1：实体设备的状态 / 计数镜像成整厂里的一台设备（只读）
  real_station  RealStation  模式 D：虚拟产线里的一个实体工位（来料 → 实体加工 → 送出，握手信号）
  handoff       Handoff      模式 D：虚拟 ⇄ 实体的交接口（只做边界）

和 PLC 的接口（plc/station.py）：ctl_points / ctl_get / ctl_set / ctl_bind。点名就是 PLC 变量名（信号线不写 name 时也不加设备前缀）；
有替身时地址、触点形式取替身单元 I/O 表的，同一份程序在替身和实体上都能跑。

写到实体：每次 PLC 扫描后，接了线的 out 点有变化（或连接重新上线、写过安全值）就经 PlantIO.write 进安全闸；
控制它的 PLC 不在 RUN（STOP / HALT / ERROR）时一律写安全值（调试时实体设备不应保持在动作中）。
块上不存连接对象，只存连接编号：工厂副本里拿不到 PlantIO（devio.of 为 None），结构上写不到实体设备。
"""
from __future__ import annotations

import copy
import json

from ..i18n import _tr
from .generic import Block

LIVE = ('online', 'degraded')
_PY = {'BOOL': 'bool', 'REAL': 'float', 'LREAL': 'float', 'STRING': 'str'}


def _dtype(td):
    return _PY.get(td.dtype, 'int')


def _cast(td, v):
    if v is None:
        return None
    try:
        if td.dtype == 'BOOL':
            return v if isinstance(v, bool) else (str(v).strip().lower() in ('1', 'true', 'on', 'yes') if isinstance(v, str) else bool(v))
        if td.dtype in ('REAL', 'LREAL'):
            return float(v)
        if td.dtype == 'STRING':
            return str(v)
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _zero(td):
    return False if td.dtype == 'BOOL' else '' if td.dtype == 'STRING' else 0


def _safe(td):
    v = _cast(td, td.safe) if td.safe is not None else None
    return _zero(td) if v is None else v


def scene_cell(scene_id):
    """控制单元场景的单元定义（替身用；和虚拟实训台 bench 的物理模型是同一个）。"""
    from .. import paths
    from ..control import catalog as K
    sid = str(scene_id or '')
    if not sid or not all(ch.isalnum() or ch in '-_' for ch in sid):
        raise ValueError(_tr('场景编号不对：{s}', s=sid))
    from ..control import scenes as S
    fn = S.scene_path(sid) or paths.app('vfactory', 'control', 'scenes', f'{sid}.json')     # 扩展包的场景目录也找（add_dir）
    with open(fn, encoding='utf-8') as f:
        sc = json.load(f)
    cell = copy.deepcopy(sc.get('cell') or {})
    cell['plc'] = copy.deepcopy(sc.get('plc') or cell.get('plc') or {'mode': 'internal', 'scan_ms': 20})
    if cell.get('io'):
        K.annotate_io(cell, cell['io'])
    return cell


def _plc_mod():
    from ..plc import station
    return station


def template_points(tpl) -> dict:
    """模板里给 PLC 的点（去掉心跳等内部点）：点名 → (通道, TagDef)。"""
    out = {}
    for ch in (tpl or {}).get('channels') or []:
        for td in ch.get('tags') or []:
            if td.internal or td.name in out:
                continue
            out[td.name] = (ch['id'], td)
    return out


class _DevioBlock(Block):
    """几种实体块共用：模板点表、连接解析和占用、实时锁、读实体点。"""
    fault_kinds = {}

    def _load_template(self):
        from ..devio import model as M
        self.tpl_id = str(self.cfg.get('template') or '')
        tpl = M.template(self.tpl_id) if self.tpl_id else None
        self.tpl_error = '' if tpl is not None else (_tr('没有设备模板 {t}', t=self.tpl_id) if self.tpl_id else _tr('还没选设备模板'))
        self.points = template_points(tpl)
        self.channels = sorted({ch for ch, _ in self.points.values()})
        return tpl

    def _pio(self):
        from .. import devio
        return devio.of(self.plant)

    def _warm(self):
        wh = float(self.plant.cfg.get('plant', {}).get('warmup_h', 0) or 0)
        return wh > 0 and self.plant.t < wh * 3600

    def _select(self):
        """→ (连接都在线?, {通道: 连接}, PlantIO, 说明)。顺带占用连接、按连接在线与否登记实时锁。"""
        pio = self._pio()
        claimed = self.__dict__.setdefault('_claimed', {})
        if pio is None or pio.closed or self._warm() or not self.channels:
            self.conn_view = {}
            return False, {}, pio, ''
        want = pio.resolve(self)
        conns, why = {}, ''
        for ch in self.channels:
            cid = want.get(ch)
            if not cid:
                continue
            c = pio.site.get(cid)
            if c is None or claimed.get(ch) != cid or c.owner != pio.pid:
                c, w = pio.claim(self, cid)
                if c is None:
                    claimed.pop(ch, None)
                    why = why or w
                    continue
                claimed[ch] = cid
            conns[ch] = c
        for ch in list(claimed):
            if ch not in conns:                       # 参数改了：放开不再用的连接
                pio.release(self.id, claimed.pop(ch))
        live = bool(conns) and all(ch in conns and pio.state_of(conns[ch], self.id) in LIVE for ch in self.channels)
        if conns and not why and not live:
            miss = [ch for ch in self.channels if ch not in conns]
            if miss:
                why = _tr('通道 {c} 没有指定连接', c=_tr('、').join(miss))
        for c in conns.values():
            pio.lock(('devio', c.id), pio.state_of(c, self.id) in LIVE)
        self.conn_view = {ch: {'id': c.id, 'state': pio.state_of(c, self.id), 'real_state': c.state, 'access': c.access, 'error': c.last_error}
                          for ch, c in conns.items()}
        return live, conns, pio, why

    def _tag(self, conns, name):
        """点名 → (通道, TagDef)：模板里的点，或者（没有模板时）主通道连接里的点。"""
        pt = self.points.get(name)
        if pt is None:
            c = conns.get('main')
            if c is not None and name in c.tags:
                pt = ('main', c.tags[name])
        return pt

    def _rd(self, c, name):
        """读点（套南向故障注入规则，devio/plantio.py PlantIO.read）。"""
        pio = self._pio()
        return pio.read(c, name, self.id) if pio is not None else c.read(name)

    def _st(self, c):
        pio = self._pio()
        return pio.state_of(c, self.id) if pio is not None else c.state

    def _read_point(self, conns, name):
        """→ (值, 质量, 设备时间戳)；读不到时保持上次的好值。"""
        pt = self._tag(conns, name)
        if pt is None:
            return None, 'bad', None
        ch, td = pt
        c = conns.get(ch)
        tv = self._rd(c, name) if c is not None else None
        last = self.__dict__.setdefault('_last_in', {})
        if tv is not None and tv.q in ('good', 'uncertain') and tv.v is not None:
            v = _cast(td, tv.v)
            last[name] = v
            return v, tv.q, tv.ts_src
        return last.get(name, _zero(td)), (tv.q if tv is not None else 'bad'), None

    def idle_power(self):
        return float(self.p('idle_kw', 0) or 0)

    def _push(self, pio, conns, want: dict, source='station'):
        """想要的输出值经安全闸写下去（同一个值、同一次上线、没写过安全值就不重复写）。→ {点: allow / shadow / deny / offline / nopoint}"""
        sent = self.__dict__.setdefault('_sent', {})
        out = {}
        for name, v in want.items():
            pt = self._tag(conns, name)
            if pt is None:
                out[name] = 'nopoint'
                continue
            c = conns.get(pt[0])
            if c is None or self._st(c) not in LIVE:
                out[name] = 'offline'
                continue
            stamp = (c.epoch, getattr(c, 'safe_seq', 0), v)
            if sent.get((c.id, name)) == stamp:
                out[name] = 'allow'
                continue
            verdict, why = pio.write(c, name, v, source=source, block=self.id)
            if verdict == 'allow':
                sent[(c.id, name)] = stamp
                self.__dict__['_last_refusal'] = ''
            else:
                self.__dict__['_last_refusal'] = why or verdict
            out[name] = verdict
        return out

    def _written(self, conns, name, v, never_ok=False):
        """这个值确实已经写到设备了（连接记的最近一次成功写入）。没有这个点算写到了；never_ok：从没写过也算（初始低电平）。"""
        from ..devio import model as M
        if not name:
            return True
        pt = self._tag(conns, name)
        if pt is None:
            return True
        c = conns.get(pt[0])
        w = c.written.get(name) if c is not None else None
        if w is None:
            return never_ok
        try:
            return w[0] == M.to_raw(pt[1], v)
        except (TypeError, ValueError):
            return False

    def _signals(self, defaults):
        sg = self.cfg.get('handshake')
        sg = sg if isinstance(sg, dict) else {}
        return {k: str(sg.get(k, d) or '').strip() for k, d in defaults.items()}

    def _chans_of(self, names):
        if not self.points:
            return ['main']
        used = {self.points[n][0] for n in names if n in self.points}
        return sorted(used) or ['main']


class RealDevice(_DevioBlock):
    kind = 'device'
    area = '实体设备'
    CTL_NAMED = True                 # plc/station.py：PLC 变量名 = 点名（不加 <设备>_ 前缀），信号线 all_io 时全部点接上

    def build_tags(self):
        tpl = self._load_template()
        self.mode = 'none'           # real 实体 / twin 虚拟替身 / hold 保持最后值（没有替身） / none 没有模板
        self.ahead = 0.0
        self._tin = 0.0
        self._ctl_out = {}
        self._last_in = {}
        self._sent = {}
        self._ins_now = None
        self._claimed = {}
        self._plc_wired = set()
        self.conn_view = {}
        self.why = ''
        self.hint = ''
        self.switches = 0
        self.twin = None
        self.twin_def = None
        self.twin_id = str(self.cfg.get('twin') or ((tpl or {}).get('twin') or {}).get('cell') or '')
        self.twin_error = ''
        self._twin_io = {}
        self._build_twin()
        tin = self.twin.inputs() if self.twin is not None else {}
        for name, (_ch, td) in self.points.items():
            e = self._twin_io.get(name)
            v = _cast(td, tin.get(e['name'])) if e is not None and not td.writable else None
            t = self.add_tag('IO/' + name, _zero(td) if v is None else v, td.unit, td.label or name, dtype=_dtype(td), writable=td.writable)
            t.quality = 'sim'
        if self.twin is not None:
            from ..control import catalog as K
            for c in (self.twin_def or {}).get('components') or []:
                if c.get('type') in K.PANEL_IN:
                    pot = c['type'] == 'potentiometer'
                    self.add_tag('Panel/' + c['id'], 0 if pot else False, '', _tr('替身操作台 {id}', id=c['id']),
                                 dtype='int' if pot or c['type'] == 'switch' else 'bool', writable=True)
        self.add_tag('Device/Mode', 'none', desc=_tr('real 实体 / twin 虚拟替身 / hold 保持最后值'), dtype='str')
        self.add_tag('Device/Online', False, desc=_tr('实体连接全部在线'), dtype='bool')
        self.add_tag('Device/Switches', 0, desc=_tr('实体 ⇄ 替身切换次数'), dtype='int')

    # ---------------- 虚拟替身
    def _build_twin(self):
        self.twin, self._twin_io, self.twin_error = None, {}, ''
        if not self.twin_id or str(self.p('fallback', 'twin')) != 'twin':
            return
        try:
            from ..control.sim import CellSim
            cell = scene_cell(self.twin_id)
            sim = CellSim(cell, self.plant.child_rng(self.id + ':twin'))
        except Exception as e:                       # noqa: BLE001
            self.twin_error = _tr('虚拟替身 {s} 加载失败：{e}', s=self.twin_id, e=e)
            return
        sim.entry_ready = self._twin_no              # 绑定方法而不是 lambda：推演 / 回放要能 pickle 整个工厂
        sim.entry_take = self._twin_none
        sim.exit_put = self._twin_exit
        sim.on_remove = None
        self.twin_def, self.twin = cell, sim
        io = {e['name']: e for e in sim.io}
        for name, (_ch, td) in self.points.items():
            e = io.get(td.twin_io)
            if e is not None:
                self._twin_io[name] = e

    def _twin_no(self):
        return False

    def _twin_none(self):
        return None

    def _twin_exit(self, part, port):
        return True

    def _sub(self):
        try:
            return max(0.005, min(0.1, float(self.p('substep_ms', 20)) / 1000))
        except (TypeError, ValueError):
            return 0.02

    def _twin_sub(self, dt):
        sim = self.twin
        tin = sim.inputs()
        ins = {}
        for name, e in self._twin_io.items():
            td = self.points[name][1]
            if not td.writable:
                ins[name] = _cast(td, tin.get(e['name']))
        self._ins_now = ins
        try:
            _plc_mod().drive(self, self.plant.t + self._tin)
        finally:
            self._ins_now = None
        outs = {}
        for name, e in self._twin_io.items():
            if self.points[name][1].writable and name in self._ctl_out:
                outs[e['name']] = self._ctl_out[name]
        sim.apply_outputs(outs)
        sim.step(dt)
        self._tin += dt
        self._last_twin_in = ins

    def _twin_tags(self):
        ins = getattr(self, '_last_twin_in', None) or {}
        for name, (_ch, td) in self.points.items():
            t = self.tags['IO/' + name]
            if td.writable:
                t.value = self._ctl_out.get(name, _zero(td))
            elif name in ins and ins[name] is not None:
                t.value = ins[name]
            t.quality, t.ts = 'sim', None
        if self.twin is not None:
            for c in self.twin.comps.values():
                nm = 'Panel/' + c.id
                if nm in self.tags:
                    self.tags[nm].value = c.state if c.type in ('potentiometer', 'switch') else bool(c.state)

    # ---------------- 实体
    def _read_real(self, conns):
        ins = {}
        bad = []
        for name, (_ch, td) in self.points.items():
            t = self.tags['IO/' + name]
            if not td.readable:
                c = conns.get(_ch)
                t.value = self._ctl_out.get(name, t.value)
                t.quality = self._rd(c, name).q if c is not None else 'bad'
                continue
            v, q, ts = self._read_point(conns, name)
            if q not in ('good', 'uncertain'):
                bad.append(name)
            if not td.writable:
                ins[name] = v
            t.value, t.quality, t.ts = v, q, ts
        return ins, bad

    def _plc_running(self):
        plcs = _plc_mod().controllers(self)
        return bool(plcs) and all(str(getattr(getattr(p, 'plc', None), 'state', 'STOP')) == 'RUN' for p in plcs)

    def _flush(self, pio, conns):
        """接了线的 out 点 → 安全闸 → 写队列。同一个值、同一次上线、没写过安全值就不重复写。"""
        run = self._plc_running()
        for name in sorted(self._plc_wired):
            pt = self.points.get(name)
            if pt is None:
                continue
            ch, td = pt
            c = conns.get(ch)
            if c is None or self._st(c) not in LIVE:
                continue
            v = self._ctl_out.get(name, _zero(td)) if run else _safe(td)
            key = (c.id, name)
            stamp = (c.epoch, getattr(c, 'safe_seq', 0), v)
            if self._sent.get(key) == stamp:
                continue
            verdict, _why = pio.write(c, name, v, source='plc', block=self.id)
            if verdict == 'allow':
                self._sent[key] = stamp

    def _real_cycle(self, pio, conns, t_abs):
        ins, bad = self._read_real(conns)
        self._ins_now = ins
        try:
            _plc_mod().drive(self, t_abs)
        finally:
            self._ins_now = None
        self._flush(pio, conns)
        for name, (_ch, td) in self.points.items():   # 只写的点显示 PLC 给的值（读回的质量看连接）
            if td.writable and not td.readable:
                self.tags['IO/' + name].value = self._ctl_out.get(name, _zero(td))
        return bad

    # ---------------- 推进
    def _mode(self):
        live, conns, pio, why = self._select()
        mode = 'real' if live else ('twin' if self.twin is not None else ('hold' if self.points else 'none'))
        if mode != self.mode:
            if self.mode in ('real', 'twin', 'hold') and mode in ('real', 'twin', 'hold'):
                self.switches += 1
                try:
                    self.plant.log(self.id, 'info', _tr('{n}：切到{m}', n=self.name, m={'real': _tr('实体设备'), 'twin': _tr('虚拟替身'),
                                                                                      'hold': _tr('保持最后值')}[mode]))
                except Exception:                    # noqa: BLE001
                    pass
            if mode == 'real':
                self._sent.clear()                   # 上线：接了线的输出全部重新下发
            self.mode = mode
        self.why = why
        return mode, conns, pio

    def pump(self, seconds):
        """实时推进（control/api.py 的泵，墙钟驱动）：实体模式每次都读点、扫描 PLC、写输出；替身模式按子步推进替身。"""
        if not self.enabled or self.failure.repair_left > 0 or self.plant.plan.blocked(self):
            return 0.0
        mode, conns, pio = self._mode()
        room = self.plant.dt - self.ahead
        if mode == 'real':
            adv = max(0.0, min(seconds, room))
            self.ahead += adv
            self._real_cycle(pio, conns, self.plant.t + self.ahead)
            return adv
        if mode == 'twin':
            sub = self._sub()
            n = int(min(seconds, room - sub * 0.5) / sub + 1e-9)
            self._tin = self.ahead
            for _ in range(max(0, n)):
                self._twin_sub(sub)
            self.ahead += max(0, n) * sub
            return max(0, n) * sub
        return 0.0

    def step(self, dt):
        mode, conns, pio = self._mode()
        bad = []
        if mode == 'real':
            bad = self._real_cycle(pio, conns, self.plant.t + dt)
        elif mode == 'twin':
            sub = self._sub()
            n = int(round((dt - self.ahead) / sub))
            self._tin = self.ahead
            for _ in range(max(0, n)):
                self._twin_sub(sub)
            self._twin_tags()
        else:
            self._ins_now = {}
            try:
                _plc_mod().drive(self, self.plant.t + dt)
            finally:
                self._ins_now = None
            for name, (_ch, _td) in self.points.items():
                self.tags['IO/' + name].quality = 'bad'
        self.ahead = 0.0
        self._status(mode, conns, pio, bad)

    def _status(self, mode, conns, pio, bad):
        self.hint = ''
        estop = False
        if mode == 'real' and pio is not None:
            estop = any(pio.gate.estop_active(c) for c in conns.values() if any(t.role in ('estop', 'estop_nc') for t in c.tags.values()))
        elif mode == 'twin' and self.twin is not None:
            estop = any(c.type == 'estop' and c.state for c in self.twin.comps.values())
        busy = any(self._ctl_out.get(n) for n in self._plc_wired if self.points.get(n) and self.points[n][1].dtype == 'BOOL')
        if self.tpl_error:
            self.state, self.alarm = 'Stopped', self.tpl_error
        elif estop:
            self.state, self.alarm = 'Stopped', _tr('急停已按下')
        elif mode == 'real' and bad:
            self.state, self.alarm = 'Executing' if busy else 'Idle', _tr('读不到 {p}（PLC 拿到的是上次的值）', p=_tr('、').join(bad[:4]))
        elif mode == 'hold':
            self.state, self.alarm = 'Stopped', self.why or self.twin_error or _tr('实体设备不在线，没有虚拟替身')
        else:
            self.state = 'Executing' if busy else 'Idle'
            self.alarm = self.twin_error if mode == 'twin' else ''
            if mode == 'twin' and self.why:
                self.hint = _tr('实体设备没接上（{w}），先用虚拟替身', w=self.why)
            elif mode == 'twin' and self.conn_view:
                self.hint = _tr('实体设备不在线，先用虚拟替身')
        if not self._plc_wired and self.points and not self.hint:
            self.hint = _tr('用信号线把它接到一台 PLC（勾选"全部 I/O"）')
        self.power_kw = self.idle_power()
        self.set('Device/Mode', mode)
        self.set('Device/Online', mode == 'real')
        self.set('Device/Switches', self.switches)

    # ---------------- PLC 接口
    def ctl_points(self):
        out = []
        for name, (ch, td) in self.points.items():
            d = {'name': name, 'dir': 'out' if td.writable else 'in', 'type': td.plc_type, 'label': td.label or name, 'channel': ch}
            if td.unit:
                d['unit'] = td.unit
            e = self._twin_io.get(name)
            if e is not None:
                d['addr'] = str(e.get('addr') or '').lstrip('%')
                for k in ('contact', 'idle'):
                    if k in e:
                        d[k] = e[k]
            elif td.role == 'estop_nc':
                d['contact'] = 'NC'
            out.append(d)
        return out

    def ctl_get(self, name):
        pt = self.points.get(name)
        if pt is None:
            return None
        td = pt[1]
        if td.writable:
            return self._ctl_out.get(name, _zero(td))
        ins = self._ins_now
        if ins is not None and name in ins:
            return ins[name]
        t = self.tags.get('IO/' + name)
        return t.value if t is not None else None

    def ctl_set(self, name, value):
        pt = self.points.get(name)
        if pt is None:
            return _tr('{name} 没有点 {p}', name=self.name, p=name)
        td = pt[1]
        if not td.writable:
            return _tr('{name} 是设备发给 PLC 的点，不能写', name=name)
        v = _cast(td, value)
        if v is None:
            return _tr('{name} 数值格式不对', name=name)
        self._ctl_out[name] = v
        return ''

    def ctl_hold(self):
        return False

    def ctl_hold_tick(self):
        return False

    def ctl_after_step(self):
        pass

    def ctl_bind(self, out_points):
        self._plc_wired = set(out_points or ())

    # ---------------- 外部写（界面、北向协议）
    def write(self, name, value):
        if name.startswith('IO/'):
            pt = self.points.get(name[3:])
            if pt is None:
                return _tr('没有点位 {name}', name=name)
            ch, td = pt
            if not td.writable:
                return _tr('{name} 只读', name=name)
            if name[3:] in self._plc_wired:
                return _tr('{name} 由 PLC 控制，不能从外部写', name=name)
            v = _cast(td, value)
            if v is None:
                return _tr('{name} 数值格式不对', name=name)
            if self.mode == 'real':
                pio = self._pio()
                c = pio.site.get(self._claimed.get(ch)) if pio is not None else None
                if c is None:
                    return _tr('连接不在线')
                verdict, why = pio.write(c, name[3:], v, source='hmi', block=self.id)
                if verdict != 'allow':
                    return why or _tr('写入被拒绝')
            self._ctl_out[name[3:]] = v
            self.tags[name].value = v
            return ''
        if name.startswith('Panel/') and self.twin is not None:
            c = self.twin.comps.get(name[6:])
            if c is None:
                return _tr('没有点位 {name}', name=name)
            try:
                if c.type in ('potentiometer', 'switch'):
                    self.twin.panel(c.id, 'set', int(float(value)))
                else:
                    on = value if isinstance(value, bool) else str(value).lower() in ('1', 'true', 'on', 'yes')
                    self.twin.panel(c.id, 'press' if on else 'release', hold=None)
            except (TypeError, ValueError):
                return _tr('{name} 数值格式不对', name=name)
            self.tags[name].value = value
            return ''
        return super().write(name, value)

    def inject(self, kind):
        if kind == 'clear' and self.twin is not None:
            self.twin.clear_faults()
        return super().inject(kind)

    # ---------------- 输出
    def view(self):
        d = {'mode': self.mode, 'template': self.tpl_id, 'twin': self.twin_id, 'conns': self.conn_view, 'why': self.why,
             'error': self.tpl_error or self.twin_error, 'switches': self.switches,
             'points': {n: {'v': self.tags['IO/' + n].value, 'q': self.tags['IO/' + n].quality, 'dir': 'out' if td.writable else 'in',
                            'wired': n in self._plc_wired} for n, (_ch, td) in self.points.items()}}
        if self.mode == 'twin' and self.twin is not None:
            v = self.twin.view()
            d['sim'] = {'t': v['t'], 'comps': v['comps'], 'parts': v['parts']}
        return {'device': d, 'hint': self.hint}



class Shadow(_DevioBlock):
    """模式 A1 状态镜像：实体设备的运行 / 故障 / 完成计数镜像成整厂里的一台设备（只读，不写实体设备）。
    计数每加 1：从上游取一件（上游空着或没接上游就新建一件）放到下游，件的档案记 real=True；OEE、甘特、追溯、MES 零件报文照常产生。
    参数 points：{running: 运行点, fault: 故障点, count: 完成计数点}（点名是模板 / 连接里的；不写的项不用）。"""
    kind = 'shadow'
    area = '实体镜像'
    fault_kinds = {}
    DEFAULT_POINTS = {'running': 'RUNNING', 'fault': 'FAULT', 'count': 'COUNT'}

    def build_tags(self):
        self._load_template()
        pts = self.cfg.get('points')
        pts = pts if isinstance(pts, dict) else self.DEFAULT_POINTS
        self.map = {k: str(pts.get(k) or '').strip() for k in ('running', 'fault', 'count')}
        if self.points:
            used = {self.points[n][0] for n in self.map.values() if n in self.points}
            self.channels = sorted(used) or self.channels
        else:
            self.channels = ['main']
            self.points = {}
        self._claimed = {}
        self._last_in = {}
        self.conn_view = {}
        self.why = ''
        self._last = None
        self._due = 0
        self._hold = None
        self.real_count = 0
        self.hint = ''
        A = self.add_tag
        A('Production/Count', 0, _tr('件'), _tr('镜像出的件数'))
        A('Shadow/Running', False, '', _tr('实体设备运行中'), dtype='bool')
        A('Shadow/Fault', False, '', _tr('实体设备报故障'), dtype='bool')
        A('Shadow/RealCount', 0, '', _tr('实体设备的计数'), dtype='int')
        A('Device/Online', False, '', _tr('实体连接全部在线'), dtype='bool')

    def _val(self, conns, key):
        n = self.map.get(key)
        if not n:
            return None, 'good'
        v, q, _ts = self._read_point(conns, n)
        return v, q

    def step(self, dt):
        live, conns, pio, why = self._select()
        self.why = why
        self.set('Device/Online', live)
        if not live:
            self.state = 'Idle'
            self.alarm = why or (_tr('实体设备不在线') if conns else _tr('没有指定连接（参数"连接"或工位）'))
            for k in ('Shadow/Running', 'Shadow/Fault', 'Shadow/RealCount'):
                self.tags[k].quality = 'bad'
            self.power_kw = self.idle_power()
            return
        run, q1 = self._val(conns, 'running')
        flt, q2 = self._val(conns, 'fault')
        cnt, q3 = self._val(conns, 'count')
        if cnt is not None and q3 in ('good', 'uncertain'):
            try:
                cnt = int(cnt)
            except (TypeError, ValueError):
                cnt = None
            if cnt is not None:
                if self._last is None or cnt < self._last:        # 第一次读到 / 计数清零：只当基准
                    self._last = cnt
                elif cnt > self._last:
                    self._due += min(cnt - self._last, 1000)
                    self._last = cnt
                self.real_count = cnt
        blocked = False
        while self._due > 0:
            if self._hold is None:
                item = self.take() if self.ins else None
                if item is None:
                    item = self.plant.new_part(heat=self.name, mold='', defects={}, rework=0)
                self._hold = item
            if self.has_out('out') and not self.put(self._hold, 'out'):
                blocked = True
                break
            self._hold.event(self.plant, self.id, 'processed', real=True)
            self.count += 1
            self._due -= 1
            self._hold = None
        if flt:
            self.state, self.alarm = 'Stopped', _tr('实体设备报故障')
        elif blocked:
            self.state, self.alarm = 'Blocked', ''
        elif run:
            self.state, self.alarm = 'Executing', ''
        else:
            self.state, self.alarm = 'Idle', ''
        self.power_kw = self.idle_power()
        for k, v, q in (('Shadow/Running', bool(run), q1), ('Shadow/Fault', bool(flt), q2), ('Shadow/RealCount', int(self.real_count or 0), q3)):
            self.tags[k].value, self.tags[k].quality = v, q
        self.set('Production/Count', self.count)

    def view(self):
        return {'device': {'mode': 'shadow', 'template': self.tpl_id, 'conns': self.conn_view, 'why': self.why, 'error': self.tpl_error if self.tpl_id else '',
                           'points': self.map, 'real_count': self.real_count, 'pending': self._due}}



def _pno(part):
    """件号（给实体工位的整数）：零件编号末尾 5 位数字（编号 SH<日期><序号>）。"""
    d = ''.join(ch for ch in str(part.get('id') or '') if ch.isdigit())
    return int(d[-5:]) if d else 0


def _on(value):
    return value if isinstance(value, bool) else str(value).strip().lower() in ('1', 'true', 'on', 'yes')


class RealStation(_DevioBlock):
    """模式 D 实体工位：对虚拟产线来说是一台加工设备，加工由实体工位完成（握手见模板 station-id 的说明）：
    来料（取上游 1 件，写件号、清"件到位"，保持低电平 min_low_s）→ 置"件到位" → 工位就绪后置"开始" → 等"完成"
    → 读 合格 / 不合格（有 RFID 时核对件号）→ 置"已读"、清"开始" → 工位清"完成"后清"件到位"、"已读" → 件进下游（不合格走 ng 口）。
    每一步有超时：超时报警、状态 Blocked，等人"手动确认"（当作等的信号已经来了）或"放弃此件"（报废，原因"交接失败"）。
    实体工位不在线、手上又没有件时按虚拟工位加工（节拍 cycle、不合格率 ng_rate）；fallback=stop 时停着等。
    写实体工位要写许可（安全闸），没有许可时握手停在第一步并提示。"""
    kind = 'real_station'
    area = '实体工位'
    fault_kinds = {}
    SIGNALS = {'arrived': 'ARRIVED', 'part_no': 'PART_NO', 'start': 'START', 'ack': 'ACK', 'ready': 'READY', 'busy': 'BUSY', 'done': 'DONE',
               'ok': 'OK', 'ng': 'NG', 'alarm': 'ALARM', 'rfid': 'TAG_UID'}
    WAIT_OF = {'arrive': 'part_no', 'arrive2': 'arrived', 'wait_ready': 'ready', 'wait_done': 'done', 'wait_clear': 'done'}
    WANT = {'arrive': (False, False, False), 'arrive2': (True, False, False), 'wait_ready': (True, False, False), 'wait_done': (True, True, False),
            'wait_clear': (True, False, True)}               # 阶段 → (件到位, 开始, 已读)；其余阶段全 0

    def build_tags(self):
        self._load_template()
        self.sig = self._signals(self.SIGNALS)
        if self.points:
            self.sig = {k: (v if v in self.points else '') for k, v in self.sig.items()}
        self.channels = self._chans_of([v for v in self.sig.values() if v])
        self._claimed, self._last_in, self._sent = {}, {}, {}
        self.conn_view, self.why, self.hint = {}, '', ''
        self.ahead = 0.0
        self.part = None
        self.pno = 0
        self.phase = 'idle'
        self.deadline = None
        self.t_phase = 0.0
        self.timeout_msg = ''
        self.result = None
        self.rfid = None
        self.mode = 'none'
        self.station_alarm = False
        self.offline = False
        self.vpart, self.vleft = None, 0.0
        self.rng_ng = self.plant.child_rng(self.id + ':ng')
        A = self.add_tag
        A('Production/Count', 0, _tr('件'), _tr('完成件数'))
        A('Quality/NG', 0, _tr('件'), _tr('不合格件数'))
        A('Handshake/Phase', 'idle', desc=_tr('握手阶段'), dtype='str')
        A('Handshake/PartNo', 0, desc=_tr('当前件号'), dtype='int')
        A('Handshake/Confirm', False, desc=_tr('手动确认（超时后写 1）'), dtype='bool', writable=True)
        A('Handshake/Abandon', False, desc=_tr('放弃此件（超时后写 1，件按报废记）'), dtype='bool', writable=True)
        A('Device/Mode', 'none', desc=_tr('real 实体 / twin 虚拟'), dtype='str')
        A('Device/Online', False, desc=_tr('实体连接全部在线'), dtype='bool')

    # ---------------- 读写
    def _r(self, conns, key):
        n = self.sig.get(key)
        if not n:
            return None
        v, q, _ = self._read_point(conns, n)
        return v if q in ('good', 'uncertain') else None

    def _w(self, pio, conns, **kv):
        want = {self.sig[k]: v for k, v in kv.items() if self.sig.get(k)}
        res = self._push(pio, conns, want)
        return all(x == 'allow' for x in res.values())

    def _go(self, phase, now):
        self.phase = phase
        self.t_phase = now
        self.deadline = now + float(self.p('timeout_s', 30) or 30)
        self.timeout_msg = ''

    # ---------------- 人工处理
    def confirm(self, who=''):
        """超时后人工确认：当作等的信号已经来了。"""
        if self.part is None:
            return _tr('没有在交接的件')
        self.plant.log(self.id, 'info', _tr('{n}：手动确认（{p}，{w}）', n=self.name, p=self.phase, w=who or '-'))
        self.part.event(self.plant, self.id, 'manual_confirm', phase=self.phase, by=who)
        self.__dict__['_force'] = True
        return ''

    def abandon(self, who=''):
        """放弃此件：按报废记（交接失败），握手信号复位。"""
        if self.part is None:
            return _tr('没有在交接的件')
        self.plant.scrap(self.part, self.id, _tr('交接失败'))
        self.plant.log(self.id, 'info', _tr('{n}：放弃此件 {p}（{w}）', n=self.name, p=self.part.get('id'), w=who or '-'))
        self.part = None
        self.phase = 'reset'
        self.deadline = None
        self.timeout_msg = ''
        return ''

    def write(self, name, value):
        if name == 'Handshake/Confirm':
            return self.confirm('protocol') if _on(value) else ''
        if name == 'Handshake/Abandon':
            return self.abandon('protocol') if _on(value) else ''
        return super().write(name, value)

    # ---------------- 推进
    def _assert(self, pio, conns):
        """把当前阶段想要的输出写下去 → 都写成了（安全闸放行）。"""
        a, st, k = self.WANT.get(self.phase, (False, False, False))
        kv = {'arrived': a, 'start': st, 'ack': k}
        if self.part is not None and self.phase in self.WANT:
            kv['part_no'] = self.pno
        return self._w(pio, conns, **kv)

    def _advance(self, now):
        """→ 这一步归实体管（True）还是可以按虚拟工位算（False）。"""
        live, conns, pio, why = self._select()
        self.why = why
        self.station_alarm = bool(self._r(conns, 'alarm')) if live else False
        if not live and self.part is None:
            self.mode = 'twin' if str(self.p('fallback', 'virtual')) == 'virtual' else 'none'
            return False
        self.mode = 'real'
        self.offline = not live
        if not live:                                  # 交接中断线：等它回来（超时照算）
            self._check_timeout(now)
            return True
        force = self.__dict__.pop('_force', False)
        okw = self._assert(pio, conns)
        ph = self.phase
        if ph == 'reset' and okw:
            self.phase = ph = 'idle'
        if ph == 'idle' and self.part is None and self.vpart is None:
            item = self.take()
            if item is None:
                return True
            self.part, self.pno, self.result, self.rfid = item, _pno(item), None, None
            item.event(self.plant, self.id, 'handoff', dir='v2r', part_no=self.pno)
            self._go('arrive', now)
            okw = self._assert(pio, conns)
            ph = self.phase
        sg = self.sig
        if ph == 'arrive':
            low = float(self.p('min_low_s', 0.3) or 0)
            if force or okw and now - self.t_phase >= low and self._written(conns, sg.get('part_no'), self.pno) \
                    and self._written(conns, sg.get('arrived'), False, never_ok=True):
                self._go('arrive2', now)
        elif ph == 'arrive2':
            if force or okw:
                self._go('wait_ready', now)
        elif ph == 'wait_ready':
            if force or okw and (not sg.get('ready') or self._r(conns, 'ready')):
                self._go('wait_done', now)
        elif ph == 'wait_done':
            if force or okw and self._r(conns, 'done'):
                ng = bool(self._r(conns, 'ng'))
                okv = self._r(conns, 'ok')
                self.result = 'ng' if ng or (not force and sg.get('ok') and okv is False and not sg.get('ng')) else 'ok'
                uid = self._r(conns, 'rfid')
                if uid:
                    self.rfid = int(uid)
                    self.part['rfid'] = self.rfid
                    if (self.rfid & 0xFFFFFF) != (self.pno & 0xFFFFFF):
                        self.part.event(self.plant, self.id, 'rfid_mismatch', rfid=self.rfid, part_no=self.pno)
                        self.plant.log(self.id, 'warn', _tr('{n}：RFID 读到的件号 {r} 和当前件 {p} 对不上', n=self.name, r=self.rfid & 0xFFFFFF, p=self.pno))
                        self.__dict__['_rfid_bad'] = self.__dict__.get('_rfid_bad', 0) + 1
                self._go('wait_clear', now)
        elif ph == 'wait_clear':
            if force or okw and not self._r(conns, 'done'):
                self.phase = 'out'
                self.deadline = None
                self.timeout_msg = ''
        if self.phase != ph:
            self._assert(pio, conns)
        if self.phase == 'out':
            port = 'ng' if self.result == 'ng' and self.has_out('ng') else 'out'
            if not self.has_out(port) or self.put(self.part, port):
                self.part.event(self.plant, self.id, 'processed', real=True, result=self.result, part_no=self.pno, rfid=self.rfid)
                self.count += 1
                if self.result == 'ng':
                    self.ng += 1
                self.part = None
                self.phase = 'idle'
        self._check_timeout(now)
        return True

    def _check_timeout(self, now):
        if self.deadline is not None and now > self.deadline and self.part is not None and not self.timeout_msg:
            sig = self.sig.get(self.WAIT_OF.get(self.phase, ''), '') or self.phase
            self.timeout_msg = _tr('交接超时：等待 {s}', s=sig)
            self.plant.log(self.id, 'warn', self.timeout_msg)
            self.part.event(self.plant, self.id, 'handoff_timeout', phase=self.phase)

    def _virtual(self, dt):
        if self.vpart is None:
            self.vpart = self.take()
            if self.vpart is None:
                return
            self.vleft = self.secs(self.p('cycle', '10'), 10)
        self.vleft -= dt
        if self.vleft <= 0:
            ng = self.rng_ng.random() < float(self.p('ng_rate', 0) or 0)
            port = 'ng' if ng and self.has_out('ng') else 'out'
            if not self.has_out(port) or self.put(self.vpart, port):
                self.vpart.event(self.plant, self.id, 'processed', real=False, result='ng' if ng else 'ok')
                self.count += 1
                self.ng += 1 if ng else 0
                self.vpart = None

    def pump(self, seconds):
        if not self.enabled or self.failure.repair_left > 0:
            return 0.0
        adv = max(0.0, min(seconds, self.plant.dt - self.ahead))
        self.ahead += adv
        self._advance(self.plant.t + self.ahead)
        return adv

    def step(self, dt):
        real = self._advance(self.plant.t + dt)
        self.ahead = 0.0
        if self.vpart is not None or (not real and self.mode == 'twin'):
            self._virtual(dt)
        ref = self.__dict__.get('_last_refusal')
        self.hint = ''
        if self.part is not None and self.mode == 'real' and self.offline:
            self.hint = _tr('实体工位断线，等它重新连上')
        elif self.part is not None and ref:
            self.hint = _tr('写不下去：{w}', w=ref)
        if self.station_alarm:
            self.state, self.alarm = 'Stopped', _tr('实体工位报警')
        elif self.timeout_msg:
            self.state, self.alarm = 'Blocked', self.timeout_msg
        elif self.part is not None and self.phase in ('arrive', 'arrive2', 'wait_ready'):
            self.state, self.alarm = 'Setup', ''
        elif self.phase in ('wait_done', 'wait_clear') or self.vpart is not None:
            self.state, self.alarm = 'Executing', ''
        elif self.phase == 'out':
            self.state, self.alarm = 'Blocked', ''
        else:
            self.state = 'Starved' if self.available() == 0 else 'Idle'
            self.alarm = ''
            if self.mode == 'none':
                self.alarm = self.why or (_tr('实体工位不在线') if self.conn_view else _tr('没有指定连接（参数"连接"或工位）'))
        self.power_kw = self.idle_power()
        self.set('Production/Count', self.count)
        self.set('Quality/NG', self.ng)
        self.set('Handshake/Phase', self.phase)
        self.set('Handshake/PartNo', self.pno if self.part is not None else 0)
        self.set('Device/Mode', self.mode)
        self.set('Device/Online', self.mode == 'real' and bool(self.conn_view) and all(v['state'] in LIVE for v in self.conn_view.values()))

    def view(self):
        left = round(self.deadline - (self.plant.t + self.ahead), 1) if self.deadline is not None and self.part is not None else None
        return {'device': {'mode': self.mode, 'phase': self.phase, 'part': (self.part or {}).get('id'), 'part_no': self.pno if self.part else None,
                           'timeout': self.timeout_msg, 'left_s': left, 'rfid': self.rfid, 'rfid_mismatch': self.__dict__.get('_rfid_bad', 0),
                           'conns': self.conn_view, 'why': self.why, 'signals': self.sig, 'can_confirm': self.part is not None,
                           'virtual_part': (self.vpart or {}).get('id'), 'template': self.tpl_id, 'error': self.tpl_error if self.tpl_id else ''},
                'hint': self.hint}


class Handoff(_DevioBlock):
    """模式 D 交接口（只做虚实边界）。
    dir = v2r：虚拟件到这里 → 写"要料 / 放行"（request）→ 等实体"到位"（arrived）上升沿 → 件交给实体侧（从虚拟产线上消失，排进交接队列）；
    dir = r2v：实体"到位"上升沿 → 在这里出一件进下游：参数 pair 指向配对的 v2r 交接口时按先进先出取回同一件（身份不变），否则新建一件。
    超时、手动确认、放弃同实体工位。实体侧不在线时：v2r 按 transit_s 直接交出，r2v 把配对队列里放满 transit_s 的件取回（纯虚拟演示也能跑通）。"""
    kind = 'handoff'
    area = '交接口'
    fault_kinds = {}
    SIGNALS = {'request': 'REQUEST', 'arrived': 'ARRIVED'}

    def build_tags(self):
        self._load_template()
        self.sig = self._signals(self.SIGNALS)
        if self.points:
            self.sig = {k: (v if v in self.points else '') for k, v in self.sig.items()}
        self.dir = 'r2v' if str(self.p('dir', 'v2r')) == 'r2v' else 'v2r'
        self.channels = self._chans_of([v for v in self.sig.values() if v])
        self._claimed, self._last_in, self._sent = {}, {}, {}
        self.conn_view, self.why, self.hint = {}, '', ''
        self.ahead = 0.0
        self.part = None
        self.phase = 'idle'
        self.deadline = None
        self.timeout_msg = ''
        self.mode = 'none'
        self._arr = None
        self._rises = []
        self._req_on = False
        self.t_low = -1e9
        self.t_take = 0.0
        A = self.add_tag
        A('Production/Count', 0, _tr('件'), _tr('交接件数'))
        A('Handoff/Queue', 0, _tr('件'), _tr('交接队列里的件（实体侧在途）'))
        A('Handshake/Confirm', False, desc=_tr('手动确认（超时后写 1）'), dtype='bool', writable=True)
        A('Handshake/Abandon', False, desc=_tr('放弃此件（超时后写 1，件按报废记）'), dtype='bool', writable=True)
        A('Device/Mode', 'none', desc=_tr('real 实体 / twin 虚拟'), dtype='str')

    def queue(self, bid=None):
        qs = self.plant.__dict__.setdefault('handoff_q', {})
        return qs.setdefault(bid or self.id, [])

    def _r(self, conns, key):
        n = self.sig.get(key)
        if not n:
            return None
        v, q, _ = self._read_point(conns, n)
        return v if q in ('good', 'uncertain') else None

    def confirm(self, who=''):
        if self.dir == 'v2r' and self.part is None:
            return _tr('没有在交接的件')
        self.__dict__['_force'] = True
        self.plant.log(self.id, 'info', _tr('{n}：手动确认（{w}）', n=self.name, w=who or '-'))
        return ''

    def abandon(self, who=''):
        if self.part is None:
            return _tr('没有在交接的件')
        self.plant.scrap(self.part, self.id, _tr('交接失败'))
        self.plant.log(self.id, 'info', _tr('{n}：放弃此件 {p}（{w}）', n=self.name, p=self.part.get('id'), w=who or '-'))
        self.part, self.phase, self.timeout_msg, self.deadline = None, 'reset', '', None
        return ''

    def write(self, name, value):
        if name == 'Handshake/Confirm':
            return self.confirm('protocol') if _on(value) else ''
        if name == 'Handshake/Abandon':
            return self.abandon('protocol') if _on(value) else ''
        return super().write(name, value)

    def _req(self, pio, conns, on, now):
        n = self.sig.get('request')
        if not n:
            return True
        if not on:
            self._push(pio, conns, {n: False})
            if self._req_on:
                self.t_low = now
            self._req_on = False
            return True
        if not self._req_on:                           # 两件之间"要料"至少保持低电平 min_low_s，对方才认得出新的上升沿
            if now - self.t_low < float(self.p('min_low_s', 0.3) or 0) or not self._written(conns, n, False, never_ok=True):
                return False
        ok = self._push(pio, conns, {n: True}).get(n) == 'allow'
        self._req_on = self._req_on or ok
        return ok

    def _hand_over(self):
        self.part['handoff_t'] = self.plant.t
        self.part.event(self.plant, self.id, 'handoff', dir='v2r')
        self.queue().append(self.part)
        self.count += 1
        self.part, self.phase, self.deadline, self.timeout_msg = None, 'idle', None, ''

    def _emit(self, real):
        pair = str(self.p('pair', '') or '')
        q = self.queue(pair) if pair else None
        if self.part is None:
            if q:
                self.part = q.pop(0)
            elif real or not pair:
                self.part = self.plant.new_part(heat=self.name, mold='', defects={}, rework=0)
            else:
                return False
        if not self.has_out('out') or self.put(self.part, 'out'):
            self.part.event(self.plant, self.id, 'handoff', dir='r2v', real=real)
            self.count += 1
            self.part = None
            return True
        return False

    def _advance(self, now):
        live, conns, pio, why = self._select()
        self.why = why
        force = self.__dict__.pop('_force', False)
        arr = self._r(conns, 'arrived') if live else None
        rise = bool(arr) and self._arr is False
        if arr is not None:
            self._arr = bool(arr)
        if self.dir == 'r2v':
            self.mode = 'real' if live else 'twin'
            if live and (rise or force):
                self._rises.append(now)
            pair = str(self.p('pair', '') or '')
            wait = float(self.p('pair_wait_s', 2) or 0)
            while self._rises or self.part is not None:
                # 配对的 v2r 可能同一拍里才把件放进队列：队列空时等一会儿（pair_wait_s），还没有才当成实体侧自己来的新件
                if self.part is None and pair and not self.queue(pair) and self._rises and now - self._rises[0] < wait:
                    break
                if not self._emit(True):
                    break
                if self._rises:
                    self._rises.pop(0)
            return live
        if self.phase == 'reset' and live:
            self._req(pio, conns, False, now)
            self.phase = 'idle'
        if self.part is None and self.phase == 'idle':
            item = self.take()
            if item is None:
                self.mode = 'real' if live else 'twin'
                return live
            self.part, self.t_take = item, now
            self.phase = 'request'
            self.deadline = now + float(self.p('timeout_s', 30) or 30)
            self.timeout_msg = ''
        if not live:
            self.mode = 'twin'
            if self.phase == 'request' and now - self.t_take >= float(self.p('transit_s', 10) or 10):
                self._hand_over()
            return False
        self.mode = 'real'
        if self.phase == 'request':
            raised = self._req(pio, conns, True, now)
            if (raised and rise) or force or (raised and not self.sig.get('arrived')):
                self._req(pio, conns, False, now)
                self._hand_over()
        if self.deadline is not None and now > self.deadline and self.part is not None and not self.timeout_msg:
            self.timeout_msg = _tr('交接超时：等待 {s}', s=self.sig.get('arrived') or 'arrived')
            self.plant.log(self.id, 'warn', self.timeout_msg)
        return True

    def pump(self, seconds):
        if not self.enabled:
            return 0.0
        adv = max(0.0, min(seconds, self.plant.dt - self.ahead))
        self.ahead += adv
        self._advance(self.plant.t + self.ahead)
        return adv

    def step(self, dt):
        self._advance(self.plant.t + dt)
        self.ahead = 0.0
        if self.dir == 'r2v' and self.mode == 'twin':           # 实体侧不在线：配对队列里在途满 transit_s 的件取回
            pair = str(self.p('pair', '') or '')
            q = self.queue(pair) if pair else []
            ts = float(self.p('transit_s', 10) or 10)
            if self.part is not None:
                self._emit(False)
            while self.part is None and q and self.plant.t - float(q[0].get('handoff_t', 0)) >= ts:
                if not self._emit(False):
                    break
        if self.timeout_msg:
            self.state, self.alarm = 'Blocked', self.timeout_msg
        elif self.part is not None:
            self.state, self.alarm = ('Setup' if self.dir == 'v2r' else 'Blocked'), ''
        else:
            self.state, self.alarm = 'Idle', ''
        self.power_kw = 0.0
        self.set('Production/Count', self.count)
        self.set('Handoff/Queue', len(self.queue()))
        self.set('Device/Mode', self.mode)

    def view(self):
        return {'device': {'mode': self.mode, 'dir': self.dir, 'phase': self.phase, 'part': (self.part or {}).get('id'), 'timeout': self.timeout_msg,
                           'queue': len(self.queue()), 'pair': self.p('pair', ''), 'conns': self.conn_view, 'why': self.why, 'signals': self.sig,
                           'can_confirm': self.part is not None}}
