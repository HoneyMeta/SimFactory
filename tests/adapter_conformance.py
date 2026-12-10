"""进程外适配器协议 SDAP v1（vfactory/devio/adapter.py）+ SDK 示例。临时 VF_HOME、临时端口，不连线上服务。

tool     一致性检查命令（python -m vfactory devio conformance）对 Python 示例 sim-bench 走 stdio 和 WebSocket，全部通过；
         装了 node 且有 Node 示例时也跑一遍
ws       真的服务端路由 /api/adapter/v1（uvicorn）：适配器令牌拨入、驱动进注册表；错令牌 / 只读令牌 / 学生被拒；
         现场连接经适配器读写模拟供料站（推料 → 到位、出料、计数）；停主程序心跳 → 适配器自己写安全值、报 degraded，恢复后 online；
         杀适配器 → 连接 offline、驱动标不可用；重新拨入 → 连接自己恢复，但写过的值不补写
stdio    主程序拉起的 stdio 适配器：连接上线；杀进程 → offline → 自动重启 → 恢复
proto    协议版本不符被拒；第一条不是 hello 被拒；和内置驱动重名的驱动被拒；适配器令牌只能用于拨入

    python tests/adapter_conformance.py [--only tool,ws,stdio,proto]
"""
import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

os.environ['VF_HOME'] = tempfile.mkdtemp(prefix='vf_adapter_')
os.environ.setdefault('VF_LANG', 'zh-CN')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding='utf-8')

import i18n_pin  # noqa: E402,F401  (asserts Chinese texts: VF_LANG=zh-CN unless VF_TEST_LANG is set; see tests/i18n_pin.py)
from vfactory import devio, store                          # noqa: E402
from vfactory.devio import adapter, hub, registry          # noqa: E402

R = []
ONLY = next((a.split('=', 1)[1] if '=' in a else sys.argv[sys.argv.index(a) + 1] for a in sys.argv if a.startswith('--only')), '')
ONLY = set(x for x in ONLY.split(',') if x)
PY = sys.executable
FEEDER = os.path.join(ROOT, 'sdk', 'adapter', 'examples', 'sim-bench', 'sim_feeder_adapter.py')
NODE_EX = os.path.join(ROOT, 'sdk', 'adapter', 'node', 'examples', 'sim_feeder.js')
TAGS = [{'name': 'PUSH', 'address': 'PUSH', 'dtype': 'BOOL', 'access': 'w'}, {'name': 'TAKE', 'address': 'TAKE', 'dtype': 'BOOL', 'access': 'w'},
        {'name': 'EXTENDED', 'address': 'EXTENDED', 'dtype': 'BOOL', 'access': 'r'}, {'name': 'RETRACTED', 'address': 'RETRACTED', 'dtype': 'BOOL', 'access': 'r'},
        {'name': 'PART_AT_END', 'address': 'PART_AT_END', 'dtype': 'BOOL', 'access': 'r'}, {'name': 'MAG_COUNT', 'address': 'MAG_COUNT', 'dtype': 'INT', 'access': 'r'},
        {'name': 'COUNT', 'address': 'COUNT', 'dtype': 'DINT', 'access': 'r'}]


def ok(name, cond, info=''):
    R.append((name, bool(cond), info))
    print(('PASS ' if cond else 'FAIL ') + name + (f'  {info}' if info and not cond else ''), flush=True)


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


async def until(cond, timeout=5.0, step=0.05):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            if cond():
                return True
        except Exception:                                  # noqa: BLE001
            pass
        await asyncio.sleep(step)
    try:
        return bool(cond())
    except Exception:                                      # noqa: BLE001
        return False


def run_tool(args, timeout=120):
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    r = subprocess.run([PY, '-m', 'vfactory', 'devio', 'conformance', *args], cwd=ROOT, capture_output=True, text=True, encoding='utf-8',
                       errors='replace', timeout=timeout, env=env)
    tail = (r.stdout or '').strip().splitlines()[-1:] or ['']
    return r.returncode, tail[0], r.stdout + r.stderr


async def case_tool():
    code, tail, out = run_tool(['--cmd', f'"{PY}" "{FEEDER}"'])
    ok('一致性检查：Python 示例（stdio）全部通过', code == 0 and ' 0 fail' in tail, out[-1500:])
    code, tail, out = run_tool(['--listen', f'127.0.0.1:{free_port()}', '--launch', f'"{PY}" "{FEEDER}"'])
    ok('一致性检查：Python 示例（WebSocket 拨入）全部通过', code == 0 and ' 0 fail' in tail, out[-1500:])
    if shutil.which('node') and os.path.exists(NODE_EX):
        code, tail, out = run_tool(['--cmd', f'node "{NODE_EX}"'])
        ok('一致性检查：Node 示例（stdio）全部通过', code == 0 and ' 0 fail' in tail, out[-1500:])
    else:
        print('SKIP Node 示例（没装 node 或还没有示例）')
    code, tail, out = run_tool(['--cmd', f'"{PY}" -c "import sys; sys.stdin.readline()"'], timeout=60)
    ok('一致性检查：不发 hello 的程序 → 判失败（退出码 1）', code == 1, out[-600:])


def users():
    c = store.conn()
    for u, r in (('adm', 'admin'), ('stu', 'student')):
        if not c.execute('select 1 from users where username=?', (u,)).fetchone():
            c.execute('insert into users(username,name,role,pw,created,active) values(?,?,?,?,?,1)', (u, u, r, store.hash_pw('x' * 12), store.now()))
    c.commit()


class Server:
    def __init__(self):
        import uvicorn
        from fastapi import FastAPI
        self.app = FastAPI()
        adapter.register(self.app)
        self.port = free_port()
        self.srv = uvicorn.Server(uvicorn.Config(self.app, host='127.0.0.1', port=self.port, log_level='warning', ws='websockets-sansio', lifespan='off'))
        self.task = None

    @property
    def url(self):
        return f'ws://127.0.0.1:{self.port}/api/adapter/v1'

    async def start(self):
        self.task = asyncio.create_task(self.srv.serve())
        await until(lambda: self.srv.started, 10)

    async def stop(self):
        self.srv.should_exit = True
        try:
            await asyncio.wait_for(self.task, 10)
        except Exception:                                  # noqa: BLE001
            pass


ERRLOG = os.path.join(os.environ['VF_HOME'], 'adapter-stderr.log')


async def spawn(*args):
    env = dict(os.environ, PYTHONUNBUFFERED='1', PYTHONIOENCODING='utf-8')
    return await asyncio.create_subprocess_exec(*args, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
                                                stderr=open(ERRLOG, 'ab'), env=env)


def errlog():
    try:
        return open(ERRLOG, encoding='utf-8', errors='replace').read()[-800:]
    except OSError:
        return ''


async def refused(url, headers):
    import websockets
    try:
        ws = await websockets.connect(url, additional_headers=headers, open_timeout=5)
    except Exception:                                      # noqa: BLE001 握手被拒（403）
        return True
    try:
        await asyncio.wait_for(ws.recv(), 3)
        return False
    except Exception:                                      # noqa: BLE001 接受后马上关
        return True


def val(c, n):
    return c.read(n).v


async def case_ws():
    users()
    tok = store.new_api_token('feeder', 'adm', 'adapter')
    ro = store.new_api_token('ro', 'adm', 'read')
    stu = store.make_session('stu')
    srv = Server()
    await srv.start()
    site = devio.site()
    procs = []
    try:
        ok('拨入：错令牌被拒', await refused(srv.url, {'Authorization': 'Bearer vf_nonsense'}))
        ok('拨入：只读令牌被拒', await refused(srv.url, {'Authorization': f'Bearer {ro}'}))
        ok('拨入：学生的会话令牌被拒', await refused(srv.url, {'Authorization': f'Bearer {stu}'}))
        procs.append(await spawn(PY, FEEDER, '--server', srv.url, '--token', tok))
        ok('拨入：适配器令牌拨入成功、会话在线', await until(lambda: 'sim-bench' in adapter.SESSIONS and adapter.SESSIONS['sim-bench'].alive, 10),
           (adapter.sessions(), errlog()))
        cat = {d['type']: d for d in registry.catalog()}
        ok('拨入：驱动 sim_feeder 进注册表、可用', cat.get('sim_feeder', {}).get('available') is True and cat['sim_feeder']['source'] == 'adapter:sim-bench',
           cat.get('sim_feeder'))
        ok('拨入：驱动的配置表单（config_schema）带过来了', 'magazine' in (cat.get('sim_feeder', {}).get('schema') or {}).get('properties', {}))
        await site.put({'id': 'feed1', 'driver': 'sim_feeder', 'access': 'rw', 'config': {'poll_ms': 50, 'watchdog_ms': 1500, 'magazine': 8}, 'tags': TAGS})
        c = site.get('feed1')
        ok('连接：经适配器上线', await until(lambda: c.state == 'online', 8), (c.state, c.last_error))
        ok('连接：记着是哪个适配器', (c.adapter_info or {}).get('id') == 'sim-bench', c.adapter_info)
        ok('连接：读到初始状态（缩回到位、料仓 8 件）', await until(lambda: val(c, 'RETRACTED') is True and val(c, 'MAG_COUNT') == 8, 4),
           (val(c, 'RETRACTED'), val(c, 'MAG_COUNT')))
        res = await c.write_now([('PUSH', True)])
        ok('写：推料气缸伸出 → 适配器回成功', res.get('PUSH') == '', res)
        ok('写：伸出到位、出料位有件、料仓 7、计数 1', await until(lambda: val(c, 'EXTENDED') and val(c, 'PART_AT_END') and val(c, 'MAG_COUNT') == 7
                                                         and val(c, 'COUNT') == 1, 3),
           [(n, val(c, n)) for n in ('EXTENDED', 'PART_AT_END', 'MAG_COUNT', 'COUNT')])
        res = await c.write_now([('EXTENDED', True)])
        ok('写：只读点被拒（不进适配器）', bool(res.get('EXTENDED')), res)
        sess = adapter.SESSIONS['sim-bench']
        sess.hold_pings(3.5)
        ok('看门狗：主程序心跳停 → 适配器报 degraded', await until(lambda: c.state == 'degraded', 3.5), c.state)
        ok('看门狗：适配器自己写了安全值（气缸缩回）', await until(lambda: val(c, 'RETRACTED') is True and not val(c, 'EXTENDED'), 3),
           (val(c, 'EXTENDED'), val(c, 'RETRACTED')))
        ok('看门狗：心跳恢复 → online', await until(lambda: c.state == 'online', 5), c.state)
        ok('看门狗：会话没被判死（适配器自己的 ping 一直在）', sess.alive)
        # 杀适配器 → offline；重新拨入 → 恢复但不补写
        await c.write_now([('PUSH', True)])
        await until(lambda: val(c, 'EXTENDED') is True, 3)
        epoch = c.epoch
        procs[0].kill()
        ok('杀适配器：连接 offline', await until(lambda: c.state not in ('online', 'degraded'), 8), c.state)
        ok('杀适配器：驱动标为不可用', await until(lambda: {d['type']: d for d in registry.catalog()}['sim_feeder']['available'] is False, 3))
        procs.append(await spawn(PY, FEEDER, '--server', srv.url, '--token', tok))
        ok('重新拨入：连接自己恢复（epoch +1）', await until(lambda: c.state == 'online' and c.epoch > epoch, 20), (c.state, c.epoch, epoch, c.last_error))
        await asyncio.sleep(1.5)
        ok('重新拨入：之前写的"伸出"不补写（气缸停在缩回）', val(c, 'RETRACTED') is True and not val(c, 'EXTENDED'), (val(c, 'EXTENDED'), val(c, 'RETRACTED')))
        ok('适配器列表：在线、带驱动和连接', any(s['id'] == 'sim-bench' and s['alive'] and 'feed1' in s['conns'] for s in adapter.sessions()), adapter.sessions())
        await site.delete('feed1')
    finally:
        for p in procs:
            if p.returncode is None:
                p.kill()
        await srv.stop()
        for s in list(adapter.SESSIONS.values()):
            await s.drop('test end')


async def case_stdio():
    site = devio.site()
    p = await adapter.AdapterProcess({'id': 'sim-stdio', 'cmd': [PY, FEEDER]}).start()
    try:
        ok('stdio：主程序拉起的适配器上线', await until(lambda: 'sim-bench' in adapter.SESSIONS and adapter.SESSIONS['sim-bench'].kind == 'stdio', 10),
           (p.error, list(p.stderr)[-3:]))
        await site.put({'id': 'feed2', 'driver': 'sim_feeder', 'access': 'rw', 'config': {'poll_ms': 50}, 'tags': TAGS})
        c = site.get('feed2')
        ok('stdio：连接上线、读到料仓', await until(lambda: c.state == 'online' and val(c, 'MAG_COUNT') == 8, 8), (c.state, c.last_error))
        res = await c.write_now([('PUSH', True)])
        ok('stdio：写入成功、气缸伸出', res.get('PUSH') == '' and await until(lambda: val(c, 'EXTENDED') is True, 3), res)
        n0 = p.restarts
        p.kill()
        ok('stdio：杀进程 → 连接 offline', await until(lambda: c.state not in ('online', 'degraded'), 8), c.state)
        ok('stdio：进程自动重启', await until(lambda: p.restarts > n0 and 'sim-bench' in adapter.SESSIONS, 10), (p.restarts, p.error))
        ok('stdio：连接恢复', await until(lambda: c.state == 'online', 20), (c.state, c.last_error))
        await site.delete('feed2')
    finally:
        await p.stop()
    ok('stdio：停掉后会话下线', 'sim-bench' not in adapter.SESSIONS)


async def case_proto():
    sent = []

    async def send(s):
        sent.append(json.loads(s))

    async def close():
        pass
    s = adapter.Session('test', send, close)
    good = await s.handle(json.dumps({'op': 'hello', 'protocol': 'sdap/2', 'adapter': {'id': 'future'}, 'drivers': [{'type': 'future_drv'}]}))
    ok('协议：主版本 2 被拒', good is False and sent and sent[-1].get('op') == 'error' and sent[-1].get('code') == 'protocol', sent)
    ok('协议：被拒的适配器的驱动没进注册表', 'future_drv' not in registry.REMOTE)
    s = adapter.Session('test', send, close)
    ok('协议：第一条不是 hello 被拒', await s.handle(json.dumps({'op': 'data', 'conn': 'x', 'values': []})) is False)
    s = adapter.Session('test', send, close)
    good = await s.handle(json.dumps({'op': 'hello', 'protocol': 'sdap/1.3', 'adapter': {'id': 'clash'},
                                      'drivers': [{'type': 's7', 'caps': ['read']}, {'type': 'clash_ok', 'caps': ['read']}, {'type': 'Bad Type'}]}))
    w = sent[-1]
    ok('协议：次版本不同照常接受（sdap/1.x）', good is True and w.get('op') == 'welcome', w)
    ok('协议：和内置驱动重名的被拒、其余接受', 's7' in w.get('rejected', {}) and w.get('accepted') == ['clash_ok'] and 'Bad Type' in w.get('rejected', {}), w)
    ok('协议：内置 s7 还是内置的', registry.REGISTRY.get('s7', (None, ''))[1] == 'builtin')
    await s.drop('test')
    ok('协议：会话断开后驱动标为不可用', {d['type']: d for d in registry.catalog()}['clash_ok']['available'] is False)
    u = {'role': 'engineer', 'token': {'scope': 'adapter'}}
    ok('令牌：适配器令牌能拨入', store.token_deny(u, 'GET', '/api/adapter/v1') == '' and adapter.ws_allowed(u))
    ok('令牌：适配器令牌不能调别的接口', bool(store.token_deny(u, 'GET', '/api/plants')) and bool(store.token_deny(u, 'POST', '/api/p/x/sim')))
    ok('令牌：只读令牌不能拨入', not adapter.ws_allowed({'role': 'admin', 'token': {'scope': 'read'}}))
    ok('令牌：老师本人不能拨入（只有管理员 / 工程师）', not adapter.ws_allowed({'role': 'teacher'}) and adapter.ws_allowed({'role': 'engineer'}))


async def main():
    site = devio.set_site(hub.Site('adapter-test', persist=False))
    await site.start()
    cases = [('proto', case_proto), ('tool', case_tool), ('ws', case_ws), ('stdio', case_stdio)]
    for name, fn in cases:
        if ONLY and name not in ONLY:
            continue
        print(f'--- {name}', flush=True)
        try:
            await fn()
        except Exception as e:                             # noqa: BLE001
            import traceback
            traceback.print_exc()
            ok(f'{name}：没有异常', False, repr(e))
    await site.stop()
    await adapter.stop_all()


if __name__ == '__main__':
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    t0 = time.time()
    asyncio.run(main())
    n = sum(1 for _, c, _ in R if c)
    print(f'\n{n}/{len(R)} passed  ({time.time() - t0:.0f} s)')
    sys.exit(0 if n == len(R) else 1)
