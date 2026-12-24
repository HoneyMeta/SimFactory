"""教学列表的省时算法和逐个计算的结果一样（离线，不起服务器）：
- tasks.task_head(作业) = task_of(作业) 的 (名称, 实体设备要求)：全部课时、场景、工单、找不到内容的作业，中英文都比；
- scenes.task_ids() 里的每个编号都能 load_scene；title_of = 场景名；
- lesson_state(..., pubs=class_pubs(班级)) 和逐课查库的结果一样；my_scores = 每个作业 best_scores 里这个学生的那一条。

    python tests/teach_list_check.py
"""
import os
import random
import sys
import tempfile

os.environ['VF_HOME'] = tempfile.mkdtemp(prefix='vf_tlist_')
os.environ.setdefault('VF_NO_PLUGINS', '1')
sys.path.insert(0, os.environ.get('VF_CORE') or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fastapi import HTTPException                                      # noqa: E402

from vfactory import courses, i18n                                     # noqa: E402
from vfactory.teach import api, db, scenes, tasks, workorder           # noqa: E402

res = []


def ok(name, cond, detail=''):
    res.append(bool(cond))
    print(('PASS ' if cond else 'FAIL ') + name + ('' if cond else f'  {str(detail)[:400]}'), flush=True)


def got(fn):
    try:
        return fn()
    except HTTPException as e:
        return ('HTTP', e.status_code, str(e.detail))


def full(a):
    t = tasks.task_of(a)
    return t.name, getattr(t, 'requires', None) or None


db.ready()
workorder.ready()
rnd = random.Random(7)
aid = 0
rows = []
base = {'faults': None, 'start_faults': None, 'spec': None, 'title': '作业', 'scene': None, 'course': None, 'lesson': None, 'requires': None, 'kind': None}
for cid in courses.all_course_ids():
    c = courses.get_course(cid)
    for _ch, les in courses.lessons(c):
        rows.append({**base, 'kind': 'lesson', 'course': cid, 'lesson': les['id']})
rows += [{**base, 'kind': 'cell', 'scene': s} for s in scenes.task_ids()]
rows += [{**base, 'kind': 'workorder', 'spec': {'wo': w['id']}} for w in workorder.all_defs()]
rows += [{**base, 'kind': 'factory'}, {**base, 'kind': 'cell', 'scene': 'no_such'}, {**base, 'kind': 'lesson', 'course': 'no_such', 'lesson': 'x'},
         {**base, 'kind': 'workorder', 'spec': {'wo': 'no_such'}}, {**base, 'kind': 'cell', 'scene': next(iter(scenes.scene_ids())), 'requires': {'template': 'tpl_x', 'gate': ''}}]
print(f'{len(rows)} assignments')
for lang in ('zh-CN', 'en'):
    cm = i18n.use(lang)
    cm.__enter__()
    bad = [(a['kind'], a['course'], a['lesson'], a['scene'], got(lambda: full(a)), got(lambda: tasks.task_head(a))) for a in rows
           if got(lambda: full(a)) != got(lambda: tasks.task_head(a))]
    ok(f'task_head = task_of（{lang}，{len(rows)} 个作业）', not bad, bad[:3])
    ids = scenes.task_ids()
    miss = [s for s in ids if not scenes.load_scene(s)]
    ok(f'task_ids 的 {len(ids)} 个编号都有场景（{lang}）', len(ids) > 20 and not miss, miss)
    diff = [(s, scenes.name_of(scenes.load_scene(s)), scenes.title_of(s)) for s in ids if scenes.name_of(scenes.load_scene(s)) != scenes.title_of(s)]
    ok(f'title_of = 场景名（{lang}）', not diff, diff[:3])
    cm.__exit__(None, None, None)

# 三个班、每班 6 门课；一门全部开放；随机交作业
cids = [c for c in courses.all_course_ids() if len(courses.lessons(courses.get_course(c))) >= 3][:6]
users = ['u1', 'u2', 'u3']
for k in (1, 2, 3):
    db.x('insert into classes(id,name,teacher,created) values(?,?,?,?)', (k, f'c{k}', 't', '2026-01-01'))
    for i, cid in enumerate(cids):
        if (i + k) % 5 == 4:
            continue
        db.x('insert into course_pubs(class_id,course,open_all) values(?,?,?)', (k, cid, int((i + k) % 3 == 0)))
        les = courses.lessons(courses.get_course(cid))
        for seq, (_ch, l) in enumerate(les, 1):
            if rnd.random() < 0.1:
                continue                                                # 有的课没发布
            db.x('insert into assignments(class_id,title,course,lesson,seq,status,kind) values(?,?,?,?,?,?,?)',
                 (k, l['title'], cid, l['id'], seq, 'closed' if rnd.random() < 0.08 else 'published', 'lesson'))
al = [r['id'] for r in db.q('select id from assignments')]
for a in al:
    for u in users:
        for _ in range(rnd.choice((0, 0, 1, 1, 2, 3))):
            db.x('insert into submissions(assignment_id,username,created,status,auto_score,override_score,details,program) values(?,?,?,?,?,?,?,?)',
                 (a, u, f'2026-01-{rnd.randint(1, 28):02d}', rnd.choice(('scored', 'scored', 'reviewed', 'submitted', 'error')), rnd.choice((None, 20, 55, 60, 80, 100)),
                  rnd.choice((None, None, None, 0, 70, 95)), '[]', '{}'))
bad, n, states = [], 0, {}
for k in (1, 2, 3):
    pubs = api.class_pubs(k)
    for u in users:
        best, cnt = api.my_scores(k, u)
        cache = api._Blank(best)
        for r in db.q('select id from assignments where class_id=?', (k,)):
            a = db.assignment(r['id'])
            one, two = api.lesson_state(a, u), api.lesson_state(a, u, cache, pubs)
            mine = api.best_scores(a['id']).get(u)
            c1 = db.q('select count(*) n from submissions where assignment_id=? and username=?', (a['id'], u), one=True)['n']
            n += 1
            states[one['state']] = states.get(one['state'], 0) + 1
            if one != two or (best.get(a['id']) or {}).get(u) != mine or cnt.get(a['id'], 0) != c1:
                bad.append((k, u, a['course'], a['lesson'], one, two, mine, best.get(a['id']), cnt.get(a['id']), c1))
ok(f'课程地图：{n} 个（学生 × 课）状态、分数、次数一样 {states}', not bad and n > 100 and len(states) == 3, bad[:2])
print(f'{sum(res)}/{len(res)} passed')
sys.exit(0 if all(res) else 1)
