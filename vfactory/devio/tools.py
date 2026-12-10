"""设备接入命令行工具。

    python -m vfactory devio conformance --cmd "python my_adapter.py"            # stdio：拉起适配器，逐条检查 SDAP v1
    python -m vfactory devio conformance --listen 127.0.0.1:9771 [--launch "python my_adapter.py"]
                                                                                 # WebSocket：等适配器拨入 ws://127.0.0.1:9771/api/adapter/v1
        [--driver 类型] [--config '{"host": "…"}'] [--tags '[{"address": "DI[1]", "dtype": "BOOL", "access": "r"}]'] [--json]
    python -m vfactory devio drivers                                              # 列出内置 / 插件驱动

一致性检查扮演主程序：hello → welcome → ping/pong → open → define → status → data（全部可读点）→ write（成功 + 未知点）
→ 读回 → 适配器侧看门狗（停心跳 → degraded + 安全值，恢复 → online）→ safe_state → 不认识的消息 → browse → close → 错的驱动
→（stdio）关 stdin 后退出。FAIL 一项退出码就是 1；WARN 是建议（协议允许但最好做到）。
不给 --tags 时用驱动 hello 里的 tag_templates；不给 --config 时用 config_schema 的默认值。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time

from ..i18n import _tr
from .adapter import split_cmd

QUALITIES = ('good', 'uncertain', 'bad', 'stale')


class Peer:
    """一个被测适配器：收到的消息进 inbox；自动回 pong（silent 时什么也不发）。"""

    def __init__(self):
        self.inbox: list = []
        self.silent = False
        self.closed = False
        self.ev = asyncio.Event()

    def got(self, text):
        try:
            d = json.loads(text)
        except ValueError:
            d = {'op': '_bad_json', 'raw': text[:200]}
        if not isinstance(d, dict):
            d = {'op': '_bad_json', 'raw': str(text)[:200]}
        d['_t'] = time.monotonic()
        self.inbox.append(d)
        self.ev.set()
        if d.get('op') == 'ping' and not self.silent:
            asyncio.get_running_loop().create_task(self.send({'op': 'pong', 't': d.get('t')}))

    async def wait(self, pred, timeout, since=0):
        end = time.monotonic() + timeout
        i = since
        while True:
            while i < len(self.inbox):
                if pred(self.inbox[i]):
                    return self.inbox[i]
                i += 1
            left = end - time.monotonic()
            if left <= 0 or self.closed:
                return None
            self.ev.clear()
            try:
                await asyncio.wait_for(self.ev.wait(), min(left, 0.2))
            except asyncio.TimeoutError:
                pass


class StdioPeer(Peer):
    def __init__(self, cmd):
        super().__init__()
        self.cmd = cmd
        self.proc = None
        self.stderr: list = []

    async def start(self):
        env = dict(os.environ, PYTHONUNBUFFERED='1', PYTHONIOENCODING='utf-8')
        self.proc = await asyncio.create_subprocess_exec(*split_cmd(self.cmd), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                                         stderr=asyncio.subprocess.PIPE, env=env, limit=1 << 22)
        loop = asyncio.get_running_loop()
        loop.create_task(self._read())
        loop.create_task(self._errs())

    async def _read(self):
        while True:
            line = await self.proc.stdout.readline()
            if not line:
                self.closed = True
                self.ev.set()
                return
            s = line.decode('utf-8', 'replace').strip()
            if s:
                self.got(s)

    async def _errs(self):
        while True:
            line = await self.proc.stderr.readline()
            if not line:
                return
            self.stderr.append(line.decode('utf-8', 'replace').rstrip())

    async def send(self, d):
        if self.silent and d.get('op') == 'pong':
            return
        try:
            self.proc.stdin.write((json.dumps(d, ensure_ascii=False) + '\n').encode('utf-8'))
            await self.proc.stdin.drain()
        except (ConnectionError, OSError):
            self.closed = True

    async def close(self):
        if self.proc is not None and self.proc.returncode is None:
            try:
                self.proc.stdin.close()
                await asyncio.wait_for(self.proc.wait(), 5)
            except Exception:                                # noqa: BLE001
                self.proc.kill()

    async def exits_on_eof(self):
        try:
            self.proc.stdin.close()
        except Exception:                                    # noqa: BLE001
            pass
        try:
            await asyncio.wait_for(self.proc.wait(), 5)
            return True
        except asyncio.TimeoutError:
            self.proc.kill()
            return False


class WsPeer(Peer):
    def __init__(self, listen, launch=''):
        super().__init__()
        self.host, _, port = listen.rpartition(':')
        self.host = self.host or '127.0.0.1'
        self.port = int(port)
        self.launch = launch
        self.ws = None
        self.server = None
        self.proc = None
        self.connected = None

    async def start(self):
        import websockets
        self.connected = asyncio.get_running_loop().create_future()

        async def handler(ws, path=None):
            if self.connected.done():
                await ws.close()
                return
            self.ws = ws
            self.connected.set_result(True)
            try:
                async for msg in ws:
                    self.got(msg)
            except Exception:                                # noqa: BLE001
                pass
            self.closed = True
            self.ev.set()
        self.server = await websockets.serve(handler, self.host, self.port, max_size=None)
        url = f'ws://{self.host}:{self.port}/api/adapter/v1'
        print(f'waiting for the adapter to dial in: {url}', flush=True)
        if self.launch:
            env = dict(os.environ, SDAP_URL=url, SDAP_TOKEN='conformance', PYTHONUNBUFFERED='1')
            self.proc = await asyncio.create_subprocess_exec(*split_cmd(self.launch), env=env, stdin=asyncio.subprocess.DEVNULL)
        await asyncio.wait_for(self.connected, 30)

    async def send(self, d):
        if self.silent and d.get('op') == 'pong':
            return
        try:
            await self.ws.send(json.dumps(d, ensure_ascii=False))
        except Exception:                                    # noqa: BLE001
            self.closed = True

    async def close(self):
        try:
            if self.ws is not None:
                await self.ws.close()
        except Exception:                                    # noqa: BLE001
            pass
        if self.server is not None:
            self.server.close()
        if self.proc is not None and self.proc.returncode is None:
            self.proc.terminate()
            try:
                await asyncio.wait_for(self.proc.wait(), 5)
            except asyncio.TimeoutError:
                self.proc.kill()


def _default_config(schema):
    out = {}
    for k, v in ((schema or {}).get('properties') or {}).items():
        if isinstance(v, dict) and 'default' in v:
            out[k] = v['default']
    return out


class Checker:
    def __init__(self, peer, driver=None, config=None, tags=None, emit=print):
        self.p = peer
        self.driver, self.config, self.tags = driver, config, tags
        self.res: list = []
        self.emit = emit
        self.rid = 100
        self.pinger = None

    def mark(self, status, name, detail=''):
        self.res.append({'status': status, 'check': name, 'detail': detail})
        self.emit(f'{status:<5} {name}' + (f'  — {detail}' if detail else ''))

    async def req(self, d, timeout=5.0):
        self.rid += 1
        rid = self.rid
        n = len(self.p.inbox)
        await self.p.send({**d, 'id': rid})
        return await self.p.wait(lambda m: m.get('op') == 'ack' and m.get('id') == rid, timeout, n)

    async def alive(self, timeout=2.0):
        t = int(time.time() * 1000) + self.rid
        n = len(self.p.inbox)
        await self.p.send({'op': 'ping', 't': t})
        return await self.p.wait(lambda m: m.get('op') == 'pong' and m.get('t') == t, timeout, n) is not None

    async def _pings(self):
        while True:
            await asyncio.sleep(0.5)
            if not self.p.silent:
                await self.p.send({'op': 'ping', 't': int(time.time() * 1000)})

    async def run(self):
        try:
            await self._run()
        finally:
            if self.pinger is not None:
                self.pinger.cancel()
        return not any(r['status'] == 'FAIL' for r in self.res)

    async def _run(self):
        p = self.p
        h = await p.wait(lambda m: True, 10)
        if h is None or h.get('op') != 'hello':
            return self.mark('FAIL', 'hello is the first message', f'got {h and h.get("op")}' if h else 'nothing in 10 s')
        ok = str(h.get('protocol') or '').startswith('sdap/1')
        self.mark('PASS' if ok else 'FAIL', 'hello.protocol = sdap/1', str(h.get('protocol')))
        a = h.get('adapter') or {}
        self.mark('PASS' if a.get('id') else 'FAIL', 'hello.adapter.id', str(a.get('id')))
        drivers = [d for d in h.get('drivers') or [] if isinstance(d, dict) and d.get('type')]
        self.mark('PASS' if drivers else 'FAIL', 'hello.drivers not empty', ', '.join(d['type'] for d in drivers))
        for d in drivers:
            good = isinstance(d.get('caps'), list) and isinstance(d.get('config_schema'), dict) and d['config_schema'].get('type', 'object') == 'object'
            self.mark('PASS' if good else 'FAIL', f'driver {d["type"]}: caps list + config_schema object')
        if not drivers:
            return
        await p.send({'op': 'welcome', 'protocol': 'sdap/1', 'server': 'conformance', 'accepted': [d['type'] for d in drivers], 'rejected': {},
                      'ping_ms': 500})
        self.pinger = asyncio.get_running_loop().create_task(self._pings())
        self.mark('PASS' if await self.alive() else 'FAIL', 'ping → pong (echoes t)')

        drv = next((d for d in drivers if d['type'] == self.driver), None) if self.driver else drivers[0]
        if drv is None:
            return self.mark('FAIL', f'driver {self.driver} offered', 'not in hello')
        caps = drv.get('caps') or []
        cfg = self.config if self.config is not None else _default_config(drv.get('config_schema'))
        cid = 'conf1'
        r = await self.req({'op': 'open', 'conn': cid, 'driver': drv['type'], 'config': cfg}, 8)
        if r is None or r.get('error'):
            return self.mark('FAIL', 'open → ack', (r or {}).get('error') or 'no ack in 8 s')
        self.mark('PASS', 'open → ack', drv['type'])

        tags = self.tags if self.tags is not None else drv.get('tag_templates') or []
        rows = []
        for i, t in enumerate(tags):
            if not isinstance(t, dict) or not t.get('address'):
                continue
            rows.append({'tag': str(t.get('tag') or t.get('name') or f't{i + 1}'), 'address': t['address'], 'dtype': str(t.get('dtype') or 'BOOL').upper(),
                         'access': str(t.get('access') or 'r'), 'scan_ms': int(t.get('scan_ms') or 100), 'deadband': 0})
        if not rows:
            return self.mark('FAIL', 'tags to test', 'the driver has no tag_templates; pass --tags')
        safe = [[x['tag'], False if x['dtype'] == 'BOOL' else 0] for x in rows if 'w' in x['access']]
        wd_ms = 1500
        n0 = len(p.inbox)
        r = await self.req({'op': 'define', 'conn': cid, 'tags': rows, 'watchdog_ms': wd_ms, 'safe': safe}, 6)
        if r is None:
            return self.mark('FAIL', 'define → ack', 'no ack in 6 s')
        errs = r.get('errors') if isinstance(r.get('errors'), dict) else None
        self.mark('PASS' if errs is not None else 'FAIL', 'define → ack with errors{}', json.dumps(errs, ensure_ascii=False)[:200] if errs else '')
        if errs:
            self.mark('WARN', 'define: tag errors', ', '.join(f'{k}: {v}' for k, v in list(errs.items())[:5]))
        good_rows = [x for x in rows if x['tag'] not in (errs or {})]
        st = await p.wait(lambda m: m.get('op') == 'status' and m.get('conn') == cid, 5, n0)
        self.mark('PASS' if st and st.get('state') in ('online', 'degraded') else 'WARN', 'status online after define',
                  (st or {}).get('state', 'no status in 5 s'))

        readable = {x['tag'] for x in good_rows if 'r' in x['access']}
        seen, bad = {}, []

        def scan(i0):
            for m in p.inbox[i0:]:
                if m.get('op') != 'data' or m.get('conn') != cid:
                    continue
                for row in m.get('values') or []:
                    if not isinstance(row, list) or len(row) != 4 or row[2] not in QUALITIES or not (row[3] is None or isinstance(row[3], (int, float))):
                        bad.append(row)
                        continue
                    seen[row[0]] = row
        end = time.monotonic() + 7
        while time.monotonic() < end and not readable <= set(seen):
            await asyncio.sleep(0.2)
            scan(n0)
        scan(n0)
        miss = sorted(readable - set(seen))
        self.mark('PASS' if not miss else 'FAIL', 'data: every readable tag reported (≤ 7 s)', ', '.join(miss[:8]))
        self.mark('PASS' if not bad else 'FAIL', 'data rows are [tag, value, quality, ts|null]', str(bad[:2]) if bad else '')
        # 写
        wr = next((x for x in good_rows if 'w' in x['access'] and x['dtype'] == 'BOOL'), None) or next((x for x in good_rows if 'w' in x['access']), None)
        if 'write' in caps and wr is not None:
            val = True if wr['dtype'] == 'BOOL' else 1
            r = await self.req({'op': 'write', 'conn': cid, 'items': [[wr['tag'], val]], 'deadline_ms': 1000}, 3)
            res = (r or {}).get('results') or []
            ok = any(isinstance(x, list) and x[0] == wr['tag'] and x[1] is True for x in res)
            self.mark('PASS' if ok else 'FAIL', f'write {wr["tag"]} = {val} → ack results', str(res)[:200] if not ok else '')
            r = await self.req({'op': 'write', 'conn': cid, 'items': [['__no_such_tag__', 1]], 'deadline_ms': 1000}, 3)
            res = (r or {}).get('results') or []
            ok = any(isinstance(x, list) and x[0] == '__no_such_tag__' and x[1] is False for x in res)
            self.mark('PASS' if ok else 'FAIL', 'write unknown tag → result false (no crash)', str(res)[:200] if not ok else '')
            if 'r' in wr['access']:
                n1 = len(p.inbox)
                got = await p.wait(lambda m: m.get('op') == 'data' and any(isinstance(x, list) and x[0] == wr['tag'] and x[1] == val
                                                                          for x in m.get('values') or []), 3, n0)
                self.mark('PASS' if got else 'WARN', f'read-back {wr["tag"]} shows the written value')
            # 适配器侧看门狗
            n1 = len(p.inbox)
            p.silent = True
            deg = await p.wait(lambda m: m.get('op') == 'status' and m.get('conn') == cid and m.get('state') == 'degraded', wd_ms / 1000 + 1.5, n1)
            self.mark('PASS' if deg else 'FAIL', f'watchdog: no server message for {wd_ms} ms → status degraded')
            if 'r' in wr['access']:
                sv = False if wr['dtype'] == 'BOOL' else 0
                got = await p.wait(lambda m: m.get('op') == 'data' and any(isinstance(x, list) and x[0] == wr['tag'] and x[1] == sv
                                                                          for x in m.get('values') or []), 2, n1)
                self.mark('PASS' if got else 'WARN', f'watchdog: safe value {sv} written to {wr["tag"]}')
            p.silent = False
            n2 = len(p.inbox)
            await p.send({'op': 'ping', 't': 1})
            back = await p.wait(lambda m: m.get('op') == 'status' and m.get('conn') == cid and m.get('state') == 'online', 3, n2)
            self.mark('PASS' if back else 'WARN', 'watchdog: server back → status online')
        else:
            self.mark('SKIP', 'write / watchdog', 'driver has no write cap or no writable tag')
        r = await self.req({'op': 'safe_state', 'conn': cid, 'reason': 'conformance'}, 2)
        self.mark('PASS' if await self.alive() else 'FAIL', 'safe_state handled (adapter still alive)', '' if r else 'no ack (allowed)')
        r = await self.req({'op': 'frobnicate', 'conn': cid}, 2)
        self.mark('PASS' if r is not None and r.get('error') else 'WARN', 'unknown op with id → ack with error')
        self.mark('PASS' if await self.alive() else 'FAIL', 'unknown op does not kill the adapter')
        if 'browse' in caps:
            r = await self.req({'op': 'browse', 'conn': cid, 'path': ''}, 4)
            self.mark('PASS' if r is not None and isinstance(r.get('items'), list) else 'FAIL', 'browse → ack items[]')
        r = await self.req({'op': 'close', 'conn': cid}, 3)
        self.mark('PASS' if await self.alive() else 'FAIL', 'close handled (adapter still alive)', '' if r else 'no ack (allowed)')
        r = await self.req({'op': 'open', 'conn': 'conf2', 'driver': '__no_such_driver__', 'config': {}}, 4)
        self.mark('PASS' if r is not None and r.get('error') else 'FAIL', 'open unknown driver → ack with error')
        if isinstance(p, StdioPeer):
            self.mark('PASS' if await p.exits_on_eof() else 'WARN', 'stdio: exits when stdin closes')


async def conformance(a):
    peer = StdioPeer(a.cmd) if a.cmd else WsPeer(a.listen, a.launch)
    out = []

    def emit(line):
        if not a.json:
            print(line, flush=True)
    try:
        await peer.start()
        chk = Checker(peer, a.driver, json.loads(a.config) if a.config else None, json.loads(a.tags) if a.tags else None, emit)
        ok = await chk.run()
        out = chk.res
    finally:
        await peer.close()
    n = {s: sum(1 for r in out if r['status'] == s) for s in ('PASS', 'FAIL', 'WARN', 'SKIP')}
    if a.json:
        print(json.dumps({'ok': ok, 'counts': n, 'results': out}, ensure_ascii=False, indent=1))
    else:
        print(f'\n{n["PASS"]} pass, {n["FAIL"]} fail, {n["WARN"]} warn, {n["SKIP"]} skip')
        if isinstance(peer, StdioPeer) and peer.stderr and not ok:
            print('--- adapter stderr (last 20 lines)')
            print('\n'.join(peer.stderr[-20:]))
    return 0 if ok else 1


def main(argv):
    ap = argparse.ArgumentParser(prog='python -m vfactory devio')
    sub = ap.add_subparsers(dest='cmd_name')
    c = sub.add_parser('conformance', help=_tr('SDAP v1 一致性检查（扮演主程序）'))
    g = c.add_mutually_exclusive_group(required=True)
    g.add_argument('--cmd', help=_tr('stdio 适配器的命令行'))
    g.add_argument('--listen', help=_tr('等 WebSocket 适配器拨入：host:port'))
    c.add_argument('--launch', default='', help=_tr('配合 --listen：拉起适配器（环境变量 SDAP_URL / SDAP_TOKEN 指向这里）'))
    c.add_argument('--driver', default='', help=_tr('测哪种驱动（默认 hello 里第一种）'))
    c.add_argument('--config', default='', help=_tr('open 的 config（JSON）'))
    c.add_argument('--tags', default='', help=_tr('define 的点表（JSON 列表）；默认用驱动的 tag_templates'))
    c.add_argument('--json', action='store_true', help=_tr('结果按 JSON 输出'))
    sub.add_parser('drivers', help=_tr('列出内置 / 插件驱动'))
    a = ap.parse_args(argv)
    if a.cmd_name == 'conformance':
        if sys.platform == 'win32':
            asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
        return asyncio.run(conformance(a))
    if a.cmd_name == 'drivers':
        from . import registry
        for d in registry.catalog():
            print(f'{d["type"]:<14} {d["source"]:<10} {d["label"]}' + ('  (hidden)' if d.get('hidden') else ''))
        for p in registry.PROBLEMS:
            print(f'unavailable    {p["source"]}: {p["error"]}')
        return 0
    ap.print_help()
    return 2
