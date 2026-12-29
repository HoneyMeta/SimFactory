"""7.1.2: the built-in course "Motor Control Circuits: Wiring" and wiring lessons in courses. Offline.

    python tests/motor_course_check.py
"""
import copy
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('VF_HOME', tempfile.mkdtemp(prefix='vf_motor_'))
os.environ['VF_LANG'] = 'zh-CN'
sys.stdout.reconfigure(encoding='utf-8')
from vfactory import courses, i18n  # noqa: E402
from vfactory.circuit import wiring  # noqa: E402
from vfactory.courses import verify  # noqa: E402
from vfactory.teach import authoring, scenes  # noqa: E402

N = [0, 0]


def ok(label, cond, extra=None):
    N[0] += 1
    N[1] += bool(cond)
    print(('PASS ' if cond else 'FAIL ') + label + ('' if cond or extra is None else f'  {extra}'), flush=True)


C = courses.get_course('motor_circuits')
LS = [l for _, l in courses.lessons(C)]
wl = [l for l in LS if courses.is_wiring(l)]
ok('the course is built in: 4 chapters, 11 wiring lessons, 4 quizzes', len(C['chapters']) == 4 and len(wl) == 11 and len(LS) == 15, (len(C['chapters']), len(wl), len(LS)))
ok('every ready-made wiring task is used once', sorted(l['scene'] for l in wl) == sorted(x['id'] for x in scenes.list_wiring()), [l['scene'] for l in wl])
ids = courses.course_ids()
ok('listed with the other built-in courses', 'motor_circuits' in ids and 'plc_basics' in ids, ids)
card = {c['id']: c for c in courses.list_courses()}['motor_circuits']
ok('course card: wiring and quiz, not "PLC lab"', card['kinds'] == ['quiz', 'wiring'], card['kinds'])
ok('a PLC course stays a PLC course', 'cell' in courses.course_card(courses.get_course('plc_basics'))['kinds'] and 'wiring' not in courses.course_card(courses.get_course('plc_basics'))['kinds'])

rows = verify.verify(['motor_circuits'], quiet=True)
bad = [r for r in rows if not r['ok']]
ok('every lesson: untouched 0, reference full marks', len(rows) == 15 and not bad, bad)

# the lesson's own introduction is what students read; the requirements and steps of the software stay below it
for l in wl:
    s0 = scenes.load_scene(l['scene'])
    s = scenes.overlay_scene(s0, l)
    ok(f'{l["id"]}: own introduction above the general steps', l['brief_md'].strip()[:40] in s['task_md'] and s['task_md'].count('\n') >= 4 and s['scoring'] == s0['scoring'] and s0['task_md'] != s['task_md'],
       s['task_md'][:120])
s0 = scenes.load_scene('s01_motor_latch')
s = scenes.overlay_scene(s0, {'brief_md': '老师自己写的任务书', 'hints': ['先看按钮', ' ']})
ok('PLC lab with its own brief and hints: students get those', s['task_md'] == '老师自己写的任务书' and s['hints'] == ['先看按钮'])
ok('... and the scene itself is not changed', s0['task_md'] != s['task_md'] and scenes.load_scene('s01_motor_latch')['task_md'] == s0['task_md'])
ok('no own text: the scene as it is', scenes.overlay_scene(s0, {'brief_md': ' ', 'hints': []}) is s0)

# quizzes
for l in LS:
    if l['kind'] == 'quiz':
        r = l['rules']
        ok(f'{l["id"]}: weights 100, every question explained', sum(x['weight'] for x in r) == 100 and all(str(x.get('explain') or '').strip() for x in r))
iss = authoring.validate_course(copy.deepcopy(C))
ok('the course passes the checks of the course editor', not [i for i in iss if i.get('level') == 'error'], [i['msg'] for i in iss][:5])

# English
with i18n.use('en'):
    en = courses.get_course('motor_circuits')
txt = []


def walk(o):
    if isinstance(o, dict):
        for v in o.values():
            walk(v)
    elif isinstance(o, list):
        for v in o:
            walk(v)
    elif isinstance(o, str):
        txt.append(o)


walk(en)
han = [t for t in txt if re.search('[一-鿿]', t)]
ok('English: no Chinese text left', not han, han[:3])
ans = lambda c: [(r['key'], r['answer']) for _, l in courses.lessons(c) if l['kind'] == 'quiz' for r in l['rules']]  # noqa: E731
ok('20 questions, the right answers are the same in both languages', len(ans(C)) == 20 and ans(C) == ans(en), (ans(C), ans(en)))

# trial run in the course editor
b = verify.baseline(wl[0])
ok('trial run: nothing wired 0, wired as drawn 100', b['start']['pct'] == 0 and b['ref']['pct'] == 100 and b['ref_source'] == 'wiring', b)
with i18n.use('en'):
    b, h = verify.baseline(wl[0], None, None, i18n.lang()), authoring.baseline_hash(wl[0])
ok('trial run of a teacher who uses English on a Chinese server: English, kept apart from the Chinese result',
   not re.search('[一-鿿]', ' '.join(f'{d["label"]} {d["value_text"]} {d.get("desc") or ""}' for d in b['start']['details'] + b['ref']['details'])) and h != authoring.baseline_hash(wl[0]), b['ref']['details'][:2])
part = wiring.full_work(scenes.load_scene(wl[0]['scene']))
part['wiring']['add'] = part['wiring']['add'][:2]
b = verify.baseline(wl[0], {'program': part})
ok("the teacher's own wiring counts as the reference", b['ref_source'] == 'teacher' and 0 < b['ref']['pct'] < 60, b.get('ref'))
print(f'{N[1]}/{N[0]} passed')
sys.exit(0 if N[0] == N[1] else 1)
