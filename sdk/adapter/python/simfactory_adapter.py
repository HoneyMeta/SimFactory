# Copyright 2026 蜂元科技（郑州）有限责任公司
# SPDX-License-Identifier: Apache-2.0
"""SimFactory 设备适配器 SDK（Python，SDAP v1）。

适配器是一个独立进程：一头用厂商 SDK、私有协议或任何库连设备，另一头按 SDAP v1 和 SimFactory 说话。
协议说明见 docs/adapter-protocol.md。这个文件可以直接拷进你的工程（Apache-2.0，没有其它义务）。

写一个驱动只要四个方法：

    from simfactory_adapter import Adapter, Driver

    class MyDriver(Driver):
        type = 'my_device'                     # 驱动类型（全局唯一，小写字母、数字、_ . -）
        label = '我的设备'
        caps = ['read', 'write']
        config_schema = {'type': 'object', 'required': ['host'],
                         'properties': {'host': {'type': 'string', 'title': 'IP'}}}
        address_help = '变量名，如 R[1]'

        async def open(self, config): ...      # 连设备；失败抛异常（会按 1 / 2 / 5 / 10 s 重试）
        async def read(self, tags):             # tags: {点名: Tag}；返回 {点名: 值} 或 {点名: (值, 质量[, 设备时间戳 ms])}
            return {}
        async def write(self, items):           # items: [(点名, 值)]；返回 {点名: ''（成功）或错误说明}
            return {}
        async def close(self): ...

    if __name__ == '__main__':
        Adapter('my-adapter', '我的适配器', '1.0.0').add(MyDriver).run()

运行：
    python my_adapter.py                                         # stdio：由 SimFactory 拉起（"设备接入 → 适配器"里登记命令行）
    python my_adapter.py --server ws://主机:8800/api/adapter/v1 --token vf_xxx    # WebSocket：适配器拨入（可以在另一台机器上）
    环境变量 SDAP_URL / SDAP_TOKEN 等同于 --server / --token。

SDK 替你做的事：hello、应答、按 scan_ms 轮询并只上报变化（每 5 s 补一次全量）、写入截止时间、心跳、
主程序心跳超时自己写安全值并报 degraded（适配器侧看门狗）、设备断开后重连、WebSocket 断开后重新拨入。
stdio 模式下 print() 会被转到 stderr（stdout 只走协议），放心打日志。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import threading
import time
import traceback

PROTOCOL = 'sdap/1'
FULL_EVERY_S = 5.0
BACKOFF = (1.0, 2.0, 5.0, 10.0)
QUALITIES = ('good', 'uncertain', 'bad', 'stale')
__version__ = '1.0.0'


def now_ms():
    return int(time.time() * 1000)


class Tag:
    """一个点：name 点名，address 地址，dtype 类型（BOOL / INT / DINT / REAL / STRING …），access r / w / rw，scan_ms 扫描周期。"""
    __slots__ = ('name', 'address', 'dtype', 'access', 'scan_ms', 'deadband')

    def __init__(self, d):
        self.name = str(d.get('tag') or d.get('name') or '')
        self.address = str(d.get('address') or '')
        self.dtype = str(d.get('dtype') or 'BOOL').upper()
        self.access = str(d.get('access') or 'r')
        self.scan_ms = int(d.get('scan_ms') or 0)
        self.deadband = float(d.get('deadband') or 0)

    @property
    def readable(self):
        return 'r' in self.access

    @property
    def writable(self):
        return 'w' in self.access

    def __repr__(self):
        return f'Tag({self.name}={self.address}:{self.dtype}/{self.access})'


class Driver:
    """驱动基类：一个对象 = 一条连接。子类实现 open / read / write / close，按需覆盖 check_address、browse。"""
    type = ''
    label = ''
    caps = ['read', 'write']
    config_schema = {'type': 'object', 'properties': {}}
    address_help = ''
    tag_templates: list = []

    def __init__(self, conn_id, adapter):
        self.conn_id = conn_id
        self.adapter = adapter
        self.config = {}
        self.tags = {}

    # ---- 子类实现
    async def open(self, config):
        pass

    async def read(self, tags) -> dict:
        return {}

    async def write(self, items) -> dict:
        return {n: 'not supported' for n, _ in items}

    async def close(self):
        pass

    def check_address(self, tag) -> str:
        """'' = 地址合法，否则返回错误说明（define 时逐点调用）。"""
        return '' if tag.address.strip() else 'empty address'

    async def browse(self, path) -> list:
        raise NotImplementedError

    # ---- 给子类用的小工具
    def log(self, level, msg):
        self.adapter.emit({'op': 'log', 'level': level, 'msg': str(msg), 'conn': self.conn_id})

    def trace(self, direction, data, text=''):
        """原始报文给 SimFactory 的报文查看器（可选）：direction 'tx' / 'rx'，data bytes 或 str。"""
        d = {'op': 'trace', 'conn': self.conn_id, 'dir': direction, 't': now_ms(), 'text': text}
        if isinstance(data, (bytes, bytearray)):
            d['hex'] = bytes(data).hex()
        else:
            d['text'] = text or str(data)
        self.adapter.emit(d)

    @classmethod
    def describe(cls):
        return {'type': cls.type, 'label': cls.label or cls.type, 'caps': list(cls.caps), 'config_schema': cls.config_schema,
                'address_help': cls.address_help, 'tag_templates': list(cls.tag_templates)}


class _Conn:
    """一条打开的连接：驱动实例 + 扫描任务 + 看门狗。"""

    def __init__(self, ad, cid, cls, config):
        self.ad, self.id = ad, cid
        self.drv = cls(cid, ad)
        self.drv.config = dict(config or {})
        self.tags = {}
        self.last = {}
        self.full_t = 0.0
        self.task = None
        self.opened = False
        self.state = ''
        self.error = ''
        self.watchdog_ms = 0
        self.safe = []
        self.tripped = False

    def status(self, state, error=''):
        if state != self.state or error != self.error:
            self.state, self.error = state, error
            d = {'op': 'status', 'conn': self.id, 'state': state}
            if error:
                d['error'] = error
            self.ad.emit(d)

    async def scan(self):
        k = 0
        while True:
            if not self.opened:
                try:
                    await self.drv.open(self.drv.config)
                    self.opened, k = True, 0
                    self.last, self.full_t = {}, 0.0
                    self.status('degraded' if self.tripped else 'online')
                except asyncio.CancelledError:
                    raise
                except Exception as e:                       # noqa: BLE001
                    self.status('offline', f'{type(e).__name__}: {e}')
                    await asyncio.sleep(BACKOFF[min(k, len(BACKOFF) - 1)])
                    k += 1
                    continue
            rd = {n: t for n, t in self.tags.items() if t.readable}
            per = min([t.scan_ms for t in rd.values() if t.scan_ms] or [int(self.drv.config.get('poll_ms') or 100)]) / 1000.0
            t0 = time.monotonic()
            if rd:
                try:
                    got = await self.drv.read(rd) or {}
                except asyncio.CancelledError:
                    raise
                except Exception as e:                       # noqa: BLE001
                    self.opened = False
                    self.status('offline', f'{type(e).__name__}: {e}')
                    try:
                        await self.drv.close()
                    except Exception:                        # noqa: BLE001
                        pass
                    continue
                self.report(got)
            await asyncio.sleep(max(0.005, per - (time.monotonic() - t0)))

    def report(self, got):
        full = time.monotonic() - self.full_t >= FULL_EVERY_S
        rows = []
        for n, v in got.items():
            if n not in self.tags:
                continue
            q, ts = 'good', None
            if isinstance(v, tuple):
                v, q, ts = (tuple(v) + (None, 'good', None)[len(v):])[:3]    # (值,) / (值, 质量) / (值, 质量, 时间戳)
                q = q if q in QUALITIES else 'bad'
            t = self.tags[n]
            old = self.last.get(n)
            changed = old is None or old[1] != q or (old[0] != v if not (t.deadband and isinstance(v, (int, float)) and isinstance(old[0], (int, float)))
                                                     else abs(v - old[0]) > t.deadband)
            if changed or full:
                rows.append([n, v, q, ts])
                self.last[n] = (v, q)
        if full:
            self.full_t = time.monotonic()
        if rows:
            self.ad.emit({'op': 'data', 'conn': self.id, 't': now_ms(), 'values': rows})

    async def write_safe(self, why):
        items = [(n, v) for n, v in self.safe if n in self.tags]
        if not items or not self.opened:
            return
        try:
            res = await asyncio.wait_for(self.drv.write(items), 2.0) or {}
            bad = {n: e for n, e in res.items() if e}
            self.drv.log('warn', f'safe state ({why}): {items}' + (f' errors {bad}' if bad else ''))
        except Exception as e:                               # noqa: BLE001
            self.drv.log('error', f'safe state ({why}) failed: {e}')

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


class Adapter:
    def __init__(self, adapter_id, name='', version='1.0.0', vendor='', lang='python'):
        self.id, self.name, self.version, self.vendor, self.lang = adapter_id, name or adapter_id, version, vendor, lang
        self.drivers = {}
        self.conns = {}
        self._out = None
        self.last_rx = time.monotonic()
        self.closing = False

    def add(self, cls):
        if not cls.type:
            raise ValueError('driver class needs a type')
        self.drivers[cls.type] = cls
        return self

    # ---------------- 发送
    def emit(self, d):
        if self._out is not None:
            self._out(json.dumps(d, ensure_ascii=False, default=str))

    def hello(self):
        return {'op': 'hello', 'protocol': PROTOCOL,
                'adapter': {'id': self.id, 'name': self.name, 'version': self.version, 'vendor': self.vendor, 'lang': self.lang, 'sdk': __version__},
                'drivers': [c.describe() for c in self.drivers.values()]}

    def ack(self, rid, **kw):
        if rid is not None:
            self.emit({'op': 'ack', 'id': rid, **kw})

    # ---------------- 处理一条消息
    async def handle(self, d):
        self.last_rx = time.monotonic()
        op, rid = d.get('op'), d.get('id')
        cid = str(d.get('conn') or '')
        c = self.conns.get(cid)
        if op == 'ping':
            self.emit({'op': 'pong', 't': d.get('t')})
        elif op in ('pong', 'welcome'):
            if op == 'welcome' and d.get('rejected'):
                sys.stderr.write(f'[sdap] server rejected drivers: {d["rejected"]}\n')
        elif op == 'error':
            sys.stderr.write(f'[sdap] server error: {d.get("msg")}\n')
        elif op == 'open':
            cls = self.drivers.get(str(d.get('driver') or ''))
            if cls is None:
                return self.ack(rid, error=f'unknown driver {d.get("driver")}')
            if c is not None:
                await c.stop()
            c = _Conn(self, cid, cls, d.get('config'))
            self.conns[cid] = c
            try:
                await asyncio.wait_for(c.drv.open(c.drv.config), float((d.get('config') or {}).get('timeout_ms') or 5000) / 1000)
                c.opened = True
            except Exception as e:                           # noqa: BLE001
                self.conns.pop(cid, None)
                return self.ack(rid, error=f'{type(e).__name__}: {e}')
            self.ack(rid)
        elif op == 'define':
            if c is None:
                return self.ack(rid, error=f'connection {cid} is not open')
            tags = [Tag(t) for t in d.get('tags') or []]
            errs = {}
            for t in tags:
                e = c.drv.check_address(t)
                if e:
                    errs[t.name] = e
            c.tags = {t.name: t for t in tags if t.name not in errs}
            c.drv.tags = dict(c.tags)
            c.watchdog_ms = int(d.get('watchdog_ms') or 0)
            c.safe = [(str(x[0]), x[1]) for x in d.get('safe') or [] if isinstance(x, (list, tuple)) and len(x) >= 2]
            self.ack(rid, errors=errs)
            c.status('online')
            if c.task is None:
                c.task = asyncio.get_running_loop().create_task(c.scan())
        elif op == 'write':
            if c is None or not c.opened:
                return self.ack(rid, results=[[x[0], False, 'connection not open'] for x in d.get('items') or []])
            items = [(str(x[0]), x[1]) for x in d.get('items') or []]
            bad = {n: 'unknown or read-only tag' for n, _ in items if n not in c.tags or not c.tags[n].writable}
            todo = [(n, v) for n, v in items if n not in bad]
            res = {}
            if todo:
                try:
                    res = await asyncio.wait_for(c.drv.write(todo), float(d.get('deadline_ms') or 2000) / 1000) or {}
                except asyncio.TimeoutError:
                    res = {n: 'deadline exceeded' for n, _ in todo}
                except Exception as e:                       # noqa: BLE001
                    res = {n: f'{type(e).__name__}: {e}' for n, _ in todo}
            res.update(bad)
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
            except NotImplementedError:
                self.ack(rid, error='browse not supported')
            except Exception as e:                           # noqa: BLE001
                self.ack(rid, error=f'{type(e).__name__}: {e}')
        elif op == 'close':
            if c is not None:
                await c.stop()
                self.conns.pop(cid, None)
            self.ack(rid)
        elif rid is not None:
            self.ack(rid, error=f'unknown op {op}')

    async def watchdog(self):
        """适配器侧看门狗：主程序超过 watchdog_ms 没消息 → 写安全值、报 degraded；恢复后报 online。另外每秒发一次 ping。"""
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
                    await c.write_safe('watchdog')
                    c.status('degraded', 'server heartbeat lost, safe values written')
                elif quiet <= c.watchdog_ms and c.tripped:
                    c.tripped = False
                    c.status('online' if c.opened else 'offline')

    async def close_all(self, why):
        for c in list(self.conns.values()):
            await c.write_safe(why)
            await c.stop()
        self.conns.clear()

    async def _serve(self, recv):
        """recv() → 一条消息（str）或 None（对端关了）。"""
        wd = asyncio.get_running_loop().create_task(self.watchdog())
        self.last_rx = time.monotonic()
        try:
            self.emit(self.hello())
            while True:
                line = await recv()
                if line is None:
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    sys.stderr.write(f'[sdap] bad json: {line[:200]}\n')
                    continue
                try:
                    await self.handle(d)
                except Exception:                            # noqa: BLE001
                    traceback.print_exc(file=sys.stderr)
        finally:
            wd.cancel()
            await self.close_all('server gone')

    # ---------------- 传输
    async def run_stdio(self):
        out = sys.stdout.buffer
        sys.stdout = sys.stderr                              # 用户的 print 不能混进协议
        lock = threading.Lock()

        def send(s):
            with lock:
                out.write((s + '\n').encode('utf-8'))
                out.flush()
        self._out = send
        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue()

        def reader():
            for raw in iter(sys.stdin.buffer.readline, b''):
                loop.call_soon_threadsafe(q.put_nowait, raw.decode('utf-8', 'replace'))
            loop.call_soon_threadsafe(q.put_nowait, None)
        threading.Thread(target=reader, daemon=True).start()
        await self._serve(q.get)

    async def run_ws(self, url, token=''):
        import websockets                                    # pip install websockets
        k = 0
        while not self.closing:
            hdr = {'Authorization': f'Bearer {token}'} if token else {}
            try:
                try:
                    ws = await websockets.connect(url, additional_headers=hdr, max_size=None)
                except TypeError:                            # websockets < 14
                    ws = await websockets.connect(url, extra_headers=hdr, max_size=None)
                k = 0
                loop = asyncio.get_running_loop()
                pending = set()

                def send(s, ws=ws):
                    pending.add(loop.create_task(ws.send(s)))
                    for t in [t for t in pending if t.done()]:
                        pending.discard(t)
                self._out = send

                async def recv(ws=ws):
                    try:
                        return await ws.recv()
                    except Exception:                        # noqa: BLE001 连接关了
                        return None
                await self._serve(recv)
                try:
                    await ws.close()
                except Exception:                            # noqa: BLE001
                    pass
            except Exception as e:                           # noqa: BLE001
                sys.stderr.write(f'[sdap] {url}: {type(e).__name__}: {e}\n')
            self._out = None
            await asyncio.sleep(BACKOFF[min(k, len(BACKOFF) - 1)])
            k += 1

    def run(self, argv=None):
        ap = argparse.ArgumentParser(description=f'{self.name} (SimFactory device adapter, {PROTOCOL})')
        ap.add_argument('--server', default=os.environ.get('SDAP_URL', ''), help='ws://host:8800/api/adapter/v1 (omit for stdio)')
        ap.add_argument('--token', default=os.environ.get('SDAP_TOKEN', ''), help='adapter token (scope "adapter")')
        a = ap.parse_args(argv)
        try:
            asyncio.run(self.run_ws(a.server, a.token) if a.server else self.run_stdio())
        except KeyboardInterrupt:
            pass
