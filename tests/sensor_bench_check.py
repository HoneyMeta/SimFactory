"""Sensor bench check (7.0 S9, vfactory/sensors): part numbers and detection physics, the bench stations (settings, limits,
capture / apply), the four sensor scenes s21-s24 (reference scores 100, the starting state and typical wrong answers score less, and
the rule that catches each wrong answer), the PLC I/O wiring diagram with stripped wires and an NPN sensor on a PNP card.
No server needed (the HTTP side: tests/sensor_api_check.py).
    python tests/sensor_bench_check.py
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import i18n_pin  # noqa: E402,F401
import copy
import os
import sys
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding='utf-8')
os.environ.setdefault('VF_HOME', os.path.join(os.environ.get('TEMP', '/tmp'), 'vf_sensor_bench_check'))

import numpy as np  # noqa: E402

from vfactory.circuit import iodiagram  # noqa: E402
from vfactory.circuit import netlist as N  # noqa: E402
from vfactory.control import CellSim, scenes  # noqa: E402
from vfactory.control.scoring import score_scene  # noqa: E402
from vfactory.sensors import bench as SB  # noqa: E402
from vfactory.sensors import models as M  # noqa: E402

res = []
IDS = ('s21_sensor_select', 's22_sensor_wiring', 's23_sensor_distance', 's24_sensor_commission')


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:300])


def part(material='metal', color='grey', kind='part', **a):
    return NS(material=material, color=color, kind=kind, attrs=a)


# ---------------------------------------------------------------- physics
steel, alu, pl = part(alloy='steel'), part(color='white', alloy='aluminium'), part('plastic', 'white')
ok('inductive M18 (Sn 8 mm): steel within 0.81 Sn = 6.48 mm, aluminium 2.59 mm, plastic never',
   abs(M.prox_reach('inductive', 0.008, steel) - 0.00648) < 1e-9 and abs(M.prox_reach('inductive', 0.008, alu) - 0.002592) < 1e-9
   and M.prox_reach('inductive', 0.008, pl) == 0)
ok('capacitive M18: plastic at half the distance of metal', abs(M.prox_reach('capacitive', 0.008, pl) * 2 - M.prox_reach('capacitive', 0.008, steel)) < 1e-12)
ok('reflectance: white 1, black 0.25, clear 0.1, shiny 0.2', (M.reflectance(pl), M.reflectance(part('plastic', 'black')), M.reflectance(part('plastic', 'white', clear=True)),
                                                              M.reflectance(part(color='white', alloy='aluminium', finish='shiny'))) == (1.0, 0.25, 0.1, 0.2))
ok('retro beam: shiny parts only with a polarising filter, clear ones only with a clear-object sensor; through-beam sees shiny',
   not M.beam_sees(part(finish='shiny'), M.params_of('PR-3M')) and M.beam_sees(part(finish='shiny'), M.params_of('PR-3M-P'))
   and not M.beam_sees(part('plastic', clear=True), M.params_of('PR-3M-P')) and M.beam_sees(part('plastic', clear=True), M.params_of('PR-2M-C'))
   and M.beam_sees(part(finish='shiny'), M.params_of('PT-10M')) and not M.beam_sees(part('plastic', clear=True), M.params_of('PT-10M')))
ok('face distance: round part nearer in the middle, a box face flat; axis missing -> None',
   abs(M.face_distance(0, -0.2, 0.06) - 0.14) < 1e-9 and M.face_distance(0.04, -0.2, 0.06) > 0.15 and M.face_distance(0.04, -0.2, 0.06, flat=True) == M.face_distance(0, -0.2, 0.06, flat=True)
   and M.face_distance(0.07, -0.2, 0.06) is None)
ok('every part number has a type, a label and a kind', all(m['type'] in M.KINDS and m['label'] for m in M.MODELS.values()) and len(M.MODELS) == 11)

# ---------------------------------------------------------------- scenes
sc = {s: scenes.get_scene(s) for s in IDS}
ok('four sensor scenes, levels 21-24, each with a bench', [sc[s].get('level') for s in IDS] == [21, 22, 23, 24] and all(SB.has_bench(sc[s]['cell']) for s in IDS),
   [sc[s].get('level') for s in IDS])
ok('s22 and s24 open with the PLC I/O wiring diagram, s21 and s23 without', [iodiagram.has_layer(sc[s]['cell']) for s in IDS] == [False, True, False, True])
diff = {s: {k: v for k, v in SB.capture(sc[s]['cell'])['set'].items() if v != sc[s]['reference']['st']['sensor_cell']['set'].get(k)} for s in IDS}
ok('the starting state differs from the reference answer at the stations to fix', {s: sorted(d) for s, d in diff.items()} == {
    's21_sensor_select': ['B1', 'B2', 'B3', 'B4'], 's22_sensor_wiring': [], 's23_sensor_distance': ['B1', 'B2', 'B3'],
    's24_sensor_commission': ['IND1', 'S0', 'S1', 'S2']}, {s: sorted(d) for s, d in diff.items()})
ok('the I/O table and the task text describe the correct installation (contacts NO; no Chinese text left in the rules)',
   all(e.get('contact', 'NO') == 'NO' for s in IDS for e in sc[s]['io'] if e['dir'] == 'in' and e.get('signal') == 'detect')
   and all('mention' not in r for s in IDS for r in sc[s]['scoring']['rules']))

# ---------------------------------------------------------------- bench: settings, limits, capture / apply
cell = copy.deepcopy(sc['s23_sensor_distance']['cell'])
ok('a field the station does not offer is refused', SB.set_station(cell, 'B1', {'model': 'PD-300'}) == ('field', 'model'), SB.set_station(cell, 'B1', {'model': 'PD-300'}))
ok('sensing distance above the part number maximum is refused', (SB.set_station(cell, 'B1', {'range': 1.5}) or ('',))[0] == 'range')
ok('mounting gap above the bracket limit is refused', (SB.set_station(cell, 'B3', {'gap': 0.05}) or ('',))[0] == 'gap')
ok('unknown station refused', (SB.set_station(cell, 'XX', {'range': 0.5}) or ('',))[0] == 'station')
ok('valid changes are taken', SB.set_station(cell, 'B1', {'range': 0.5}) is None and SB.set_station(cell, 'B3', {'gap': 0.0013}) is None)
b3 = next(c for c in cell['components'] if c['id'] == 'B3')
ok('the proximity switch moves with its mounting gap (face 1.3 mm from the part line)', abs(b3['pos'][1] - (-1.42 + 0.0013 + 0.05)) < 1e-6, b3['pos'])
cap = SB.capture(cell)
fresh = copy.deepcopy(sc['s23_sensor_distance']['cell'])
SB.apply_cell_state(fresh, cap)
ok('capture -> apply on the starting cell gives the same settings and positions', SB.capture(fresh) == cap
   and next(c for c in fresh['components'] if c['id'] == 'B3')['pos'] == b3['pos'], cap['set'])
c21 = copy.deepcopy(sc['s21_sensor_select']['cell'])
SB.set_station(c21, 'B2', {'model': 'PR-3M'})
b2 = next(c for c in c21['components'] if c['id'] == 'B2')
ok('choosing another part number changes the component type and its rated values', b2['type'] == 'retro_sensor' and b2['params'].get('rated') == 3.0, b2)
SB.set_station(c21, 'B2', {'model': 'PD-1000'})
direct = copy.deepcopy(sc['s21_sensor_select']['cell'])
SB.set_station(direct, 'B2', {'model': 'PD-1000'})
b2a, b2b = (next(c for c in x['components'] if c['id'] == 'B2') for x in (c21, direct))
ok('the result does not depend on the way there (PR-3M then PD-1000 = PD-1000 at once)', b2a == b2b and b2a['type'] == 'diffuse_sensor', (b2a, b2b))

# ---------------------------------------------------------------- scoring: reference, start, wrong answers
WRONG = {
    's21_sensor_select': [('start', None, ['b1_ok', 'b2_ok', 'b3_ok', 'b4_ok']), ('B1 IND-M12-4: aluminium out of reach', {'B1': {'model': 'IND-M12-4'}}, ['b1_ok']),
                          ('B2 PD-1000: black cartons missed', {'B2': {'model': 'PD-1000'}}, ['b2_ok']),
                          ('B3 PT-10M: clear bottles missed', {'B3': {'model': 'PT-10M'}}, ['b3_ok']),
                          ('B4 PR-3M: shiny cans reflect', {'B4': {'model': 'PR-3M'}}, ['b4_ok'])],
    's23_sensor_distance': [('start', None, ['b1_ok', 'b2_ok', 'b3_ok']), ('B1 300 mm: grey cartons missed', {'B1': {'range': 0.3}}, ['b1_ok']),
                            ('B1 700 mm: sees the rail', {'B1': {'range': 0.7}}, ['b1_ok']), ('B2 1000 mm: sees the next line', {'B2': {'range': 1.0}}, ['b2_ok']),
                            ('B3 gap 0.6 mm: face rubbed', {'B3': {'gap': 0.0006}}, ['sensors.B3.hits']),
                            ('B3 gap 2 mm: aluminium missed', {'B3': {'gap': 0.002}}, ['b3_ok'])],
    's24_sensor_commission': [('start', None, ['s0_ok', 'ind_ok', 's1_ok', 's2_ok', 'sort_accuracy']), ('S0 280 mm: flicker', {'S0': {'range': 0.28}}, ['s0_ok']),
                              ('IND1 NPN on the PNP card', {'IND1': {'out': 'npn'}}, ['ind_ok', 'sort_accuracy']),
                              ('S1 light-on', {'S1': {'mode': 'L'}}, ['s1_ok']), ('S2 1000 mm: sees the rail', {'S2': {'range': 1.0}}, ['s2_ok']),
                              ('S2 300 mm: blue parts missed', {'S2': {'range': 0.3}}, ['s2_ok'])],
}


def run(sid, sets=None, edits=None, start=False, seed=None):
    prog = copy.deepcopy(sc[sid]['reference']['st'])
    if start:
        prog.pop('sensor_cell', None)
    else:
        for k, v in (sets or {}).items():
            prog['sensor_cell']['set'][k].update(v)
        if edits is not None:
            prog['sensor_cell']['edits'] = {'EIO': edits}
    r = score_scene(sc[sid], program=prog, seed=seed)
    return r['score'], sorted(d['key'] for d in r['details'] if not d['ok'])


for sid in IDS:
    got = [run(sid, seed=s) for s in (None, 3, 7)]
    ok(f'{sid}: the reference answer scores 100 (three seeds)', all(g == (100.0, []) for g in got), got)
for sid, rows in WRONG.items():
    for label, sets, fails in rows:
        g = run(sid, sets, start=sets is None)
        ok(f'{sid}: {label} -> fails {fails}', g[1] == sorted(fails) and g[0] <= 80, g)

# s22: the wiring (student edits of the PLC I/O wiring diagram)
s22 = sc['s22_sensor_wiring']
nl, link = iodiagram.build(s22['cell'], s22['io'], 'pnp')
nl = N.load(nl)
dev = {x['comp']: x['dev'] for x in link['in']}
strip = set(iodiagram.strip_ids(s22['cell'], 'pnp', ['S1', 'IND1', 'P1', '1M']))
wires = {w['id']: w for w in nl['wires']}
in_devs = {x['dev'] for x in link['in'] if x['comp'] in ('S1', 'IND1', 'P1')}
ends = {i: (str(wires[i]['from']), str(wires[i]['to'])) for i in strip}
ok('s22 stripped wires: both 3-wire sensors, both magnetic switches and 1M; the pusher valve and the motor stay wired',
   len(strip) == 11 and all(any(e.split(':')[0] in in_devs for e in ends[i]) or 'PLC:1M' in ends[i] for i in strip)
   and not any(e.startswith(('YV', 'KM')) for i in strip for e in ends[i]), sorted(strip))
lay = next(c for c in s22['cell']['components'] if iodiagram.is_layer(c))
ok('s22 starts with those wires removed', sorted((lay['params'].get('edits') or {}).get('remove') or []) == sorted(strip))
w1m = [i for i in wires if 'PLC:1M' in (wires[i]['from'], wires[i]['to'])]
bk = {k: next(w for w in nl['wires'] if w['from'] == dev[k] + ':BK') for k in ('IND1', 'S1')}
bn, bu = (next(w for w in nl['wires'] if w['to'] == dev['IND1'] + t) for t in (':BN', ':BU'))
for label, edits, fails in (
        ('start: nothing wired', None, ['ind_ok', 'p1_ok', 's1_ok', 'sort_accuracy']),
        ('1M not connected', {'remove': w1m}, ['ind_ok', 'p1_ok', 's1_ok', 'sort_accuracy']),
        ('1M on L+ instead of M', {'remove': w1m, 'add': [{'from': 'PLC:L+', 'to': 'PLC:1M'}]}, ['ind_ok', 'p1_ok', 's1_ok', 'sort_accuracy']),
        ('black wires of IND1 and S1 swapped', {'remove': [bk['IND1']['id'], bk['S1']['id']], 'add': [{'from': dev['IND1'] + ':BK', 'to': bk['S1']['to']},
                                                                                                    {'from': dev['S1'] + ':BK', 'to': bk['IND1']['to']}]},
         ['ind_ok', 'p1_ok', 's1_ok', 'sort_accuracy']),
        ('IND1 brown and blue swapped', {'remove': [bn['id'], bu['id']], 'add': [{'from': 'PLC:L+', 'to': dev['IND1'] + ':BU'}, {'from': 'PLC:M', 'to': dev['IND1'] + ':BN'}]},
         ['ind_ok', 'p1_ok', 'sort_accuracy'])):
    g = run('s22_sensor_wiring', start=edits is None, edits=edits)
    ok(f's22_sensor_wiring: {label} -> fails {fails}', g[1] == sorted(fails) and g[0] <= 50, g)

# ---------------------------------------------------------------- NPN sensor on a PNP card: lamp on, PLC input off
c24 = copy.deepcopy(sc['s24_sensor_commission']['cell'])
SB.apply_cell_state(c24, sc['s24_sensor_commission']['reference']['st']['sensor_cell'])
SB.set_station(c24, 'IND1', {'out': 'npn'})
sim = CellSim(c24, np.random.default_rng(1))
ind, lamp, inp = sim.comps['IND1'], 0, 0
for _ in range(int(16 / 0.02)):
    sim.apply_outputs({'C1_FWD': True})
    sim.step(0.02)
    lamp += bool(ind.sig.get('detect'))
    inp += bool(sim.inputs()['IND1'])
ok('s24: an NPN switch on the PNP input card lights its lamp but the PLC input stays 0', lamp > 5 and inp == 0, (lamp, inp))
SB.set_station(c24, 'IND1', {'out': 'pnp'})
sim = CellSim(c24, np.random.default_rng(1))
inp = 0
for _ in range(int(16 / 0.02)):
    sim.apply_outputs({'C1_FWD': True})
    sim.step(0.02)
    inp += bool(sim.inputs()['IND1'])
ok('... and as PNP the PLC input follows the lamp', inp > 5, inp)
nl24, _l = iodiagram.build(c24, sc['s24_sensor_commission']['io'], 'pnp')
ok('the wiring diagram draws each sensor with its own output type', all(d['params'].get('out') == 'pnp' for d in nl24['components'] if d.get('type') == 'sensor'))

n_ok = sum(1 for _, c in res if c)
print(f'\n{n_ok}/{len(res)} passed')
sys.exit(0 if n_ok == len(res) else 1)
