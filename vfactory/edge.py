"""边缘代理（6.0）：把本机的内置驱动（S7、Modbus TCP/RTU、OPC UA、MQTT、SLMP、FINS、HTTP、串口文本）和本机装的驱动插件
包成一个 SDAP v1 适配器（docs/adapter-protocol.md），从车间的电脑向外拨到服务器。

    python -m vfactory edge --server https://sim.example.com --token vf_xxx [--id edge-lab2] [--name "实训楼 2 层"] [--trace]

什么时候用：服务器在机房或云上，实训设备在实训室的内网里，服务器连不到设备（或者不该让服务器直接连设备）。
  - 服务器设环境变量 VF_DEVIO_INPROC=0：服务器进程里不连设备，s7、modbus_tcp 这些驱动由边缘代理提供，连接配置不用改；
  - 边缘代理只向外拨一条 WebSocket（/api/adapter/v1，可以经 HTTPS 反向代理），实训室不用开任何入站端口；
  - 令牌用"API 令牌"里范围为 adapter 的令牌（管理员 / 工程师本人的令牌也行）；
  - 设备地址白名单在边缘这台机器上查（它自己的 VF_DEVIO_ALLOW，默认只许内网地址）；
  - 服务器心跳断了（网络断、服务器重启）超过连接的 watchdog_ms：边缘代理自己把安全值写下去并报 degraded；
    重新连上后服务器重开连接（epoch + 1），写许可要老师重新发，不会自动恢复写入。
  - 报文：默认不往服务器送原始报文（省带宽），加 --trace 才送（服务器的报文查看器 / pcap 导出就能看到边缘这一侧的报文）。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import socket
import sys
import time

from .devio import model as M
from .devio import registry
from .devio.driver import Sink
from .i18n import _tr

log = logging.getLogger('vfactory.edge')
PROTOCOL = 'sdap/1'
FULL_EVERY_S = 5.0
BACKOFF = (1.0, 2.0, 5.0, 10.0)
QUALITIES = ('good', 'uncertain', 'bad', 'stale')


def now_ms():
    return int(time.time() * 1000)


def _why(e) -> str:
    from .devio.hub import err_text
    return err_text(e)


def ws_url(server: str) -> str:
    """https://host[:port][/前缀] → wss://host[:port][/前缀]/api/adapter/v1（已经是 ws:// 的原样，没写路径的补上）。"""
    s = str(server or '').strip().rstrip('/')
    if s.startswith('http://'):
        s = 'ws://' + s[7:]
    elif s.startswith('https://'):
        s = 'wss://' + s[8:]
    elif not s.startswith(('ws://', 'wss://')):
        s = 'ws://' + s
    if '/api/adapter/' not in s:
        s += '/api/adapter/v1'
    return s


class _Sink(Sink):
    """内置驱动往回报的出口 → SDAP 消息。"""

    def __init__(self, ec):
        self.ec = ec

    def push(self, samples):
        self.ec.report(samples)

    def trace(self, direction, data, text=''):
        if not self.ec.edge.trace:
            return
        d = {'op': 'trace', 'conn': self.ec.id, 'dir': direction, 't': now_ms(), 'text': text or ''}
        if isinstance(data, (bytes, bytearray)):
            d['hex'] = bytes(data).hex()
        else:
            d['text'] = text or str(data)
        self.ec.edge.emit(d)

    def log(self, level, msg):
        self.ec.edge.emit({'op': 'log', 'level': level, 'msg': str(msg), 'conn': self.ec.id})

    def status(self, state, **info):
        self.ec.status(state, str(info.get('error') or ''))


class EdgeConn:
    """一条连接：内置驱动实例 + 扫描任务 + 安全值。"""

    def __init__(self, edge, cid, cls, config):
        self.edge, self.id, self.cls = edge, cid, cls
        self.config = dict(config or {})
        self.drv = cls(cid, self.config, _Sink(self))
        self.tags: dict = {}
        self.last: dict = {}
        self.full_t = 0.0
        self.task = None
        self.opened = False
        self.defined = False
        self.state = ''
        self.error = ''
        self.more: dict = {}
        self.notes: list = []
        self.watchdog_ms = 0
        self.safe: list = []
        self.tripped = False
        self.io = asyncio.Lock()                     # 内置驱动不是并发安全的：轮询和写入排队用同一条设备连接（主程序里 hub 也是这样串行的）

    def status(self, state, error='', more=None):
        more = more or {}
        if state != self.state or error != self.error or more != self.more:
            self.state, self.error, self.more = state, error, more
            d = {'op': 'status', 'conn': self.id, 'state': state, **more}
            if error:
                d['error'] = error
            self.edge.emit(d)

    def up(self):
        """设备连着：看门狗跳过、设备停机、有点读不到 → degraded，否则 online（只在变化时发）。"""
        halted, errs = str(self.drv.halted or ''), {str(k): str(v) for k, v in self.drv.point_errors.items()}
        more = {k: v for k, v in (('halted', halted), ('tag_errors', errs)) if v}
        error = 'server heartbeat lost, safe values written' if self.tripped else halted or next(iter(errs.values()), '')
        self.status('degraded' if self.tripped or more else 'online', error, more)
        if self.drv.notes != self.notes:
            self.notes = list(self.drv.notes)
            for x in self.notes:
                self.drv.sink.log('warn', x)

    def timeout(self):
        try:
            return max(0.2, float(self.config.get('timeout_ms') or 2000) / 1000)
        except (TypeError, ValueError):
            return 2.0

    async def open(self):
        await asyncio.wait_for(self.drv.open(), self.timeout() + 1)
        self.opened = True

    async def define(self, rows):
        tags = []
        errs = {}
        for r in rows:
            try:
                td = {'name': str(r.get('tag') or r.get('name') or ''), 'address': str(r.get('address') or ''),
                      'dtype': str(r.get('dtype') or 'BOOL').upper(), 'access': str(r.get('access') or 'r')}
                if r.get('scan_ms'):
                    td['scan_ms'] = int(r['scan_ms'])
                if r.get('deadband'):
                    td['deadband'] = float(r['deadband'])
                tags.append(M.TagDef.from_dict(td))
            except (TypeError, ValueError) as e:
                errs[str(r.get('tag') or r.get('name') or '?')] = str(e)
        self.tags = {t.name: t for t in tags}
        errs.update(await asyncio.wait_for(self.drv.define(tags), self.timeout() + 1) or {})
        await self.first()
        self.defined = True
        return {str(k): str(v) for k, v in errs.items()}

    async def first(self):
        """握手成功不等于能读（PLC 可以只拒绝读写）：读通一遍才报 online。"""
        self.last, self.full_t = {}, 0.0
        self.report(await asyncio.wait_for(self.drv.poll(), self.timeout() + 1))

    async def scan(self):
        k = 0
        per = max(0.01, float(self.config.get('poll_ms') or 100) / 1000)
        while True:
            if not self.opened:
                try:
                    self.drv = self.cls(self.id, self.config, _Sink(self))
                    await self.open()
                    await asyncio.wait_for(self.drv.define(list(self.tags.values())), self.timeout() + 1)
                    await self.first()
                    k = 0
                    self.up()
                except asyncio.CancelledError:
                    raise
                except Exception as e:                       # noqa: BLE001
                    await self.lost(e)
                    await asyncio.sleep(BACKOFF[min(k, len(BACKOFF) - 1)])
                    k += 1
                    continue
            t0 = time.monotonic()
            try:
                async with self.io:
                    got = await asyncio.wait_for(self.drv.poll(), self.timeout() + 1)
                if got:                                      # 订阅型驱动（push）的数据走 _Sink.push，poll 只保活
                    self.report(got)
                self.up()
            except asyncio.CancelledError:
                raise
            except Exception as e:                           # noqa: BLE001
                await self.lost(e)
                continue
            await asyncio.sleep(max(0.005, per - (time.monotonic() - t0)))

    async def lost(self, e):
        self.opened = False
        self.status('offline', _why(e))
        try:
            await asyncio.wait_for(self.drv.close(), 2)
        except Exception:                                    # noqa: BLE001
            pass

    def report(self, samples):
        """[(点名, 原始值, 质量, 时间戳)] → data（只送变化的，每 5 s 补一次全量）。"""
        full = time.monotonic() - self.full_t >= FULL_EVERY_S
        rows = []
        for s in samples or []:
            n = s[0]
            if n not in self.tags:
                continue
            v = s[1] if len(s) > 1 else None
            q = s[2] if len(s) > 2 and s[2] in QUALITIES else 'good'
            ts = s[3] if len(s) > 3 else None
            old = self.last.get(n)
            if old is None or old != (v, q) or full:
                rows.append([n, v, q, ts])
                self.last[n] = (v, q)
        if full:
            self.full_t = time.monotonic()
        if rows:
            self.edge.emit({'op': 'data', 'conn': self.id, 't': now_ms(), 'values': rows})

    async def write(self, items):
        bad = {n: 'unknown or read-only tag' for n, _ in items if n not in self.tags or not self.tags[n].writable}
        todo = [(n, v) for n, v in items if n not in bad]
        res = {}
        if todo:
            if not self.opened:
                res = {n: 'device offline' for n, _ in todo}
            else:
                async with self.io:
                    res = await self.drv.write(todo) or {}
        res.update(bad)
        return res

    async def write_safe(self, why):
        items = [(n, v) for n, v in self.safe if n in self.tags]
        if not items or not self.opened:
            return
        try:
            async with self.io:
                res = await asyncio.wait_for(self.drv.write(items), 2.0) or {}
            bad = {n: e for n, e in res.items() if e}
            self.edge.emit({'op': 'log', 'level': 'warn', 'conn': self.id, 'msg': f'safe state ({why}): {items}' + (f' errors {bad}' if bad else '')})
            log.warning('edge %s safe state (%s): %s', self.id, why, items)
        except Exception as e:                               # noqa: BLE001
            log.warning('edge %s safe state (%s) failed: %s', self.id, why, e)

    async def stop(self):
        if self.task is not None:
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):      # noqa: BLE001
                pass
            self.task = None
        if self.opened:
            try:
                await asyncio.wait_for(self.drv.close(), 3.0)
            except Exception:                                # noqa: BLE001
                pass
        self.opened = False


class Edge:
    def __init__(self, adapter_id='', name='', trace=False, mem=False):
        host = socket.gethostname()
        self.id = adapter_id or ('edge-' + ''.join(ch if ch.isalnum() or ch in '-_.' else '-' for ch in host))[:64]
        self.name = name or _tr('边缘代理 {h}', h=host)
        self.trace = trace
        self.mem = mem
        self.conns: dict = {}
        self._out = None
        self.last_rx = time.monotonic()
        self.closing = False
        self.accepted: list = []
        self.rejected: dict = {}

    # ---------------- 驱动
    def drivers(self) -> dict:
        registry.ensure()
        out = {}
        for t, (cls, src) in sorted(registry.REGISTRY.items()):
            if t == 'mem' and not self.mem:
                continue
            out[t] = cls
        return out

    def hello(self):
        from . import __version__
        ds = []
        for t, cls in self.drivers().items():
            caps = sorted(getattr(cls, 'CAPS', {'read'}))
            ds.append({'type': t, 'label': cls.label or t, 'caps': caps, 'config_schema': cls.schema(), 'address_help': cls.ADDRESS_HELP or ''})
        return {'op': 'hello', 'protocol': PROTOCOL,
                'adapter': {'id': self.id, 'name': self.name, 'version': __version__, 'vendor': 'SimFactory', 'lang': 'python', 'sdk': 'edge'},
                'drivers': ds}

    # ---------------- 发送
    def emit(self, d):
        if self._out is not None:
            self._out(json.dumps(d, ensure_ascii=False, default=str))

    def ack(self, rid, **kw):
        if rid is not None:
            self.emit({'op': 'ack', 'id': rid, **kw})

    # ---------------- 消息
    async def handle(self, d):
        self.last_rx = time.monotonic()
        op, rid = d.get('op'), d.get('id')
        cid = str(d.get('conn') or '')
        c = self.conns.get(cid)
        if op == 'ping':
            self.emit({'op': 'pong', 't': d.get('t')})
        elif op == 'welcome':
            self.accepted, self.rejected = list(d.get('accepted') or []), dict(d.get('rejected') or {})
            log.info('edge %s online: drivers %s', self.id, self.accepted)
            if self.rejected:
                log.warning('server rejected drivers: %s (server still runs in-process drivers? set VF_DEVIO_INPROC=0 on the server)', self.rejected)
        elif op == 'pong':
            pass
        elif op == 'error':
            log.warning('server error: %s %s', d.get('code'), d.get('msg'))
        elif op == 'open':
            cls = self.drivers().get(str(d.get('driver') or ''))
            if cls is None:
                return self.ack(rid, error=f'unknown driver {d.get("driver")}')
            cfg = dict(d.get('config') or {})
            from .devio.hub import config_host, host_allowed
            why = host_allowed(config_host(cfg))
            if why:
                return self.ack(rid, error=f'{why} (edge {self.id})')
            if c is not None:
                await c.stop()
            c = EdgeConn(self, cid, cls, cfg)
            self.conns[cid] = c
            try:
                await c.open()
            except Exception as e:                           # noqa: BLE001
                self.conns.pop(cid, None)
                return self.ack(rid, error=_why(e))
            self.ack(rid)
        elif op == 'define':
            if c is None:
                return self.ack(rid, error=f'connection {cid} is not open')
            try:
                errs = await c.define(d.get('tags') or [])
            except Exception as e:                           # noqa: BLE001
                return self.ack(rid, error=_why(e))
            c.watchdog_ms = int(d.get('watchdog_ms') or 0)
            c.safe = [(str(x[0]), x[1]) for x in d.get('safe') or [] if isinstance(x, (list, tuple)) and len(x) >= 2]
            self.ack(rid, errors=errs)
            c.up()
            if c.task is None:
                c.task = asyncio.get_running_loop().create_task(c.scan())
        elif op == 'write':
            items = [(str(x[0]), x[1]) for x in d.get('items') or [] if isinstance(x, (list, tuple)) and len(x) >= 2]
            if c is None:
                return self.ack(rid, results=[[n, False, 'connection not open'] for n, _ in items])
            try:
                res = await asyncio.wait_for(c.write(items), float(d.get('deadline_ms') or 2000) / 1000)
            except asyncio.TimeoutError:
                res = {n: 'deadline exceeded' for n, _ in items}
            except Exception as e:                           # noqa: BLE001
                res = {n: _why(e) for n, _ in items}
            self.ack(rid, results=[[n, not res.get(n), res.get(n) or ''] for n, _ in items])
        elif op == 'safe_state':
            if c is not None:
                await c.write_safe(d.get('reason') or 'requested')
            self.ack(rid)
        elif op == 'browse':
            if c is None:
                return self.ack(rid, error=f'connection {cid} is not open')
            try:
                self.ack(rid, items=await c.drv.browse(str(d.get('path') or '')))
            except Exception as e:                           # noqa: BLE001
                self.ack(rid, error=_why(e))
        elif op == 'close':
            if c is not None:
                await c.stop()
                self.conns.pop(cid, None)
            self.ack(rid)
        elif rid is not None:
            self.ack(rid, error=f'unknown op {op}')

    async def watchdog(self):
        """服务器超过 watchdog_ms 没消息 → 写安全值、报 degraded；恢复后报 online。每秒发一次 ping。"""
        last_ping = 0.0
        while True:
            await asyncio.sleep(0.05)
            now = time.monotonic()
            if now - last_ping >= 1.0:
                last_ping = now
                self.emit({'op': 'ping', 't': now_ms()})
            quiet = (now - self.last_rx) * 1000
            for c in list(self.conns.values()):
                if not c.watchdog_ms:
                    continue
                if quiet > c.watchdog_ms and not c.tripped:
                    c.tripped = True
                    await c.write_safe('server heartbeat lost')
                    c.up()
                elif quiet <= c.watchdog_ms and c.tripped:
                    c.tripped = False
                    if c.opened:
                        c.up()
                    else:
                        c.status('offline')

    async def close_all(self, why):
        for c in list(self.conns.values()):
            await c.write_safe(why)
            await c.stop()
        self.conns.clear()

    async def _serve(self, recv):
        wd = asyncio.get_running_loop().create_task(self.watchdog())
        self.last_rx = time.monotonic()
        try:
            self.emit(self.hello())
            while True:
                msg = await recv()
                if msg is None:
                    break
                try:
                    d = json.loads(msg)
                except ValueError:
                    continue
                if isinstance(d, dict):
                    try:
                        await self.handle(d)
                    except Exception:                        # noqa: BLE001
                        log.exception('edge handle %s', d.get('op'))
        finally:
            wd.cancel()
            await self.close_all('server connection lost')

    async def run(self, url, token=''):
        import websockets
        k = 0
        while not self.closing:
            hdr = {'Authorization': f'Bearer {token}'} if token else {}
            try:
                try:
                    ws = await websockets.connect(url, additional_headers=hdr, max_size=None, open_timeout=10)
                except TypeError:                            # websockets < 14
                    ws = await websockets.connect(url, extra_headers=hdr, max_size=None, open_timeout=10)
                k = 0
                loop = asyncio.get_running_loop()
                pending = set()

                def send(s, ws=ws):
                    pending.add(loop.create_task(ws.send(s)))
                    for t in [t for t in pending if t.done()]:
                        pending.discard(t)
                self._out = send
                log.info('edge %s connected to %s', self.id, url)

                async def recv(ws=ws):
                    try:
                        return await ws.recv()
                    except Exception:                        # noqa: BLE001
                        return None
                await self._serve(recv)
                try:
                    await ws.close()
                except Exception:                            # noqa: BLE001
                    pass
            except Exception as e:                           # noqa: BLE001
                log.warning('edge %s: %s: %s', url, type(e).__name__, e)
            self._out = None
            if self.closing:
                break
            await asyncio.sleep(BACKOFF[min(k, len(BACKOFF) - 1)])
            k += 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog='vfactory edge', description=_tr('SimFactory 边缘代理：把本机的内置驱动作为 SDAP v1 适配器拨到服务器'))
    ap.add_argument('--server', default=os.environ.get('VF_EDGE_SERVER', ''), help=_tr('服务器地址，如 https://sim.example.com（或 ws://…/api/adapter/v1）'))
    ap.add_argument('--token', default=os.environ.get('VF_EDGE_TOKEN', ''), help=_tr('API 令牌（范围 adapter）；也可用环境变量 VF_EDGE_TOKEN'))
    ap.add_argument('--id', default=os.environ.get('VF_EDGE_ID', ''), help=_tr('适配器编号（默认 edge-<主机名>）'))
    ap.add_argument('--name', default='', help=_tr('显示名称，如"实训楼 2 层"'))
    ap.add_argument('--trace', action='store_true', help=_tr('把原始报文送给服务器的报文查看器'))
    ap.add_argument('--mem', action='store_true', help=_tr('也提供 mem（内存）驱动（测试用）'))
    ap.add_argument('--log', default=os.environ.get('VF_EDGE_LOG', 'INFO'))
    a = ap.parse_args(argv)
    if not a.server:
        ap.error(_tr('要给 --server（或环境变量 VF_EDGE_SERVER）'))
    logging.basicConfig(level=getattr(logging, str(a.log).upper(), logging.INFO), format='%(asctime)s %(levelname)s %(message)s', stream=sys.stderr)
    try:
        import websockets  # noqa: F401
    except ImportError:
        print(_tr('需要 websockets 库：pip install websockets'), file=sys.stderr)
        return 2
    e = Edge(a.id, a.name, trace=a.trace, mem=a.mem)
    url = ws_url(a.server)
    print(json.dumps({'edge': e.id, 'server': url, 'drivers': sorted(e.drivers())}, ensure_ascii=False), flush=True)
    try:
        asyncio.run(e.run(url, a.token))
    except KeyboardInterrupt:
        pass
    return 0
