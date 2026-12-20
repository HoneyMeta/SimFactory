"""7.0.2 共享服务器的限制和清理：工厂数量上限（VF_MAX_PLANTS）、客户端不给单机使用（VF_STANDALONE=0 / server.json "standalone": false）、
定时清理运行数据（python -m vfactory prune）。自己起服务（临时数据目录，不碰别的实例）：

    python tests/server_limits_check.py
环境变量：VF_TEST_SERVER_PORT（默认 8821，OPC UA/Modbus/MQTT 用 4921/5121/18921）、VF_TEST_CLIENT_PORT（默认 8822）、VF_TEST_KEEP=1 保留临时目录。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import i18n_pin  # noqa: E402,F401
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

sys.stdout.reconfigure(encoding='utf-8')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SP = int(os.environ.get('VF_TEST_SERVER_PORT', 8821))
CP = int(os.environ.get('VF_TEST_CLIENT_PORT', 8822))
SV, CL = f'http://127.0.0.1:{SP}', f'http://127.0.0.1:{CP}'
WORK = tempfile.mkdtemp(prefix='vf-limits-check-')
SHOME, CHOME = os.path.join(WORK, 'server'), os.path.join(WORK, 'client')
BOOT = f"import sys, runpy; sys.path.insert(0, {ROOT!r}); sys.argv = ['vfactory'] + sys.argv[1:]; runpy.run_module('vfactory', run_name='__main__', alter_sys=True)"
res, procs = [], {}


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:240], flush=True)


def call(base, method, url, body=None, tok='', headers=None, timeout=120):
    h = {'Content-Type': 'application/json', **({'Authorization': 'Bearer ' + tok} if tok else {}), **(headers or {})}
    r = urllib.request.Request(base + url, method=method, data=json.dumps(body).encode() if body is not None else None, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as f:
            return f.status, json.loads(f.read() or b'null')
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b'null')
        except ValueError:
            return e.code, None


def up(base):
    for _ in range(240):
        try:
            with urllib.request.urlopen(base + '/api/health', timeout=3):
                return True
        except Exception:
            time.sleep(0.5)
    return False


def stop(name):
    p = procs.pop(name, None)
    if p:
        p.terminate()
        try:
            p.wait(20)
        except subprocess.TimeoutExpired:
            p.kill()


def run_cli(*args, home):
    env = dict(os.environ, VF_HOME=home, PYTHONIOENCODING='utf-8')
    return subprocess.run([sys.executable, '-c', BOOT, *args], env=env, cwd=ROOT, capture_output=True, text=True, encoding='utf-8', timeout=300)


try:
    # ------------------------------------------------ 工厂数量上限
    env = dict(os.environ, VF_HOME=SHOME, PYTHONIOENCODING='utf-8', VF_DEMO='1', VF_MAX_PLANTS='2')
    log = open(os.path.join(WORK, 'server.log'), 'a', encoding='utf-8')
    procs['server'] = subprocess.Popen([sys.executable, '-c', BOOT, 'serve', '--http', str(SP), '--opcua', '4921', '--modbus', '5121', '--mqtt', '18921'],
                                       env=env, stdout=log, stderr=subprocess.STDOUT, cwd=ROOT)
    ok('服务器起来了', up(SV))
    st, r = call(SV, 'POST', '/api/login', {'username': 'admin', 'password': 'honey123'})
    tok = (r or {}).get('token', '')
    ok('管理员登录', st == 200 and tok, st)
    st, r = call(SV, 'GET', '/api/plants', tok=tok)
    n0 = len(r['plants'])
    ok('工厂列表带上限 max_plants=2', st == 200 and r.get('max_plants') == 2, (n0, r.get('max_plants')))
    made = []
    for i in range(2 - n0):
        st, r = call(SV, 'POST', '/api/plants', {'name': f'测试{i}', 'template': 'integrated'}, tok=tok)
        ok(f'没到上限能新建（第 {n0 + i + 1} 座）', st == 200 and r.get('ok'), r)
        made.append((r or {}).get('id'))
    st, r = call(SV, 'POST', '/api/plants', {'name': '超了', 'template': 'integrated'}, tok=tok)
    ok('到上限再建：400，说明最多 2 座', st == 400 and '2' in str((r or {}).get('detail')), r)
    st, r = call(SV, 'POST', '/api/plants', {'name': '复制也算', 'copy_from': 'foundry-housing'}, tok=tok)
    ok('复制工厂也受上限', st == 400, st)
    if made and made[-1]:
        st, _ = call(SV, 'DELETE', f'/api/plants/{made[-1]}', tok=tok)
        st2, r = call(SV, 'POST', '/api/plants', {'name': '删了再建', 'template': 'integrated'}, tok=tok)
        ok('删掉一座以后又能建', st == 200 and st2 == 200, (st, st2, r))
    st, r = call(SV, 'GET', '/api/plants', tok=tok)
    ok('工厂数量没超过上限', len(r['plants']) <= 2, len(r['plants']))
    stop('server')

    # ------------------------------------------------ prune：先造旧数据（服务停着）
    data = os.path.join(SHOME, 'data')
    old = time.time() - 10 * 86400
    def touch(p, t=None):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w', encoding='utf-8') as f:
            f.write('x' * 1000)
        if t:
            os.utime(p, (t, t))
    touch(os.path.join(data, 'recordings', 'old.jsonl'), old)
    touch(os.path.join(data, 'recordings', 'new.jsonl'))
    touch(os.path.join(data, 'drafts', 'gone.json'), old)
    touch(os.path.join(data, 'drafts', 'fresh.json'))
    touch(os.path.join(data, 'warm-cache', 'a.bin'))
    touch(os.path.join(data, 'plc', 'no-such-plant', 'cells', 'p.json'))
    plants = [f[:-5] for f in os.listdir(os.path.join(SHOME, 'plants')) if f.endswith('.yaml')]
    touch(os.path.join(data, 'plc', plants[0], 'cells', 'keep.json'), old)
    touch(os.path.join(data, 'sandboxes', 'sb-old.yaml'), old)
    touch(os.path.join(data, 'sandboxes', 'sb-new.yaml'))
    touch(os.path.join(data, 'plc', 'sb-old', 'cells', 'p.json'), old)
    db = sqlite3.connect(os.path.join(data, 'vf.db'))
    db.execute('create table if not exists sandboxes(pid text primary key, username text, assignment_id integer, created text, last_access text)')
    db.execute("insert or replace into sandboxes values('sb-old', 's1', 1, '2020-01-01 00:00:00', '2020-01-02 00:00:00')")
    db.execute("insert or replace into sandboxes values('sb-new', 's1', 2, ?, ?)", (time.strftime('%Y-%m-%d %H:%M:%S'),) * 2)
    db.execute("insert into audit(t, username, method, path, status) values('2020-01-01 00:00:00', 'x', 'GET', '/old', 200)")
    db.execute("insert into audit(t, username, method, path, status) values(?, 'x', 'GET', '/new', 200)", (time.strftime('%Y-%m-%d %H:%M:%S'),))
    db.commit()
    users0 = db.execute('select count(*) from users').fetchone()[0]
    db.close()
    p = run_cli('prune', '--days', '7', '--dry-run', home=SHOME)
    ok('prune --dry-run 只统计', p.returncode == 0 and 'dry-run' in p.stdout and 'sandboxes=1' in p.stdout and os.path.exists(os.path.join(data, 'recordings', 'old.jsonl')),
       p.stdout + p.stderr)
    p = run_cli('prune', '--days', '7', home=SHOME)
    ok('prune 跑完', p.returncode == 0, p.stdout + p.stderr[-300:])
    ex = lambda *a: os.path.exists(os.path.join(data, *a))  # noqa: E731
    ok('旧录制删了、新的留着', not ex('recordings', 'old.jsonl') and ex('recordings', 'new.jsonl'))
    ok('旧草稿删了、新的留着', not ex('drafts', 'gone.json') and ex('drafts', 'fresh.json'))
    ok('预热缓存清掉', not ex('warm-cache'))
    ok('没有工厂的 PLC 程序删了，工厂自己的留着（不看时间）', not ex('plc', 'no-such-plant') and ex('plc', plants[0], 'cells', 'keep.json'))
    ok('超过 7 天没进的沙箱删了（文件、PLC 程序），新的留着', not ex('sandboxes', 'sb-old.yaml') and not ex('plc', 'sb-old') and ex('sandboxes', 'sb-new.yaml'))
    db = sqlite3.connect(os.path.join(data, 'vf.db'))
    sbs = [r[0] for r in db.execute('select pid from sandboxes')]
    paths_ = [r[0] for r in db.execute('select path from audit')]
    users1 = db.execute('select count(*) from users').fetchone()[0]
    db.close()
    ok('沙箱记录：旧的删了', sbs == ['sb-new'], sbs)
    ok('留痕：旧的删了、新的留着', '/old' not in paths_ and '/new' in paths_, paths_)
    ok('账号不动', users1 == users0, (users0, users1))
    ok('工厂文件不动', sorted(f[:-5] for f in os.listdir(os.path.join(SHOME, 'plants')) if f.endswith('.yaml')) == sorted(plants))

    # ------------------------------------------------ 客户端不给单机使用
    cenv = {k: v for k, v in os.environ.items() if k not in ('VF_HOME', 'VF_DESKTOP')}
    cenv.update(PYTHONIOENCODING='utf-8', VF_STANDALONE='0')
    procs['client'] = subprocess.Popen([sys.executable, '-c', BOOT, 'desktop', '--port', str(CP), '--home', CHOME, '--watch-pid', str(os.getpid())],
                                       env=cenv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=ROOT)
    ok('客户端起来了', up(CL))
    st, r = call(CL, 'GET', '/api/desktop/login_info')
    ok('登录页信息：standalone=false', st == 200 and r.get('standalone') is False, r)
    st, r = call(CL, 'POST', '/api/desktop/standalone', {})
    ok('单机使用被拒（403）', st == 403, (st, r))
    stop('client')
    cenv['VF_STANDALONE'] = '1'
    procs['client'] = subprocess.Popen([sys.executable, '-c', BOOT, 'desktop', '--port', str(CP), '--home', CHOME + '2', '--watch-pid', str(os.getpid())],
                                       env=cenv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=ROOT)
    up(CL)
    st, r = call(CL, 'GET', '/api/desktop/login_info')
    ok('默认（开源版）：standalone=true', st == 200 and r.get('standalone') is True, r)
finally:
    for n in list(procs):
        stop(n)
    if os.environ.get('VF_TEST_KEEP') != '1':
        shutil.rmtree(WORK, ignore_errors=True)
    else:
        print('kept', WORK)

bad = [n for n, c in res if not c]
print(f'\n{len(res) - len(bad)}/{len(res)} passed' + (('；失败：' + '、'.join(bad)) if bad else ''))
sys.exit(1 if bad else 0)
