"""进程外适配器协议 SDAP v1（docs/adapter-protocol.md）：主程序这一侧。

适配器是独立进程（任何语言，可以在另一台机器上），一头连设备（厂商 SDK、私有协议），一头按 SDAP 和主程序说话：
  - WebSocket：适配器拨入 /api/adapter/v1（Authorization: Bearer <令牌>，令牌范围 adapter；管理员 / 工程师的令牌也行）
  - stdio：主程序按现场配置里登记的命令行拉起（每行一个 JSON），退出后退避重启

Session        一个在线适配器：hello 协商、请求 / 应答、心跳（0.5 s ping；5 s 收不到任何消息算断开）、把 data / status / trace 分给连接
RemoteDriver   把适配器带来的一种驱动包成 Driver（hub 的 Connection 照常用）：open / define / write 走请求，数据靠推送（PUSH）
AdapterProcess stdio 适配器进程的拉起、重启（1 → 2 → 5 → 10 s）、停止

适配器断开 → 它的连接全部 offline；重新拨入后连接自动重开（epoch +1），写许可失效，不自动恢复写入。
主程序心跳停了，适配器要自己写安全值（define 时交给它的 safe 列表）并报 degraded：主程序死了设备也能进安全态。
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shlex
import time
from collections import deque

from ..i18n import _tr
from . import model as M
from . import registry
from .driver import Driver

log = logging.getLogger('vfactory.devio')
PROTOCOL = 'sdap/1'
PING_S = 0.5
DEAD_S = 5.0
HELLO_S = 10.0
BACKOFF = (1.0, 2.0, 5.0, 10.0)
QUALITIES = ('good', 'uncertain', 'bad', 'stale')
_ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}$')
_TYPE = re.compile(r'^[a-z0-9][a-z0-9_.\-]{0,63}$')
SESSIONS: dict = {}            # 适配器 id → Session（在线的）
PROCS: dict = {}               # 登记的 stdio 适配器 id → AdapterProcess


def _major(proto):
    m = re.match(r'^sdap/(\d+)', str(proto or ''))
    return int(m.group(1)) if m else None


class Session:
    """一个在线适配器。send(str) / close() 由传输层（WebSocket、stdio）给。"""

    def __init__(self, kind, send, close, peer='', user=''):
        self.kind, self._send, self._close, self.peer, self.user = kind, send, close, peer, user
        self.adapter_id = ''
        self.info: dict = {}
        self.drivers: dict = {}
        self.rejected: dict = {}
        self.alive = False
        self.closed = False
        self.pending: dict = {}
        self.seq = 0
        self.conns: dict = {}
        self.last_rx = time.monotonic()
        self.since = time.time()
        self.logbuf = deque(maxlen=500)
        self.ping_task = None
        self.ping_hold_until = 0.0
        self.stats = {'rx': 0, 'tx': 0, 'bad': 0}
        self.why = ''

    # ---------------- 发送
    async def send(self, d):
        self.stats['tx'] += 1
        await self._send(json.dumps(d, ensure_ascii=False, default=str))

    async def request(self, d, timeout=5.0):
        if self.closed:
            raise ConnectionError(self.why or _tr('适配器已断开'))
        self.seq += 1
        rid = self.seq
        fut = asyncio.get_running_loop().create_future()
        self.pending[rid] = fut
        try:
            await self.send({**d, 'id': rid})
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            raise TimeoutError(_tr('适配器 {a} 没有在 {s} s 内应答 {op}', a=self.adapter_id or '-', s=round(timeout, 1), op=d.get('op'))) from None
        finally:
            self.pending.pop(rid, None)

    def log(self, level, msg, conn=''):
        self.logbuf.append((time.time(), level, str(msg), conn))

    # ---------------- 接收
    async def handle(self, line) -> bool:
        """处理一条消息；返回 False 表示要断开（协议不符等）。"""
        self.last_rx = time.monotonic()
        self.stats['rx'] += 1
        try:
            d = json.loads(line)
            if not isinstance(d, dict):
                raise ValueError('not an object')
        except ValueError:
            self.stats['bad'] += 1
            self.log('warn', _tr('收到不是 JSON 对象的消息：{m}', m=str(line)[:200]))
            return True
        op = d.get('op')
        if self.closed:
            return False
        if not self.alive:
            if op != 'hello':
                self.log('error', _tr('第一条消息必须是 hello，收到 {op}', op=op))
                await self._error('hello_expected', _tr('第一条消息必须是 hello'))
                return False
            return await self.hello(d)
        if op == 'ack':
            fut = self.pending.get(d.get('id'))
            if fut is not None and not fut.done():
                fut.set_result(d)
        elif op == 'data':
            drv = self.conns.get(str(d.get('conn') or ''))
            if drv is not None:
                drv.on_data(d)
        elif op == 'status':
            drv = self.conns.get(str(d.get('conn') or ''))
            if drv is not None:
                drv.on_status(d)
        elif op == 'trace':
            drv = self.conns.get(str(d.get('conn') or ''))
            if drv is not None:
                drv.on_trace(d)
        elif op == 'log':
            cid = str(d.get('conn') or '')
            self.log(str(d.get('level') or 'info'), d.get('msg') or '', cid)
            drv = self.conns.get(cid)
            if drv is not None:
                drv.sink.log(str(d.get('level') or 'info'), _tr('适配器：{m}', m=d.get('msg') or ''))
        elif op == 'ping':
            if time.monotonic() >= self.ping_hold_until:          # 测试停心跳时连 pong 也不回（适配器侧看门狗看的是"有没有主程序的消息"）
                await self.send({'op': 'pong', 't': d.get('t')})
        elif op == 'pong':
            pass
        elif op == 'hello':
            self.log('warn', _tr('重复的 hello，忽略'))
        else:
            self.log('warn', _tr('不认识的消息 {op}，忽略', op=op))
        return True

    async def _error(self, code, msg):
        try:
            await self.send({'op': 'error', 'code': code, 'msg': msg})
        except Exception:                                    # noqa: BLE001
            pass

    async def hello(self, d) -> bool:
        major = _major(d.get('protocol'))
        if major != 1:
            msg = _tr('协议版本 {p} 不支持（主程序是 {s}）', p=d.get('protocol'), s=PROTOCOL)
            self.log('error', msg)
            await self._error('protocol', msg)
            self.why = msg
            return False
        a = d.get('adapter') if isinstance(d.get('adapter'), dict) else {}
        aid = str(a.get('id') or '').strip()
        if not _ID.match(aid):
            await self._error('adapter_id', _tr('适配器 id 只能用字母、数字、_ . -（1–64 个字符）'))
            return False
        self.adapter_id = aid
        self.info = {k: str(a.get(k) or '') for k in ('id', 'name', 'version', 'vendor', 'lang', 'sdk')}
        old = SESSIONS.get(aid)
        if old is not None and old is not self:
            await old.drop(_tr('同一个适配器重新拨入，旧会话关闭'))
        accepted, rejected = [], {}
        for info in d.get('drivers') or []:
            if not isinstance(info, dict):
                continue
            t = str(info.get('type') or '').strip()
            if not _TYPE.match(t):
                rejected[t or '?'] = _tr('驱动类型只能用小写字母、数字、_ . -')
                continue
            registry.ensure()
            if t in registry.REGISTRY and registry.inproc():        # 禁用进程内驱动时，边缘代理正是来提供这些同名驱动的
                rejected[t] = _tr('和主程序里的驱动 {t} 重名', t=t)
                continue
            cur = registry.REMOTE.get(t)
            cs = (cur or {}).get('adapter')
            if cs is not None and cs is not self and cs.alive and cs.adapter_id != aid:
                rejected[t] = _tr('驱动 {t} 已由适配器 {a} 提供', t=t, a=cs.adapter_id)
                continue
            caps = [str(c) for c in info.get('caps') or ['read'] if isinstance(c, str)]
            schema = info.get('config_schema') if isinstance(info.get('config_schema'), dict) else {'type': 'object', 'properties': {}}
            clean = {'type': t, 'label': str(info.get('label') or t), 'caps': caps, 'config_schema': schema,
                     'address_help': str(info.get('address_help') or ''), 'tag_templates': list(info.get('tag_templates') or [])}
            self.drivers[t] = clean
            registry.REMOTE[t] = {'adapter': self, 'info': clean}
            _CLASSES.pop(t, None)
            accepted.append(t)
        self.rejected = rejected
        self.alive = True
        SESSIONS[aid] = self
        self.log('info', _tr('适配器上线：{n} {v}（{k} {p}）', n=self.info.get('name') or aid, v=self.info.get('version'), k=self.kind, p=self.peer))
        log.info('devio adapter %s online (%s %s): drivers %s rejected %s', aid, self.kind, self.peer, accepted, rejected)
        from .. import __version__
        await self.send({'op': 'welcome', 'protocol': PROTOCOL, 'server': 'SimFactory', 'version': __version__, 'accepted': accepted,
                         'rejected': rejected, 'ping_ms': int(PING_S * 1000)})
        self.ping_task = asyncio.get_running_loop().create_task(self._ping_loop())
        return True

    async def _ping_loop(self):
        try:
            while self.alive:
                await asyncio.sleep(PING_S)
                if time.monotonic() - self.last_rx > DEAD_S:
                    await self.drop(_tr('{s} s 没收到适配器的消息', s=DEAD_S))
                    return
                if time.monotonic() < self.ping_hold_until:
                    continue
                try:
                    await self.send({'op': 'ping', 't': int(time.time() * 1000)})
                except Exception as e:                       # noqa: BLE001
                    await self.drop(_tr('发送失败：{e}', e=e))
                    return
        except asyncio.CancelledError:
            pass

    def hold_pings(self, seconds):
        """测试用：停发心跳一段时间（看适配器侧看门狗）。"""
        self.ping_hold_until = time.monotonic() + float(seconds)

    async def drop(self, why=''):
        if self.closed:
            return
        self.closed = True
        self.alive = False
        self.why = why or _tr('适配器断开')
        for fut in list(self.pending.values()):
            if not fut.done():
                fut.set_exception(ConnectionError(self.why))
        for drv in list(self.conns.values()):
            drv.lost(self.why)
        if SESSIONS.get(self.adapter_id) is self:
            SESSIONS.pop(self.adapter_id, None)
        t, self.ping_task = self.ping_task, None
        if t is not None and t is not asyncio.current_task():
            t.cancel()
        self.log('warn', _tr('适配器断开：{w}', w=self.why))
        log.info('devio adapter %s gone: %s', self.adapter_id, self.why)
        try:
            await self._close()
        except Exception:                                    # noqa: BLE001
            pass

    def public(self):
        return {'id': self.adapter_id, **self.info, 'kind': self.kind, 'peer': self.peer, 'user': self.user, 'alive': self.alive,
                'since': self.since, 'drivers': sorted(self.drivers), 'rejected': self.rejected, 'conns': sorted(self.conns),
                'stats': dict(self.stats), 'log': [{'t': t, 'level': lv, 'msg': m, 'conn': c} for t, lv, m, c in list(self.logbuf)[-50:]]}


# ---------------------------------------------------------------- 远端驱动
class RemoteDriver(Driver):
    """适配器带来的驱动。数据靠适配器推送（PUSH）；poll 只看会话和适配器报的设备状态。"""
    REMOTE = True
    PUSH = True

    def __init__(self, conn_id, config, sink=None):
        super().__init__(conn_id, config, sink)
        self.sess = None
        self.err = ''
        self.remote_state = ''
        self.degraded = False

    @classmethod
    def check_address(cls, address, dtype):
        return '' if str(address or '').strip() else _tr('地址不能为空')

    def _session(self):
        r = registry.REMOTE.get(self.type) or {}
        s = r.get('adapter')
        if s is None or not s.alive:
            raise ConnectionError(_tr('提供驱动 {t} 的适配器不在线', t=self.type))
        return s

    async def open(self):
        s = self._session()
        old = s.conns.get(self.conn_id)
        if old is not None and old is not self:
            old.sess = None
        s.conns[self.conn_id] = self
        self.sess, self.err, self.remote_state = s, '', ''
        r = await s.request({'op': 'open', 'conn': self.conn_id, 'driver': self.type, 'config': self.config}, self.timeout() + 1)
        if r.get('error'):
            s.conns.pop(self.conn_id, None)
            raise ConnectionError(_tr('适配器：{e}', e=r['error']))
        try:
            self.sink.adapter_info = {'id': s.adapter_id, 'name': s.info.get('name'), 'version': s.info.get('version'), 'kind': s.kind, 'peer': s.peer}
        except AttributeError:
            pass

    async def define(self, tags):
        self.tags = {t.name: t for t in tags}
        s = self.sess or self._session()
        poll = int(self.config.get('poll_ms') or 100)
        rows = [{'tag': t.name, 'address': t.address, 'dtype': t.dtype, 'access': t.access, 'scan_ms': int(t.scan_ms or poll), 'deadband': t.deadband}
                for t in tags]
        safe = []
        try:
            for n, v in self.sink.safe_items():
                safe.append([n, M.to_raw(self.tags[n], v)])
        except (AttributeError, KeyError, TypeError, ValueError):
            pass
        wd = int(self.config.get('watchdog_ms') or 2000)
        r = await s.request({'op': 'define', 'conn': self.conn_id, 'tags': rows, 'watchdog_ms': wd, 'safe': safe}, self.timeout() + 1)
        if r.get('error'):
            raise ConnectionError(_tr('适配器：{e}', e=r['error']))
        errs = r.get('errors') if isinstance(r.get('errors'), dict) else {}
        return {str(k): str(v) for k, v in errs.items()}

    async def poll(self):
        if self.sess is None or not self.sess.alive:
            raise ConnectionError(self.err or _tr('适配器断开'))
        if self.remote_state == 'offline':
            raise ConnectionError(_tr('适配器报告设备离线：{e}', e=self.err or '-'))
        return []

    async def write(self, items):
        s = self.sess
        caps = (registry.REMOTE.get(self.type) or {}).get('info', {}).get('caps') or []
        if 'write' not in caps:
            return {n: _tr('这个驱动不支持写入') for n, _ in items}
        if s is None or not s.alive:
            raise ConnectionError(self.err or _tr('适配器断开'))
        dl = self.timeout()
        r = await s.request({'op': 'write', 'conn': self.conn_id, 'items': [[n, v] for n, v in items], 'deadline_ms': int(dl * 1000)}, dl + 0.5)
        res, got = {}, set()
        for row in r.get('results') or []:
            if not isinstance(row, (list, tuple)) or len(row) < 2:
                continue
            n, ok = str(row[0]), bool(row[1])
            got.add(n)
            if not ok:
                res[n] = str(row[2] if len(row) > 2 and row[2] else _tr('写入失败'))
        if r.get('error'):
            return {n: str(r['error']) for n, _ in items}
        for n, _ in items:
            if n not in got:
                res[n] = _tr('适配器没有回这个点的写入结果')
        return res

    async def browse(self, path=''):
        caps = (registry.REMOTE.get(self.type) or {}).get('info', {}).get('caps') or []
        if 'browse' not in caps or self.sess is None:
            return []
        r = await self.sess.request({'op': 'browse', 'conn': self.conn_id, 'path': path}, self.timeout() + 1)
        if r.get('error'):
            raise ValueError(r['error'])
        return list(r.get('items') or [])

    async def close(self):
        s, self.sess = self.sess, None
        if s is not None and s.conns.get(self.conn_id) is self:
            s.conns.pop(self.conn_id, None)
            if s.alive:
                try:
                    await s.send({'op': 'close', 'conn': self.conn_id})
                except Exception:                            # noqa: BLE001
                    pass

    # ---- 会话分过来的
    def on_data(self, d):
        out = []
        for row in d.get('values') or []:
            if not isinstance(row, (list, tuple)) or len(row) < 2:
                continue
            name = str(row[0])
            if name not in self.tags:
                continue
            q = row[2] if len(row) > 2 and row[2] in QUALITIES else ('good' if len(row) <= 2 or row[2] is None else 'bad')
            ts = row[3] if len(row) > 3 and isinstance(row[3], (int, float)) else None
            out.append((name, row[1], q, ts))
        if out:
            self.sink.push(out)

    def on_status(self, d):
        st = str(d.get('state') or '')
        self.remote_state = st
        self.degraded = st == 'degraded'
        self.err = str(d.get('error') or '')
        # 可选的两项（边缘代理会带）：设备停机的说明、运行中读不到的点；hub 按它们记日志、标点位，和进程内驱动一样
        te = d.get('tag_errors')
        self.halted = str(d.get('halted') or '')
        self.point_errors = {str(k): str(v) for k, v in te.items() if str(k) in self.tags} if isinstance(te, dict) else {}
        if st in ('online', 'degraded'):
            own = self.err and self.err not in (self.halted, *self.point_errors.values())
            info = {k: d[k] for k in ('peer', 'latency_ms') if k in d}
            if own:
                info['error'] = self.err
            self.sink.status(st, **info)
            if st == 'degraded' and (own or not (self.halted or self.point_errors)):
                self.sink.log('warn', _tr('适配器报 degraded：{e}', e=self.err or '-'))
        elif st == 'offline':
            self.sink.log('error', _tr('适配器报告设备离线：{e}', e=self.err or '-'))

    def on_trace(self, d):
        hx = d.get('hex')
        try:
            data = bytes.fromhex(hx) if hx else str(d.get('text') or '')
        except ValueError:
            data = str(d.get('text') or '')
        self.sink.trace('tx' if d.get('dir') == 'tx' else 'rx', data, str(d.get('text') or ''))

    def lost(self, why):
        self.err = why
        self.sess = None


_CLASSES: dict = {}


def remote_driver(t):
    """驱动类型 → RemoteDriver 子类（registry.get 用）。"""
    r = registry.REMOTE.get(t)
    if r is None:
        return None
    cls = _CLASSES.get(t)
    if cls is None:
        info = r.get('info') or {}
        cls = type(f'Remote_{re.sub(r"[^A-Za-z0-9_]", "_", t)}', (RemoteDriver,),
                   {'type': t, 'label': info.get('label') or t, 'CAPS': set(info.get('caps') or ['read']),
                    'CONFIG_SCHEMA': info.get('config_schema') or {'type': 'object', 'properties': {}}, 'ADDRESS_HELP': info.get('address_help') or ''})
        _CLASSES[t] = cls
    return cls


def sessions() -> list:
    out = [s.public() for s in SESSIONS.values()]
    for aid, p in PROCS.items():
        if aid not in SESSIONS:
            out.append({'id': aid, 'kind': 'stdio', 'alive': False, 'cmd': p.cmd_text, 'error': p.error, 'restarts': p.restarts,
                        'log': [{'t': t, 'level': lv, 'msg': m, 'conn': ''} for t, lv, m in list(p.stderr)[-50:]]})
    return out


# ---------------------------------------------------------------- stdio 适配器进程
def split_cmd(cmd):
    if isinstance(cmd, (list, tuple)):
        return [str(x) for x in cmd]
    s = str(cmd or '').strip()
    if os.name == 'nt':
        return [x[1:-1] if len(x) >= 2 and x[0] == x[-1] == '"' else x for x in shlex.split(s, posix=False)]
    return shlex.split(s)


class AdapterProcess:
    """主程序拉起的 stdio 适配器：stdout 每行一个 JSON（协议），stderr 进日志；进程退出后退避重启。"""

    def __init__(self, cfg):
        self.id = str(cfg.get('id') or '')
        self.cmd = split_cmd(cfg.get('cmd'))
        self.cmd_text = cfg.get('cmd') if isinstance(cfg.get('cmd'), str) else ' '.join(self.cmd)
        self.cwd = cfg.get('cwd') or None
        self.env = {str(k): str(v) for k, v in (cfg.get('env') or {}).items()}
        self.proc = None
        self.sess = None
        self.task = None
        self.stopping = False
        self.error = ''
        self.restarts = 0
        self.stderr = deque(maxlen=300)

    async def start(self):
        await self.stop()
        self.stopping = False
        self.task = asyncio.get_running_loop().create_task(self._run())
        PROCS[self.id] = self
        return self

    async def _run(self):
        k = 0
        while not self.stopping:
            started = time.monotonic()
            try:
                await self._once()
            except asyncio.CancelledError:
                raise
            except Exception as e:                           # noqa: BLE001
                self.error = f'{type(e).__name__}: {e}'
                log.warning('devio adapter process %s: %s', self.id, self.error)
            if self.stopping:
                break
            if time.monotonic() - started > 30:
                k = 0
            self.restarts += 1
            await asyncio.sleep(BACKOFF[min(k, len(BACKOFF) - 1)])
            k += 1

    async def _once(self):
        env = dict(os.environ)
        env.update(self.env)
        env.setdefault('PYTHONUNBUFFERED', '1')
        env.setdefault('PYTHONIOENCODING', 'utf-8')
        self.proc = proc = await asyncio.create_subprocess_exec(*self.cmd, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                                                stderr=asyncio.subprocess.PIPE, cwd=self.cwd, env=env, limit=1 << 22)

        async def send(s):
            proc.stdin.write((s + '\n').encode('utf-8'))
            await proc.stdin.drain()

        async def close():
            await _terminate(proc)
        self.sess = sess = Session('stdio', send, close, peer=f'pid {proc.pid}', user='')

        async def errs():
            while True:
                line = await proc.stderr.readline()
                if not line:
                    return
                self.stderr.append((time.time(), 'stderr', line.decode('utf-8', 'replace').rstrip()))
        et = asyncio.get_running_loop().create_task(errs())
        try:
            hello_by = time.monotonic() + HELLO_S
            while True:
                timeout = None if sess.alive else max(0.1, hello_by - time.monotonic())
                try:
                    line = await asyncio.wait_for(proc.stdout.readline(), timeout)
                except asyncio.TimeoutError:
                    raise TimeoutError(_tr('适配器 {s} s 内没发 hello', s=HELLO_S)) from None
                if not line:
                    break
                if not await sess.handle(line.decode('utf-8', 'replace')):
                    break
            code = await asyncio.wait_for(proc.wait(), 3) if proc.returncode is None else proc.returncode
            self.error = _tr('适配器进程退出（{c}）', c=code) if not self.stopping else ''
        finally:
            await sess.drop(self.error or (_tr('主程序停止适配器') if self.stopping else _tr('适配器进程退出')))
            await _terminate(proc)
            et.cancel()

    async def stop(self):
        self.stopping = True
        p, t = self.proc, self.task
        self.task = None
        if t is not None:
            t.cancel()
            try:
                await t
            except (asyncio.CancelledError, Exception):     # noqa: BLE001
                pass
        if self.sess is not None:
            await self.sess.drop(_tr('主程序停止适配器'))
        if p is not None:
            await _terminate(p)
        if PROCS.get(self.id) is self:
            PROCS.pop(self.id, None)

    def kill(self):
        """测试用：模拟适配器崩溃。"""
        if self.proc is not None and self.proc.returncode is None:
            self.proc.kill()


async def _terminate(proc):
    if proc.returncode is not None:
        return
    try:
        proc.stdin.close()
    except Exception:                                        # noqa: BLE001
        pass
    try:
        await asyncio.wait_for(proc.wait(), 2)
        return
    except (asyncio.TimeoutError, Exception):                # noqa: BLE001
        pass
    try:
        proc.kill()
        await asyncio.wait_for(proc.wait(), 2)
    except Exception:                                        # noqa: BLE001
        pass


async def start_procs(cfgs):
    """现场配置里登记的 stdio 适配器（enabled 的）全部拉起；已有的先停。"""
    for p in list(PROCS.values()):
        await p.stop()
    for c in cfgs or []:
        if c.get('enabled', True) and c.get('id') and c.get('cmd'):
            await AdapterProcess(c).start()


async def stop_all():
    for p in list(PROCS.values()):
        await p.stop()
    for s in list(SESSIONS.values()):
        await s.drop(_tr('主程序退出'))


# ---------------------------------------------------------------- WebSocket 拨入
def ws_allowed(u) -> bool:
    """拨入的令牌：范围 adapter 的 API 令牌；或者管理员 / 工程师本人（会话令牌、admin 范围或旧令牌）。"""
    if not u:
        return False
    sc = (u.get('token') or {}).get('scope')
    if sc == 'adapter':
        return True
    return u.get('role') in ('admin', 'engineer') and sc in (None, 'admin')


def register(app, mgr=None):
    from fastapi import WebSocket, WebSocketDisconnect

    async def adapter_ws(sock):
        if os.environ.get('VF_DEVIO', '1') == '0':
            await sock.close(code=4403)
            return
        from .. import store
        h = sock.headers.get('authorization') or ''
        tok = h[7:].strip() if h.lower().startswith('bearer ') else (sock.query_params.get('token') or '')
        ip = sock.client.host if sock.client else ''
        u, _err = store.check_token(tok, ip)
        if not ws_allowed(u):
            await sock.close(code=4401)
            return
        await sock.accept()

        async def close():
            try:
                await sock.close()
            except Exception:                                # noqa: BLE001
                pass
        sess = Session('ws', sock.send_text, close, peer=ip, user=u.get('username', ''))
        try:
            hello_by = time.monotonic() + HELLO_S
            while True:
                if sess.alive:
                    msg = await sock.receive_text()
                else:
                    msg = await asyncio.wait_for(sock.receive_text(), max(0.1, hello_by - time.monotonic()))
                if not await sess.handle(msg):
                    break
        except (WebSocketDisconnect, asyncio.TimeoutError, RuntimeError):
            pass
        finally:
            await sess.drop(sess.why or _tr('适配器断开'))

    adapter_ws.__annotations__ = {'sock': WebSocket}         # 本文件有 from __future__ import annotations：直接给类型，FastAPI 才认得出 WebSocket 参数
    app.websocket('/api/adapter/v1')(adapter_ws)
