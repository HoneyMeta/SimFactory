"""7.0.4 免登录体验：外网访客不用账号，在登录页点"免登录体验"就以学生身份进一个限时的体验班。

只在服务器上、由环境变量打开（SaaS 和桌面客户端里不生效）：
  VF_VISITOR=1               打开
  VF_VISITOR_MINUTES=30      每次体验多长时间；到时会话失效，账号和它的沙箱、提交一起删掉
  VF_VISITOR_MAX=20          同时最多几个体验账号（每个体验账号运行时占一个学生沙箱，按 CPU 核数定，约每核 5 个）
  VF_VISITOR_PER_IP=2        同一个网络地址同时最多几个
  VF_VISITOR_COOLDOWN_S=20   同一个网络地址两次开始体验至少隔几秒
  VF_VISITOR_COURSES=plc_basics,motor_circuits,data_acquisition,machining   体验班里发布的课程（全部开放，不用按顺序解锁）
  VF_VISITOR_AI=0            体验账号能不能用 AI 助教（默认不能：大模型按次计费）

体验账号：账号 try_<随机>，角色学生，没有密码（不能用账号密码登录）；都在"免登录体验"班里，班的老师是停用的系统账号 try_teacher。
能做学生能做的事（进课程沙箱、写 PLC 程序、接线、交作业看评分）；不能改密码、不能用 AI 助教，学生本来就不能改工厂和系统设置。
到时或点"结束体验"：删掉会话、沙箱（模型、PLC 程序、编辑器草稿）、提交和作业包、作答、故障记录、进度、账号。服务重启后照样清理。

公开的初始密码（honey123 / 123456 / teach123；演示账号用的就是）外网的人都知道：开了免登录体验时，
还在用这些密码的账号只能从本机或内网（私有地址）登录。来源地址按 uvicorn 的规则取：反向代理（默认只认 127.0.0.1，
环境变量 FORWARDED_ALLOW_IPS 可改）传来的 X-Forwarded-For；请求带着代理的头（X-Forwarded-Proto、X-Real-IP、Forwarded、Via）
却没有 X-Forwarded-For 时，当作外网（代理没传来源地址，分不清）。
"""
from ..i18n import _tr
import asyncio
import ipaddress
import logging
import os
import secrets
import time

from fastapi import HTTPException, Request

from .. import store
from . import db

log = logging.getLogger('vfactory.teach')
PREFIX = 'try_'                 # 沙箱编号 sb-<账号>-<任务号> 只认小写字母数字下划线：账号里有 - 会变成哈希
TEACHER = 'try_teacher'
WELL_KNOWN = ('honey123', '123456', 'teach123')
_PROXY_HEADERS = ('x-forwarded-proto', 'x-forwarded-host', 'x-real-ip', 'forwarded', 'via')
# 内网：本机、私有地址、链路本地。不用 ipaddress 的 is_private（它把文档用的 192.0.2.0/24 等也算进去）；运营商级 NAT 100.64.0.0/10 不算
_LAN = [ipaddress.ip_network(n) for n in ('127.0.0.0/8', '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '169.254.0.0/16',
                                         '::1/128', 'fc00::/7', 'fe80::/10')]
_state = {'on': False, 'cid': None, 'pool': None, 'task': None}
_last_start: dict = {}          # 网络地址 → 上次开始体验的时间（冷却）
_lock = asyncio.Lock()


def _num(k, d):
    try:
        return float(os.environ.get(k) or d)
    except ValueError:
        return float(d)


def minutes():
    return max(0.05, _num('VF_VISITOR_MINUTES', 30))


def enabled():
    return _state['on']


def is_visitor(u):
    return bool(u) and str(u.get('username') or '').startswith(PREFIX) and u.get('role') == 'student'


def public_info():
    """登录页和 /api/health 用：没开是 None。"""
    return {'minutes': round(minutes(), 2)} if _state['on'] else None


def info(username):
    """/api/me 里的 visitor：{expires（服务器时间，秒）, left_s, ai（能不能用 AI 助教）}；不是体验账号是 None。"""
    if not _state['on'] or not str(username or '').startswith(PREFIX):
        return None
    r = store.q('select expires from visitors where username=?', (username,), one=True)
    if not r:
        return None
    return {'expires': int(r['expires']), 'left_s': max(0, int(r['expires'] - time.time())), 'ai': os.environ.get('VF_VISITOR_AI') == '1'}


# ---------------------------------------------------------------- 来源地址
def client_ip(request: Request):
    return request.client.host if request.client else ''


def is_local(request: Request):
    """本机或内网（私有地址）。代理传了别的头却没传 X-Forwarded-For：分不清来源，当外网。"""
    try:
        a = ipaddress.ip_address(client_ip(request))
    except ValueError:
        return False
    if getattr(a, 'ipv4_mapped', None):
        a = a.ipv4_mapped
    if not any(a in n for n in _LAN):
        return False
    h = request.headers
    if 'x-forwarded-for' not in h and any(k in h for k in _PROXY_HEADERS):
        return False
    return True


def login_block(u, password, request: Request):
    """/api/login：开了免登录体验时，用公开初始密码的账号只能从本机或内网登录。返回拒绝原因或空串。"""
    if not _state['on'] or password not in WELL_KNOWN or is_local(request):
        return ''
    return _tr('这个账号还在用公开的初始密码：开了免登录体验的服务器上，只能在本机或内网登录。请在内网改掉密码再从外网登录')


# ---------------------------------------------------------------- 体验班
def _ensure_class():
    from . import demo
    if not store.q('select 1 from users where username=?', (TEACHER,), one=True):
        store.x('insert into users(username,name,role,pw,active,created) values(?,?,?,?,?,?)',
                (TEACHER, _tr('体验班老师'), 'teacher', '!', 0, store.now()))
    c = db.q('select id from classes where teacher=?', (TEACHER,), one=True)
    cid = c['id'] if c else db.x('insert into classes(name,teacher,descr,created) values(?,?,?,?)',
                                     (_tr('免登录体验'), TEACHER, _tr('外网访客的临时账号，到时自动删除'), store.now()))
    wanted = [x.strip() for x in (os.environ.get('VF_VISITOR_COURSES') or 'plc_basics,motor_circuits,data_acquisition,machining').split(',') if x.strip()]
    for course in wanted:
        try:
            demo._publish(cid, course, TEACHER)
        except Exception:                                  # noqa: BLE001  课程名写错：跳过，日志里说
            log.exception(_tr('免登录体验：课程 %s 发布失败'), course)
    db.x('update course_pubs set open_all=1 where class_id=?', (cid,))
    return cid


# ---------------------------------------------------------------- 清理
async def purge(username):
    """删掉一个体验账号和它留下的一切。只删 try_ 开头的学生账号。"""
    if not str(username).startswith(PREFIX) or username == TEACHER:
        return False
    row = store.q('select role, pw from users where username=?', (username,), one=True)
    if row and (row['role'] != 'student' or row['pw'] != '!'):   # 有密码的 try_ 账号是别人建的真账号：不动
        store.x('delete from visitors where username=?', (username,))
        return False
    from .. import plugins
    from .api import _data_dir
    pool = _state['pool']
    for r in db.q('select pid from sandboxes where username=?', (username,)):
        try:
            if pool is not None:
                await pool.drop(r['pid'])
        except Exception:                                  # noqa: BLE001
            log.exception('visitor sandbox drop %s', r['pid'])
    pdir = os.path.join(_data_dir(), 'teach', 'packages')
    for s in db.q('select package from submissions where username=?', (username,)):
        fn = s.get('package')
        if fn and os.path.basename(fn) == fn:
            try:
                os.remove(os.path.join(pdir, fn))
            except OSError:
                pass
    try:
        plugins.call('visitor.purge', username)            # 扩展包自己的按人数据（实训版的考试记录等）
    except Exception:                                      # noqa: BLE001
        log.exception('visitor.purge hook')
    store.revoke_sessions(username=username)
    for t in ('submissions', 'answers', 'fault_log', 'fault_queue', 'notices', 'score_audit', 'wo_runs', 'progress_reports', 'progress_log',
              'presence', 'ai_suggestions', 'assistant_threads', 'class_members', 'sandboxes', 'pw_reset', 'tokens', 'sessions'):
        try:
            store.x(f'delete from {t} where username=?', (username,))
        except Exception:                                  # noqa: BLE001  老库没有这张表
            pass
    store.x('delete from users where username=?', (username,))
    store.x('delete from visitors where username=?', (username,))
    return True


async def sweep():
    """到时的体验账号全部清掉（服务重启前没清的也算：visitors 里过期的，加上没有登记的 try_ 账号）。"""
    now = time.time()
    gone = [r['username'] for r in store.q('select username from visitors where expires<?', (now,))]
    gone += [r['username'] for r in store.q("select username from users where substr(username, 1, 4)=? and username!=? and role='student' "
                                            "and pw='!' and username not in (select username from visitors)", (PREFIX, TEACHER))]
    for u in gone:
        await purge(u)
    return len(gone)


async def _sweeper():
    while True:
        try:
            await sweep()
        except Exception:                                  # noqa: BLE001
            log.exception(_tr('免登录体验：清理失败'))
        await asyncio.sleep(max(1.0, _num('VF_VISITOR_SWEEP_S', 30)))


def _start_sweeper():
    t = _state['task']
    if t is None or t.done():
        _state['task'] = asyncio.create_task(_sweeper())


# ---------------------------------------------------------------- 接口
def register(app, mgr):
    from .. import tenancy
    on = os.environ.get('VF_VISITOR') == '1'
    if on and (mgr.desktop or tenancy.saas()):
        log.warning(_tr('免登录体验（VF_VISITOR=1）只在自部署服务器上可用，桌面客户端和 SaaS 里不打开'))
        on = False
    _state['on'] = on
    if not on:
        return
    store.x('create table if not exists visitors(username text primary key, ip text, created text, expires real)')
    _state['cid'] = _ensure_class()
    _state['pool'] = getattr(app.state, 'teach_pool', None)
    mgr.on_start = [*getattr(mgr, 'on_start', []), _start_sweeper]
    log.info(_tr('免登录体验已打开：每次 %s 分钟，同时最多 %s 个'), minutes(), int(_num('VF_VISITOR_MAX', 20)))

    @app.post('/api/visitor/start')
    async def start(request: Request):
        """开始免登录体验 → {token, user, expires, minutes}（和 /api/login 一样带令牌）。不用登录。"""
        from .. import plugins
        _start_sweeper()
        ip = client_ip(request)
        now = time.time()
        async with _lock:
            cool = _num('VF_VISITOR_COOLDOWN_S', 20)
            if cool > 0 and now - _last_start.get(ip, 0) < cool:
                raise HTTPException(429, _tr('刚开始过一次体验：请 {s} 秒后再试', s=int(cool - (now - _last_start.get(ip, 0))) + 1))
            await sweep()
            live = store.q('select ip from visitors where expires>=?', (now,))
            mx, per_ip = int(_num('VF_VISITOR_MAX', 20)), int(_num('VF_VISITOR_PER_IP', 2))
            if len(live) >= mx:
                raise HTTPException(503, _tr('体验名额已满（同时最多 {n} 人）：请过几分钟再试', n=mx))
            if sum(1 for r in live if r['ip'] == ip) >= per_ip:
                raise HTTPException(429, _tr('同一个网络地址已经有 {n} 个体验在进行：先在那边点"结束体验"，或等它到时', n=per_ip))
            username = PREFIX + secrets.token_hex(4)
            while store.q('select 1 from users where username=?', (username,), one=True):
                username = PREFIX + secrets.token_hex(4)
            store.x('insert into users(username,name,role,pw,created) values(?,?,?,?,?)',
                    (username, _tr('访客 {n}', n=username[-4:].upper()), 'student', '!', store.now()))
            db.x('insert into class_members(class_id,username,created) values(?,?,?)', (_state['cid'], username, store.now()))
            m = minutes()
            exp = now + m * 60
            store.x('insert into visitors(username, ip, created, expires) values(?,?,?,?)', (username, ip, store.now(), exp))
            _last_start[ip] = now
            if len(_last_start) > 5000:
                _last_start.clear()
        u = store.q('select * from users where username=?', (username,), one=True)
        why = plugins.first('auth.login_block', u, ip, {'visitor': True}, default='')    # 实训版：并发席位
        if why:
            await purge(username)
            raise HTTPException(403, str(why))
        tok = store.make_session(username, hours=m / 60, ip=ip, agent=request.headers.get('user-agent', ''))
        plugins.call('auth.login', u, ip, {'visitor': True})
        store.audit(username, 'LOGIN', '/api/visitor/start', 200, _tr('免登录体验'), ip)
        return {'token': tok, 'user': {'username': username, 'name': u['name'], 'role': 'student'}, 'expires': int(exp), 'minutes': m}

    @app.post('/api/me/visitor/end')
    async def end(request: Request):
        """结束体验：马上删掉这个体验账号和它的沙箱、提交。"""
        u = request.state.user
        if not is_visitor(u):
            raise HTTPException(400, _tr('这不是体验账号'))
        await purge(u['username'])
        return {'ok': True}


def deny(u, method, path):
    """教学角色范围（teach.guard）之外，体验账号另外不能用的接口。返回拒绝原因或 None。"""
    if not is_visitor(u):
        return None
    if path == '/api/me/password':
        return _tr('体验账号没有密码，不能改')
    if path.startswith(('/api/tutor', '/api/ai/')) and os.environ.get('VF_VISITOR_AI') != '1':
        return _tr('免登录体验不能用 AI 助教')
    return None
