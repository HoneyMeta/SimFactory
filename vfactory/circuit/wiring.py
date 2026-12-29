"""Wiring tasks: the student wires all or part of a circuit; the result is checked in two ways.

  1. Electrical equivalence: the partition of terminals into nodes made by the wires equals the reference partition
     (any wiring order or daisy chain that connects the same terminals is right; a missing or an extra connection is not).
  2. Powered functional test: the netlist's own tests run on the student's wiring with power on. A wrong short blows a fuse
     there exactly as it would in the cabinet, so the test fails and the blown fuse is reported.

    task = make_task('start_stop', remove='ctrl')      # -> {'netlist', 'remove': [wire ids], 'edits': {'remove': [...]}}
    r = check(reference_netlist, student_netlist)      # -> {ok, equivalent, missing, extra, tests, tests_ok, blown, safety}

Ready-made tasks are data in the netlists: `wiring_tasks: [{id, name, desc, remove: ctrl | main | all | [wire ids]}]`.
tasks() lists them; each opens as the circuit scene 'circuit_<netlist>__<task id>' (circuit/scenes.py), whose circuit part
carries the task's edits, so the student starts from the drawing with those wires missing.

Grading (a wiring task as a lesson: no PLC, the work handed in is the wiring itself):

    work(cell_def, scene)  -> {'wiring': {'add': [...], 'remove': [...]}} (None: nothing wired yet)
    rules(netlist, task)   -> the scene's scoring rules: the connections (WIRE_POINTS, by the share that is right) + the powered tests
    score(scene, work)     -> {ok, score, max, details, ...} like control/scoring.py
"""
from __future__ import annotations

from ..i18n import _tr
from . import functest
from . import netlist as N


def _roots(wires):
    parent: dict = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for w in wires:
        a, b = find(str(w['from'])), find(str(w['to']))
        if a != b:
            parent[max(a, b)] = min(a, b)
    return {t: find(t) for t in parent}


def groups(wires):
    """Nodes made by the wires: sorted lists of terminals (only nodes with two or more terminals)."""
    out: dict = {}
    for t, r in _roots(wires).items():
        out.setdefault(r, []).append(t)
    return sorted(sorted(g) for g in out.values() if len(g) > 1)


def term_sheet(nl, ref):
    """Sheet on which the part holding terminal ref is drawn (None if not drawn)."""
    cid, _, t = str(ref).partition(':')
    for c in nl['components']:
        if c['id'] != cid:
            continue
        p = N.proto(c)
        names = {pt['name']: pt['terms'] for pt in (p.parts() if p is not None else [])}
        for x in c.get('draw') or []:
            if t in names.get(x['part'], ()):
                return x['sheet']
        return (c.get('draw') or [{}])[0].get('sheet')
    return None


def make_task(nl, remove='ctrl'):
    """A wiring task from a netlist: remove='ctrl' (wires of the control sheet), 'main', 'all' or a list of wire ids."""
    nl = N.load(nl)
    if isinstance(remove, (list, tuple, set)):
        ids = [str(x) for x in remove]
    elif remove == 'all':
        ids = [w['id'] for w in nl['wires']]
    else:
        ids = [w['id'] for w in nl['wires'] if term_sheet(nl, w['from']) == remove and term_sheet(nl, w['to']) == remove]
    return {'netlist': nl['id'], 'remove': ids, 'edits': {'remove': ids}, 'n': len(ids)}


TASK_SEP = '__'


def tasks(nid=None):
    """Wiring tasks declared by the netlists on the search path (one netlist with nid):
    [{key: '<netlist>__<task id>', id, netlist, name, desc, level, remove: [wire ids], n}]."""
    out = []
    for i in [nid] if nid else [x['id'] for x in N.library()]:       # one netlist: read that one only (every poll of a wiring lesson asks for its task)
        try:
            nl = N.load(i)
        except N.NetlistError:
            continue
        for t in nl.get('wiring_tasks') or []:
            if not isinstance(t, dict) or not t.get('id'):
                continue
            tk = make_task(nl, remove=t.get('remove') or 'ctrl')
            out.append({'key': f"{nl['id']}{TASK_SEP}{t['id']}", 'id': str(t['id']), 'netlist': nl['id'], 'name': t.get('name') or '',
                        'desc': t.get('desc') or '', 'level': nl.get('level'), 'remove': tk['remove'], 'n': tk['n']})
    return out


def task(key):
    """One task by key '<netlist>__<task id>' (None if there is none)."""
    nid, _, tid = str(key or '').partition(TASK_SEP)
    return next((t for t in tasks(nid) if t['id'] == tid), None) if nid and tid else None


def _split(group, roots):
    """Terminals of one group, split by another partition -> [[terminals]] (one list per node of the other partition)."""
    parts: dict = {}
    for t in group:
        parts.setdefault(roots.get(t, t), []).append(t)
    return sorted(sorted(p) for p in parts.values())


def compare(ref_wires, stu_wires):
    """-> (missing, extra): missing = [[a, b]] connections the reference has and the student does not,
    extra = [[a, b]] connections the student made that the reference does not have."""
    rr, sr = _roots(ref_wires), _roots(stu_wires)
    missing, extra = [], []
    for g in groups(ref_wires):
        ps = _split(g, sr)
        for p in ps[1:]:
            missing.append([ps[0][0], p[0]])
    for g in groups(stu_wires):
        ps = _split(g, rr)
        for p in ps[1:]:
            extra.append([ps[0][0], p[0]])
    return missing, extra


def check(ref, student, run_tests=True, dt=0.02):
    """Check a student's netlist (same components, student's wires) against the reference."""
    from .devices import Fuse
    from .engine import Circuit
    ref = N.load(ref)
    stu = N.load(student)
    missing, extra = compare(ref['wires'], stu['wires'])
    out = {'equivalent': not missing and not extra, 'missing': missing, 'extra': extra, 'n_ref': len(ref['wires']), 'n_student': len(stu['wires']),
           'tests': [], 'tests_ok': None, 'blown': [], 'safety': []}
    if run_tests and ref.get('tests'):
        res = []
        blown = set()
        for t in ref['tests']:
            c = Circuit(stu)
            r = functest.run(c, t.get('steps') or [], dt=dt)
            for d in c.order:
                if isinstance(d, Fuse) and any(d.blown):
                    blown.add(d.id)
            out['safety'] += [e for e in c.events if e['kind'] == 'safety']
            res.append({'name': t.get('name') or '', 'ok': r['ok'], 'failed': [x for x in r['checks'] if not x['ok']], 'errors': r['errors']})
        out['tests'] = res
        out['tests_ok'] = all(r['ok'] for r in res)
        out['blown'] = sorted(blown)
    out['ok'] = out['equivalent'] and out['tests_ok'] is not False
    if out['ok']:
        out['msg'] = _tr('接线正确，通电试车通过')
    elif out['blown']:
        out['msg'] = _tr('通电试车时 {f} 熔断：接线有短路', f=_tr('、').join(out['blown']))
    elif not out['equivalent']:
        out['msg'] = _tr('接线和原理图不一致：少接 {m} 处，多接 {e} 处', m=len(missing), e=len(extra))
    else:
        out['msg'] = _tr('接线和原理图一致，但通电试车没通过')
    return out


# ---------------- grading a wiring task ----------------
WIRE_POINTS = 60                     # points for the connections; the rest is shared by the powered tests
MAX_WIRES = 400                      # wires accepted in one hand-in


def rules(nl, tk):
    """Scoring rules of a wiring task (shown in the lesson, weights adjustable by the teacher like any other rule)."""
    names = [t.get('name') or '' for t in nl.get('tests') or []]
    pts = WIRE_POINTS if names else 100
    out = [{'key': 'wiring', 'label': _tr('接线和原理图一致'), 'op': '>=', 'value': tk['n'], 'weight': pts,
            'goal': _tr('按原理图接对 {n} 处连接，按接对的比例给分；接错一处抵掉一处', n=tk['n']),
            'how': _tr('接好后点"检查接线"，会列出少接和多接的地方')}]
    rest = 100 - pts
    for i, nm in enumerate(names):
        w = rest // len(names) + (1 if i < rest % len(names) else 0)
        out.append({'key': f'test{i + 1}', 'label': _tr('通电试车：{n}', n=nm), 'op': '==', 'value': 1, 'weight': w,
                    'goal': _tr('按你的接线通电试车，这一项动作要正确'),
                    'how': _tr('合上电源，按按钮看接触器和电动机的动作；熔断器熔断说明有短路')})
    return out


def clean(edits, tk):
    """Wiring edits from a hand-in (it may come from an assignment package): known keys only, as text. The wires the task took
    away count as taken away whatever the hand-in says: only wires the student added can replace them."""
    ed = edits if isinstance(edits, dict) else {}
    add, rm = ([x for x in v][:MAX_WIRES] if isinstance(v, (list, tuple)) else [] for v in (ed.get('add'), ed.get('remove')))
    own = set(tk['remove'])
    add = [{k: str(w[k])[:80] for k in ('id', 'from', 'to', 'no', 'via') if w.get(k) not in (None, '')}
           for w in add if isinstance(w, dict) and w.get('from') and w.get('to')]
    for i, w in enumerate(add):
        if not w.get('id') or w['id'] in own:
            w['id'] = f'H{i + 1}'
    return {'add': add, 'remove': list(tk['remove']) + [str(x)[:80] for x in rm if str(x) not in own]}


def is_work(x):
    return isinstance(x, dict) and isinstance(x.get('wiring'), dict)


def full_work(scene):
    """The hand-in that puts every missing wire back as drawn: the reference of a wiring task (full marks)."""
    tk = scene['wiring_task']
    rm = set(tk['remove'])
    return {'wiring': {'remove': list(tk['remove']), 'add': [{'from': w['from'], 'to': w['to']} for w in N.load(scene['netlist'])['wires'] if w['id'] in rm]}}


def _part(cell_def):
    return next((c for c in (cell_def or {}).get('components') or [] if c.get('type') == 'circuit'), None)


def work(cell_def, scene):
    """What the student wired in the cell of a wiring task -> {'wiring': edits}; None if it still is as the task gave it."""
    c = _part(cell_def)
    tk = (scene or {}).get('wiring_task')
    if c is None or not tk:
        return None
    ed = clean((c.get('params') or {}).get('edits'), tk)
    if not ed['add'] and len(ed['remove']) == len(tk['remove']):
        return None
    return {'wiring': ed}


def install(cfg, x, scene):
    """Put a handed-in wiring into a sandbox model (plant config) made from the task's scene, in place."""
    for b in cfg.get('blocks') or []:
        c = _part((b.get('params') or {}).get('cell'))
        if c is not None and is_work(x):
            c.setdefault('params', {})['edits'] = clean(x['wiring'], scene['wiring_task'])
            return True
    return False


def score(scene, x):
    """Grade a wiring task (scene from circuit/scenes.py) -> the same shape as control/scoring.py score_scene."""
    tk = scene['wiring_task']
    ed = clean(x.get('wiring') if isinstance(x, dict) else None, tk)
    nid = scene['netlist']
    ref = N.load(nid)
    try:
        stu = N.effective({'netlist': nid, 'edits': ed})
        r = check(ref, stu)
    except N.NetlistError as e:
        return {'ok': False, 'error': _tr('电路网表加载失败：{e}', e=e), 'score': 0, 'max': 100, 'details': []}
    start = check(ref, N.effective({'netlist': nid, 'edits': {'remove': list(tk['remove'])}}))
    total = max(1, len(start['missing']))
    right = max(0, total - len(r['missing']) - len(r['extra']))
    free = {i for i, t in enumerate(start['tests']) if t['ok']}               # passed by a panel with nothing wired ("stays off")
    runs = any(t['ok'] for i, t in enumerate(r['tests']) if i not in free)    # ... count once the machine really does something
    got = {'wiring': right}
    for i, t in enumerate(r['tests']):
        got[f'test{i + 1}'] = 1 if t['ok'] and (i not in free or runs) else 0
    det, tot, mx = [], 0.0, 0.0
    for rule in (scene.get('scoring') or {}).get('rules') or []:
        k, w = rule.get('key'), float(rule.get('weight') or 0)
        v = got.get(k)
        full = total if k == 'wiring' else 1
        pt = round(w * min(1.0, (v or 0) / full), 2)
        good = v is not None and v >= full
        why = ''
        if k == 'wiring':
            txt = _tr('接对 {a} / {b} 处', a=right, b=total)
            if r['missing'] or r['extra']:
                why = _tr('少接 {m} 处，多接 {e} 处', m=len(r['missing']), e=len(r['extra']))
        else:
            txt = _tr('通过') if good else _tr('没通过')
            if not good:
                why = _tr('通电试车时 {f} 熔断：接线有短路', f=_tr('、').join(r['blown'])) if r['blown'] else _tr('通电试车时动作不对')
        mx += w
        tot += pt
        det.append({'key': k, 'label': rule.get('label') or k, 'op': rule.get('op'), 'target': full, 'value': v, 'weight': w, 'score': pt, 'ok': good,
                    'goal': rule.get('goal') or '', 'value_text': txt, 'desc': why, 'text': _tr('{a}：{b}', a=rule.get('label') or k, b=txt)})
    return {'ok': True, 'score': round(tot, 2), 'max': round(mx, 2) or 100, 'details': det,
            'stats': {'right': right, 'total': total, 'missing': len(r['missing']), 'extra': len(r['extra']), 'blown': r['blown']},
            'checks': {}, 'log': [{'t': 0, 'msg': r['msg']}]}
