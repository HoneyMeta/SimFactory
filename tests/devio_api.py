"""设备接入接口（6.0 WP12，vfactory/devio/api.py）。临时 VF_HOME、临时端口起一个真服务（子进程），不连线上服务。

server  学生建连接 403、老师能建；密码字段读回是打码的，打码回传 = 不改（库里解密后还是原值）；试连对实训台返回逐点结果；
        Excel 点表导出再导入不变；驱动清单 / 设备模板；工厂级：建工厂套上实训台模型 → 状态里设备块在实体模式；
        学生发写许可 403、老师能发；学生能按一键停写（任何工厂）；审计里有许可和停写；报文开关、JSON / pcap 导出；
        stdio 适配器只有 admin 能登记，登记后拉起、拨入、能删
feature 授权功能 devio 关 → 除一键停写外 403（进程内，替换 seats.feature）
    python tests/devio_api.py [--only server,feature]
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

HOME = tempfile.mkdtemp(prefix='vf_devio_api_')
os.environ['VF_HOME'] = HOME
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding='utf-8')

import i18n_pin  # noqa: E402,F401  (asserts Chinese texts: VF_LANG=zh-CN unless VF_TEST_LANG is set; see tests/i18n_pin.py)
from devrig import DevRig                                  # noqa: E402

R = []
ONLY = next((a.split('=', 1)[1] if '=' in a else sys.argv[sys.argv.index(a) + 1] for a in sys.argv if a.startswith('--only')), '')
ONLY = set(x for x in ONLY.split(',') if x)
PW = 'Devio#Test2026'
BOOT = f"import sys, runpy; sys.path.insert(0, {ROOT!r}); sys.argv = ['vfactory'] + sys.argv[1:]; runpy.run_module('vfactory', run_name='__main__', alter_sys=True)"
FEEDER = os.path.join(ROOT, 'sdk', 'adapter', 'examples', 'sim-bench', 'sim_feeder_adapter.py')


def ok(name, cond, info=''):
    R.append((name, bool(cond), info))
    print(('PASS ' if cond else 'FAIL ') + name + (f'  {str(info)[:400]}' if info and not cond else ''), flush=True)


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Api:
    def __init__(self, base):
        self.base = base

    def call(self, method, path, body=None, tok='', raw=None, ctype=None):
        h = {'Authorization': 'Bearer ' + tok} if tok else {}
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        if data is not None:
            h['Content-Type'] = ctype or ('application/octet-stream' if raw is not None else 'application/json')
        r = urllib.request.Request(self.base + path, method=method, data=data, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=60) as f:
                d = f.read()
                ct = f.headers.get('Content-Type', '')
                return f.status, (json.loads(d) if 'json' in ct else d), dict(f.headers)
        except urllib.error.HTTPError as e:
            d = e.read()
            try:
                return e.code, json.loads(d), dict(e.headers)
            except ValueError:
                return e.code, d, dict(e.headers)


def users():
    from vfactory import store
    c = store.conn()
    for u, r in (('dv_admin', 'admin'), ('dv_eng', 'engineer'), ('dv_tch', 'teacher'), ('dv_stu', 'student')):
        if not c.execute('select 1 from users where username=?', (u,)).fetchone():
            c.execute('insert into users(username,name,role,pw,created,active) values(?,?,?,?,?,1)', (u, u, r, store.hash_pw(PW), store.now()))
    c.commit()


def wait_up(api, secs=120):
    t0 = time.time()
    while time.time() - t0 < secs:
        try:
            if api.call('GET', '/api/health')[0] == 200:
                return True
        except Exception:                                  # noqa: BLE001
            pass
        time.sleep(0.5)
    return False


def until(f, secs=10, step=0.3):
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


def scene_model():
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
    return m


# ============================================================ 1. 真服务
def case_server():
    users()
    port = free_port()
    env = dict(os.environ, VF_HOME=HOME, PYTHONIOENCODING='utf-8', VF_DEVIO_ALLOW='127.0.0.0/8')
    log = open(os.path.join(HOME, 'server.log'), 'a', encoding='utf-8')
    srv = subprocess.Popen([sys.executable, '-c', BOOT, 'serve', '--http', str(port), '--opcua', str(free_port()), '--modbus', str(free_port()),
                            '--mqtt', str(free_port())], env=env, stdout=log, stderr=subprocess.STDOUT, cwd=ROOT)
    bench = DevRig('sort-s7')
    A = Api(f'http://127.0.0.1:{port}')
    try:
        ok('服务起来了', wait_up(A), open(os.path.join(HOME, 'server.log'), encoding='utf-8', errors='replace').read()[-800:])
        tok = {}
        for u in ('dv_admin', 'dv_eng', 'dv_tch', 'dv_stu'):
            c, j, _ = A.call('POST', '/api/login', {'username': u, 'password': PW})
            tok[u] = (j or {}).get('token', '') if c == 200 else ''
        ok('四个角色都能登录', all(tok.values()), {k: bool(v) for k, v in tok.items()})
        ADM, ENG, TCH, STU = tok['dv_admin'], tok['dv_eng'], tok['dv_tch'], tok['dv_stu']
        S = '/api/devio/sites/default/connections'

        c, j, _ = A.call('GET', '/api/devio/drivers', tok=TCH)
        names = {d.get('type') or d.get('id') for d in (j or {}).get('drivers', [])} if c == 200 else set()
        ok('驱动清单（含 s7 / modbus_tcp / opcua / mqtt）', {'s7', 'modbus_tcp', 'opcua', 'mqtt'} <= names, (c, sorted(names)[:12]))
        c, j, _ = A.call('GET', '/api/devio/templates', tok=STU)
        ok('设备模板（学生也能看）', c == 200 and any(t['id'] == 'sort-s7' for t in j['templates']), (c, j))
        c, j, _ = A.call('GET', '/api/devio/drivers')
        ok('不登录 → 401', c == 401, c)

        bench_cfg = {'template': 'sort-s7', 'channel': 'main', 'access': 'rw', 'label': '分拣实训台',
                     'config': {'host': '127.0.0.1', 'port': bench.ports['main'], 'poll_ms': 20}}
        c, j, _ = A.call('PUT', S + '/bench1', bench_cfg, tok=STU)
        ok('学生建连接 → 403', c == 403, (c, j))
        c, j, _ = A.call('PUT', S + '/bench1', bench_cfg, tok=TCH)
        ok('老师建连接 → 200', c == 200 and j.get('id') == 'bench1', (c, j))
        ok('连接上线', until(lambda: A.call('GET', S + '/bench1', tok=TCH)[1].get('state') == 'online', 10), A.call('GET', S + '/bench1', tok=TCH)[1].get('state'))
        c, j, _ = A.call('PUT', S + '/bad%20host', bench_cfg, tok=TCH)
        ok('编号不合法 → 400', c in (400, 404, 422), (c, j))
        c, j, _ = A.call('PUT', S + '/far', {**bench_cfg, 'config': {'host': '8.8.8.8', 'port': 102}}, tok=TCH)
        ok('不在允许网段的地址 → 403', c == 403, (c, j))

        # 密码打码
        mq = {'driver': 'mqtt', 'access': 'ro', 'enabled': False, 'config': {'host': '127.0.0.1', 'port': 1, 'username': 'u1', 'password': 'S3cret!pw'},
              'tags': [{'name': 'T', 'address': 'a/b', 'dtype': 'REAL'}]}
        c, j, _ = A.call('PUT', S + '/mq1', mq, tok=ENG)
        ok('工程师建 MQTT 连接', c == 200, (c, j))
        c, j, _ = A.call('GET', S + '/mq1', tok=STU)
        from vfactory.devio import hub
        ok('密码字段读回是打码的', c == 200 and j['config'].get('password') == hub.MASK and j['config'].get('username') == 'u1', (c, j.get('config')))
        c, j, _ = A.call('GET', S, tok=STU)
        ok('连接列表里也打码、不含明文', c == 200 and 'S3cret!pw' not in json.dumps(j), c)
        c, j, _ = A.call('PUT', S + '/mq1', {**mq, 'config': {**mq['config'], 'password': hub.MASK, 'username': 'u2'}}, tok=ENG)
        from vfactory import store
        row = store.q('select v from settings where k=?', ('devio:default',), one=True)
        stored = next((x for x in json.loads(row['v'] if isinstance(row, dict) else row[0])['connections'] if x['id'] == 'mq1'), {})
        ok('打码回传 = 不改密码；库里是密文、解开还是原值', c == 200 and 'S3cret!pw' not in json.dumps(stored)
           and hub.unseal(stored['config']).get('password') == 'S3cret!pw' and hub.unseal(stored['config']).get('username') == 'u2', stored.get('config'))

        # 试连
        c, j, _ = A.call('POST', S + '/bench1/test', tok=TCH)
        vals = (j or {}).get('values') or {}
        ok('试连实训台：逐点结果（S1、V1_CODE、START 都有值和质量）', c == 200 and j.get('ok') and all(n in vals and vals[n]['q'] == 'good' for n in ('S1', 'V1_CODE', 'START')),
           (c, j))
        c, j, _ = A.call('POST', '/api/devio/test', {'driver': 's7', 'config': {'host': '127.0.0.1', 'port': free_port(), 'timeout_ms': 500},
                                                      'tags': [{'name': 'X', 'address': 'DB1.DBX0.0', 'dtype': 'BOOL'}]}, tok=TCH)
        ok('试连一个没人听的端口 → ok=false 带原因', c == 200 and j.get('ok') is False and j.get('error'), (c, j))
        c, j, _ = A.call('POST', S + '/bench1/test', tok=STU)
        ok('学生试连 → 403', c == 403, c)

        # Excel 点表
        c, x, h = A.call('GET', S + '/bench1/points.xlsx', tok=TCH)
        ok('导出点表 Excel', c == 200 and isinstance(x, bytes) and x[:2] == b'PK', (c, h.get('Content-Type')))
        c, j, _ = A.call('POST', '/api/devio/points/import', raw=x, tok=TCH)
        cur = A.call('GET', S + '/bench1', tok=TCH)[1]['tags']
        ok('Excel 导出再导入，点表不变', c == 200 and not j.get('errors') and j.get('tags') == cur, (c, j.get('errors'), [t for t in j.get('tags', []) if t not in cur][:2]))
        mq_tags = A.call('GET', S + '/mq1', tok=TCH)[1]['tags']
        c, x2, _ = A.call('POST', '/api/devio/points/template.xlsx', {'tags': [{'name': 'AI1', 'address': 'IW64', 'dtype': 'INT', 'label': '模拟量',
                                                                                 'scale': {'raw': [0, 27648], 'eng': [0, 10], 'clamp': True},
                                                                                 'limits': {'min': 0, 'max': 10}, 'unit': 'bar'},
                                                                                {'name': 'Q1', 'address': 'Q0.0', 'dtype': 'BOOL', 'access': 'rw', 'risk': 'motion',
                                                                                 'safe': False, 'my_field': 3}]}, tok=TCH)
        c, j, _ = A.call('POST', '/api/devio/points/import', raw=x2, tok=TCH)
        t = {d['name']: d for d in j.get('tags', [])}
        ok('Excel：缩放、限值、单位、风险、安全值、驱动自己的字段都能往返', c == 200 and t.get('AI1', {}).get('scale') == {'raw': [0, 27648], 'eng': [0, 10], 'clamp': True}
           and t['AI1'].get('limits') == {'min': 0, 'max': 10} and t['AI1'].get('unit') == 'bar' and t.get('Q1', {}).get('risk') == 'motion'
           and t['Q1'].get('my_field') == 3, j)
        ok('MQTT 连接点表读得回', mq_tags and mq_tags[0]['name'] == 'T', mq_tags)
        c, j, _ = A.call('POST', '/api/devio/points/import', raw=b'not an excel', tok=TCH)
        ok('不是 Excel → 400', c == 400, c)
        c, j, _ = A.call('GET', '/api/devio/sites/other/connections', tok=TCH)
        ok('没有的现场 → 404', c == 404, c)

        # 工厂
        c, j, _ = A.call('GET', '/api/plants', tok=ADM)
        tl = (j or {}).get('templates') or []
        tpl = (list(tl)[0] if tl else None) if c == 200 else None
        c, j, _ = A.call('POST', '/api/plants', {'name': 'devio-api', 'template': tpl, 'id': 'devio-api'}, tok=ADM)
        pid = (j or {}).get('id') or 'devio-api'
        ok('建工厂', c == 200, (c, j))
        cur = A.call('GET', f'/api/p/{pid}/model', tok=ADM)[1]['model']
        sm = scene_model()
        cur.update({k: v for k, v in sm.items() if k != 'plant'})
        cur['plant'] = {**cur.get('plant', {}), **{k: v for k, v in (sm.get('plant') or {}).items() if not k.endswith('_port')}}
        c, j, _ = A.call('POST', f'/api/p/{pid}/model/apply', {'model': cur, 'rebuild': True}, tok=ADM)
        ok('套上实训台模型（device 块 + PLC）', c == 200, (c, j))
        P = f'/api/p/{pid}/devio'
        ok('工厂状态：设备块在实体模式、连接被本厂占用', until(lambda: any(b['id'] == 'CELL1' and b['mode'] == 'real' for b in A.call('GET', P + '/status', tok=TCH)[1].get('blocks', [])), 20),
           A.call('GET', P + '/status', tok=TCH)[1])
        c, j, _ = A.call('POST', P + '/permit', {'conn': 'bench1', 'minutes': 5}, tok=STU)
        ok('学生发写许可 → 403', c == 403, (c, j))
        c, j, _ = A.call('POST', P + '/permit', {'conn': 'bench1', 'minutes': 5}, tok=TCH)
        ok('老师发写许可 → 200', c == 200 and j.get('permit', {}).get('conn') == 'bench1', (c, j))
        c, j, _ = A.call('GET', P + '/status', tok=TCH)
        ok('状态里有这条许可', 'bench1' in (j.get('gate') or {}).get('permits', {}), j.get('gate'))
        c, j, _ = A.call('POST', P + '/permit', {'conn': 'nope', 'minutes': 5}, tok=TCH)
        ok('给没用到的连接发许可 → 404', c == 404, c)
        c, j, _ = A.call('POST', P + '/stop', {'reason': '测试一键停写'}, tok=STU)
        ok('学生按一键停写 → 200（任何登录用户、任何工厂）', c == 200 and 'bench1' in j.get('stopped', []), (c, j))
        c, j, _ = A.call('GET', P + '/status', tok=TCH)
        ok('停写后许可没了', 'bench1' not in (j.get('gate') or {}).get('permits', {}) and 'bench1' in (j.get('gate') or {}).get('stopped', {}), j.get('gate'))
        c, j, _ = A.call('GET', P + '/audit', tok=TCH)
        ev = [x.get('event') for x in (j or {}).get('items', [])]
        ok('审计里有许可和一键停写（按工厂过滤）', c == 200 and 'permit' in ev and 'stop_all' in ev and all(x.get('pid') == pid for x in j['items']), ev[:10])
        c, j, _ = A.call('POST', P + '/stop', tok='')
        ok('不登录按停写 → 401', c == 401, c)

        # 报文
        c, j, _ = A.call('POST', P + '/trace', {'conn': 'bench1', 'minutes': 1}, tok=STU)
        ok('学生开报文 → 403', c == 403, c)
        c, j, _ = A.call('POST', P + '/trace', {'conn': 'bench1', 'minutes': 1}, tok=TCH)
        ok('老师开报文', c == 200 and j.get('on'), (c, j))
        time.sleep(0.6)
        c, j, _ = A.call('GET', P + '/trace?conn=bench1&limit=50', tok=STU)
        ok('学生看别人工厂的报文 → 403（只能看自己的实训沙盒）', c == 403, c)
        c, j, _ = A.call('GET', P + '/trace?conn=bench1&limit=50', tok=TCH)
        ok('报文 JSON：十六进制 + S7 讲解', c == 200 and j['items'] and j['items'][-1]['hex'] and any('S7' in i['explain'] for i in j['items']), (c, str(j)[:300]))
        c, x, h = A.call('GET', P + '/trace?conn=bench1&format=pcap', tok=TCH)
        ok('报文导出 pcap', c == 200 and isinstance(x, bytes) and x[:4] == b'\xd4\xc3\xb2\xa1' and len(x) > 100, (c, h.get('Content-Type'), len(x or b'')))
        c, x, h = A.call('GET', S + '/bench1/trace?format=csv', tok=TCH)
        ok('现场级报文导出 CSV', c == 200 and isinstance(x, bytes) and 'explain' in x.decode('utf-8-sig').splitlines()[0], (c, x[:80] if isinstance(x, bytes) else x))
        c, j, _ = A.call('GET', P + '/faults', tok=TCH)
        ok('故障注入规则接口（支持的模式）', c == 200 and 'stuck' in j.get('supported', []), (c, j))

        # stdio 适配器
        acfg = {'cmd': f'"{sys.executable}" "{FEEDER}"', 'enabled': True, 'env': {'PYTHONIOENCODING': 'utf-8'}}
        c, j, _ = A.call('PUT', '/api/devio/adapters/feeder', acfg, tok=TCH)
        ok('老师登记 stdio 适配器 → 403（会在服务器上运行命令，只有 admin）', c == 403, c)
        c, j, _ = A.call('PUT', '/api/devio/adapters/feeder', acfg, tok=ADM)
        ok('admin 登记 stdio 适配器', c == 200, (c, j))
        ok('适配器拉起并拨入（会话里有 sim_feeder 驱动）',
           until(lambda: any(s.get('alive') and 'sim_feeder' in (s.get('drivers') or []) for s in A.call('GET', '/api/devio/adapters', tok=TCH)[1].get('sessions', [])), 20),
           A.call('GET', '/api/devio/adapters', tok=TCH)[1])
        c, j, _ = A.call('GET', '/api/devio/drivers', tok=TCH)
        ok('驱动清单里出现适配器的驱动', any((d.get('type') or d.get('id')) == 'sim_feeder' for d in j.get('drivers', [])), [d.get('type') for d in j.get('drivers', [])])
        c, j, _ = A.call('GET', '/api/devio/adapters', tok=TCH)
        p0 = next((p for p in j.get('procs', []) if p['id'] == 'feeder'), {})
        ok('适配器进程状态（环境变量打码）', p0.get('running') and p0.get('env', {}).get('PYTHONIOENCODING') == hub.MASK, p0)
        c, j, _ = A.call('PUT', '/api/devio/adapters/other', {'cmd': f'"{sys.executable}" -c "import time; time.sleep(120)"'}, tok=ADM)
        time.sleep(1.0)
        pr = {p['id']: p for p in A.call('GET', '/api/devio/adapters', tok=TCH)[1].get('procs', [])}
        ok('再登记一个适配器，不影响已经在跑的那个', c == 200 and pr.get('feeder', {}).get('running') and pr.get('other', {}).get('running')
           and any(s.get('alive') for s in A.call('GET', '/api/devio/adapters', tok=TCH)[1].get('sessions', [])), pr)
        A.call('DELETE', '/api/devio/adapters/other', tok=ADM)
        c, j, _ = A.call('DELETE', '/api/devio/adapters/feeder', tok=ADM)
        ok('删掉适配器 → 会话没了', c == 200 and until(lambda: not A.call('GET', '/api/devio/adapters', tok=TCH)[1].get('sessions'), 10),
           A.call('GET', '/api/devio/adapters', tok=TCH)[1].get('sessions'))

        c, j, _ = A.call('DELETE', S + '/mq1', tok=STU)
        ok('学生删连接 → 403', c == 403, c)
        c, j, _ = A.call('DELETE', S + '/mq1', tok=TCH)
        ok('老师删连接', c == 200 and A.call('GET', S + '/mq1', tok=TCH)[0] == 404, c)
    finally:
        srv.terminate()
        try:
            srv.wait(20)
        except subprocess.TimeoutExpired:
            srv.kill()
        bench.stop()


# ============================================================ 2. 授权开关（进程内）
def case_feature():
    import threading
    import uvicorn
    from fastapi import FastAPI, HTTPException, Request
    from vfactory.devio import api as dapi
    from vfactory.tenancy import seats
    app = FastAPI()
    who = {'u': {'username': 'x', 'role': 'admin', 'org': 'o1'}}

    @app.middleware('http')
    async def auth(request: Request, call_next):
        request.state.user = who['u']
        return await call_next(request)

    class Mgr:
        def get(self, pid):
            raise HTTPException(404, 'no plant')
    dapi.register(app, Mgr())
    port = free_port()
    us = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='warning'))
    th = threading.Thread(target=us.run, daemon=True)
    th.start()
    cl = Api(f'http://127.0.0.1:{port}')
    until(lambda: cl.call('GET', '/api/devio/templates')[0] in (200, 403), 15)
    old = seats.feature
    try:
        seats.feature = lambda oid, name: False if name == 'devio' else old(oid, name)
        c1, j1, _ = cl.call('GET', '/api/devio/drivers')
        c2, _, _ = cl.call('PUT', '/api/devio/sites/default/connections/x', {'driver': 's7'})
        c3, _, _ = cl.call('POST', '/api/p/any/devio/stop')
        ok('授权关了 devio → 看清单 403', c1 == 403 and '设备接入' in (j1 or {}).get('detail', ''), (c1, j1))
        ok('授权关了 devio → 建连接 403', c2 == 403, c2)
        ok('授权关了 devio → 一键停写不受影响（这里没有工厂所以 404，不是 403）', c3 == 404, c3)
        seats.feature = lambda oid, name: True if name == 'devio' else old(oid, name)
        ok('授权开着 → 200', cl.call('GET', '/api/devio/drivers')[0] == 200)
    finally:
        seats.feature = old
        us.should_exit = True
        th.join(10)


def main():
    if not ONLY or 'feature' in ONLY:
        case_feature()
    if not ONLY or 'server' in ONLY:
        case_server()
    bad = [r for r in R if not r[1]]
    print(f'\n{len(R) - len(bad)}/{len(R)} passed')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
