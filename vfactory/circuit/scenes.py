"""Circuit lessons as control scenes: 'circuit_<netlist id>' -> a scene with one control cell holding the circuit part EC1.
Wiring tasks (netlist `wiring_tasks`, see wiring.py): 'circuit_<netlist id>__<task id>' -> the same scene with the task's wires
removed from the part (params.edits) and a `wiring_task` summary.

A netlist with PLC terminals can carry a PLC lesson (`plc_lesson`: reference program, test steps, scoring rules, task text),
for example a machine whose control circuit was replaced by a PLC: the scene then grades a program like any PLC scene.

control.scenes.get_scene() falls back to this module, so teach (lessons, sandboxes) can open a circuit like any cell scene.
They are not in control.scenes.scene_ids() / list_scenes() (the PLC scene library stays as it is); list them with scene_ids() here.
"""
from __future__ import annotations

from . import netlist as N

PREFIX = 'circuit_'


def scene_ids():
    from . import wiring
    return [PREFIX + x['id'] for x in N.library()] + [PREFIX + t['key'] for t in wiring.tasks()]


def get_scene(sid):
    sid = str(sid or '')
    if not sid.startswith(PREFIX):
        return None
    nid = sid[len(PREFIX):]
    tk = None
    if '__' in nid:
        from . import wiring
        tk = wiring.task(nid)
        if tk is None:
            return None
        nid = tk['netlist']
    try:
        nl = N.translated(N.load(nid))
    except N.NetlistError:
        return None
    from ..control import catalog
    params = {'netlist': nid}
    name, desc = nl.get('name') or nid, nl.get('desc') or ''
    if tk is not None:
        params['edits'] = {'remove': list(tk['remove'])}
        t = next((x for x in nl.get('wiring_tasks') or [] if str(x.get('id')) == tk['id']), {})
        name, desc = t.get('name') or name, t.get('desc') or desc
    comp = {'id': 'EC1', 'type': 'circuit', 'label': nl.get('name') or nid, 'pos': [0, 0, 0], 'size': [1.0, 0.6], 'params': params}
    cell = {'size': [3, 2], 'components': [comp]}
    cell['io'] = catalog.auto_io(cell, keep=[])
    has_plc = bool(cell['io'])
    out = {'id': sid, 'name': name, 'level': nl.get('level') or 1, 'desc': desc, 'kind': 'circuit', 'netlist': nid,
           'cell': cell, 'io': cell['io'], 'plc': {'mode': 'internal', 'scan_ms': 20} if has_plc else {'mode': 'none'},
           'test': {'duration': 30, 'steps': []}, 'scoring': {'rules': []},
           'circuit': {'tests': [t.get('name') or '' for t in nl.get('tests') or []], 'fault_points': len(nl.get('fault_points') or [])}}
    if tk is not None:
        out['wiring_task'] = {'id': tk['id'], 'name': name, 'desc': desc, 'remove': list(tk['remove']), 'n': tk['n']}
    les = nl.get('plc_lesson')
    if has_plc and isinstance(les, dict) and tk is None:
        import copy
        for k in ('reference', 'test', 'scoring', 'task_md', 'hints', 'faults'):
            if les.get(k) is not None:
                out[k] = copy.deepcopy(les[k])
        out['plc_lesson'] = True
    return out


def list_scenes():
    out = []
    for sid in scene_ids():
        s = get_scene(sid)
        if s:
            x = {'id': s['id'], 'name': s['name'], 'level': s['level'], 'desc': s['desc'], 'kind': 'circuit', 'netlist': s['netlist'],
                 'tests': len(s['circuit']['tests']), 'fault_points': s['circuit']['fault_points']}
            if s.get('wiring_task'):
                x['wiring_task'] = s['wiring_task']['n']
            if s.get('plc_lesson'):
                x['plc_lesson'] = len((s.get('scoring') or {}).get('rules') or [])
            out.append(x)
    out.sort(key=lambda x: (x.get('level') or 99, x['netlist'], x['id']))
    return out
