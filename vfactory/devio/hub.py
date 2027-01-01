"""连接与现场配置。

Connection = 一条连接（一个驱动实例 + 它的点表）。状态机 disabled → connecting → online → degraded → offline。
degraded = 通讯正常但有问题：部分点读不到、心跳写不进去、设备停机（PLC 在 STOP，值是冻结的，质量给 stale）。
建连失败退避重连 1 → 2 → 5 → 10 s；读通一遍才算连上，才重新从 1 s 开始退避。重连成功后不自动恢复写入（写许可按连接的 epoch 失效，见 safety.py）。
写入只有一个入口：PlantIO.write（经安全闸）→ Connection.enqueue；安全值（safe_state）是唯一绕过许可的写入。

Site = 一台服务器上的全部连接（现场配置，存 settings 表 devio:<站点>；凭据字段按驱动 Schema 的 x-secret 加密保存、读出打码）。
连接的点表：模板（template + channel）给默认点表；连接自己的 tags 列表（点表编辑器保存的）优先。
"""
from __future__ import annotations

import asyncio
import copy
import ipaddress
import json
import logging
import os
import socket
import time
from collections import deque

from ..i18n import _tr
from . import model as M
from . import registry
from .driver import Sink
from .trace import Trace

log = logging.getLogger('vfactory.devio')
BACKOFF = (1.0, 2.0, 5.0, 10.0)
MASK = '******'
DEFAULT_ALLOW = '127.0.0.0/8,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,169.254.0.0/16,100.64.0.0/10,::1/128,fc00::/7,fe80::/10'


# ---------------------------------------------------------------- 网络收口
def allow_nets():
    v = os.environ.get('VF_DEVIO_ALLOW', DEFAULT_ALLOW).strip()
    if v in ('*', 'any', 'all'):
        return None
    out = []
    for s in v.split(','):
        s = s.strip()
        if s:
            try:
                out.append(ipaddress.ip_network(s, strict=False))
            except ValueError:
                pass
    return out


def host_allowed(host) -> str:
    """'' = 允许；否则是拒绝原因。主机名按解析出的全部地址判断。"""
    nets = allow_nets()
    if nets is None or not host:
        return ''
    h = str(host).strip().strip('[]')
    try:
        addrs = [ipaddress.ip_address(h)]
    except ValueError:
        try:
            addrs = list({ipaddress.ip_address(ai[4][0].split('%')[0]) for ai in socket.getaddrinfo(h, None)})
        except (socket.gaierror, UnicodeError, ValueError):
            return _tr('解析不了主机名 {h}', h=h)
    for a in addrs:
        if not any(a in n for n in nets):
            return _tr('地址 {a} 不在允许的设备网段里（服务器环境变量 VF_DEVIO_ALLOW）', a=a)
    return ''


def inproc_allowed() -> bool:
    return registry.inproc()


def config_host(cfg: dict) -> str:
    c = cfg or {}
    h = str(c.get('host') or '').strip()
    if not h:
        ep = str(c.get('endpoint') or c.get('url') or '').strip()
        if '://' in ep:
            from urllib.parse import urlparse
            try:
                h = urlparse(ep).hostname or ''
            except ValueError:
                h = ''
        elif ep:
            h = ep.rsplit(':', 1)[0] if ep.count(':') == 1 else ep
    return h


def err_text(e) -> str:
    """An exception as a message for people: our own texts as they are, anything else with its type in front."""
    s = str(e)
    if not s:
        return type(e).__name__
    own = type(e).__module__.startswith('vfactory.') or (type(e) in (ConnectionError, PermissionError, RuntimeError, ValueError)
                                                          and getattr(e, 'errno', None) is None)
    return s if own else f'{type(e).__name__}: {s}'


def some(names, k=8) -> str:
    names = list(names)
    return _tr('、').join(names[:k]) + (f' … (+{len(names) - k})' if len(names) > k else '')


# ---------------------------------------------------------------- 凭据
_FERNET = None


def _fernet():
    global _FERNET
    if _FERNET is None:
        from cryptography.fernet import Fernet
        from .. import paths
        p = paths.data('devio.key')
        if not os.path.exists(p):
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, 'wb') as f:
                f.write(Fernet.generate_key())
            try:
                os.chmod(p, 0o600)
            except OSError:
                pass
        with open(p, 'rb') as f:
            _FERNET = Fernet(f.read().strip())
    return _FERNET


def secret_keys(driver):
    cls = registry.get(driver)
    props = ((cls.schema() if cls is not None and hasattr(cls, 'schema') else {}) or {}).get('properties') or {}
    if not props:
        r = registry.REMOTE.get(driver)
        props = (((r or {}).get('info') or {}).get('config_schema') or {}).get('properties') or {}
    return {k for k, v in props.items() if isinstance(v, dict) and v.get('x-secret')}


def seal(cfg: dict, keys) -> dict:
    out = dict(cfg)
    for k in keys:
        v = out.get(k)
        if v not in (None, '', MASK) and not str(v).startswith('enc:'):
            out[k] = 'enc:' + _fernet().encrypt(str(v).encode()).decode()
    return out


def unseal(cfg: dict) -> dict:
    out = dict(cfg)
    for k, v in list(out.items()):
        if isinstance(v, str) and v.startswith('enc:'):
            try:
                out[k] = _fernet().decrypt(v[4:].encode()).decode()
            except Exception:                        # noqa: BLE001 换了密钥：当作没填
                out[k] = ''
    return out


def masked(cfg: dict, keys) -> dict:
    return {k: (MASK if k in keys and v not in (None, '') else v) for k, v in (cfg or {}).items()}


# ---------------------------------------------------------------- 连接
class Connection(Sink):
    def __init__(self, site, cfg: dict):
        self.site = site
        self.cfg = copy.deepcopy(cfg)
        self.id = str(cfg['id'])
        self.driver = str(cfg.get('driver') or '')
        self.access = 'rw' if cfg.get('access') == 'rw' else 'ro'
        self.enabled = cfg.get('enabled', True) is not False
        self.template_id = cfg.get('template') or ''
        self.channel_id = cfg.get('channel') or 'main'
        tpl = M.template(self.template_id) if self.template_id else None
        ch = M.channel(tpl, self.channel_id) if tpl else None
        if tpl is not None and ch is None:
            raise ValueError(_tr('模板 {t} 没有通道 {c}', t=self.template_id, c=self.channel_id))
        if not self.driver and ch is not None:
            self.driver = ch['driver']
        self.template = tpl
        base = dict(ch.get('defaults') or {}) if ch else {}
        base.update(unseal(cfg.get('config') or {}))
        self.config = base
        if cfg.get('tags'):
            tags = [M.TagDef.from_dict(t, self.channel_id) for t in cfg['tags']]
        else:
            tags = [copy.deepcopy(t) for t in (ch['tags'] if ch else [])]
        self.tags: dict = {}
        for t in tags:
            if t.name in self.tags:
                raise ValueError(_tr('连接 {id} 的点位 {n} 重名', id=self.id, n=t.name))
            self.tags[t.name] = t
        self.values: dict = {n: M.TagValue() for n in self.tags}
        self.written: dict = {}                     # 点名 → (原始值, 墙钟) 最近一次成功写下去的
        self.state = 'disabled' if not self.enabled else 'offline'
        self.since = None
        self.last_error = ''
        self.errors: dict = {}                      # 逐点错误：define 查出来的 + 运行中读不到的 + 心跳点写不进去
        self.halted = ''                            # 设备没在运行（PLC 停机）：说明；'' = 正常
        self.notes: list = []                       # 驱动的提醒（不影响使用，如服务器改慢了发布周期）
        self._def_errs: dict = {}
        self._told = ''                             # last_error 里由 _sync 写上去的那一句（恢复后清掉它）
        self._fails = 0                             # 连续失败次数（退避）；读通一遍才清零
        self.epoch = 0                              # 每次上线 +1：写许可、"已停写"按它失效
        self.owner = None                           # 占用它的工厂（pid），一个连接同一时刻只属于一个工厂实例
        self.stats = {'polls': 0, 'errors': 0, 'last_ms': 0.0, 'p95_ms': 0.0, 'writes_ok': 0, 'writes_fail': 0, 'bytes_tx': 0, 'bytes_rx': 0,
                      'reconnects': 0}
        self._lat = deque(maxlen=200)
        self.logbuf = deque(maxlen=2000)
        self.trace_buf = Trace(proto=self.driver)
        self.drv = None
        self.task = None
        self._wq: list = []
        self._wev = None
        self._verify: dict = {}
        self._stopping = False
        self.adapter_info = None
        self.watchdog = (tpl or {}).get('watchdog') if tpl else (cfg.get('watchdog') or None)
        if self.watchdog and self.watchdog.get('tag') not in self.tags:
            self.watchdog = None
        self._hb = False
        self._hb_t = 0.0
        self._hb_bad = 0
        self._hb_err = ''

    # ---- 信息
    @property
    def poll_s(self):
        try:
            return max(0.01, float(self.config.get('poll_ms') or 100) / 1000)
        except (TypeError, ValueError):
            return 0.1

    @property
    def blocked(self) -> str:
        """为什么现在不能给写许可：心跳写不进去（设备侧的看门狗不起作用），或者设备停机。'' = 可以。"""
        return self._hb_err or self.halted

    def label(self):
        return self.cfg.get('label') or self.id

    def public(self, values=False):
        keys = secret_keys(self.driver)
        d = {'id': self.id, 'label': self.label(), 'driver': self.driver, 'template': self.template_id, 'channel': self.channel_id, 'access': self.access,
             'enabled': self.enabled, 'config': masked(self.config, keys), 'state': self.state, 'since': self.since, 'error': self.last_error,
             'stats': dict(self.stats), 'owner': self.owner, 'epoch': self.epoch, 'tag_errors': dict(self.errors),
             'halted': self.halted, 'notes': list(self.notes),
             'custom_tags': bool(self.cfg.get('tags')), 'trace_on': self.trace_buf.on, 'site': self.site.name if self.site else '',
             'tags': [t.to_dict() for t in self.tags.values()]}
        if values:
            d['values'] = {n: self.read(n).view() for n in self.tags}
        if self.adapter_info:
            d['adapter'] = self.adapter_info
        return d

    # ---- Sink：驱动回报
    def push(self, samples):
        now = time.time()
        for s in samples or ():
            try:
                name, raw = s[0], s[1]
                q = s[2] if len(s) > 2 and s[2] else 'good'
                ts = s[3] if len(s) > 3 else None
            except (TypeError, IndexError):
                continue
            td = self.tags.get(name)
            if td is None:
                continue
            tv = self.values[name]
            v = M.to_eng(td, raw) if q != 'bad' or raw is not None else tv.v
            if M.changed(td, tv.v, v):
                tv.changes += 1
                tv.last_change = now
                if td.dtype == 'BOOL' and v and not tv.v:
                    tv.__dict__['rise'] = now
                tv.v = v
            tv.raw, tv.q = raw, q if q in M.QUALITIES else 'uncertain'
            tv.ts_src = (ts / 1000.0 if ts and ts > 1e11 else ts) if ts else None
            tv.ts_rx = now
            vf = self._verify.get(name)
            if vf is not None:
                want, t0 = vf
                if M.to_eng(td, want) == v:
                    self._verify.pop(name, None)
                elif now - t0 > max(1.0, 4 * self.poll_s):
                    self._verify.pop(name, None)
                    self.log('warn', _tr('{n} 写入未生效：写的是 {w}，读回 {v}', n=name, w=M.to_eng(td, want), v=v))

    def trace(self, direction, data, text=''):
        if isinstance(data, (bytes, bytearray)):
            self.stats['bytes_tx' if direction == 'tx' else 'bytes_rx'] += len(data)
        self.trace_buf.add(direction, data, text)

    def log(self, level, msg):
        self.logbuf.append((time.time(), level, str(msg)))
        if level == 'error':
            log.info('devio %s: %s', self.id, msg)

    def status(self, state, **info):
        if state == 'offline' or state in ('online', 'degraded') and self.state != 'connecting':       # 建连过程中由 _run 决定什么时候算连上
            if state == 'offline':
                self._mark_bad()
            self.state = state
        if info.get('error'):
            self.last_error, self._told = str(info['error']), ''
        elif state == 'online':
            self.last_error = self._told

    # ---- 读
    def read(self, name) -> M.TagValue:
        td = self.tags.get(name)
        tv = self.values.get(name)
        if td is None or tv is None:
            return M.TagValue(q='bad')
        now = time.time()
        if not td.readable:                         # 只写的点：显示最近写下去的值
            w = self.written.get(name)
            out = M.TagValue(v=M.to_eng(td, w[0]) if w else None, raw=w[0] if w else None, q='good' if (w and self.state in ('online', 'degraded')) else 'bad',
                             ts_rx=w[1] if w else 0.0)
            return out
        out = M.TagValue(tv.v, tv.raw, tv.q, tv.ts_src, tv.ts_rx, tv.changes, tv.last_change)
        if self.state not in ('online', 'degraded'):
            out.q = 'bad'
        elif out.q == 'good':
            per = (td.scan_ms / 1000.0) if td.scan_ms else self.poll_s
            limit = max(3 * per, 0.5) if not getattr(self.drv, 'PUSH', False) else max(30.0, 3 * per)
            if now - tv.ts_rx > limit:
                out.q = 'stale'
        if self.halted and out.q in ('good', 'uncertain'):       # 设备停机：读得到，但值是停机那一刻的
            out.q = 'stale'
        if td.stretch_ms and td.dtype == 'BOOL' and not out.v:
            r = tv.__dict__.get('rise')
            if r and now - r < td.stretch_ms / 1000.0:
                out.v = True
        return out

    def _mark_bad(self):
        for tv in self.values.values():
            if tv.q != 'bad':
                tv.q = 'bad'

    # ---- 写
    def enqueue(self, items, meta=None):
        """items [(点名, 工程值)] → {点名: 错误}；合法的进写队列（下一个周期前写下去）。"""
        errs, ok = {}, []
        if self.access != 'rw':                                  # 只读连接一个字节也不写（各条写入路径的最后一道关）
            return {name: _tr('连接 {c} 是只读的', c=self.id) for name, _ in items}
        for name, v in items:
            td = self.tags.get(name)
            if td is None:
                errs[name] = _tr('没有点位 {n}', n=name)
                continue
            if not td.writable:
                errs[name] = _tr('{n} 是只读点', n=name)
                continue
            try:
                ok.append((name, M.to_raw(td, v), meta))
            except (TypeError, ValueError) as e:
                errs[name] = str(e) or _tr('{n} 数值格式不对', n=name)
        if ok:
            self._wq.extend(ok)
            if self._wev is not None:
                self._wev.set()
        return errs

    async def write_now(self, items, timeout=3.0):
        """直接写并等结果（试连接、安全态）：{点名: 错误或 ''}。"""
        fut = asyncio.get_running_loop().create_future()
        res: dict = {}
        errs = self.enqueue(items, {'fut': fut, 'res': res, 'n': len(items)})
        res.update(errs)
        if len(errs) == len(items):
            return res
        if self.drv is None or self.state not in ('online', 'degraded'):
            self._wq = [w for w in self._wq if w[2] is None or w[2].get('fut') is not fut]
            for n, _ in items:
                res.setdefault(n, _tr('连接不在线'))
            return res
        try:
            await asyncio.wait_for(asyncio.shield(fut), timeout)
        except asyncio.TimeoutError:
            for n, _ in items:
                res.setdefault(n, _tr('写入超时'))
        return res

    def safe_items(self, risk=None, commands=False):
        """安全值：模板写了 safe 的点按 safe；没写时开关量输出默认 false（断开），数值点不动。心跳等内部点只有写了 safe 才写。
        commands=True：只要命令（开关量输出和 risk: motion 的点），给定值之类的数值点保持原值。"""
        out = []
        for t in self.tags.values():
            if not t.writable or (risk is not None and t.risk != risk):
                continue
            if commands and t.dtype != 'BOOL' and t.risk != 'motion':
                continue
            v = t.safe
            if v is None and t.dtype == 'BOOL' and not t.internal:
                v = False
            if v is not None:
                out.append((t.name, v))
        return out

    def safe_state(self, reason='', risk=None, commands=False):
        """把可写点写成安全值（排到写队列最前面）。"""
        self.safe_seq = getattr(self, 'safe_seq', 0) + 1        # 设备块据此清掉"已发送"缓存，恢复后重新下发
        if self.access != 'rw':                                  # 只读连接一个字节也不写（安全值也不写）
            return
        items = self.safe_items(risk, commands)
        if not items:
            return
        good = []
        for name, v in items:
            try:
                good.append((name, M.to_raw(self.tags[name], v), {'safe': reason}))
            except (TypeError, ValueError):
                pass
        drop = {n for n, _, _ in good}
        self._wq = good + [w for w in self._wq if w[0] not in drop]
        if self._wev is not None:
            self._wev.set()
        self.log('warn', _tr('进入安全态（{r}）', r=reason or '-'))
        from .safety import write_audit
        write_audit({'t': round(time.time(), 3), 'pid': self.owner, 'event': 'safe', 'conn': self.id, 'items': dict(items), 'reason': reason,
                     'risk': risk, 'online': self.state in ('online', 'degraded')})

    async def _do_write(self, drv, items):
        last = {}
        for name, raw, meta in items:            # 同一点只写最后一次的值
            last[name] = (raw, meta)
        pairs = [(n, rv[0]) for n, rv in last.items()]
        cause = ''
        try:
            res = await asyncio.wait_for(drv.write(pairs), self.timeout_s()) or {}
        except Exception as e:                       # noqa: BLE001 整条连接的问题：重连，原因留在连接的错误里
            cause = _tr('写入超时') if isinstance(e, asyncio.TimeoutError) else err_text(e)
            res = {n: cause for n, _ in pairs}
        now = time.time()
        metas = {}
        for name, raw, meta in items:
            if meta and meta.get('fut') is not None:
                metas[id(meta)] = meta
        for n, raw in pairs:
            e = res.get(n) or ''
            if e:
                self.stats['writes_fail'] += 1
                self.log('error', _tr('写 {n} 失败：{e}', n=n, e=e))
            else:
                self.stats['writes_ok'] += 1
                self.written[n] = (raw, now)
                td = self.tags[n]
                if td.readable:
                    self._verify[n] = (raw, now)
        for meta in metas.values():
            r = meta['res']
            for n, _ in pairs:
                if any(w[0] == n and w[2] is meta for w in items):
                    r[n] = res.get(n) or ''
            if not meta['fut'].done():
                meta['fut'].set_result(True)
        if cause:
            raise ConnectionError(_tr('写入失败，重新连接：{e}', e=cause))

    def timeout_s(self):
        try:
            return max(0.2, float(self.config.get('timeout_ms') or 2000) / 1000 * 1.5)
        except (TypeError, ValueError):
            return 3.0

    # ---- 生命周期
    async def start(self):
        await self.stop()
        self._stopping = False
        if not self.enabled:
            self.state = 'disabled'
            return
        self._wev = asyncio.Event()
        self.task = asyncio.get_running_loop().create_task(self._run())

    async def stop(self):
        self._stopping = True
        t, self.task = self.task, None
        if t is not None:
            t.cancel()
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass
        self.state = 'disabled' if not self.enabled else 'offline'
        self.halted = self._hb_err = ''
        self._mark_bad()

    async def _beat(self, drv, tag):
        """写一次心跳。写不进去（点被设备拒绝）时设备侧的看门狗不起作用：连接降级，不给写许可，继续重试。连着两次才算，偶尔一次不算。"""
        self._hb = not self._hb
        self._hb_t = time.time()
        try:
            res = await asyncio.wait_for(drv.write([(tag, M.to_raw(self.tags[tag], self._hb))]), self.timeout_s()) or {}
        except asyncio.TimeoutError:
            raise ConnectionError(_tr('心跳写入超时')) from None
        e = res.get(tag)
        self._hb_bad = self._hb_bad + 1 if e else 0
        if not e:
            self._hb_err = ''
        elif self._hb_bad >= 2:
            self._hb_err = _tr('心跳写不进去：{e}。设备侧的看门狗不起作用，暂时不给写许可', e=e)

    def _sync(self, drv):
        """把点表错误、读不到的点、心跳、设备停机合成连接的状态。只在变化时记日志（不是每个周期一条）。"""
        errs = {**self._def_errs, **(getattr(drv, 'point_errors', None) or {})}
        if self._hb_err:
            errs[self.watchdog['tag']] = self._hb_err
        if errs != self.errors:
            by: dict = {}
            for n, e in errs.items():
                if self.errors.get(n) != e:
                    by.setdefault(e, []).append(n)
                    if n in self.values and n != (self.watchdog or {}).get('tag'):
                        self.values[n].q = 'bad'
            for e, names in by.items():
                self.log('error', _tr('点位 {n}：{e}', n=some(names), e=e))
            back = [n for n in self.errors if n not in errs]
            if back:
                self.log('info', _tr('点位恢复正常：{n}', n=some(back)))
            self.errors = errs
        halted = str(getattr(drv, 'halted', '') or '')
        if halted != self.halted:
            self.log('warn' if halted else 'info', halted or _tr('设备恢复运行'))
            self.halted = halted
        notes = [str(x) for x in getattr(drv, 'notes', None) or []]
        if notes != self.notes:
            for x in notes:
                self.log('warn', x)
            self.notes = notes
        told = self.blocked
        if told != self._told:
            if told or self.last_error == self._told:
                self.last_error = told
            self._told = told
        self.state = 'degraded' if errs or halted or getattr(drv, 'degraded', False) else 'online'     # 适配器自己报的 degraded 由它报 online 解除

    async def _run(self):
        self._fails = 0
        while not self._stopping:
            self.state = 'connecting'
            drv = None
            try:
                cls = registry.get(self.driver)
                if cls is None:
                    raise RuntimeError(_tr('驱动 {d} 不可用（没装、加载失败或适配器不在线）', d=self.driver))
                if not getattr(cls, 'REMOTE', False) and not inproc_allowed():
                    raise RuntimeError(_tr('这台服务器禁用了进程内驱动（VF_DEVIO_INPROC=0），请经适配器或边缘代理接入'))
                why = host_allowed(config_host(self.config)) if not getattr(cls, 'REMOTE', False) else ''
                if why:
                    raise PermissionError(why)
                drv = cls(self.id, self.config, self)
                await asyncio.wait_for(drv.open(), self.timeout_s() + 1)
                self._def_errs = dict(await asyncio.wait_for(drv.define(list(self.tags.values())), self.timeout_s() + 1) or {})
                samples = await asyncio.wait_for(drv.poll(), self.timeout_s())      # 端口通、握手成功不等于能读：读通一遍才算连上
                self.drv = drv
                self._hb_bad, self._hb_err = 0, ''
                self.push(samples)
                self.epoch += 1
                self.stats['reconnects'] += 1 if self.since else 0
                self.since = time.time()
                self.last_error = self._told = ''
                self.log('info', _tr('已连接（第 {e} 次上线）', e=self.epoch))
                self._sync(drv)
                if self.access == 'rw':
                    # 先把命令写回安全值、再开始心跳：设备上可能还留着上次的命令（断线、服务器重启前写的），
                    # 直通程序见心跳恢复就会放行它们。给定值等数值点不动（单独不会让设备动）。
                    self.safe_state(_tr('上线'), commands=True)
                await self._loop(drv)
            except asyncio.CancelledError:
                if drv is not None:
                    await self._close(drv)
                raise
            except Exception as e:                   # noqa: BLE001
                self.stats['errors'] += 1
                self.last_error, self._told = err_text(e), ''
                self.log('error', self.last_error)
            if drv is not None:
                await self._close(drv)
            self.drv = None
            self.state = 'offline'
            self.halted = self._hb_err = ''           # 断线了就不知道了，连上后重新判断
            self._mark_bad()
            for name, raw, meta in self._wq:          # 断线时队列里的写入作废（重连后不补写）
                if meta and meta.get('fut') is not None and not meta['fut'].done():
                    meta['res'].setdefault(name, _tr('连接断开'))
                    meta['fut'].set_result(False)
            self._wq = []
            await asyncio.sleep(BACKOFF[min(self._fails, len(BACKOFF) - 1)])
            self._fails += 1

    async def _close(self, drv):
        try:
            await asyncio.wait_for(drv.close(), 2)
        except Exception:                            # noqa: BLE001
            pass

    async def _loop(self, drv):
        per = self.poll_s
        wd = self.watchdog
        hb_per = max(0.05, float((wd or {}).get('period_ms') or 200) / 1000) if wd else 0
        push = getattr(drv, 'PUSH', False)
        while not self._stopping:
            t_cycle = time.perf_counter()
            if self._wq:
                items, self._wq = self._wq, []
                await self._do_write(drv, items)
            if wd and self.access == 'rw' and time.time() - self._hb_t >= hb_per:
                await self._beat(drv, wd['tag'])
            t0 = time.perf_counter()
            samples = await asyncio.wait_for(drv.poll(), self.timeout_s())
            ms = (time.perf_counter() - t0) * 1000
            if samples:
                self.push(samples)
            if not push or samples:
                self.stats['polls'] += 1
                self.stats['last_ms'] = round(ms, 2)
                self._lat.append(ms)
                if len(self._lat) >= 5 and self.stats['polls'] % 10 == 0:
                    s = sorted(self._lat)
                    self.stats['p95_ms'] = round(s[int(len(s) * 0.95) - 1], 2)
            self._sync(drv)
            self._fails = 0
            wait = per - (time.perf_counter() - t_cycle)
            if wd and self.access == 'rw':
                wait = min(wait, hb_per - (time.time() - self._hb_t))
            if wait > 0 and not self._wq:
                try:
                    await asyncio.wait_for(self._wev.wait(), wait)
                except asyncio.TimeoutError:
                    pass
            self._wev.clear()
            if wait <= 0:
                await asyncio.sleep(0)


# ---------------------------------------------------------------- 现场
class Site:
    def __init__(self, name='default', persist=True):
        self.name = name
        self.persist = persist
        self.cfgs: dict = {}                         # id → 存储的配置（凭据已加密）
        self.conns: dict = {}
        self.benches: list = []                      # 工位表（实训版 simfactory_pro/classroom.py 用；开源版只存不用）
        self.adapters: list = []                     # 主程序拉起的 stdio 适配器 [{id, cmd, cwd, env, enabled}]（devio/adapter.py）
        self.loaded = False
        self.started = False

    def _key(self):
        return f'devio:{self.name}'

    def load(self):
        self.loaded = True
        if not self.persist:
            return
        try:
            from .. import store
            r = store.q('select v from settings where k=?', (self._key(),), one=True)
            d = json.loads(r['v']) if r else {}
        except Exception:                            # noqa: BLE001 没有数据库（离线测试）
            d = {}
        self.cfgs = {c['id']: c for c in d.get('connections') or [] if c.get('id')}
        self.benches = list(d.get('benches') or [])
        self.adapters = [a for a in d.get('adapters') or [] if isinstance(a, dict) and a.get('id')]

    def save(self):
        if not self.persist:
            return
        from .. import store
        store.x('insert or replace into settings(k,v) values(?,?)',
                (self._key(), json.dumps({'connections': list(self.cfgs.values()), 'benches': self.benches, 'adapters': self.adapters},
                                                ensure_ascii=False)))

    def ensure(self):
        if not self.loaded:
            self.load()

    async def start(self):
        self.ensure()
        registry.ensure()
        self.started = True
        if self.adapters and os.environ.get('VF_DEVIO_ADAPTERS', '1') != '0':
            from . import adapter
            try:
                await adapter.start_procs(self.adapters)
            except Exception:                        # noqa: BLE001 适配器起不来不影响内置驱动的连接
                log.exception('devio adapters start failed')
        for cid, c in list(self.cfgs.items()):
            try:
                conn = Connection(self, c)
            except Exception as e:                   # noqa: BLE001 坏配置不影响别的连接
                log.warning('devio connection %s invalid: %s', cid, e)
                continue
            self.conns[cid] = conn
            await conn.start()

    async def stop(self):
        for c in list(self.conns.values()):
            await c.stop()
        if self.adapters:
            from . import adapter
            for a in self.adapters:
                p = adapter.PROCS.get(a.get('id'))
                if p is not None:
                    await p.stop()
        self.started = False

    def get(self, cid):
        return self.conns.get(cid)

    def validate(self, cfg: dict) -> dict:
        c = dict(cfg or {})
        cid = str(c.get('id') or '').strip()
        if not cid or not all(ch.isalnum() or ch in '-_.' for ch in cid) or len(cid) > 64:
            raise ValueError(_tr('连接编号只能用字母、数字和 - _ .（不超过 64 个字符）'))
        c['id'] = cid
        c['access'] = 'rw' if c.get('access') == 'rw' else 'ro'
        c['enabled'] = c.get('enabled', True) is not False
        if c.get('template') and M.template(c['template']) is None:
            raise ValueError(_tr('没有设备模板 {t}', t=c['template']))
        if not c.get('driver') and not c.get('template'):
            raise ValueError(_tr('要选驱动或设备模板'))
        conn = Connection(None, c)                   # 点表、模板、通道是否成立
        c['driver'] = conn.driver
        old = unseal((self.cfgs.get(cid) or {}).get('config') or {})
        cfg_in = dict(c.get('config') or {})
        for k, v in list(cfg_in.items()):
            if v == MASK:                            # 打码回传 = 不改
                cfg_in[k] = old.get(k, '')
        c['config'] = seal(cfg_in, secret_keys(conn.driver))
        why = host_allowed(config_host(unseal(c['config'])))
        if why and registry.inproc() and not registry.REMOTE.get(conn.driver):    # 禁用进程内驱动：设备地址由边缘代理 / 适配器那台机器查
            raise PermissionError(why)
        return c

    def address_errors(self, cfg: dict) -> dict:
        conn = Connection(None, cfg)
        cls = registry.get(conn.driver)
        if cls is None or not hasattr(cls, 'check_address'):
            return {}
        out = {}
        for t in conn.tags.values():
            e = cls.check_address(t.address, t.dtype)
            if e:
                out[t.name] = e
        return out

    async def put(self, cfg: dict):
        self.ensure()
        c = self.validate(cfg)
        old = self.conns.pop(c['id'], None)
        owner = old.owner if old is not None else None
        if old is not None:
            await old.stop()
        self.cfgs[c['id']] = c
        self.save()
        conn = Connection(self, c)
        conn.owner = owner
        self.conns[c['id']] = conn
        if self.started or conn.enabled:
            await conn.start()
        return conn

    async def delete(self, cid):
        self.ensure()
        c = self.conns.pop(cid, None)
        if c is not None:
            await c.stop()
        self.cfgs.pop(cid, None)
        self.save()

    def list(self, values=False):
        self.ensure()
        out = []
        for cid, cfg in self.cfgs.items():
            c = self.conns.get(cid)
            if c is not None:
                out.append(c.public(values))
            else:
                out.append({'id': cid, 'label': cfg.get('label') or cid, 'driver': cfg.get('driver'), 'template': cfg.get('template'), 'state': 'invalid',
                            'error': _tr('配置无效或还没启动'), 'config': masked(cfg.get('config') or {}, secret_keys(cfg.get('driver'))), 'tags': []})
        return out

    async def test(self, cfg: dict, timeout=5.0) -> dict:
        """试连：按配置临时建一个驱动，读一遍全部可读点（不写任何东西）。有点读不到、设备停机都不算通过；读到的值照样返回。"""
        c = self.validate(cfg) if cfg.get('id') else cfg
        conn = Connection(None, c)
        cls = registry.get(conn.driver)
        if cls is None:
            return {'ok': False, 'error': _tr('驱动 {d} 不可用', d=conn.driver)}
        why = host_allowed(config_host(conn.config)) if not getattr(cls, 'REMOTE', False) else ''
        if why:
            return {'ok': False, 'error': why}
        drv = conn.drv = cls(conn.id + '~test', conn.config, conn)
        t0 = time.perf_counter()
        try:
            await asyncio.wait_for(drv.open(), timeout)
            errs = await asyncio.wait_for(drv.define([t for t in conn.tags.values() if t.readable]), timeout) or {}
            samples = await asyncio.wait_for(drv.poll(), timeout) or []
            if getattr(drv, 'PUSH', False) and not samples:
                await asyncio.sleep(min(1.5, timeout / 2))
            ms = round((time.perf_counter() - t0) * 1000, 1)
            conn.state = 'online'
            conn.push(samples)
            conn.halted = str(getattr(drv, 'halted', '') or '')
            errs = {**errs, **(getattr(drv, 'point_errors', None) or {})}
            out = {'ok': not errs and not conn.halted, 'ms': ms, 'errors': errs, 'notes': list(getattr(drv, 'notes', None) or []),
                   'values': {n: conn.read(n).view() for n, t in conn.tags.items() if t.readable}}
            if conn.halted:
                out['error'] = conn.halted
            elif errs:
                out['error'] = _tr('连上了，但有 {k} 个点读不到：{n}：{e}', k=len(errs), n=some(errs, 3), e=next(iter(errs.values())))
            return out
        except Exception as e:                       # noqa: BLE001
            return {'ok': False, 'error': err_text(e)}
        finally:
            try:
                await asyncio.wait_for(drv.close(), 2)
            except Exception:                        # noqa: BLE001
                pass
