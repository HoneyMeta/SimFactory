"""边缘代理（6.0 WP14，vfactory/edge.py）。临时 VF_HOME、临时端口起真服务（子进程，VF_DEVIO_INPROC=0）+ 虚拟实训台 + 边缘代理子进程。

服务器禁用进程内驱动 → 直连实训台的连接起不来（说清原因）；边缘代理用 adapter 范围的令牌拨入 → 同名驱动 s7 由它提供，连接配置不用改；
经边缘代理读（实训台传感器变化读得到）、写（老师发许可、按启动 → 输送线转）、报文（--trace，S7 讲解）；
杀掉边缘代理 → 连接 offline、设备块退回替身、实训台心跳超时把输出断开；重启边缘代理 → 连接回来（epoch + 1），许可作废、不自动恢复写入；
服务器卡住（挂起进程 3 s）→ 边缘代理自己写安全值（实训台输送线命令变 0）、报 degraded。
    python tests/edge_agent.py
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HOME = tempfile.mkdtemp(prefix='vf_edge_')
os.environ['VF_HOME'] = HOME
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding='utf-8')

import i18n_pin  # noqa: E402,F401  (asserts Chinese texts: VF_LANG=zh-CN unless VF_TEST_LANG is set; see tests/i18n_pin.py)
from devrig import DevRig                                  # noqa: E402

R = []
PW = 'Edge#Test2026'
BOOT = f"import sys, runpy; sys.path.insert(0, {ROOT!r}); sys.argv = ['vfactory'] + sys.argv[1:]; runpy.run_module('vfactory', run_name='__main__', alter_sys=True)"
S = '/api/devio/sites/default/connections'


def ok(name, cond, info=''):
    R.append((name, bool(cond), info))
    print(('PASS ' if cond else 'FAIL ') + name + (f'  {str(info)[:500]}' if info and not cond else ''), flush=True)


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Api:
    def __init__(self, base):
        self.base = base

    def call(self, method, path, body=None, tok=''):
        h = {'Authorization': 'Bearer ' + tok} if tok else {}
        data = json.dumps(body).encode() if body is not None else None
        if data is not None:
            h['Content-Type'] = 'application/json'
        r = urllib.request.Request(self.base + path, method=method, data=data, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=60) as f:
                d = f.read()
                return f.status, (json.loads(d) if 'json' in f.headers.get('Content-Type', '') else d)
        except urllib.error.HTTPError as e:
            d = e.read()
            try:
                return e.code, json.loads(d)
            except ValueError:
                return e.code, d


def until(f, secs=10, step=0.2):
    t0 = time.time()
    while time.time() - t0 < secs:
        try:
            if f():
                return True
        except Exception:                                  # noqa: BLE001
            pass
        time.sleep(step)
    try:
        return bool(f())
    except Exception:                                      # noqa: BLE001
        return False


def users():
    from vfactory import store
    c = store.conn()
    for u, r in (('ed_admin', 'admin'), ('ed_eng', 'engineer')):
        if not c.execute('select 1 from users where username=?', (u,)).fetchone():
            c.execute('insert into users(username,name,role,pw,created,active) values(?,?,?,?,?,1)', (u, u, r, store.hash_pw(PW), store.now()))
    c.commit()


def scene_model(cur):
    from vfactory.control import scenes
    s = scenes.get_scene('s04_sort_color')
    m = scenes.scene_plant(s, with_reference=True)
    for b in m['blocks']:
        if b['id'] == 'CELL1':
            b['type'] = 'device'
            b['name'] = 'Sort bench'
            b['params'] = {'template': 'sort-s7', 'conn': 'bench1'}
    m['blocks'] = [b for b in m['blocks'] if b['id'] in ('CELL1', 'PLC1')]
    m['links'] = [l for l in m['links'] if l['kind'] == 'signal']
    cur.update({k: v for k, v in m.items() if k != 'plant'})
    cur['plant'] = {**cur.get('plant', {}), **{k: v for k, v in (m.get('plant') or {}).items() if not k.endswith('_port')}}
    return cur


class EdgeProc:
    def __init__(self, url, token, eid='edge-lab1', extra=()):
        env = dict(os.environ, PYTHONIOENCODING='utf-8', VF_DEVIO_ALLOW='127.0.0.0/8', VF_HOME=os.path.join(HOME, 'edge-home'))
        self.err = open(os.path.join(HOME, f'{eid}.log'), 'a', encoding='utf-8')
        self.p = subprocess.Popen([sys.executable, '-m', 'vfactory', 'edge', '--server', url, '--token', token, '--id', eid, *extra],
                                  cwd=ROOT, stdout=subprocess.PIPE, stderr=self.err, text=True, encoding='utf-8', env=env)
        line = self.p.stdout.readline()
        self.info = json.loads(line) if line.strip().startswith('{') else {}

    def kill(self):
        self.p.kill()
        self.p.wait(10)

    def stop(self):
        if self.p.poll() is None:
            self.p.terminate()
            try:
                self.p.wait(10)
            except subprocess.TimeoutExpired:
                self.p.kill()


def main():
    users()
    port = free_port()
    env = dict(os.environ, VF_HOME=HOME, PYTHONIOENCODING='utf-8', VF_DEVIO_INPROC='0', VF_DEVIO_ALLOW='10.255.255.0/24')
    log = open(os.path.join(HOME, 'server.log'), 'a', encoding='utf-8')
    srv = subprocess.Popen([sys.executable, '-c', BOOT, 'serve', '--http', str(port), '--opcua', str(free_port()), '--modbus', str(free_port()),
                            '--mqtt', str(free_port())], env=env, stdout=log, stderr=subprocess.STDOUT, cwd=ROOT)
    bench = DevRig('sort-s7')
    A = Api(f'http://127.0.0.1:{port}')
    edges = []
    try:
        run(A, bench, srv, port, edges)
    finally:
        for e in edges:
            e.stop()
        srv.terminate()
        try:
            srv.wait(20)
        except subprocess.TimeoutExpired:
            srv.kill()
        bench.stop()
    bad = [r for r in R if not r[1]]
    print(f'\n{len(R) - len(bad)}/{len(R)} passed')
    sys.exit(1 if bad else 0)


def run(A, bench, srv, port, edges):
    ok('服务起来了（VF_DEVIO_INPROC=0）', until(lambda: A.call('GET', '/api/health')[0] == 200, 120))
    ADM = (A.call('POST', '/api/login', {'username': 'ed_admin', 'password': PW})[1] or {}).get('token', '')
    ENG = (A.call('POST', '/api/login', {'username': 'ed_eng', 'password': PW})[1] or {}).get('token', '')
    ok('登录', ADM and ENG)
    c, j = A.call('GET', '/api/devio/drivers', tok=ENG)
    s7 = next((d for d in j.get('drivers', []) if d['type'] == 's7'), {})
    ok('禁用进程内驱动：s7 显示不可用并说明原因', s7 and s7['available'] is False and 'VF_DEVIO_INPROC' in s7.get('note', ''), s7)
    cfg = {'template': 'sort-s7', 'channel': 'main', 'access': 'rw', 'config': {'host': '127.0.0.1', 'port': bench.ports['main'], 'poll_ms': 20}}
    c, j = A.call('PUT', S + '/bench1', cfg, tok=ENG)
    ok('建连接（配置和直连时一模一样）', c == 200, (c, j))
    ok('没有边缘代理：连接起不来，原因说清楚',
       until(lambda: 'VF_DEVIO_INPROC' in json.dumps(A.call('GET', S + '/bench1', tok=ENG)[1], ensure_ascii=False), 8),
       {k: v for k, v in A.call('GET', S + '/bench1', tok=ENG)[1].items() if k in ('state', 'error', 'last_error', 'log')})

    c, j = A.call('POST', '/api/tokens', {'name': 'edge lab1', 'scope': 'adapter'}, tok=ADM)
    tok = (j or {}).get('token') or ''
    ok('建 adapter 范围的令牌', c == 200 and tok, (c, j))
    url = f'http://127.0.0.1:{port}'
    e1 = EdgeProc(url, tok, extra=('--trace',))
    edges.append(e1)
    ok('边缘代理启动（打印编号、服务器地址、本机驱动）', e1.info.get('edge') == 'edge-lab1' and e1.info.get('server', '').endswith('/api/adapter/v1')
       and 's7' in e1.info.get('drivers', []), e1.info)

    def sess():
        return next((s for s in A.call('GET', '/api/devio/adapters', tok=ENG)[1].get('sessions', []) if s.get('id') == 'edge-lab1'), {})
    ok('边缘代理拨入：会话在线，同名驱动 s7 被接受', until(lambda: sess().get('alive') and 's7' in sess().get('drivers', []) and not sess().get('rejected'), 15), sess())
    c, j = A.call('GET', '/api/devio/drivers', tok=ENG)
    s7 = next((d for d in j.get('drivers', []) if d['type'] == 's7'), {})
    ok('驱动清单：s7 来自边缘代理、可用', s7.get('source') == 'adapter:edge-lab1' and s7.get('available') is True, s7)

    def conn():
        return A.call('GET', S + '/bench1', tok=ENG)[1]
    ok('连接经边缘代理上线', until(lambda: conn().get('state') == 'online', 25), {k: conn().get(k) for k in ('state', 'last_error')})
    ok('连接上看得到是哪个适配器', (conn().get('adapter') or {}).get('id') == 'edge-lab1' or 'edge-lab1' in json.dumps(conn(), ensure_ascii=False), conn().get('adapter'))

    def val(n):
        return (conn().get('values') or {}).get(n) or {}
    ok('读：实训台的点读得到（质量 good）', until(lambda: val('ESTOP').get('q') == 'good' and val('ESTOP').get('v') is True, 8), val('ESTOP'))
    bench.post('/sensor', {'name': 'S1', 'value': True})
    ok('读：实训台传感器变化经边缘代理传上来', until(lambda: val('S1').get('v') is True, 5), val('S1'))
    bench.post('/sensor', {'name': 'S1', 'value': None})
    ok('松开后回到 0', until(lambda: val('S1').get('v') is False, 5), val('S1'))

    # 写：工厂 + 设备块 + 参考程序，发许可，按启动
    c, j = A.call('GET', '/api/plants', tok=ADM)
    tl = (j or {}).get('templates') or []
    c, j = A.call('POST', '/api/plants', {'name': 'edge', 'template': list(tl)[0] if tl else None, 'id': 'edge-p'}, tok=ADM)
    pid = (j or {}).get('id') or 'edge-p'
    cur = A.call('GET', f'/api/p/{pid}/model', tok=ADM)[1]['model']
    c, j = A.call('POST', f'/api/p/{pid}/model/apply', {'model': scene_model(cur), 'rebuild': True}, tok=ADM)
    ok('工厂套上实训台模型', c == 200, (c, j))
    P = f'/api/p/{pid}/devio'

    def mode():
        return next((b['mode'] for b in A.call('GET', P + '/status', tok=ENG)[1].get('blocks', []) if b['id'] == 'CELL1'), None)
    ok('设备块走实体', until(lambda: mode() == 'real', 20), mode())
    c, j = A.call('POST', P + '/permit', {'conn': 'bench1', 'minutes': 10}, tok=ENG)
    ok('发写许可', c == 200, (c, j))

    def bv(n, k='v'):
        return bench.state()['tags'][n][k]
    bench.post('/panel', {'name': 'START', 'action': 'press'})
    ok('写：按启动 → 程序经边缘代理让实训台输送线转', until(lambda: bv('C1_FWD') is True, 8), bench.state()['tags']['C1_FWD'])
    ok('实训台的心跳由边缘代理送到（直通程序在放行）', until(lambda: bv('C1_FWD', 'effective') is True, 5), bench.state()['tags']['C1_FWD'])

    A.call('POST', S + '/bench1/trace', {'minutes': 1, 'clear': True}, tok=ENG)
    time.sleep(0.8)
    c, j = A.call('GET', S + '/bench1/trace?limit=50', tok=ENG)
    ok('报文（--trace）：边缘这一侧的 S7 报文送到了服务器的报文查看器', c == 200 and j.get('items') and any('S7' in (i.get('explain') or '') for i in j['items']),
       (c, str(j)[:300]))

    # 杀掉边缘代理
    e1.kill()
    ok('杀掉边缘代理 → 连接 offline', until(lambda: conn().get('state') == 'offline', 10), conn().get('state'))
    ok('设备块退回虚拟替身', until(lambda: mode() == 'twin', 10), mode())
    ok('实训台收不到心跳 → 直通程序断开输出（安全态）', until(lambda: bv('C1_FWD', 'effective') is False, 5), bench.state()['tags']['C1_FWD'])
    ep0 = conn().get('epoch') or 0

    e2 = EdgeProc(url, tok)
    edges.append(e2)
    ok('重启边缘代理 → 连接回来', until(lambda: conn().get('state') == 'online', 25), conn().get('state'))
    ok('重连后 epoch + 1', (conn().get('epoch') or 0) > ep0, (ep0, conn().get('epoch')))
    ok('设备块切回实体', until(lambda: mode() == 'real', 10), mode())
    time.sleep(1.0)
    perms = (A.call('GET', P + '/status', tok=ENG)[1].get('gate') or {}).get('permits') or {}
    ok('重连后许可作废、不自动恢复写入（输送线命令保持 0）', 'bench1' not in perms and bv('C1_FWD') is False, (perms, bench.state()['tags']['C1_FWD']))

    # 服务器卡住 → 边缘代理自己写安全值
    c, j = A.call('POST', P + '/permit', {'conn': 'bench1', 'minutes': 10}, tok=ENG)
    bench.post('/panel', {'name': 'START', 'action': 'press'})
    ok('重新发许可、按启动 → 输送线又转', c == 200 and until(lambda: bv('C1_FWD') is True, 8), (c, bench.state()['tags']['C1_FWD']))
    try:
        import psutil
    except ImportError:
        psutil = None
    if psutil is None:
        print('SKIP 服务器卡住（没有 psutil）')
        return
    ps = psutil.Process(srv.pid)
    kids = ps.children(recursive=True)
    for p in [ps] + kids:
        p.suspend()
    t0 = time.time()
    try:
        ok('服务器卡住超过 watchdog → 边缘代理自己把安全值写下去', until(lambda: bv('C1_FWD') is False, 6), bench.state()['tags']['C1_FWD'])
    finally:
        for p in [ps] + kids:
            p.resume()
    print(f'   服务器挂起 {time.time() - t0:.1f} s')
    ok('服务器恢复后连接回来', until(lambda: conn().get('state') in ('online', 'degraded'), 20), conn().get('state'))
    log = '\n'.join(x['msg'] for x in conn().get('log', []))
    ok('连接日志里有边缘代理报的安全值 / degraded', 'safe state' in log or 'degraded' in log, log[-600:])


if __name__ == '__main__':
    main()
