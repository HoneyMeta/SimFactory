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
    for x in N.library():
        if nid and x['id'] != nid:
            continue
        try:
            nl = N.load(x['id'])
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
