"""Extra scene folders of add-ons (control.scenes.add_dir): offline check.

    python tests/scene_dirs_check.py

An add-on (the Training Edition's practical-task bank) registers a folder of scene JSONs, or a function returning one (None while
its licence is off). Checked here: the scenes appear in every scene list (control and teach), open, translate through the folder's
own i18n/<id>.en.json, are graded like core scenes (also in the scoring worker processes, which load the add-ons themselves), and
disappear when the function returns None; files that do not match the folder's pattern are not scenes; core scenes win on a name
clash; the real-device twin finds the scene file too.
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import i18n_pin  # noqa: E402
import copy
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding='utf-8')

from vfactory import i18n  # noqa: E402
from vfactory.control import scenes as CS  # noqa: E402
from vfactory.teach import scenes as TS  # noqa: E402

res = []


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name, '' if cond else str(detail)[:300], flush=True)


def main():
    print(f'language {i18n_pin.LANG}')
    TMP = tempfile.mkdtemp(prefix='vf_scene_dirs_')
    D1 = os.path.join(TMP, 'tasks')
    D2 = os.path.join(TMP, 'clash')
    for d in (D1, os.path.join(D1, 'i18n'), D2):
        os.makedirs(d)
    with open(CS.scene_path('s01_motor_latch'), encoding='utf-8') as f:
        BASE = json.load(f)
    sc = copy.deepcopy(BASE)
    sc['id'] = 'x01_demo'
    sc['name'] = '扩展包场景'
    with open(os.path.join(D1, 'x01_demo.json'), 'w', encoding='utf-8') as f:
        json.dump(sc, f, ensure_ascii=False)
    with open(os.path.join(D1, 'bank.json'), 'w', encoding='utf-8') as f:        # not a scene: does not match the pattern
        json.dump({'tasks': []}, f)
    with open(os.path.join(D1, 'i18n', 'x01_demo.en.json'), 'w', encoding='utf-8') as f:
        json.dump({'扩展包场景': 'Add-on scene'}, f, ensure_ascii=False)
    fake = copy.deepcopy(BASE)
    fake['name'] = 'FAKE'
    with open(os.path.join(D2, 's01_motor_latch.json'), 'w', encoding='utf-8') as f:
        json.dump(fake, f, ensure_ascii=False)

    ON = {'v': False}
    CS.add_dir(lambda: D1 if ON['v'] else None, 'x[0-9][0-9]_*.json')
    CS.add_dir(D2)


    def listed():
        return ('x01_demo' in CS.scene_ids(), 'x01_demo' in {s['id'] for s in CS.list_scenes()},
                'x01_demo' in TS.scene_ids(), 'x01_demo' in {s['id'] for s in TS.list_scenes()})


    try:
        ok('switched off: not in any scene list, does not open', listed() == (False,) * 4 and CS.get_scene('x01_demo') is None
           and TS.load_scene('x01_demo') is None, listed())
        ON['v'] = True
        ok('switched on: in the control and teach scene lists', listed() == (True,) * 4, listed())
        ok('only files matching the pattern are scenes (bank.json is not)', 'bank' not in CS.scene_ids() and 'bank' not in TS.scene_ids())
        s = CS.get_scene('x01_demo')
        t = TS.load_scene('x01_demo')
        ok('opens through control.scenes and teach.scenes', s and s['name'] == '扩展包场景' and t and t['name'] == '扩展包场景' and s.get('reference'))
        ok('core scene wins on a name clash', CS.get_scene('s01_motor_latch')['name'] != 'FAKE' and TS.load_scene('s01_motor_latch')['name'] != 'FAKE'
           and CS.scene_path('s01_motor_latch') == os.path.join(CS.HERE, 's01_motor_latch.json'))
        en = i18n.content(CS.get_scene('x01_demo'), CS.scene_path('x01_demo'), 'en')
        ok('English through the folder\'s own i18n/<id>.en.json', en['name'] == 'Add-on scene', en['name'])
        ok('the folder is in the content folders while switched on', D1 in i18n.content_dirs())
        pub = TS.public_scene(t)
        ok('student view without the reference answer', 'reference' not in pub and pub['task_md'])
        from vfactory.models import realdev
        ok('real-device twin finds the scene file', realdev.scene_cell('x01_demo').get('io'))
        from vfactory.control import scoring
        r = scoring.score_scene(s, s['reference']['st'])
        ok('graded like a core scene (reference answer 100)', r['score'] == r['max'] == 100, r.get('error') or [d['text'] for d in r['details'] if not d['ok']])
        r = TS.score_job('x01_demo', s['reference']['ld'])
        ok('teach.scenes.score_job in this process', r['score'] == 100, r.get('error'))

        # scoring worker processes load the add-ons themselves (teach.api.score_pool initializer = plugins.load)
        mod = os.path.join(TMP, 'vf_scene_dirs_plugin.py')
        with open(mod, 'w', encoding='utf-8') as f:
            f.write('import os\n\ndef setup(reg):\n    from vfactory.control import scenes\n'
                    f'    scenes.add_dir({D1!r}, "x[0-9][0-9]_*.json")\n')
        os.environ['VF_PLUGINS'] = 'vf_scene_dirs_plugin'
        saved = os.environ.pop('VF_NO_PLUGINS', None)
        sys.path.insert(0, TMP)                 # spawned workers get this process's sys.path
        try:
            from vfactory.teach import api as tapi
            fut = tapi.score_pool().submit(TS.score_job, 'x01_demo', s['reference']['st'])
            r = fut.result(timeout=240)
            ok('scoring worker process finds the add-on scene (plugins loaded by the pool initializer)', r.get('score') == 100, r.get('error'))
            tapi.score_pool().shutdown(wait=True)
        finally:
            if saved is not None:
                os.environ['VF_NO_PLUGINS'] = saved
            os.environ.pop('VF_PLUGINS', None)
        ON['v'] = False
        ok('switched off again: gone from the lists and the content folders', listed() == (False,) * 4 and D1 not in i18n.content_dirs())
    finally:
        CS.DIRS[:] = [x for x in CS.DIRS if x[0] != D2 and not callable(x[0])]
        shutil.rmtree(TMP, ignore_errors=True)



if __name__ == '__main__':                  # the scoring pool spawns processes that import this file
    main()
    n_ok = sum(1 for _, c in res if c)
    print(f'\n{n_ok}/{len(res)} passed')
    sys.exit(0 if n_ok == len(res) else 1)
