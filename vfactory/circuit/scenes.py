"""Circuit lessons as control scenes: 'circuit_<netlist id>' -> a scene with one control cell holding the circuit part EC1.

control.scenes.get_scene() falls back to this module, so teach (lessons, sandboxes) can open a circuit like any cell scene.
They are not in control.scenes.scene_ids() / list_scenes() (the PLC scene library stays as it is); list them with scene_ids() here.
"""
from __future__ import annotations

from . import netlist as N

PREFIX = 'circuit_'


def scene_ids():
    return [PREFIX + x['id'] for x in N.library()]


def get_scene(sid):
    sid = str(sid or '')
    if not sid.startswith(PREFIX):
        return None
    nid = sid[len(PREFIX):]
    try:
        nl = N.translated(N.load(nid))
    except N.NetlistError:
        return None
    from ..control import catalog
    comp = {'id': 'EC1', 'type': 'circuit', 'label': nl.get('name') or nid, 'pos': [0, 0, 0], 'size': [1.0, 0.6], 'params': {'netlist': nid}}
    cell = {'size': [3, 2], 'components': [comp]}
    cell['io'] = catalog.auto_io(cell, keep=[])
    has_plc = bool(cell['io'])
    return {'id': sid, 'name': nl.get('name') or nid, 'level': nl.get('level') or 1, 'desc': nl.get('desc') or '', 'kind': 'circuit', 'netlist': nid,
            'cell': cell, 'io': cell['io'], 'plc': {'mode': 'internal', 'scan_ms': 20} if has_plc else {'mode': 'none'},
            'test': {'duration': 30, 'steps': []}, 'scoring': {'rules': []},
            'circuit': {'tests': [t.get('name') or '' for t in nl.get('tests') or []], 'fault_points': len(nl.get('fault_points') or [])}}


def list_scenes():
    out = []
    for sid in scene_ids():
        s = get_scene(sid)
        if s:
            out.append({'id': s['id'], 'name': s['name'], 'level': s['level'], 'desc': s['desc'], 'kind': 'circuit', 'netlist': s['netlist'],
                        'tests': len(s['circuit']['tests']), 'fault_points': s['circuit']['fault_points']})
    out.sort(key=lambda x: (x.get('level') or 99, x['id']))
    return out
