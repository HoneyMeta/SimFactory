"""7.0 T2 三步开课（选课程包 → 选课次 → 选班级并发布）的接口测试（先启动 serve，VF_URL 指向它；不要指向正在用的 8800）：
    python tests/course_pick_check.py
覆盖：只发布选中的课（其余不生成作业）；课次校验；课程目录里每个班发布了哪些课；学员课程地图只有发布了的课，
     按顺序解锁跳过没发布的课；以后补发其余的课，顺序和课程一致；再发已发布的课不重复；学员不能发布。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import i18n_pin  # noqa: E402,F401
import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.stdout.reconfigure(encoding='utf-8')
B = os.environ.get('VF_URL', 'http://127.0.0.1:8800')
COURSE = os.environ.get('VF_COURSE', 'machining')
res = []
STAMP = time.strftime('%m%d%H%M%S')


def call(method, url, body=None, tok='', timeout=120):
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


A = call('POST', '/api/login', {'username': 'admin', 'password': 'honey123'})['token']
users = {u['username'] for u in call('GET', '/api/admin/users', tok=A)['users']}
if 'cp_teacher' not in users:
    call('POST', '/api/admin/users', {'username': 'cp_teacher', 'name': '开课老师', 'role': 'teacher', 'password': 'teach123'}, tok=A)
T = call('POST', '/api/login', {'username': 'cp_teacher', 'password': 'teach123'})['token']
cid = call('POST', '/api/teach/classes', {'name': f'开课班 {STAMP}', 'descr': ''}, tok=T)['id']
stu = f'cp{STAMP[-6:]}'
call('POST', f'/api/teach/classes/{cid}/roster', {'csv': f'{stu},学员甲', 'default_password': 'stu123'}, tok=T)
S = call('POST', '/api/login', {'username': stu, 'password': 'stu123'})['token']

c = next(x for x in call('GET', '/api/teach/courses', tok=T) if x['id'] == COURSE)
L = [l['id'] for ch in c['chapters'] for l in ch['lessons']]
ok(f'课程目录：{COURSE} 有 {len(L)} 课，章和课都在', len(L) >= 4 and c['lessons'] == len(L), L[:6])

ok('课次校验：空列表、没有的课、格式不对 = 400', code('POST', f'/api/teach/courses/{COURSE}/publish', {'class_id': cid, 'lessons': []}, tok=T) == 400
   and code('POST', f'/api/teach/courses/{COURSE}/publish', {'class_id': cid, 'lessons': ['nope']}, tok=T) == 400
   and code('POST', f'/api/teach/courses/{COURSE}/publish', {'class_id': cid, 'lessons': 'abc'}, tok=T) == 400)
ok('学员不能发布课程', code('POST', f'/api/teach/courses/{COURSE}/publish', {'class_id': cid, 'lessons': L[:1]}, tok=S) == 403)

pick = [L[0], L[2]]
r = call('POST', f'/api/teach/courses/{COURSE}/publish', {'class_id': cid, 'lessons': pick}, tok=T)
asg = sorted((a for a in call('GET', f'/api/teach/assignments?class_id={cid}', tok=T) if a.get('course') == COURSE), key=lambda a: a['seq'])
ok('只发布选中的 2 课：生成 2 个作业，其余跳过', r['created'] == 2 and r['skipped'] == len(L) - 2 and r['published'] == 2 and [a['lesson'] for a in asg] == pick, r)
c2 = next(x for x in call('GET', '/api/teach/courses', tok=T) if x['id'] == COURSE)
ok('课程目录：这个班发布了哪些课', next(x for x in c2['classes'] if x['class_id'] == cid)['lessons'] == pick, c2['classes'])

mc = next(x for x in call('GET', '/api/teach/my/courses', tok=S)['courses'] if x['course'] == COURSE)
ml = {l['id']: l for ch in mc['chapters'] for l in ch['lessons']}
ok('学员课程地图：只有发布了的 2 课', list(ml) == pick and mc['total'] == 2, list(ml))
ok('按顺序解锁跳过没发布的课：第 1 课能做，第 3 课等第 1 课完成', ml[L[0]]['state'] == 'open' and not ml[L[0]]['locked'] and ml[L[2]]['locked'],
   {k: (v['state'], v['locked']) for k, v in ml.items()})

r2 = call('POST', f'/api/teach/courses/{COURSE}/publish', {'class_id': cid, 'lessons': pick}, tok=T)
ok('再发已经发布的课：不重复生成', r2['created'] == 0 and r2['published'] == 2, r2)
r3 = call('POST', f'/api/teach/courses/{COURSE}/publish', {'class_id': cid}, tok=T)
asg3 = sorted((a for a in call('GET', f'/api/teach/assignments?class_id={cid}', tok=T) if a.get('course') == COURSE), key=lambda a: a['seq'])
ok('以后补发其余的课：生成剩下的，顺序和课程一致', r3['created'] == len(L) - 2 and [a['lesson'] for a in asg3] == L, (r3, [a['lesson'] for a in asg3][:6]))
mc3 = next(x for x in call('GET', '/api/teach/my/courses', tok=S)['courses'] if x['course'] == COURSE)
ok('补发后学员课程地图是整门课', mc3['total'] == len(L), mc3['total'])

npass = sum(1 for _, c_ in res if c_)
print(f'\n{npass}/{len(res)} passed')
sys.exit(0 if npass == len(res) else 1)
