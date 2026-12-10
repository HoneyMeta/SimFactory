"""测试助手：设备接入测试用的"协议设备替身"（开源版测试用，不是虚拟实训台）。

按设备模板（templates/devices/*.yaml）的通道开出真实协议端口（vfactory/devio/faces：S7、Modbus TCP/RTU、OPC UA 等），
点位就是一块内存：读点（r）由测试经控制口设置，写点（w）是主程序写来的命令。没有物理模型、没有面板、没有变频器——
这些是实训版的虚拟实训台（python -m vfactory bench）的事。这里只模拟一台 PLC 里跑的"直通程序"：
    实际输出 = 命令 AND 心跳正常 AND 没有急停（risk: motion 的点）
心跳是模板 watchdog.tag，超过 timeout_ms 没翻转 → 全部输出 = 安全值（第一次翻转之前也算超时）。

    from devrig import DevRig, until
    r = DevRig('sort-s7')                # r.ports['main'] = S7 端口；r.post('/sensor', {...})；r.state()
    python tests/devrig.py --profile sort-s7 --port-base 23000          # 单独起一个，打印 ready 行

控制口（HTTP，JSON）：
  GET  /state                    {tags: {点名: {v, effective, dir}}, passthrough: {alive, estop, trips}, model: {outputs}, faces: [...]}
  POST /sensor {name, value}     设读点（value = null 取消）
  POST /panel  {name}            按一下按钮（读点置 1，0.3 s 后回 0；常闭按钮反过来）
  POST /estop  {on}              急停（模板里 role: estop_nc 的点变 0，运动输出断开）
  POST /fault  {kind: disconnect | drop | reject | delay, on, ms}
  POST /stop
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = [int(os.environ.get('VF_TEST_BENCH_PORT', '23000'))]
DT = 0.02
PULSE_S = 0.3


async def until(cond, timeout=4.0, step=0.03):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if cond():
                return True
        except Exception:                                    # noqa: BLE001
            pass
        await asyncio.sleep(step)
    try:
        return bool(cond())
    except Exception:                                        # noqa: BLE001
        return False


# ---------------------------------------------------------------- 子进程助手（和测试在不同进程，端口是真的）
class DevRig:
    def __init__(self, profile, extra=()):
        PORT[0] += 20
        self.base = PORT[0]
        self.p = subprocess.Popen([sys.executable, os.path.abspath(__file__), '--profile', profile, '--port-base', str(self.base), *extra],
                                  cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8',
                                  env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError('rig did not start: ' + self.p.stderr.read()[-2000:])
        self.info = json.loads(line)
        self.ports = {f['channel']: f['port'] for f in self.info['faces']}

    def url(self, p):
        return f'http://127.0.0.1:{self.info["control"]}{p}'

    def state(self):
        with urllib.request.urlopen(self.url('/state'), timeout=3) as r:
            return json.load(r)

    def post(self, p, body=None):
        req = urllib.request.Request(self.url(p), data=json.dumps(body or {}).encode(), method='POST', headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=3) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            return json.load(e)

    async def astate(self):
        return await asyncio.to_thread(self.state)

    async def apost(self, p, body=None):
        return await asyncio.to_thread(self.post, p, body)

    def stop(self):
        try:
            self.post('/stop')
        except Exception:                                    # noqa: BLE001
            pass
        try:
            self.p.wait(5)
        except subprocess.TimeoutExpired:
            self.p.kill()


# ---------------------------------------------------------------- 替身本体（子进程里跑）
class Rig:
    def __init__(self, profile, host='127.0.0.1', port_base=23000):
        sys.path.insert(0, ROOT)
        from vfactory.devio import model as M
        self.M = M
        t = M.templates(reload=True).get(profile)
        if t is None or t.get('error'):
            raise SystemExit(f'device template {profile}: {(t or {}).get("error") or "not found"}')
        self.tpl, self.host, self.port_base = t, host, int(port_base)
        self.tags = dict(t['tags'])
        wd = t.get('watchdog') or {}
        self.hb, self.timeout = wd.get('tag') or '', float(wd.get('timeout_ms') or 1000) / 1000
        self.reads = [x for x in self.tags.values() if x.readable and not x.writable]
        self.cmds = [x for x in self.tags.values() if x.writable and x.name != self.hb]
        self.faces: dict = {}                       # 通道 → 面孔
        self.last: dict = {}                        # 点名 → 面孔上最后的原始值
        self.values: dict = {}
        self.effective: dict = {}
        self.forced: dict = {}
        self.pulses: dict = {}                      # 点名 → 回弹时间
        self.estop = False
        self.last_hb, self.last_change, self.blocked, self.trips = None, None, False, 0
        self.stopping = False
        self.base = {x.name: self._normal(x) for x in self.reads}     # 读点的常态：常闭的点（急停、停止按钮）= 1
        self.values.update(self.base)

    @staticmethod
    def _nc(t):
        return getattr(t, 'role', '') == 'estop_nc' or '常闭' in str(t.label or '')

    def _normal(self, t):
        if t.dtype == 'BOOL':
            return bool(self._nc(t))
        return 0

    def _make_face(self, ch, port):
        from vfactory.devio import faces
        tags = [t for t in self.tags.values() if t.channel == ch['id']]
        d = ch.get('defaults') or {}
        proto = ch['driver']
        kw = {'host': self.host, 'port': port}
        if proto == 's7':
            from vfactory.devio.faces.s7 import S7Face, S7Memory
            from vfactory.plc.drivers.s7 import parse_addr
            dbs = sorted({parse_addr(t.address)[1] for t in tags if parse_addr(t.address)[0] == 0x84})
            return S7Face(S7Memory(dbs=dbs), rack=int(d.get('rack') or 0), slot=int(d.get('slot') if d.get('slot') is not None else 1), **kw)
        if proto in ('modbus_tcp', 'modbus_rtu'):
            from vfactory.devio.builtin.modbus_tcp import split_unit
            units = sorted({split_unit(t.address)[1] or int(d.get('unit') or 1) for t in tags}) or [1]
            return faces.make(proto, units=units, word_swap=bool(d.get('word_swap')), **kw)
        if proto == 'opcua':
            from vfactory.devio.faces.opcua import sid
            return faces.make(proto, points={sid(t.address): t.dtype for t in tags}, name=f'SimFactory test rig {self.tpl["id"]}', **kw)
        return faces.make(proto, **kw)

    async def start(self):
        offs = {}
        for sp in (self.tpl.get('bench') or {}).get('faces') or []:      # 端口偏移和实训台一致（同一份模板）
            if not sp.get('proto') and not sp.get('mirror'):
                offs.setdefault(sp.get('channel') or 'main', int(sp.get('offset') or 0))
        for i, ch in enumerate(self.tpl['channels']):
            f = self._make_face(ch, self.port_base + (offs.get(ch['id']) or i + 1))
            await f.start()
            self.faces[ch['id']] = f
        init = (self.tpl.get('bench') or {}).get('init') or {}
        for k, v in init.items():
            if k in self.tags:
                self.values[k] = v
                if k in self.base:
                    self.base[k] = v
                self._put(self.tags[k], v)

    async def stop(self):
        for f in self.faces.values():
            try:
                await f.stop()
            except Exception:                                # noqa: BLE001
                pass

    def _put(self, t, v):
        f = self.faces.get(t.channel)
        if f is None or v is None:
            return
        raw = self.M.to_raw(t, v)
        try:
            f.set(t.address, t.dtype, raw)
        except Exception:                                    # noqa: BLE001
            return
        self.last[t.name] = raw

    def _take(self, t):
        f = self.faces.get(t.channel)
        try:
            raw = f.get(t.address, t.dtype) if f is not None else None
        except Exception:                                    # noqa: BLE001
            raw = None
        if raw is not None and raw != self.last.get(t.name):
            self.last[t.name] = raw
            self.values[t.name] = self.M.to_eng(t, raw)
        return self.values.get(t.name)

    def alive(self, now):
        if not self.hb:
            return True
        return self.last_change is not None and now - self.last_change < self.timeout

    def tick(self):
        now = time.time()
        if self.hb in self.tags:
            hb = self._take(self.tags[self.hb])
            if hb is not None and hb != self.last_hb:
                if self.last_hb is not None:
                    self.last_change = now
                self.last_hb = hb
        ok = self.alive(now)
        if not ok and not self.blocked:
            self.trips += 1
        self.blocked = not ok
        eff = {}
        for t in self.cmds:
            v = self._take(t)
            safe = t.safe if t.safe is not None else (False if t.dtype == 'BOOL' else 0)
            if v is None or not ok or (self.estop and t.risk == 'motion'):
                v = safe
            eff[t.name] = v
        self.effective = eff
        for n, until_t in list(self.pulses.items()):
            if now >= until_t:
                self.pulses.pop(n)
                self.forced.pop(n, None)
        for t in self.reads:
            v = self.forced.get(t.name, self.base.get(t.name))
            if getattr(t, 'role', '') == 'estop_nc' and t.name not in self.forced:
                v = not self.estop
            if v is not None:
                self.values[t.name] = v
                if self.last.get(t.name) != self.M.to_raw(t, v):
                    self._put(t, v)

    async def run(self):
        while not self.stopping:
            self.tick()
            await asyncio.sleep(DT)

    def state(self):
        now = time.time()
        return {'profile': self.tpl['id'], 'rig': True,
                'tags': {t.name: {'v': self.values.get(t.name), 'effective': self.effective.get(t.name),
                                  'dir': 'in' if t.readable and not t.writable else 'out', 'forced': t.name in self.forced} for t in self.tags.values()},
                'passthrough': {'watchdog': bool(self.hb), 'alive': self.alive(now), 'estop': self.estop, 'trips': self.trips},
                'model': {'outputs': dict(self.effective)},
                'faces': [{'channel': c, 'port': f.port, 'mirror': False, 'clients': f.clients, 'writes': f.writes, 'reads': f.reads, 'fault': dict(f.fault)}
                          for c, f in self.faces.items()]}

    async def act(self, path, d):
        if path == '/sensor':
            t = self.tags.get(str(d.get('name') or ''))
            if t is None or not t.readable:
                return f'no sensor {d.get("name")}'
            if d.get('value') is None:
                self.forced.pop(t.name, None)
            else:
                self.forced[t.name] = bool(d['value']) if t.dtype == 'BOOL' else d['value']
        elif path == '/panel':
            t = self.tags.get(str(d.get('name') or ''))
            if t is None or t.dtype != 'BOOL' or not t.readable:
                return f'no button {d.get("name")}'
            self.forced[t.name] = not self._nc(t)
            self.pulses[t.name] = time.time() + PULSE_S
        elif path == '/estop':
            self.estop = d.get('on', True) is not False
        elif path == '/fault':
            kind, on = str(d.get('kind') or ''), d.get('on', True) is not False
            for c, f in self.faces.items():
                if d.get('channel') and c != d.get('channel'):
                    continue
                if kind == 'disconnect':
                    f.kick()
                elif kind in ('drop', 'reject'):
                    f.fault[kind] = on
                elif kind == 'delay':
                    f.fault['delay_ms'] = float(d.get('ms') or 0) if on else 0
                else:
                    return f'unknown fault {kind}'
        elif path == '/stop':
            self.stopping = True
        else:
            return None
        return ''


async def _serve(rig, host):
    async def client(reader, writer):
        try:
            line = await reader.readline()
            method, target, _ = line.decode('latin-1').split(' ', 2)
            headers = {}
            while True:
                h = await reader.readline()
                if h in (b'\r\n', b'\n', b''):
                    break
                k, _, v = h.decode('latin-1').partition(':')
                headers[k.strip().lower()] = v.strip()
            n = int(headers.get('content-length') or 0)
            body = await reader.readexactly(n) if n else b''
            path = target.split('?', 1)[0]
            if method == 'GET' and path == '/state':
                status, out = 200, rig.state()
            else:
                err = await rig.act(path, json.loads(body or b'{}') or {}) if method == 'POST' else None
                status, out = (404, {'error': 'not found'}) if err is None else ((400, {'ok': False, 'error': err}) if err else (200, {'ok': True}))
            b = json.dumps(out, ensure_ascii=False, default=str).encode()
            writer.write(f'HTTP/1.1 {status} X\r\nContent-Type: application/json\r\nContent-Length: {len(b)}\r\nConnection: close\r\n\r\n'.encode() + b)
            await writer.drain()
        except (ValueError, ConnectionError, asyncio.IncompleteReadError, OSError):
            pass
        finally:
            writer.close()
    return await asyncio.start_server(client, host, rig.port_base)


async def _main(a):
    rig = Rig(a.profile, a.host, a.port_base)
    await rig.start()
    srv = await _serve(rig, a.host)
    print(json.dumps({'rig': 'ready', 'profile': a.profile, 'control': rig.port_base,
                      'faces': [{'channel': c, 'port': f.port, 'mirror': False} for c, f in rig.faces.items()]}), flush=True)
    try:
        await rig.run()
    finally:
        srv.close()
        await rig.stop()


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description='SimFactory device test rig (protocol faces + tag memory, no physics)')
    ap.add_argument('--profile', required=True)
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port-base', type=int, default=23000)
    try:
        asyncio.run(_main(ap.parse_args()))
    except KeyboardInterrupt:
        pass
