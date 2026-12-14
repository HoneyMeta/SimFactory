"""7.0: course folders registered by add-ons (courses.add_dir) and the work-order lesson kind. Offline.

    python tests/course_dirs_check.py
"""
import io
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('VF_HOME', tempfile.mkdtemp(prefix='vf_cdirs_'))
from vfactory import courses  # noqa: E402
from vfactory.teach import authoring  # noqa: E402

N = [0, 0]


def ok(label, cond, extra=None):
    N[0] += 1
    N[1] += bool(cond)
    print(('PASS ' if cond else 'FAIL ') + label + ('' if cond or extra is None else f'  {extra}'))


d = tempfile.mkdtemp(prefix='vf_pack_')
course = {'id': 'zz_pack', 'name': '测试课包', 'level': 3, 'order': 1, 'desc': '一节 PLC 课、一张工单',
          'chapters': [{'id': 'c1', 'title': '第一章', 'lessons': [
              {'id': 'l1', 'title': '电机启停', 'kind': 'cell', 'scene': 's01_motor_latch'},
              {'id': 'l2', 'title': '贴标机不贴标', 'kind': 'workorder', 'wo': 'wo_label_01'}]}]}
with io.open(os.path.join(d, 'zz_pack.json'), 'w', encoding='utf-8') as f:
    json.dump(course, f, ensure_ascii=False)
on = {'v': False}
courses.add_dir(lambda: d if on['v'] else None)

ok('workorder is a lesson kind', 'workorder' in courses.KINDS and courses.KIND_CN['workorder'])
ok('folder off (function gives None): the pack is not listed', 'zz_pack' not in courses.course_ids() and courses.get_course('zz_pack') is None)
on['v'] = True
ids = courses.course_ids()
ok('folder on: the pack is listed after the built-in courses', 'zz_pack' in ids and ids.index('plc_basics') < ids.index('zz_pack'), ids)
c = courses.get_course('zz_pack')
ok('the pack loads like a built-in course', c and [l['kind'] for _, l in courses.lessons(c)] == ['cell', 'workorder'], c)
cards = {x['id']: x for x in courses.list_courses()}
ok('course card: kinds include workorder', 'zz_pack' in cards and cards['zz_pack']['kinds'] == ['cell', 'workorder'], cards.get('zz_pack'))
_, l2 = courses.get_lesson('zz_pack', 'l2')
ok('get_lesson finds the work-order lesson', l2 and l2['wo'] == 'wo_label_01', l2)
v = authoring.validate_lesson(l2) if hasattr(authoring, 'validate_lesson') else None
ok('the lesson checker knows the kind', v is None or not any('不认识' in (m.get('msg') or '') for m in v), v)
courses.add_dir(lambda: 1 / 0)
ok('a broken folder function is ignored', 'zz_pack' in courses.course_ids())
on['v'] = False
ok('folder off again: gone at once', 'zz_pack' not in courses.course_ids())
shutil.rmtree(d, ignore_errors=True)
print(f'{N[1]}/{N[0]} passed')
sys.exit(0 if N[0] == N[1] else 1)
