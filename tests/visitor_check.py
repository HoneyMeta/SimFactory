"""7.0.4 免登录体验（VF_VISITOR=1）：开始体验、学生身份和限制、名额、公开初始密码只能内网登录、结束和到时清理。
自己起服务（临时数据目录，不碰别的实例）：

    python tests/visitor_check.py
环境变量：VF_TEST_SERVER_PORT（默认 8826，OPC UA/Modbus/MQTT 用 4926/5126/18926）、VF_TEST_KEEP=1 保留临时目录。
来源地址用 X-Forwarded-For 模拟（服务只认 127.0.0.1 来的这个头，测试正好从本机连）。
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
SP = int(os.environ.get('VF_TEST_SERVER_PORT', 8826))
SV = f'http://127.0.0.1:{SP}'
WORK = tempfile.mkdtemp(prefix='vf-visitor-check-')
BOOT = f"import sys, runpy; sys.path.insert(0, {ROOT!r}); sys.argv = ['vfactory'] + sys.argv[1:]; runpy.run_module('vfactory', run_name='__main__', alter_sys=True)"
MIN = 0.25                                  # 每次体验 15 秒
res, procs = [], {}
PUB, PUB2, PUB3, LAN = '1.2.3.4', '1.2.3.5', '5.6.7.8', '192.168.31.20'     # 文档用的 203.0.113.x 在 Python 里算私有地址，不能用


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:240], flush=True)


def call(method, url, body=None, tok='', ip=None, headers=None, timeout=120):
    h = {'Content-Type': 'application/json', **({'Authorization': 'Bearer ' + tok} if tok else {}),
         **({'X-Forwarded-For': ip} if ip else {}), **(headers or {})}
    r = urllib.request.Request(SV + url, method=method, data=json.dumps(body).encode() if body is not None else None, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as f:
            return f.status, json.loads(f.read() or b'null')
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b'null')
        except ValueError:
            return e.code, None


def up():
    for _ in range(240):
        try:
            with urllib.request.urlopen(SV + '/api/health', timeout=3):
                return True
        except Exception:
            time.sleep(0.5)
    return False


def serve(home, **extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith('VF_VISITOR')}
    env.update(VF_HOME=home, PYTHONIOENCODING='utf-8', VF_DEMO='1', **extra)
    log = open(os.path.join(WORK, 'server.log'), 'a', encoding='utf-8')
    procs['server'] = subprocess.Popen([sys.executable, '-c', BOOT, 'serve', '--http', str(SP), '--opcua', '4926', '--modbus', '5126', '--mqtt', '18926'],
                                       env=env, stdout=log, stderr=subprocess.STDOUT, cwd=ROOT)
    return up()


def stop():
    p = procs.pop('server', None)
    if p:
        p.terminate()
        try:
            p.wait(20)
        except subprocess.TimeoutExpired:
            p.kill()


def rows(home, sql, args=()):
    db = sqlite3.connect(os.path.join(home, 'data', 'vf.db'))
    try:
        return db.execute(sql, args).fetchall()
    finally:
        db.close()


def sandbox_files(home, user):
    d = os.path.join(home, 'data', 'sandboxes')
    return [f for f in (os.listdir(d) if os.path.isdir(d) else []) if f.startswith(f'sb-{user}-')]


try:
    # ------------------------------------------------ 不开：和以前一样
    home0 = os.path.join(WORK, 'off')
    ok('服务器起来了（没开免登录体验）', serve(home0))
    st, h = call('GET', '/api/health')
    ok('没开：health 里 visitor 是空', st == 200 and h.get('visitor') is None, h.get('visitor'))
    st, r = call('POST', '/api/visitor/start', {}, ip=PUB)
    ok('没开：没有这个接口（404/405）', st in (404, 405), (st, r))
    st, r = call('POST', '/api/login', {'username': 'admin', 'password': 'honey123'}, ip=PUB)
    ok('没开：演示账号外网照样能登录', st == 200, st)
    stop()

    # ------------------------------------------------ 打开
    home = os.path.join(WORK, 'on')
    ok('服务器起来了（VF_VISITOR=1）', serve(home, VF_VISITOR='1', VF_VISITOR_MINUTES=str(MIN), VF_VISITOR_MAX='3', VF_VISITOR_PER_IP='2',
                                           VF_VISITOR_COOLDOWN_S='0', VF_VISITOR_SWEEP_S='1'))
    st, h = call('GET', '/api/health')
    ok('health 里有 visitor.minutes', st == 200 and (h.get('visitor') or {}).get('minutes') == MIN, h.get('visitor'))
    st, s = call('GET', '/api/setup/admin')
    ok('登录页信息里有 visitor', st == 200 and (s.get('visitor') or {}).get('minutes') == MIN, s)

    st, r = call('POST', '/api/login', {'username': 'admin', 'password': 'honey123'})
    atok0 = (r or {}).get('token', '')
    st, o = call('GET', '/api/org', tok=atok0)
    seats0 = (((o or {}).get('limits') or {}).get('used') or {}).get('students')
    st, v1 = call('POST', '/api/visitor/start', {}, ip=PUB)
    t1 = (v1 or {}).get('token', '')
    u1 = ((v1 or {}).get('user') or {}).get('username', '')
    ok('开始体验：拿到令牌，账号 try_ 开头，学生', st == 200 and t1 and u1.startswith('try_') and v1['user']['role'] == 'student', (st, v1))
    st, me = call('GET', '/api/me', tok=t1)
    left = ((me or {}).get('visitor') or {}).get('left_s', -1)
    ok('/api/me 带剩余时间', st == 200 and me['role'] == 'student' and 0 < left <= MIN * 60, (st, me and me.get('visitor')))
    pw = rows(home, 'select pw, role from users where username=?', (u1,))
    ok('体验账号没有密码（不能用账号密码登录）', pw and pw[0][0] == '!' and pw[0][1] == 'student', pw)
    st, r = call('POST', '/api/login', {'username': u1, 'password': '!'}, ip=PUB)
    ok('用体验账号名登录：失败', st in (401, 403), st)

    st, my = call('GET', '/api/teach/my', tok=t1)
    asg = my if st == 200 and isinstance(my, list) else []
    ok('学生首页能看到体验班的课', len(asg) > 0, (st, str(my)[:200]))
    ok('体验班的课全部开放（不用按顺序解锁）', asg and not any(a.get('locked') for a in asg), [a.get('locked') for a in asg][:8])
    sb_aid = next((a['id'] for a in asg if a.get('kind') in ('cell', 'plant')), None)
    st, r = call('POST', f'/api/teach/assignments/{sb_aid}/sandbox', {}, tok=t1)
    pid = (r or {}).get('pid') or (r or {}).get('id') or ''
    ok('进入一课的沙箱', st == 200 and pid.startswith('sb-try_'), (st, str(r)[:200]))
    st, r = call('GET', f'/api/p/{pid}/state', tok=t1)
    ok('沙箱能读', st == 200, st)
    st, r = call('POST', '/api/me/password', {'old': '!', 'new': 'abcdefgh'}, tok=t1)
    ok('不能改密码（403）', st == 403, (st, r))
    st, r = call('POST', '/api/tutor/ask', {'question': 'hi'}, tok=t1)
    ok('不能用 AI 助教（403）', st == 403, (st, r))
    st, r = call('GET', '/api/plants', tok=t1)
    ok('不能看工厂列表（学生本来就不能）', st == 403, st)
    st, r = call('POST', '/api/tokens', {'name': 'x'}, tok=t1)
    ok('不能建 API 令牌', st == 403, st)
    st, r = call('GET', '/api/p/foundry-housing/state', tok=t1)
    ok('不能进演示工厂', st == 403, st)

    # ------------------------------------------------ 名额
    st, v2 = call('POST', '/api/visitor/start', {}, ip=PUB)
    ok('同一地址第 2 个：可以', st == 200, st)
    st, r = call('POST', '/api/visitor/start', {}, ip=PUB)
    ok('同一地址第 3 个：429', st == 429, (st, r))
    st, v3 = call('POST', '/api/visitor/start', {}, ip=PUB2)
    ok('别的地址：可以（一共 3 个）', st == 200, st)
    st, r = call('POST', '/api/visitor/start', {}, ip=PUB3)
    ok('超过同时上限 3：503', st == 503 and '3' in str((r or {}).get('detail')), (st, r))
    st, o = call('GET', '/api/org', tok=atok0)
    seats1 = (((o or {}).get('limits') or {}).get('used') or {}).get('students')
    ok('体验账号不占学生席位', seats0 is not None and seats1 == seats0, (seats0, seats1))

    # ------------------------------------------------ 公开初始密码：只能本机 / 内网
    st, r = call('POST', '/api/login', {'username': 'admin', 'password': 'honey123'}, ip=PUB)
    ok('演示管理员从外网登录：403', st == 403, (st, r))
    st, r = call('POST', '/api/login', {'username': 'demo_teacher', 'password': 'teach123'}, ip=PUB)
    ok('演示老师从外网登录：403', st == 403, st)
    st, r = call('POST', '/api/login', {'username': 'admin', 'password': 'honey123'}, ip=LAN)
    ok('演示管理员从内网登录：可以', st == 200, st)
    st, r = call('POST', '/api/login', {'username': 'admin', 'password': 'honey123'})
    ok('演示管理员从本机登录：可以', st == 200, st)
    atok = (r or {}).get('token', '')
    st, r = call('POST', '/api/login', {'username': 'admin', 'password': 'honey123'}, headers={'X-Forwarded-Proto': 'https'})
    ok('代理没传来源地址（只有 X-Forwarded-Proto）：当外网，403', st == 403, st)
    st, r = call('POST', '/api/login', {'username': 'admin', 'password': 'wrong-one'}, ip=PUB)
    ok('密码错：还是 401（不提前说是不是演示账号）', st == 401, st)
    st, r = call('POST', '/api/admin/users', {'username': 'try_real', 'name': 'x', 'role': 'student', 'password': 'Strong-pass-1'}, tok=atok)
    real_made = st == 200
    st, r = call('POST', '/api/login', {'username': 'try_real', 'password': 'Strong-pass-1'}, ip=PUB)
    ok('有自己密码的账号从外网登录：可以', not real_made or st == 200, (real_made, st))

    # ------------------------------------------------ 结束体验
    st, r = call('POST', '/api/me/visitor/end', {}, tok=t1)
    ok('结束体验', st == 200, (st, r))
    st, r = call('GET', '/api/me', tok=t1)
    ok('结束后令牌失效（401）', st == 401, st)
    ok('结束后账号删了', not rows(home, 'select 1 from users where username=?', (u1,)))
    ok('结束后沙箱记录和文件删了', not rows(home, 'select 1 from sandboxes where username=?', (u1,)) and not sandbox_files(home, u1), sandbox_files(home, u1))
    ok('结束后班级名单里没了', not rows(home, 'select 1 from class_members where username=?', (u1,)))
    st, r = call('POST', '/api/me/visitor/end', {}, tok=atok)
    ok('管理员点结束体验：400（不是体验账号）', st == 400, st)

    # ------------------------------------------------ 到时清理
    time.sleep(MIN * 60 + 4)
    t2 = (v2 or {}).get('token', '')
    st, r = call('GET', '/api/me', tok=t2)
    ok('到时：令牌失效', st == 401, st)
    left_users = rows(home, "select username from users where substr(username, 1, 4)='try_' and username != 'try_teacher'")
    ok('到时：体验账号都删了（有密码的 try_real 留着）', [u for (u,) in left_users] in ([], ['try_real']), left_users)
    ok('到时：visitors 表空了', not rows(home, 'select 1 from visitors'))
    st, v4 = call('POST', '/api/visitor/start', {}, ip=PUB3)
    ok('清理后又能开始体验', st == 200, st)
    stop()

    # ------------------------------------------------ 服务重启：没清的照样清
    time.sleep(MIN * 60 + 1)
    ok('重启', serve(home, VF_VISITOR='1', VF_VISITOR_MINUTES=str(MIN), VF_VISITOR_SWEEP_S='1'))
    time.sleep(4)
    u4 = ((v4 or {}).get('user') or {}).get('username', '')
    ok('重启后：停服期间到时的体验账号也删了', u4 and not rows(home, 'select 1 from users where username=?', (u4,)), u4)
finally:
    stop()
    if os.environ.get('VF_TEST_KEEP') != '1':
        shutil.rmtree(WORK, ignore_errors=True)
    else:
        print('kept', WORK)

bad = [n for n, c in res if not c]
print(f'\n{len(res) - len(bad)}/{len(res)} passed' + (('；失败：' + '、'.join(bad)) if bad else ''))
sys.exit(1 if bad else 0)
