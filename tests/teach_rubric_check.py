"""7.0 T3 调评分权重、改分留痕的接口测试（先启动 serve，VF_URL 指向它；不要指向正在用的 8800）：
    python tests/teach_rubric_check.py
覆盖：
  重算公式（不连服务器）：权重不变分数不变；改权重按比例换算；改回默认精确复原；细则以外的扣分保留；课程明细里 got 是实测值不能当得分；
     工单明细（got/points/value）；考试否决仍 0 分；客户端自报的分不重算。
  接口：评分项和默认权重；改权重要写原因、权重校验、学员和别的老师不能改；已评的按新权重重算（老师改过的分不动），以后交的也按新权重算；
     恢复默认分数复原；改分要写原因（改自动分、改上次改的分），恢复自动分自动记原因；改分记录（接口、学员提交里、成绩册 Excel 第三张表）；
     排故工单改权重（工单进度里的分数同步）。
  纸质评分表：空白表、学员表（得分、扣分原因、改分和原因、总评）、全班每人一页、工单表（★ 否决项）、权限、带 token 的链接直接打开、英文。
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
CELL = os.environ.get('VF_SCENE', 's01_motor_latch')
WO = os.environ.get('VF_WO', 'wo_label_01')
res = []
STAMP = time.strftime('%m%d%H%M%S')


def call(method, url, body=None, tok='', timeout=300, raw=False):
    r = urllib.request.Request(B + url, method=method, data=json.dumps(body).encode() if body is not None else None,
                               headers={'Content-Type': 'application/json', **({'Authorization': 'Bearer ' + tok} if tok else {})})
    with urllib.request.urlopen(r, timeout=timeout) as f:
        d = f.read()
        if raw:
            return d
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


def got_of(d):
    for k in ('score', 'points', 'pts'):
        if isinstance(d.get(k), (int, float)):
            return float(d[k])
    return float(d.get('got') or 0) if d.get('kind') == 'wo' else 0.0


def expect(view, weights):
    """本地按公式算：提交（sub_view）按新权重的自动分。"""
    det = view['details']
    raw, mx = float(view['raw']['score']), float(view['raw']['max'])
    w0 = {d['key']: float(d.get('weight0', d['weight'])) for d in det}
    g0 = {d['key']: float(d['got0']) if 'got0' in d else got_of(d) for d in det}
    w1 = {k: float((weights or {}).get(k, w0[k])) for k in w0}
    g1 = {k: (g0[k] * w1[k] / w0[k] if w0[k] > 0 else 0.0) for k in w0}
    m1 = mx - sum(float(d['weight']) for d in det) + sum(w1.values())     # 当前的满分、得分（可能已经重算过）换成新权重的
    r1 = raw - sum(got_of(d) for d in det) + sum(g1.values())
    return round(max(0.0, min(100.0, r1 / m1 * 100)), 1)


# ---------------- 重算公式（不连服务器）----------------
from vfactory.teach.rubric import regrade  # noqa: E402

det = {'max': 100, 'raw_score': 40, 'details': [{'key': 'a', 'weight': 40, 'score': 40, 'ok': True}, {'key': 'b', 'weight': 60, 'score': 0, 'ok': False}]}
r0 = regrade(det, 40.0, None)
r1 = regrade(det, 40.0, {'b': 20})
r2 = regrade(r1[1], r1[0], None)
r3 = regrade(r1[1], r1[0], {'a': 10})
ok('公式：权重不变 → 分数不变', r0[0] == 40.0, r0[0])
ok('公式：没拿分的一项权重 60 → 20，40/60 = 66.7', r1[0] == 66.7 and r1[1]['details'][1]['weight'] == 20 and r1[1]['max'] == 60, (r1[0], r1[1]['max']))
ok('公式：改回默认精确复原（从 weight0/got0 算，不越算越偏）', r2[0] == 40.0 and r2[1]['details'][1]['weight'] == 60 and r2[1]['details'][0]['score'] == 40, r2[0])
ok('公式：再改一次从原始权重算（a 10、b 60 → 10/70）', r3[0] == 14.3, r3[0])
det2 = {'max': 100, 'raw_score': 30, 'details': [{'key': 'a', 'weight': 40, 'score': 40, 'ok': True}, {'key': 'b', 'weight': 60, 'score': 0, 'ok': False}]}
ok('公式：细则以外的扣分（-10）保留：a 40 → 80，(80-10)/140 = 50', regrade(det2, 30.0, {'a': 80})[0] == 50.0, regrade(det2, 30.0, {'a': 80})[0])
det3 = {'max': 50, 'raw_score': 30, 'details': [{'key': 'k1', 'weight': 30, 'score': 30, 'pts': 30, 'got': 812.5, 'ok': True},
                                                {'key': 'k2', 'weight': 20, 'score': 0, 'pts': 0, 'got': 3, 'ok': False}]}
r = regrade(det3, 60.0, {'k1': 60})
ok('公式：课程明细里 got 是实测值，不当得分、也不改', r[0] == 75.0 and r[1]['details'][0]['got'] == 812.5 and r[1]['details'][0]['pts'] == 60, (r[0], r[1]['details'][0]))
det4 = {'max': 100, 'raw_score': 47.5, 'details': [{'key': 'diagnose', 'kind': 'wo', 'weight': 25, 'got': 12.5, 'points': 12.5, 'value': 12.5},
                                                   {'key': 'time', 'kind': 'wo', 'weight': 75, 'got': 35, 'points': 35, 'value': 35}]}
r = regrade(det4, 47.5, {'diagnose': 50})
ok('公式：工单明细 got/points/value 一起换算（60/125 = 48）', r[0] == 48.0 and r[1]['details'][0]['got'] == 25 and r[1]['details'][0]['value'] == 25, (r[0], r[1]['details'][0]))
ok('公式：考试否决仍 0 分', regrade({**det4, 'veto_fail': True, 'raw_score': 0}, 0.0, {'diagnose': 50})[0] == 0.0)
ok('公式：客户端自报的分不重算', regrade({**det, 'client_reported': True}, 40.0, {'b': 20}) is None)

# ---------------- 准备：老师、3 人的班、PLC 任务 ----------------
A = call('POST', '/api/login', {'username': 'admin', 'password': 'honey123'})['token']
users = {u['username'] for u in call('GET', '/api/admin/users', tok=A)['users']}
for t in ('rb_teacher', 'rb_other'):
    if t not in users:
        call('POST', '/api/admin/users', {'username': t, 'name': t + '老师', 'role': 'teacher', 'password': 'teach123'}, tok=A)
T = call('POST', '/api/login', {'username': 'rb_teacher', 'password': 'teach123'})['token']
T2 = call('POST', '/api/login', {'username': 'rb_other', 'password': 'teach123'})['token']
cid = call('POST', '/api/teach/classes', {'name': f'评分班 {STAMP}', 'descr': ''}, tok=T)['id']
studs = [f'rb{STAMP[-4:]}_{i:02d}' for i in range(1, 4)]
buf = io.StringIO()
w = csv.writer(buf)
w.writerow(['学号', '姓名', '密码'])
for i, s in enumerate(studs):
    w.writerow([s, f'学员{i + 1:02d}', 'stu123'])
call('POST', f'/api/teach/classes/{cid}/roster', {'csv': buf.getvalue(), 'default_password': 'stu123'}, tok=T)
S = {s: call('POST', '/api/login', {'username': s, 'password': 'stu123'})['token'] for s in studs}
s1, s2, s3 = studs
detail = call('GET', f'/api/teach/scenes/{CELL}', tok=T)
ref = detail['reference']
ref_st = ref.get('st') if isinstance(ref, dict) and 'st' in ref else ref
lines = ref_st['source'].split('\n')
broken = {**ref_st, 'source': '\n'.join(ln if i < len(lines) // 2 or ':=' not in ln else '(* ' + ln.replace('*)', '') + ' *)' for i, ln in enumerate(lines))}
aid = call('POST', '/api/teach/assignments', {'class_id': cid, 'scene': CELL, 'title': f'评分权重 {STAMP}', 'faults': [], 'start_faults': [],
                                             'hints': True, 'tutor': False}, tok=T)['id']
sub = {}
for u, prog in ((s1, ref_st), (s2, broken)):
    sb = call('POST', f'/api/teach/assignments/{aid}/sandbox', tok=S[u])
    call('POST', f"/api/p/{sb['pid']}/cells/CELL1/program/download", {'program': prog}, tok=S[u])
    sub[u] = call('POST', f'/api/teach/assignments/{aid}/submit', {}, tok=S[u])
print(f"   提交：{s1} {sub[s1]['score']}，{s2} {sub[s2]['score']}")
ok('准备：参考答案满分、改坏的程序部分得分', sub[s1]['score'] == 100 and sub[s2]['score'] is not None and sub[s2]['score'] < 100, (sub[s1]['score'], sub[s2]['score']))


def subs_of(u, a=None):
    return call('GET', f'/api/teach/assignments/{a or aid}/submissions?username={u}', tok=T)


# ---------------- 评分项、权限、校验 ----------------
rb = call('GET', f'/api/teach/assignments/{aid}/rubric', tok=T)
keys = [r['key'] for r in rb['rules']]
ok('评分项 = 场景的评分规则，默认权重', keys == [r['key'] for r in sub[s1]['details']] and all(r['weight'] == r['weight0'] for r in rb['rules'])
   and rb['custom'] is False and rb['submissions'] == 2, (keys, rb['total0'], rb['submissions']))
ok('学员、别的老师不能看也不能改评分权重', code('GET', f'/api/teach/assignments/{aid}/rubric', tok=S[s1]) == 403
   and code('PUT', f'/api/teach/assignments/{aid}/rubric', {'weights': {keys[0]: 1}, 'reason': 'x'}, tok=S[s1]) == 403
   and code('PUT', f'/api/teach/assignments/{aid}/rubric', {'weights': {keys[0]: 1}, 'reason': 'x'}, tok=T2) == 403)
ok('改权重不写原因：不让改', code('PUT', f'/api/teach/assignments/{aid}/rubric', {'weights': {keys[0]: 1}}, tok=T) == 400)
ok('权重校验：没有的评分项、负数、全是 0', code('PUT', f'/api/teach/assignments/{aid}/rubric', {'weights': {'nope': 1}, 'reason': 'x'}, tok=T) == 400
   and code('PUT', f'/api/teach/assignments/{aid}/rubric', {'weights': {keys[0]: -1}, 'reason': 'x'}, tok=T) == 400
   and code('PUT', f'/api/teach/assignments/{aid}/rubric', {'weights': {k: 0 for k in keys}, 'reason': 'x'}, tok=T) == 400)

# ---------------- 改分要写原因 ----------------
sid1, sid2 = sub[s1]['id'], sub[s2]['id']
ok('改自动分不写原因：不让改', code('POST', f'/api/teach/submissions/{sid1}/review', {'score': 95, 'comment': '注释太少'}, tok=T) == 400)
rv = call('POST', f'/api/teach/submissions/{sid1}/review', {'score': 95, 'comment': '注释太少', 'reason': '程序没写注释，按规范扣 5 分'}, tok=T)
ok('写了原因能改分', rv['score'] == 95 and rv['override_score'] == 95, rv['score'])
ok('再改上次改的分也要原因', code('POST', f'/api/teach/submissions/{sid1}/review', {'score': 90}, tok=T) == 400)
ok('只改评语不用原因', code('POST', f'/api/teach/submissions/{sid1}/review', {'comment': '注释太少，变量名也要规范'}, tok=T) == 200)

# ---------------- 改权重：已评的重算 ----------------
v2 = subs_of(s2)[0]
passed = [d for d in v2['details'] if got_of(d) > 0]
k = (passed or v2['details'])[0]['key']
w0 = next(r['weight0'] for r in rb['rules'] if r['key'] == k)
W = {k: w0 * 3}
exp2 = expect(v2, W)
t0 = time.time()
pr = call('PUT', f'/api/teach/assignments/{aid}/rubric', {'weights': W, 'reason': '这次侧重自锁'}, tok=T)
ms = (time.time() - t0) * 1000
v2b = subs_of(s2)[0]
v1b = subs_of(s1)[0]
print(f'   改 {k} 权重 {w0} → {w0 * 3}：{s2} 自动分 {v2["auto_score"]} → {v2b["auto_score"]}（本地算 {exp2}），{ms:.0f} ms')
ok('改权重：两份提交都重算', pr['ok'] and pr['regraded'] == 2 and pr['custom'] is True, pr)
ok('改权重：自动分 = 本地按公式算的', abs(v2b['auto_score'] - exp2) < 0.06 and (exp2 == v2['auto_score'] or pr['changed'] >= 1), (v2b['auto_score'], exp2))
ok('改权重：明细里这一项的权重变了，原权重留着', next(d for d in v2b['details'] if d['key'] == k)['weight'] == w0 * 3
   and next(d for d in v2b['details'] if d['key'] == k)['weight0'] == w0)
ok('改权重：满分的还是满分；老师改过的分不动（95）', v1b['auto_score'] == 100 and v1b['score'] == 95, (v1b['auto_score'], v1b['score']))
rb2 = call('GET', f'/api/teach/assignments/{aid}/rubric', tok=T)
ok('评分项显示新权重和合计', rb2['custom'] and next(r for r in rb2['rules'] if r['key'] == k)['weight'] == w0 * 3
   and abs(rb2['total'] - (rb['total0'] + 2 * w0)) < 1e-6, (rb2['total'], rb2['total0']))
pg = call('GET', f'/api/teach/assignments/{aid}/progress', tok=T)
row2 = next(r for r in pg['rows'] if r['username'] == s2)
ok('进度里的最高分跟着变', abs(row2['best'] - exp2) < 0.06, (row2['best'], exp2))

# ---------------- 以后交的也按新权重 ----------------
again = call('POST', f'/api/teach/assignments/{aid}/submit', {}, tok=S[s2])
ok('改权重以后交的：按新权重算（和重算的一致）', abs(again['score'] - exp2) < 0.06 and next(d for d in again['details'] if d['key'] == k)['weight'] == w0 * 3,
   (again['score'], exp2))
mine = call('GET', f'/api/teach/assignments/{aid}/task', tok=S[s2])
ok('学员看到的分数也是新的', abs(mine['best'] - exp2) < 0.06, mine['best'])

# ---------------- 恢复默认 ----------------
pr2 = call('PUT', f'/api/teach/assignments/{aid}/rubric', {'weights': None, 'reason': '恢复学校统一标准'}, tok=T)
vs = subs_of(s2)
ok('恢复默认：所有提交精确复原', pr2['regraded'] == 3 and pr2['custom'] is False and all(x['auto_score'] == v2['auto_score'] for x in vs),
   [x['auto_score'] for x in vs])
ok('恢复默认：明细权重复原', all(next(d for d in x['details'] if d['key'] == k)['weight'] == w0 for x in vs))
ok('没改动再保存：不要原因、不记录', code('PUT', f'/api/teach/assignments/{aid}/rubric', {'weights': None}, tok=T) == 200)

# ---------------- 恢复自动分、改分记录 ----------------
rv0 = call('POST', f'/api/teach/submissions/{sid1}/review', {'score': None}, tok=T)
ok('恢复自动分不用写原因', rv0['score'] == 100, rv0['score'])
au = call('GET', f'/api/teach/assignments/{aid}/audit', tok=T)
kinds = [e['kind'] for e in au]
print('   改分记录：', [(e['kind'], e['username'], e['old'], e['new'], e['reason']) for e in au])
ok('改分记录：新的在前（恢复自动分、恢复权重、重算、改权重、改分）', kinds[0] == 'restore' and kinds[1] == 'rubric' and kinds[-1] == 'override'
   and kinds.count('rubric') == 2 and ('regrade' in kinds or exp2 == v2['auto_score']), kinds)
ov = au[-1]
ok('改分记录：谁、什么时候、几分到几分、原因', ov['username'] == s1 and ov['by'] == 'rb_teacher' and ov['by_name'] == 'rb_teacher老师' and ov['old'] == 100
   and ov['new'] == 95 and '注释' in ov['reason'] and ov['at'], ov)
ok('改分记录：恢复自动分自动写原因', au[0]['reason'] == '恢复自动评分' and au[0]['old'] == 95 and au[0]['new'] == 100, au[0])
rbe = [e for e in au if e['kind'] == 'rubric']
ok('改分记录：改权重记下新旧权重、重算了几份和原因', set(rbe[1]['data']['new']) == set(W) and abs(rbe[1]['data']['new'][k] - W[k]) < 1e-3
   and rbe[1]['data']['regraded'] == 2 and rbe[0]['data']['new'] is None and rbe[0]['data']['regraded'] == 3 and rbe[0]['reason'] == '恢复学校统一标准', rbe)
rg = [e for e in au if e['kind'] == 'regrade']
ok('改分记录：重算的每份分数都记了', all(e['username'] == s2 and e['reason'] for e in rg) and (len(rg) >= 2 or exp2 == v2['auto_score']), len(rg))
ok('学员、别的老师看不到改分记录', code('GET', f'/api/teach/assignments/{aid}/audit', tok=S[s1]) == 403 and code('GET', f'/api/teach/assignments/{aid}/audit', tok=T2) == 403)
v1c = subs_of(s1)[0]
ok('老师看学员的提交：带这份提交的改分记录', [e['kind'] for e in v1c['audit']] == ['restore', 'override'], v1c.get('audit'))
xb = call('GET', f'/api/teach/classes/{cid}/gradebook.xlsx', tok=T, raw=True)
from openpyxl import load_workbook  # noqa: E402
wb = load_workbook(io.BytesIO(xb))
xr = [list(r) for r in wb['改分记录'].iter_rows(min_row=2, values_only=True)] if '改分记录' in wb.sheetnames else []
ok('成绩册 Excel 第三张表：改分记录（按时间顺序）', wb.sheetnames == ['成绩册', '提交明细', '改分记录'] and xr and xr[0][5] == '改分' and xr[0][6] == 100
   and xr[0][7] == 95 and any(r[5] == '改评分权重' and '新权重' in (r[8] or '') for r in xr) and xr[-1][5] == '恢复自动分', xr[:3])

# ---------------- 排故工单 ----------------
aw = call('POST', '/api/teach/workorders/publish', {'class_id': cid, 'wo': WO, 'mode': 'practice'}, tok=T)['id']
call('POST', f'/api/teach/assignments/{aw}/wo/accept', tok=S[s3])
call('POST', f'/api/teach/assignments/{aw}/sandbox', tok=S[s3])
call('POST', f'/api/teach/assignments/{aw}/wo/record', {'phenomenon': '贴标不正', 'cause': '不清楚', 'action': '检查了一遍', 'prevention': '定期点检'}, tok=S[s3])
call('POST', f'/api/teach/assignments/{aw}/wo/submit', tok=S[s3])
vw = subs_of(s3, aw)[0]
rbw = call('GET', f'/api/teach/assignments/{aw}/rubric', tok=T)
ok('工单评分项：判断、处理、安全、试车、记录、用时', [r['key'] for r in rbw['rules']] == ['diagnose', 'fix', 'safety', 'test', 'record', 'time'] and rbw['total0'] == 100,
   [(r['key'], r['weight0']) for r in rbw['rules']])
Ww = {'record': 30, 'time': 0}
expw = expect(vw, Ww)
call('PUT', f'/api/teach/assignments/{aw}/rubric', {'weights': Ww, 'reason': '这次重点练维修记录'}, tok=T)
vw2 = subs_of(s3, aw)[0]
runs = call('GET', f'/api/teach/assignments/{aw}/wo/runs', tok=T)
rs3 = next(r for r in runs['rows'] if r['username'] == s3)
print(f"   工单：{vw['auto_score']} → {vw2['auto_score']}（本地算 {expw}），工单进度 {rs3.get('score')}")
ok('工单改权重：自动分按公式重算', abs(vw2['auto_score'] - expw) < 0.06 and next(d for d in vw2['details'] if d['key'] == 'record')['weight'] == 30,
   (vw['auto_score'], vw2['auto_score'], expw))
ok('工单改权重：工单进度里的分数同步', abs(float(rs3.get('score') or -1) - expw) < 0.06, rs3.get('score'))

# ---------------- 纸质评分表 ----------------
def sheet(q='', tok=T, a=None):
    return call('GET', f'/api/teach/assignments/{a or aid}/scoresheet{q}', tok=tok, raw=True).decode('utf-8')


labels = [r['label'] for r in rb['rules']]
h0 = sheet()
ok('空白评分表：标题、每个评分项和配分、三个签字栏，没有学员信息', f'评分权重 {STAMP} 评分表' in h0 and all(lb in h0 for lb in labels)
   and all(k in h0 for k in ('学员签字', '评分人签字', '复核人签字', '最终成绩')) and '学员0' not in h0 and h0.count('class="sheet"') == 1, len(h0))
h2 = sheet(f'?username={s2}')
best2 = call('GET', f'/api/teach/assignments/{aid}/progress', tok=T)
b2 = next(r for r in best2['rows'] if r['username'] == s2)['best']
ok('学员评分表：姓名、学号、第几次提交、最终成绩', '学员02' in h2 and s2 in h2 and '第 ' in h2 and f'<b>{b2:g}</b>' in h2, b2)
fail = [d for d in v2['details'] if d.get('ok') is False]
ok('学员评分表：没得满分的项印出扣分原因', not fail or (fail[0].get('text') or '')[:6] in h2, fail[:1])
call('POST', f'/api/teach/submissions/{sid2}/review', {'score': 88, 'comment': '整体不错，自锁再练练', 'reason': '现场答辩表现好，酌情加分'}, tok=T)
h2b = sheet(f'?username={s2}&sub={sid2}')
ok('改过分的：印出自动分、老师改分、改分原因、总评', '<b>88</b>' in h2b and '现场答辩表现好，酌情加分' in h2b and '整体不错，自锁再练练' in h2b, '')
ha = sheet('?all=1')
ok('全班评分表：每人一页（没交的也有，印上姓名学号）', ha.count('class="sheet"') == 3 and all(u in ha for u in studs) and '共 3 页' in ha, ha.count('class="sheet"'))
hw = sheet(f'?username={s3}', a=aw)
ok('工单评分表：工单名、练习、评分要求、★ 否决项勾选栏', '否决项（★）' in hw and '☐' in hw and '练习' in hw and '试车一次合格' in hw and '限时' in hw, '')
ok('学员、别的老师不能打印评分表；不是这个人的提交 404', code('GET', f'/api/teach/assignments/{aid}/scoresheet', tok=S[s1]) == 403
   and code('GET', f'/api/teach/assignments/{aid}/scoresheet', tok=T2) == 403 and code('GET', f'/api/teach/assignments/{aid}/scoresheet?username={s1}&sub={sid2}', tok=T) == 404)
r = urllib.request.urlopen(B + f'/api/teach/assignments/{aid}/scoresheet?token={T}', timeout=60)
hz = r.read().decode('utf-8')
ok('浏览器直接打开（链接带 token，不带登录头）：HTML 评分表', r.headers.get('content-type', '').startswith('text/html') and '评分人签字' in hz, r.headers.get('content-type'))
he = urllib.request.urlopen(urllib.request.Request(B + f'/api/teach/assignments/{aid}/scoresheet', headers={'Authorization': 'Bearer ' + T, 'X-Lang': 'en'}),
                            timeout=60).read().decode('utf-8')
ok('英文界面：评分表是英文', 'Score Sheet' in he and 'Grader signature' in he and 'Deductions / comments' in he, '')

npass = sum(1 for _, c in res if c)
print(f'\n{npass}/{len(res)} passed')
sys.exit(0 if npass == len(res) else 1)
