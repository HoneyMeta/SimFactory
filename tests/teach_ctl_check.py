"""7.0 T5 远程设故障、T6 课堂控制的接口测试（先启动 serve，VF_URL 指向它；不要指向正在用的 8800）：
    python tests/teach_ctl_check.py
覆盖：
  T5 编号故障开关（电路网表 fault_points）给一个人设、撤；发给全班（开着沙箱的马上生效，没开的排队、进沙箱时注入）；
     每人不同（按作业 + 第几轮 + 学员确定地分配，本地重算和服务器一致，40 人分 6 个故障最多差 1 个）；
     注入不写进学员能看到的日志；场景故障清单；工单任务不能远程设；下发到学员能看到 < 3 秒。
  T6 全班暂停（沙箱停住、学员写操作被挡、暂停中才进来的也停住）、继续；广播老师沙箱（本班学员只读能进、不能写，别的班不能进）、
     停止广播；重置全班沙箱（故障清掉、没开始的跳过）；学员和别的老师不能操作。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import i18n_pin  # noqa: E402,F401
import csv
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections import Counter

sys.stdout.reconfigure(encoding='utf-8')
B = os.environ.get('VF_URL', 'http://127.0.0.1:8800')
CELL = os.environ.get('VF_SCENE', 's01_motor_latch')
CKT = os.environ.get('VF_CKT_SCENE', 'circuit_fwd_rev')
WO = os.environ.get('VF_WO', 'wo_label_01')
N = int(os.environ.get('VF_CTL_N', 40))
res = []
STAMP = time.strftime('%m%d%H%M%S')


def call(method, url, body=None, tok='', timeout=300):
    r = urllib.request.Request(B + url, method=method, data=json.dumps(body).encode() if body is not None else None,
                               headers={'Content-Type': 'application/json', **({'Authorization': 'Bearer ' + tok} if tok else {})})
    with urllib.request.urlopen(r, timeout=timeout) as f:
        d = f.read()
        return json.loads(d) if d else None


def code(method, url, body=None, tok=''):
    try:
        call(method, url, body, tok)
        return 200
    except urllib.error.HTTPError as e:
        return e.code


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:400], flush=True)


# ---------------- 每人不同的分配（不连服务器）----------------
from vfactory.teach.classctl import spread  # noqa: E402

us = [f'u{i:02d}' for i in range(40)]
pool6 = [{'k': i} for i in range(6)]
p1, p1b, p2 = spread(7, 1, us, pool6), spread(7, 1, list(reversed(us)), pool6), spread(7, 2, us, pool6)
cnt = Counter(p1[u]['k'] for u in us)
ok('分配：同样的作业、轮次、学员 → 同样的结果（和名单顺序无关）', p1 == p1b)
ok('分配：40 人分 6 个故障，每个故障 6 或 7 人', sorted(cnt.values()) == [6, 6, 7, 7, 7, 7], cnt)
ok('分配：人数不超过故障数 → 人人不同；换一轮结果不同', len({spread(7, 3, us[:6], pool6)[u]['k'] for u in us[:6]}) == 6 and p1 != p2)

# ---------------- 准备：老师、40 人的班、一个电路任务、一个 PLC 任务、一个工单 ----------------
A = call('POST', '/api/login', {'username': 'admin', 'password': 'honey123'})['token']
users = {u['username'] for u in call('GET', '/api/admin/users', tok=A)['users']}
for t in ('ct_teacher', 'ct_other'):
    if t not in users:
        call('POST', '/api/admin/users', {'username': t, 'name': t, 'role': 'teacher', 'password': 'teach123'}, tok=A)
T = call('POST', '/api/login', {'username': 'ct_teacher', 'password': 'teach123'})['token']
T2 = call('POST', '/api/login', {'username': 'ct_other', 'password': 'teach123'})['token']


def roster(cid, names):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(['学号', '姓名', '密码'])
    for i, s in enumerate(names):
        w.writerow([s, f'学员{i + 1:02d}', 'stu123'])
    call('POST', f'/api/teach/classes/{cid}/roster', {'csv': buf.getvalue(), 'default_password': 'stu123'}, tok=T)


cid = call('POST', '/api/teach/classes', {'name': f'课堂控制班 {STAMP}', 'descr': ''}, tok=T)['id']
studs = [f'ct{STAMP[-4:]}_{i:02d}' for i in range(1, N + 1)]
roster(cid, studs)
cid2 = call('POST', '/api/teach/classes', {'name': f'隔壁班 {STAMP}', 'descr': ''}, tok=T)['id']
xstu = f'cx{STAMP[-4:]}_01'
roster(cid2, [xstu])
S = {s: call('POST', '/api/login', {'username': s, 'password': 'stu123'})['token'] for s in studs[:9]}
SX = call('POST', '/api/login', {'username': xstu, 'password': 'stu123'})['token']
aid_k = call('POST', '/api/teach/assignments', {'class_id': cid, 'scene': CKT, 'title': f'正反转排故 {STAMP}', 'faults': [], 'start_faults': [],
                                                'hints': True, 'tutor': False}, tok=T)['id']
sc = call('GET', f'/api/teach/scenes/{CELL}', tok=T)
aid_c = call('POST', '/api/teach/assignments', {'class_id': cid, 'scene': CELL, 'title': f'电机自锁 {STAMP}', 'faults': sc['faults'],
                                                'start_faults': [], 'hints': True, 'tutor': False}, tok=T)['id']
aid_w = call('POST', '/api/teach/workorders/publish', {'class_id': cid, 'wo': WO, 'mode': 'practice'}, tok=T)['id']
s1, s2, s3, s4, s5, s6, s7, s8, s9 = studs[:9]
pids = {}
for s in (s1, s2, s3, s4, s5):
    pids[s] = call('POST', f'/api/teach/assignments/{aid_k}/sandbox', tok=S[s])['pid']
bid = call('POST', f'/api/teach/assignments/{aid_k}/sandbox', tok=S[s1])['bid']


def ckt_faults(s):
    """学员沙箱里电路真正生效的故障（老师读学员沙箱：只读放行）。"""
    r = call('GET', f'/api/p/{pids[s]}/cells/{bid}/circuit/faults?comp=EC1', tok=T)
    return sorted(f.get('point') for f in r['active'] if f.get('point') is not None)


def menu(aid, user=''):
    return call('GET', f'/api/teach/assignments/{aid}/faults/menu' + (f'?user={user}' if user else ''), tok=T)


# ---------------- T5：编号故障开关 ----------------
m0 = menu(aid_k)
pts = m0['points']
ok('电路任务：编号故障开关 1–6（来自网表 fault_points），全班 40 人', [p['no'] for p in pts] == [1, 2, 3, 4, 5, 6]
   and all(p['kind'] == f"circuit:point@{p['no']}" and p['comp'] == 'EC1' and p['symptom'] for p in pts) and m0['students'] == N, pts[:2])
t0 = time.perf_counter()
r = call('POST', f'/api/teach/assignments/{aid_k}/faults/dispatch', {'users': [s1], 'point': 3}, tok=T)
lv = call('GET', f'/api/teach/assignments/{aid_k}/live', tok=S[s1])
dt = time.perf_counter() - t0
ok('给一个人设 3 号故障：马上生效（电路里真有、学员端 live 看得到），< 3 秒', len(r['applied']) == 1 and ckt_faults(s1) == [3]
   and lv['faults_active'] == 1 and dt < 3, (r, dt))
m1 = menu(aid_k, s1)
ok('这个学员的开关状态：3 号亮', m1['active'] == [{'comp': 'EC1', 'kind': 'circuit:point@3'}] and m1['sandbox'] == 'running', m1['active'])
ev = call('GET', f'/api/p/{pids[s1]}/events?limit=500', tok=T)
evc = call('GET', f'/api/p/{pids[s1]}/cells/{bid}/circuit/events', tok=S[s1])['events']
ok('注入是悄悄的：工厂日志里没有"注入故障"，学员读电路事件看不到注入', not any('circuit:point' in str(e.get('msg')) or '注入' in str(e.get('msg')) for e in ev)
   and not any(e['kind'] == 'fault_inject' for e in evc), [e.get('msg') for e in ev][-3:])
again = call('POST', f'/api/teach/assignments/{aid_k}/faults/dispatch', {'users': [s1], 'point': 3}, tok=T)
ok('同一个故障再设一次：报"本来就有"，不重复', len(again['already']) == 1 and not again['applied'])
call('POST', f'/api/teach/assignments/{aid_k}/faults/clear', {'users': [s1], 'comp': 'EC1', 'kind': 'circuit:point@3'}, tok=T)
ok('再点一次撤掉：电路里没了，开关不亮', ckt_faults(s1) == [] and menu(aid_k, s1)['active'] == [])

# ---------------- T5：发给全班（开着的马上生效，没开的排队）----------------
r = call('POST', f'/api/teach/assignments/{aid_k}/faults/dispatch', {'point': 1}, tok=T)
ok(f'1 号发给全班：开着沙箱的 5 人马上生效，{N - 5} 人排队，用时 < 3 秒', len(r['applied']) == 5 and len(r['queued']) == N - 5 and not r['failed']
   and r['ms'] < 3000 and all(ckt_faults(s) == [1] for s in (s1, s2, s3, s4, s5)), {k: len(v) if isinstance(v, list) else v for k, v in r.items()})
mc = menu(aid_k)
ok('全班视图：1 号 5 人有，排队 35 个', mc['active'].get('EC1|circuit:point@1') == 5 and mc['queued'] == N - 5, (mc['active'], mc['queued']))
pids[s6] = call('POST', f'/api/teach/assignments/{aid_k}/sandbox', tok=S[s6])['pid']
ok('排队的学员进沙箱时故障生效，排队清掉', ckt_faults(s6) == [1] and menu(aid_k, s6)['queued'] == [] and menu(aid_k)['queued'] == N - 6)
call('POST', f'/api/teach/assignments/{aid_k}/faults/clear', {}, tok=T)
mc = menu(aid_k)
ok('清除全班：都没了，排队的也取消', not mc['active'] and mc['queued'] == 0 and all(ckt_faults(s) == [] for s in (s1, s6)), mc)

# ---------------- T5：每人不同 ----------------
pool = [{'comp': p['comp'], 'kind': p['kind']} for p in pts]
rv = call('POST', f'/api/teach/assignments/{aid_k}/faults/dispatch', {'vary': True, 'pool': pool}, tok=T)
got = {x['username']: x['kind'] for x in rv['applied'] + rv['queued'] + rv['already']}
rnd = int(rv['batch'][1:])
mine = {u: p['kind'] for u, p in spread(aid_k, rnd, studs, pts).items()}
c2 = Counter(got.values())
ok('每人不同：40 人都分到，6 个故障每个 6–7 人；本地按"作业 + 轮次 + 学员"重算和服务器一致（复评能复现）',
   len(got) == N and max(c2.values()) - min(c2.values()) <= 1 and got == mine and rv['batch'].startswith('v'), (rv['batch'], c2))
ok('每人不同：开着沙箱的 6 人电路里就是分到的那个', all(ckt_faults(s) == [int(got[s].split('@')[1])] for s in (s1, s2, s3, s4, s5, s6)))
call('POST', f'/api/teach/assignments/{aid_k}/faults/clear', {}, tok=T)
r5 = call('POST', f'/api/teach/assignments/{aid_k}/faults/dispatch', {'vary': True, 'users': [s1, s2, s3, s4, s5]}, tok=T)
ok('5 个人从 6 个里分：人人不同（不给 pool 时用全部故障开关）', len({x['kind'] for x in r5['applied']}) == 5 and len(r5['applied']) == 5, r5['applied'])
call('POST', f'/api/teach/assignments/{aid_k}/faults/clear', {}, tok=T)

# ---------------- T5：场景故障清单（PLC 任务）、工单任务 ----------------
pc8 = call('POST', f'/api/teach/assignments/{aid_c}/sandbox', tok=S[s8])['pid']
mk = menu(aid_c, s8)
f0 = mk['faults'][0] if mk['faults'] else None
rc = call('POST', f'/api/teach/assignments/{aid_c}/faults/dispatch', {'users': [s8], 'comp': f0['comp'], 'kind': f0['kind']}, tok=T) if f0 else {}
ev8 = call('GET', f'/api/p/{pc8}/events?limit=500', tok=T)
ok('PLC 任务：场景故障清单能设（没有故障开关），学员沙箱里生效，日志里不写', f0 and not mk['points'] and len(rc.get('applied') or []) == 1
   and menu(aid_c, s8)['active'] == [{'comp': f0['comp'], 'kind': f0['kind']}] and not any('注入' in str(e.get('msg')) for e in ev8), (f0, rc))
call('POST', f'/api/teach/assignments/{aid_c}/faults/clear', {'users': [s8]}, tok=T)
ok('工单任务不能远程设故障（400）', code('POST', f'/api/teach/assignments/{aid_w}/faults/dispatch', {'point': 1}, tok=T) == 400)
ok('不在清单里的故障、不存在的开关、不在班里的账号：400 / 400 / 404',
   code('POST', f'/api/teach/assignments/{aid_k}/faults/dispatch', {'comp': 'EC1', 'kind': 'circuit:open_wire@C3'}, tok=T) == 400
   and code('POST', f'/api/teach/assignments/{aid_k}/faults/dispatch', {'point': 99}, tok=T) == 400
   and code('POST', f'/api/teach/assignments/{aid_k}/faults/dispatch', {'point': 1, 'users': [xstu]}, tok=T) == 404)

# ---------------- T6：全班暂停 ----------------
st = lambda s, pid=None: call('GET', f'/api/p/{pid or pids[s]}/status', tok=T)   # noqa: E731
t0 = time.perf_counter()
rp = call('POST', f'/api/teach/classes/{cid}/control', {'action': 'pause'}, tok=T)
lv = call('GET', f'/api/teach/assignments/{aid_k}/live', tok=S[s1])
dt = time.perf_counter() - t0
ok('全班暂停：班上开着的沙箱都停住（6 个电路 + 1 个 PLC），学员端 live 里 paused，< 3 秒', rp['n'] == 7 and lv['ctl']['paused']
   and all(st(s)['paused'] for s in (s1, s2, s6)) and st(s8, pc8)['paused'] and dt < 3, (rp, dt))
ok('暂停中学员不能自己点继续（写操作 403），只读照常', code('POST', f'/api/p/{pids[s1]}/sim', {'paused': False}, tok=S[s1]) == 403
   and code('GET', f'/api/p/{pids[s1]}/status', tok=S[s1]) == 200)
pids[s7] = call('POST', f'/api/teach/assignments/{aid_k}/sandbox', tok=S[s7])['pid']
ok('暂停中才进沙箱的学员：沙箱也停住', st(s7)['paused'])
rr = call('POST', f'/api/teach/classes/{cid}/control', {'action': 'resume'}, tok=T)
ok('继续：恢复 8 个沙箱，学员能操作了', rr['n'] == 8 and not any(st(s)['paused'] for s in (s1, s6, s7)) and not st(s8, pc8)['paused']
   and not call('GET', f'/api/teach/assignments/{aid_k}/live', tok=S[s1])['ctl']['paused']
   and code('POST', f'/api/p/{pids[s1]}/sim', {'paused': False}, tok=S[s1]) == 200, rr)

# ---------------- T6：广播老师沙箱 ----------------
rb = call('POST', f'/api/teach/classes/{cid}/control', {'action': 'broadcast', 'aid': aid_k}, tok=T)
bp = rb['broadcast']['pid']
lv = call('GET', f'/api/teach/assignments/{aid_c}/live', tok=S[s8])
ok('广播：老师自己的试做沙箱，全班学员（别的任务里的也是）live 里看到广播', bp.startswith('sb-') and 'ct_teacher' in bp
   and lv['ctl']['broadcast']['pid'] == bp and rb['broadcast']['aid'] == aid_k, rb['broadcast'])
ok('本班学员能只读进老师沙箱（GET 200），不能写（403）', code('GET', f'/api/p/{bp}/status', tok=S[s9]) == 200
   and code('GET', f'/api/p/{bp}/cells/{bid}/circuit?comp=EC1', tok=S[s9]) == 200
   and code('POST', f'/api/p/{bp}/sim', {'paused': True}, tok=S[s9]) == 403)
ok('别的班的学员进不了（403）', code('GET', f'/api/p/{bp}/status', tok=SX) == 403)
rs = call('POST', f'/api/teach/classes/{cid}/control', {'action': 'stop_broadcast'}, tok=T)
ok('停止广播：live 里没有广播；学员端切回去之前（宽限几秒）还能读，不弹错', call('GET', f'/api/teach/assignments/{aid_k}/live', tok=S[s1])['ctl']['broadcast'] is None
   and code('GET', f'/api/p/{bp}/status', tok=S[s9]) == 200 and code('POST', f'/api/p/{bp}/sim', {'paused': True}, tok=S[s9]) == 403, rs.get('grace_s'))
time.sleep(rs['grace_s'] + 0.5)
ok('宽限过后学员再进老师沙箱 403', code('GET', f'/api/p/{bp}/status', tok=S[s9]) == 403)

# ---------------- T6：重置全班沙箱 ----------------
call('POST', f'/api/teach/assignments/{aid_k}/faults/dispatch', {'users': [s1, s2], 'point': 2}, tok=T)
call('POST', f'/api/teach/assignments/{aid_k}/faults/dispatch', {'users': [s9], 'point': 2}, tok=T)        # s9 没开沙箱：排队
rz = call('POST', f'/api/teach/classes/{cid}/control', {'action': 'reset', 'aid': aid_k}, tok=T)
ok('重置全班：开着的 7 人重置，没开始的跳过，故障清掉、排队取消', sorted(rz['reset']) == sorted([s1, s2, s3, s4, s5, s6, s7])
   and len(rz['skipped']) == N - 7 and all(x['why'] == 'not_started' for x in rz['skipped'])
   and ckt_faults(s1) == [] and ckt_faults(s2) == [] and not menu(aid_k)['active'] and menu(aid_k)['queued'] == 0, {k: rz[k] for k in ('reset', 'reset_cold', 'ms')})

# ---------------- 权限 ----------------
ok('学员不能操作课堂控制、不能下发故障（403）', code('POST', f'/api/teach/classes/{cid}/control', {'action': 'pause'}, tok=S[s1]) == 403
   and code('POST', f'/api/teach/assignments/{aid_k}/faults/dispatch', {'point': 1}, tok=S[s1]) == 403
   and code('GET', f'/api/teach/assignments/{aid_k}/faults/menu', tok=S[s1]) == 403)
ok('别的老师不能操作这个班（403）', code('POST', f'/api/teach/classes/{cid}/control', {'action': 'pause'}, tok=T2) == 403
   and code('POST', f'/api/teach/assignments/{aid_k}/faults/dispatch', {'point': 1}, tok=T2) == 403)
ok('不认识的操作 400', code('POST', f'/api/teach/classes/{cid}/control', {'action': 'boom'}, tok=T) == 400)

n_ok = sum(1 for _, c in res if c)
print(f'\n{n_ok}/{len(res)} 通过')
sys.exit(0 if n_ok == len(res) else 1)
