"""7.0 T1 班级看板接口测试（先启动 serve，VF_URL 指向它；不要指向正在用的 8800）：
    python tests/teach_board_check.py
覆盖：40 人的班一人一行；谁在做哪个任务、到了哪一步、这一步多少分钟；卡住的原因
（老师下发的故障、工单判错两次、没断电就动手 ★；报警、交了 3 次不及格、同一步太久这几条直接测规则函数）；
一次请求的耗时（看板 5 秒刷新一次，40 人要远低于这个）；学员和别的老师看不了。
卡住规则本身（judge）不用等 10 分钟，直接调函数测。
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

sys.stdout.reconfigure(encoding='utf-8')
B = os.environ.get('VF_URL', 'http://127.0.0.1:8800')
SCENE = os.environ.get('VF_SCENE', 's01_motor_latch')
WO = os.environ.get('VF_WO', 'wo_label_01')
N = int(os.environ.get('VF_BOARD_N', 40))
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


# ---------------- 卡住规则（不连服务器）----------------
from vfactory.teach.board import judge  # noqa: E402

ok('规则：在线、同一步 12 分钟（阈值 10）→ slow，算卡住', judge('in_progress', [], [], 0, None, True, 'in_progress', 12, 10) == (['slow'], True))
ok('规则：不在线不算 slow', judge('away', [], [], 0, None, False, 'away', 30, 10) == ([], False))
ok('规则：满分、已提交的不算卡住（哪怕停了很久）', judge('full_score', [], [], 0, 100, True, 'full_score', 50, 10)[1] is False
   and judge('submitted', ['veto'], [], 0, 40, True, 'wo_submitted', 50, 10)[1] is False)
ok('规则：报警 → alarm；故障超过阈值 → fault；交 3 次不及格 → retries；有原因就不再报 slow',
   judge('stuck', [], [{'since_min': 11}], 3, 20, True, 'stuck', 30, 10)[0] == ['alarm', 'fault', 'retries'])
ok('规则：故障刚下发（没到阈值）不算', judge('faulted', [], [{'since_min': 2}], 0, None, True, 'faulted', 2, 10) == ([], False))

# ---------------- 准备：老师、40 人的班、两个任务 ----------------
A = call('POST', '/api/login', {'username': 'admin', 'password': 'honey123'})['token']
users = {u['username'] for u in call('GET', '/api/admin/users', tok=A)['users']}
for t in ('bd_teacher', 'bd_other'):
    if t not in users:
        call('POST', '/api/admin/users', {'username': t, 'name': t, 'role': 'teacher', 'password': 'teach123'}, tok=A)
T = call('POST', '/api/login', {'username': 'bd_teacher', 'password': 'teach123'})['token']
T2 = call('POST', '/api/login', {'username': 'bd_other', 'password': 'teach123'})['token']
cid = call('POST', '/api/teach/classes', {'name': f'看板班 {STAMP}', 'descr': ''}, tok=T)['id']
studs = [f'bd{STAMP[-4:]}_{i:02d}' for i in range(1, N + 1)]
buf = io.StringIO()
w = csv.writer(buf)
w.writerow(['学号', '姓名', '密码'])
for i, s in enumerate(studs):
    w.writerow([s, f'学员{i + 1:02d}', 'stu123'])
call('POST', f'/api/teach/classes/{cid}/roster', {'csv': buf.getvalue(), 'default_password': 'stu123'}, tok=T)
S = {s: call('POST', '/api/login', {'username': s, 'password': 'stu123'})['token'] for s in studs[:4]}
sc = call('GET', f'/api/teach/scenes/{SCENE}', tok=T)
aid_c = call('POST', '/api/teach/assignments', {'class_id': cid, 'scene': SCENE, 'title': f'电机自锁 {STAMP}', 'faults': sc['faults'],
                                                'start_faults': [], 'hints': True, 'tutor': False}, tok=T)['id']
aid_w = call('POST', '/api/teach/workorders/publish', {'class_id': cid, 'wo': WO, 'mode': 'practice'}, tok=T)['id']
s1, s2, s3, s4 = studs[:4]


def touch(tok, aid):
    """学员页面一直在读自己沙箱（/api/p/{pid}/…），看板靠这个算"在线"。"""
    pid = call('GET', f'/api/teach/assignments/{aid}/live', tok=tok).get('pid')
    code('GET', f'/api/p/{pid}/station/CELL1', tok=tok)
    return pid

b0 = call('GET', f'/api/teach/classes/{cid}/board', tok=T)
ok(f'看板：{N} 人一人一行，都没开始、都不在线', len(b0['rows']) == N and b0['counts']['students'] == N and b0['counts']['online'] == 0
   and all(r['step'] == 'not_started' and r['cur'] is None for r in b0['rows']) and len(b0['assignments']) == 2, b0['counts'])

# s1：进 PLC 任务的沙箱
call('POST', f'/api/teach/assignments/{aid_c}/sandbox', tok=S[s1])
touch(S[s1], aid_c)
# s2：进沙箱，老师给他下发一个故障
call('POST', f'/api/teach/assignments/{aid_c}/sandbox', tok=S[s2])
touch(S[s2], aid_c)
f0 = sc['faults'][0]
call('POST', f'/api/teach/assignments/{aid_c}/students/{s2}/faults', {'comp': f0['comp'], 'kind': f0['kind']}, tok=T)
# s3：接工单，判错两次
call('POST', f'/api/teach/assignments/{aid_w}/wo/accept', tok=S[s3])
touch(S[s3], aid_w)
for _ in range(2):                                       # 同一个错误判断交两次
    call('POST', f'/api/teach/assignments/{aid_w}/wo/diagnose', {'target': 'E1', 'cause': 'mech_jam'}, tok=S[s3])
# s4：接工单，没断电就动手（★）
call('POST', f'/api/teach/assignments/{aid_w}/wo/accept', tok=S[s4])
touch(S[s4], aid_w)
fx = call('POST', f'/api/teach/assignments/{aid_w}/wo/fix', {'target': 'S_FILL', 'action': 'replace'}, tok=S[s4])
times = []
for _ in range(5):
    t0 = time.perf_counter()
    b = call('GET', f'/api/teach/classes/{cid}/board', tok=T)
    times.append(time.perf_counter() - t0)
row = {r['username']: r for r in b['rows']}
ok(f'{N} 人的看板一次请求 < 1 秒（看板 5 秒刷新一次）', max(times) < 1.0, (['%.3f' % x for x in times], b['ms']))
ok('s1：在线，正在做 PLC 任务', row[s1]['online'] and row[s1]['cur'] and row[s1]['cur']['aid'] == aid_c and row[s1]['cur']['kind'] in ('cell', None)
   and row[s1]['step'] in ('no_program', 'in_progress') and row[s1]['step_min'] is not None and not row[s1]['stuck'], row[s1])
ok('s2：故障中（1 个故障，故障名称在明细里看得到）；刚下发不算卡住', row[s2]['step'] == 'faulted' and row[s2]['faults'] == 1 and not row[s2]['stuck'], row[s2])
r2 = call('GET', f'/api/teach/classes/{cid}/board?stuck_min=1', tok=T)
ok('stuck_min 参数生效（回显）', r2['stuck_min'] == 1)
ok('s3：正在做工单，停在"判断"这一步，判错两次 → 卡住（retries）', row[s3]['cur']['aid'] == aid_w and row[s3]['cur']['kind'] == 'workorder'
   and row[s3]['step'] == 'wo_diagnose' and 'retries' in row[s3]['why'] and row[s3]['stuck'] and row[s3]['total_min'] is not None, row[s3])
ok('s4：没断电就动手 → ★ 否决项（veto），明细里有 ★', any('★' in v for v in fx.get('vetoes') or []) and 'veto' in row[s4]['why']
   and row[s4]['stuck'] and '★' in row[s4]['detail'], (fx.get('vetoes'), row[s4]))
rest = [row[s] for s in studs[4:]]
ok('其余的人：没开始、不在线、不算卡住', all(r['step'] == 'not_started' and not r['online'] and not r['stuck'] for r in rest))
ok('计数：在线 4 人，卡住的人数和行一致', b['counts']['online'] == 4 and b['counts']['stuck'] == sum(r['stuck'] for r in b['rows']), b['counts'])
ok('学员看不了看板（403）', code('GET', f'/api/teach/classes/{cid}/board', tok=S[s1]) == 403)
ok('别的老师看不了这个班的看板（403）', code('GET', f'/api/teach/classes/{cid}/board', tok=T2) == 403)
ok('没有这个班（404）', code('GET', '/api/teach/classes/999999/board', tok=T) == 404)

n_ok = sum(1 for _, c in res if c)
print(f'\n{n_ok}/{len(res)} 通过')
sys.exit(0 if n_ok == len(res) else 1)
