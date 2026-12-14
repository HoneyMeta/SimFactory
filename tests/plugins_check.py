"""Add-on extension points (vfactory/plugins.py) that need a running server: a probe add-on on a temporary server.

auth.request      called for authenticated requests (with method, path and client address), not for open paths
auth.login_block  a non-empty reason refuses the login (403) and leaves no session
auth.login        called after a successful login
open_prefix       paths under the prefix need no login; other add-on paths still do
    python tests/plugins_check.py
Temporary VF_HOME and ports; never the live servers.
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

HOME = tempfile.mkdtemp(prefix='vf_plugins_')
os.environ['VF_HOME'] = HOME
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding='utf-8')
PW = 'Probe#Test2026'
BOOT = f"import sys, runpy; sys.path.insert(0, {ROOT!r}); sys.argv = ['vfactory'] + sys.argv[1:]; runpy.run_module('vfactory', run_name='__main__', alter_sys=True)"
R = []

PROBE = '''
import json, os
LOG = os.path.join(os.environ['VF_HOME'], 'probe.jsonl')

def _w(kind, **kw):
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(json.dumps({'kind': kind, **kw}) + '\\n')

def setup(reg):
    reg.open_prefix('/api/probe/public/')
    reg.hook('auth.request', lambda u, method, path, ip: _w('request', user=u['username'], method=method, path=path, ip=ip))
    reg.hook('auth.login_block', lambda u, ip, body: 'probe says no' if u['username'] == 'pr_blocked' else '')
    reg.hook('auth.login', lambda u, ip, body: _w('login', user=u['username'], ip=ip, client=body.get('client')))

    def routes(app, mgr):
        @app.get('/api/probe/public/ping')
        async def ping():
            return {'pong': True}

        @app.get('/api/probe/private')
        async def private():
            return {'secret': True}
    reg.routes(routes)
'''


def ok(name, cond, info=''):
    R.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name + (f'  {str(info)[:400]}' if info and not cond else ''), flush=True)


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


def call(base, method, path, body=None, tok=''):
    h = {'Authorization': 'Bearer ' + tok} if tok else {}
    data = json.dumps(body).encode() if body is not None else None
    if data is not None:
        h['Content-Type'] = 'application/json'
    r = urllib.request.Request(base + path, method=method, data=data, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=30) as f:
            return f.status, json.loads(f.read() or b'null')
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b'null')
        except ValueError:
            return e.code, None


def users():
    from vfactory import store
    c = store.conn()
    for u, r in (('pr_admin', 'admin'), ('pr_stu', 'student'), ('pr_blocked', 'student')):
        c.execute('insert into users(username,name,role,pw,created,active) values(?,?,?,?,?,1)', (u, u, r, store.hash_pw(PW), store.now()))
    c.commit()


def events():
    try:
        with open(os.path.join(HOME, 'probe.jsonl'), encoding='utf-8') as f:
            return [json.loads(x) for x in f if x.strip()]
    except OSError:
        return []


def main():
    users()
    mod = os.path.join(HOME, 'addon')
    os.makedirs(mod)
    with open(os.path.join(mod, 'vf_probe_addon.py'), 'w', encoding='utf-8') as f:
        f.write(PROBE)
    port = free_port()
    env = dict(os.environ, VF_HOME=HOME, PYTHONIOENCODING='utf-8', VF_PLUGINS='vf_probe_addon',
               PYTHONPATH=os.pathsep.join([mod, ROOT] + [x for x in (os.environ.get('PYTHONPATH') or '').split(os.pathsep) if x]))
    env.pop('VF_NO_PLUGINS', None)
    log = open(os.path.join(HOME, 'server.log'), 'a', encoding='utf-8')
    srv = subprocess.Popen([sys.executable, '-c', BOOT, 'serve', '--http', str(port), '--opcua', str(free_port()), '--modbus', str(free_port()),
                            '--mqtt', str(free_port())], env=env, stdout=log, stderr=subprocess.STDOUT, cwd=ROOT)
    B = f'http://127.0.0.1:{port}'
    try:
        t0 = time.time()
        up = False
        while time.time() - t0 < 120 and not up:
            try:
                up = call(B, 'GET', '/api/health')[0] == 200
            except Exception:                              # noqa: BLE001
                time.sleep(0.5)
        ok('server up', up, open(os.path.join(HOME, 'server.log'), encoding='utf-8', errors='replace').read()[-800:])
        c, j = call(B, 'GET', '/api/ext')
        ok('probe add-on loaded', c == 401 or any(p.get('name') == 'vf_probe_addon' for p in (j or {}).get('plugins', [])), (c, j))

        c, j = call(B, 'GET', '/api/probe/public/ping')
        ok('open prefix: no login needed', c == 200 and (j or {}).get('pong') is True, (c, j))
        c, j = call(B, 'GET', '/api/probe/private')
        ok('other add-on path still needs a login (401)', c == 401, (c, j))

        c, j = call(B, 'POST', '/api/login', {'username': 'pr_blocked', 'password': PW})
        ok('auth.login_block refuses the login with its reason (403)', c == 403 and 'probe says no' in str((j or {}).get('detail')), (c, j))
        ok('a refused login is not reported to auth.login', not any(e['kind'] == 'login' and e['user'] == 'pr_blocked' for e in events()), events()[-3:])

        c, j = call(B, 'POST', '/api/login', {'username': 'pr_stu', 'password': PW, 'client': 'web'})
        tok = (j or {}).get('token', '')
        ok('normal login works', c == 200 and tok, (c, j))
        lg = [e for e in events() if e['kind'] == 'login' and e['user'] == 'pr_stu']
        ok('auth.login called with the address and the request body', lg and lg[-1]['ip'] == '127.0.0.1' and lg[-1]['client'] == 'web', lg)

        n0 = len([e for e in events() if e['kind'] == 'request'])
        c, _ = call(B, 'GET', '/api/me', tok=tok)
        c2, _ = call(B, 'GET', '/api/probe/private', tok=tok)
        rq = [e for e in events() if e['kind'] == 'request'][n0:]
        ok('auth.request called for each authenticated request', c == 200 and c2 == 200 and [e['path'] for e in rq] == ['/api/me', '/api/probe/private'], rq)
        ok('auth.request gets user, method and address', rq and rq[0]['user'] == 'pr_stu' and rq[0]['method'] == 'GET' and rq[0]['ip'] == '127.0.0.1', rq[:1])
        n1 = len([e for e in events() if e['kind'] == 'request'])
        call(B, 'GET', '/api/probe/public/ping')
        call(B, 'GET', '/api/health')
        ok('auth.request not called for open paths', len([e for e in events() if e['kind'] == 'request']) == n1)
    finally:
        srv.terminate()
        try:
            srv.wait(10)
        except subprocess.TimeoutExpired:
            srv.kill()
    bad = [n for n, c in R if not c]
    print(f'\n{len(R) - len(bad)}/{len(R)} passed')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
