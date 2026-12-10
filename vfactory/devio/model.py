"""点位模型与设备模板。

点位分三层（课程要能在 10 个工位、不同 IP、甚至没有设备的机器上跑同一份工厂模型，所以 IP 不进模型）：
  设备模板   一类设备的点表（点名、地址、类型、读写、缩放、安全值、风险等级）——templates/devices/<id>.yaml，可随课程包分发
  连接实例   模板的一个通道 + 驱动 + 实际地址（IP、站号、机架槽位）+ 凭据 ——现场配置（hub.Site），不进模型文件
  绑定       工厂模型里的设备块（type: device）引用模板和工位 / 连接，信号线把它的点接到 PLC

模板格式（单通道可以省掉 channels，直接写 driver / defaults / tags）：
    id: sort-s7
    label: 通用分拣台（S7-1200 风格）
    channels:
      - id: main
        driver: s7
        defaults: {port: 102, rack: 0, slot: 1, poll_ms: 50}
        tags:
          - {name: S1, label: 入口光电, address: DB100.DBX0.0, dtype: BOOL, access: r}
          - {name: P1_EXTEND, label: 推料气缸, address: DB101.DBX0.0, dtype: BOOL, access: w, safe: false, risk: motion,
             limits: {min_dwell_ms: 200, max_per_s: 5}}
          - {name: HB, label: 心跳, address: DB101.DBX1.0, dtype: BOOL, access: w, internal: true}
          - {name: ESTOP, label: 急停, address: DB100.DBX1.0, dtype: BOOL, access: r, role: estop}
    watchdog: {tag: HB, period_ms: 200, timeout_ms: 1000}   # 主程序翻转心跳；实训台的直通程序超时就断输出
    interlocks: [{write: P1_EXTEND, allow_if: "not ESTOP"}]
    twin: {cell: s04_sort_color}                             # 没有设备时用哪个控制单元场景当虚拟替身（点名对场景的 I/O 名）
    bench: {...}                                             # 虚拟实训台怎么扮演它（实训版 simfactory_pro/bench；开源测试的设备替身 tests/devrig.py 也读 faces/init）

点名就是 PLC 看到的 I/O 名；io 字段写对应的替身 I/O 名（不写 = 同名）。access：r 设备 → 软件（传感器、状态），w 软件 → 设备（命令），rw 两者。
"""
from __future__ import annotations

import glob
import math
import os
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from ..i18n import _tr

DTYPES = ('BOOL', 'INT', 'DINT', 'UINT', 'UDINT', 'WORD', 'DWORD', 'BYTE', 'SINT', 'USINT', 'REAL', 'LREAL', 'STRING')
INTS = ('INT', 'DINT', 'UINT', 'UDINT', 'WORD', 'DWORD', 'BYTE', 'SINT', 'USINT')
QUALITIES = ('good', 'uncertain', 'bad', 'stale', 'sim')
RISKS = ('none', 'motion', 'process')


@dataclass
class TagDef:
    name: str
    address: str = ''
    dtype: str = 'BOOL'
    access: str = 'r'
    label: str = ''
    unit: str = ''
    scan_ms: int = 0                 # 0 = 用连接的 poll_ms
    deadband: float = 0.0
    scale: dict | None = None        # {raw: [0, 27648], eng: [0, 10], clamp: true}
    invert: bool = False
    safe: Any = None                 # 安全值：撤销许可、急停、一键停写、工厂暂停时写下去；不写时开关量输出按 false，数值点不动
    risk: str = 'none'               # none 指示灯一类 / motion 会动的执行器 / process 工艺设定
    limits: dict | None = None       # {min, max, max_per_s, min_dwell_ms}
    role: str = ''                   # estop：为真时所有 motion 写入被拒
    stretch_ms: int = 0              # 输入最短保持（短脉冲展宽）
    internal: bool = False           # 内部点（心跳等），不给 PLC、不进点表
    io: str = ''                     # 对应虚拟替身的 I/O 名
    channel: str = 'main'
    extra: dict = field(default_factory=dict)    # 驱动或实训台自己的字段（模板里其它键）

    @property
    def readable(self):
        return 'r' in self.access

    @property
    def writable(self):
        return 'w' in self.access

    @property
    def twin_io(self):
        return self.io or self.name

    @property
    def plc_type(self):
        """PLC 一侧的类型（BOOL / INT / DINT / REAL）。"""
        t = self.dtype
        if t == 'BOOL':
            return 'BOOL'
        if t in ('REAL', 'LREAL') or self.scale:
            return 'REAL'
        if t in ('DINT', 'UDINT', 'DWORD'):
            return 'DINT'
        if t == 'STRING':
            return 'STRING'
        return 'INT'

    KNOWN = ('name', 'address', 'dtype', 'access', 'label', 'unit', 'scan_ms', 'deadband', 'scale', 'invert', 'safe', 'risk', 'limits', 'role',
             'stretch_ms', 'internal', 'io', 'channel')

    @classmethod
    def from_dict(cls, d: dict, channel='main') -> 'TagDef':
        d = dict(d or {})
        name = str(d.get('name') or '').strip()
        if not name:
            raise ValueError(_tr('点位没有名称'))
        dt = str(d.get('dtype') or d.get('type') or 'BOOL').upper()
        if dt not in DTYPES:
            raise ValueError(_tr('点位 {name} 的类型 {dt} 不认识（可用：{all}）', name=name, dt=dt, all=' '.join(DTYPES)))
        acc = str(d.get('access') or 'r').lower()
        if acc not in ('r', 'w', 'rw'):
            raise ValueError(_tr('点位 {name} 的读写方式只能是 r / w / rw', name=name))
        risk = str(d.get('risk') or 'none')
        if risk not in RISKS:
            risk = 'motion'
        t = cls(name=name, address=str(d.get('address') or d.get('addr') or '').strip(), dtype=dt, access=acc,
                label=str(d.get('label') or ''), unit=str(d.get('unit') or ''), scan_ms=int(d.get('scan_ms') or 0),
                deadband=float(d.get('deadband') or 0), scale=d.get('scale') or None, invert=bool(d.get('invert')),
                safe=d.get('safe'), risk=risk, limits=d.get('limits') or None, role=str(d.get('role') or ''),
                stretch_ms=int(d.get('stretch_ms') or 0), internal=bool(d.get('internal')), io=str(d.get('io') or ''),
                channel=str(d.get('channel') or channel or 'main'))
        t.extra = {k: v for k, v in d.items() if k not in cls.KNOWN and k != 'type' and k != 'addr'}
        if t.scale:
            sc = t.scale
            if not (isinstance(sc.get('raw'), (list, tuple)) and isinstance(sc.get('eng'), (list, tuple)) and len(sc['raw']) == 2 and len(sc['eng']) == 2
                    and sc['raw'][0] != sc['raw'][1]):
                raise ValueError(_tr('点位 {name} 的缩放要写成 {{raw: [下限, 上限], eng: [下限, 上限]}}', name=name))
        if t.writable and t.safe is None:
            t.safe = False if dt == 'BOOL' else (None if dt == 'STRING' else 0)
        return t

    def to_dict(self):
        d = {k: v for k, v in asdict(self).items() if k != 'extra'}
        d = {k: v for k, v in d.items() if v not in (None, '', 0, False, {}) or k in ('name', 'dtype', 'access')}
        d.update(self.extra or {})
        return d


@dataclass
class TagValue:
    v: Any = None                    # 工程值（缩放、取反后）
    raw: Any = None
    q: str = 'bad'                   # good / uncertain / bad / stale / sim
    ts_src: float | None = None      # 设备时间戳（秒）
    ts_rx: float = 0.0               # 主程序收到时刻（墙钟秒）
    changes: int = 0
    last_change: float = 0.0

    def view(self):
        return {'v': self.v, 'raw': self.raw, 'q': self.q, 'ts': self.ts_src or self.ts_rx or None, 'changes': self.changes}


# ---------------------------------------------------------------- 换算
def to_eng(td: TagDef, raw):
    if raw is None:
        return None
    if td.dtype == 'BOOL':
        v = bool(raw)
        return (not v) if td.invert else v
    if td.dtype == 'STRING':
        return str(raw)
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return None
    sc = td.scale
    if sc:
        r0, r1 = float(sc['raw'][0]), float(sc['raw'][1])
        e0, e1 = float(sc['eng'][0]), float(sc['eng'][1])
        v = e0 + (v - r0) * (e1 - e0) / (r1 - r0)
        if sc.get('clamp'):
            v = max(min(e0, e1), min(max(e0, e1), v))
        return round(v, 6)
    if td.dtype in INTS:
        return int(v)
    return v


def to_raw(td: TagDef, eng):
    """工程值 → 驱动写的原始值。类型不对抛 ValueError。"""
    if td.dtype == 'BOOL':
        if isinstance(eng, str):
            v = eng.strip().lower() in ('1', 'true', 'on', 'yes')
        else:
            v = bool(eng)
        return (not v) if td.invert else v
    if td.dtype == 'STRING':
        return '' if eng is None else str(eng)
    v = float(eng)
    if math.isnan(v) or math.isinf(v):
        raise ValueError(_tr('{name} 不能写 NaN / 无穷大', name=td.name))
    sc = td.scale
    if sc:
        r0, r1 = float(sc['raw'][0]), float(sc['raw'][1])
        e0, e1 = float(sc['eng'][0]), float(sc['eng'][1])
        v = r0 + (v - e0) * (r1 - r0) / (e1 - e0)
    if td.dtype in INTS:
        v = int(round(v))
        lo, hi = INT_RANGE.get(td.dtype, (None, None))
        if lo is not None and not (lo <= v <= hi):
            raise ValueError(_tr('{name} 的值 {v} 超出 {dt} 的范围', name=td.name, v=v, dt=td.dtype))
    return v


INT_RANGE = {'INT': (-32768, 32767), 'SINT': (-128, 127), 'DINT': (-2 ** 31, 2 ** 31 - 1), 'UINT': (0, 65535), 'WORD': (0, 65535),
             'UDINT': (0, 2 ** 32 - 1), 'DWORD': (0, 2 ** 32 - 1), 'BYTE': (0, 255), 'USINT': (0, 255)}


def changed(td: TagDef, old, new) -> bool:
    if old is None or new is None:
        return old is not new
    if td.deadband and isinstance(new, (int, float)) and isinstance(old, (int, float)) and not isinstance(new, bool):
        return abs(new - old) >= td.deadband
    return old != new


# ---------------------------------------------------------------- 设备模板
def _dirs():
    from .. import paths
    out = [paths.app('templates', 'devices')]
    h = paths.home('devices')
    if os.path.normcase(h) != os.path.normcase(out[0]):
        out.append(h)
    return out


_CACHE: dict = {'t': 0.0, 'data': {}}


def templates(reload=False) -> dict:
    """全部设备模板 {id: 规范化后的模板}。2 秒内重复调用用缓存。"""
    if not reload and time.time() - _CACHE['t'] < 2 and _CACHE['data']:
        return _CACHE['data']
    import yaml
    out = {}
    for d in _dirs():
        for f in sorted(glob.glob(os.path.join(d, '*.yaml'))):
            try:
                with open(f, encoding='utf-8') as fh:
                    raw = yaml.safe_load(fh) or {}
                t = normalize(raw)
                t['_file'] = f
                out[t['id']] = t
            except Exception as e:                      # noqa: BLE001 坏模板不影响别的
                out[os.path.splitext(os.path.basename(f))[0]] = {'id': os.path.splitext(os.path.basename(f))[0], 'error': str(e), 'channels': [],
                                                                   'label': os.path.basename(f)}
    _CACHE.update(t=time.time(), data=out)
    return out


def template(tid):
    if not tid:
        return None
    t = templates().get(str(tid))
    if t is None or t.get('error'):
        return None
    return t


def normalize(raw: dict) -> dict:
    """模板 → {id, label, channels:[{id, driver, defaults, tags:[TagDef]}], tags:{名: TagDef}, watchdog, interlocks, twin, bench}。"""
    raw = dict(raw or {})
    tid = str(raw.get('id') or '').strip()
    if not tid:
        raise ValueError(_tr('设备模板缺少 id'))
    chans = raw.get('channels')
    if not chans:
        chans = [{'id': 'main', 'driver': raw.get('driver'), 'defaults': raw.get('defaults') or {}, 'tags': raw.get('tags') or []}]
    out_ch, names = [], {}
    for c in chans:
        cid = str(c.get('id') or 'main')
        drv = str(c.get('driver') or '').strip()
        if not drv:
            raise ValueError(_tr('模板 {tid} 的通道 {cid} 没写驱动', tid=tid, cid=cid))
        tags = []
        for td in c.get('tags') or []:
            t = TagDef.from_dict(td, cid)
            if t.name in names:
                raise ValueError(_tr('模板 {tid} 里点位 {name} 重名', tid=tid, name=t.name))
            names[t.name] = t
            tags.append(t)
        out_ch.append({'id': cid, 'driver': drv, 'label': c.get('label') or '', 'defaults': dict(c.get('defaults') or {}), 'tags': tags})
    wd = raw.get('watchdog') or None
    if wd and wd.get('tag') and wd['tag'] not in names:
        raise ValueError(_tr('模板 {tid} 的看门狗点 {tag} 不在点表里', tid=tid, tag=wd['tag']))
    for il in raw.get('interlocks') or []:
        if il.get('write') not in names:
            raise ValueError(_tr('模板 {tid} 的联锁写的是不存在的点 {w}', tid=tid, w=il.get('write')))
    return {'id': tid, 'label': str(raw.get('label') or tid), 'desc': str(raw.get('desc') or ''), 'vendor_style': raw.get('vendor_style') or '',
            'channels': out_ch, 'tags': names, 'watchdog': wd, 'interlocks': list(raw.get('interlocks') or []), 'twin': raw.get('twin') or None,
            'bench': raw.get('bench') or None, 'version': raw.get('version') or 1}


def channel(t: dict, cid='main'):
    for c in t.get('channels') or []:
        if c['id'] == cid:
            return c
    return None


def public(t: dict) -> dict:
    """给接口和前端：TagDef 转成字典。"""
    if not t:
        return t
    return {'id': t['id'], 'label': t.get('label'), 'desc': t.get('desc', ''), 'error': t.get('error'), 'twin': t.get('twin'),
            'watchdog': t.get('watchdog'), 'interlocks': t.get('interlocks') or [], 'bench': bool(t.get('bench')),
            'channels': [{'id': c['id'], 'driver': c['driver'], 'label': c.get('label', ''), 'defaults': c.get('defaults') or {},
                          'tags': [x.to_dict() for x in c['tags']]} for c in t.get('channels') or []]}
