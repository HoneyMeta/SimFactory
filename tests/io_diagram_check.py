"""PLC I/O wiring diagram check (7.0 E2, vfactory/circuit/iodiagram.py): the netlist generated from a control cell's I/O table and its
link to the cell simulation. No server needed.

  - the scene flag: s01, s02 and s16 open with the layer, the other PLC scenes without; the layer adds no I/O
  - the generated netlist: valid, a PLC terminal per addressed BOOL point, the right field device per signal, 5 outputs per common
  - at rest the PLC inputs read through the diagram equal the plain cell's, in every scene and every component type (PNP and NPN)
  - a field button sets the PLC input, a PLC output energises the coil and the actuator follows; sensors (3-wire PNP/NPN, 2-wire)
  - wire_break is an open wire in the diagram only, for a part and for an I/O point; clearing it; circuit faults (coil open, QF1 off)
  - operating a field device in the circuit panel goes to the cell's own button / switch; sensors refuse
  - every reference program of the 16 PLC scenes still scores 100 with the layer on (odd scenes PNP, even ones NPN)
    python tests/io_diagram_check.py [--quick]      (--quick: skip the 16 scoring runs)
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import i18n_pin  # noqa: E402,F401
import copy
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding='utf-8')
os.environ.setdefault('VF_HOME', os.path.join(os.environ.get('TEMP', '/tmp'), 'vf_io_diagram_check'))

from vfactory.circuit import iodiagram  # noqa: E402
from vfactory.circuit import netlist as N  # noqa: E402
from vfactory.control import CellSim, catalog, scenes  # noqa: E402

QUICK = '--quick' in sys.argv
res = []


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:300])


def plain(cell):
    return iodiagram.remove_layer(copy.deepcopy(cell))


def layered(cell, style='pnp'):
    return iodiagram.add_layer(plain(cell), {'style': style})


def dev_of(sim, name):
    return sim.link.ckt.devs[sim.link.lin[name]['dev']] if name in sim.link.lin else sim.link.ckt.devs[sim.link.lout[name]['dev']]


# ---------------------------------------------------------------- scene flag
ids = scenes.scene_ids()
on = [s for s in ids if iodiagram.has_layer(scenes.get_scene(s)['cell'])]
ok('scene flag: s01, s02, s16 and the sensor scenes s22, s24 open with the PLC wiring diagram, the other PLC scenes without',
   on == ['s01_motor_latch', 's02_fwd_rev', 's16_food_line', 's22_sensor_wiring', 's24_sensor_commission'], on)
s01 = scenes.get_scene('s01_motor_latch')
eio = [c for c in s01['cell']['components'] if c['type'] == 'circuit']
ok('the layer part: one circuit part EIO with io_link, no netlist of its own', len(eio) == 1 and eio[0]['id'] == 'EIO' and eio[0]['params'] == {'io_link': True, 'style': 'pnp'},
   eio)
ok('the layer adds no I/O (catalog and auto_io)', catalog.circuit_points(eio[0]) == {'in': [], 'out': []}
   and [e['name'] for e in catalog.auto_io(s01['cell'], keep=[])] == [e['name'] for e in catalog.auto_io(plain(s01['cell']), keep=[])])
ok('s02 is drawn NPN (sinking), s16 PNP', scenes.get_scene('s02_fwd_rev')['circuit_layer'] == {'style': 'npn'}
   and scenes.get_scene('s16_food_line')['circuit_layer'] == {'style': 'pnp'})

# ---------------------------------------------------------------- generated netlist
s16 = scenes.get_scene('s16_food_line')
nl, link = iodiagram.build(s16['cell'], s16['io'], 'pnp')
nn = N.load(nl)
ok('s16 netlist valid', not [m for lv, m in N.validate(nn) if lv == 'error'], N.validate(nn))
ok('sheets: PLC supply, one per input byte, outputs', [s['id'] for s in nn['sheets']] == ['pwr', 'di0', 'di1', 'di2', 'dq0'], [s['name'] for s in nn['sheets']])
plc = next(c for c in nn['components'] if c['type'] == 'plc')
bools = [e for e in s16['io'] if e['type'] == 'BOOL']
ok('a PLC terminal for every addressed BOOL point, with the address of the I/O table',
   sorted(d['addr'] for d in plc['params']['di'] + plc['params']['dq']) == sorted(e['addr'] for e in bools)
   and all(d['name'] == next(e['name'] for e in bools if e['addr'] == d['addr']) for d in plc['params']['di'] + plc['params']['dq']))
ok('relay outputs: five on one common (1L Q0.0-Q0.4, 2L Q0.5-Q1.1)', [d['com'] for d in plc['params']['dq']] == ['1L'] * 5 + ['2L'] * 5, [d['com'] for d in plc['params']['dq']])
byid = {c['id']: c for c in nn['components']}
kinds = {x['name']: byid[x['dev']] for x in link['in'] + link['out']}


def kind(name):
    c = kinds[name]
    p = c['params']
    return c['type'] + ('/' + str(p.get('kind')) if c['type'] == 'button' else '/w%s' % p.get('wires') if c['type'] == 'sensor' else '') \
        + ('/' + p['sym'] if c['type'] == 'sensor' and p.get('wires') == 0 else '')


want = {'START': 'button/no', 'STOP': 'button/nc', 'ESTOP': 'button/estop', 'S_FILL': 'sensor/w3', 'LB1_GAP': 'sensor/w3', 'F1_LEVEL': 'sensor/w3',
        'P_NG_FRONT': 'sensor/w2', 'CP1_READY': 'sensor/w0/no', 'C1_FWD': 'contactor', 'LAMP_RUN': 'lamp', 'ST1_RAISE': 'solenoid', 'P_NG_EXTEND': 'solenoid',
        'F1_VALVE': 'solenoid', 'CP1_START': 'relay', 'LB1_FEED': 'relay'}
got = {k: kind(k) for k in want}
ok('field devices: buttons, 3-wire sensors, 2-wire cylinder switches, contacts; contactor, lamp, valves, interface relays', got == want,
   {k: v for k, v in got.items() if v != want[k]})
s1 = N.load(iodiagram.build(s01['cell'], s01['io'], 'pnp')[0])
b1 = {c['id']: c for c in s1['components']}
ok('motor feedback: thermal overload contact FR 95-96 (NC), rotation monitor KS; device codes SB / FR / KS / KM / HL',
   b1['FR1']['params'] == {'wires': 0, 'sym': 'fr', 'contact': '95-96:NC', 'linked': True} and b1['KS1']['params']['sym'] == 'ks'
   and {'SB1', 'SB2', 'KM1', 'HL1'} <= set(b1), sorted(b1))
ok('every DI / DQ wire is named after its terminal (I0.0, Q0.0): that is where wire_break goes',
   all(any(w['id'] == x['wire'] for w in nn['wires']) for x in link['in'] + link['out']))

# ---------------------------------------------------------------- at rest
diff = []
for i, sid in enumerate(ids):
    sc = scenes.get_scene(sid)
    for style in ('pnp',) if sc['cell'].get('sensor_bench') else ('pnp', 'npn'):   # 7.0 S9 bench sensors carry their own PNP / NPN type
        a, b = CellSim(layered(sc['cell'], style)), CellSim(plain(sc['cell']))
        if a.link is None:
            diff.append((sid, style, 'no link', a.comps.get('EIO') and a.comps['EIO'].error))
            continue
        ia, ib = a.inputs(), b.inputs()
        if ia != ib:
            diff.append((sid, style, {k: (ia[k], ib.get(k)) for k in ia if ia[k] != ib.get(k)}))
ok('at rest the PLC inputs through the diagram equal the plain cell, 16 scenes x PNP / NPN', not diff, diff[:4])

# a cell with the rest of the component types: selector switches (2 and 3 positions), turntable, lift, gripper
cell = {'size': [8, 4], 'components': [
    {'id': 'SW1', 'type': 'switch', 'pos': [-3, 1.5, 0.95], 'params': {'positions': 2}},
    {'id': 'SW2', 'type': 'switch', 'pos': [-2.8, 1.5, 0.95], 'params': {'positions': 3}},
    {'id': 'T1', 'type': 'turntable', 'pos': [0, 0, 0]}, {'id': 'L1', 'type': 'lift', 'pos': [2, 0, 0]},
    {'id': 'G1', 'type': 'gripper', 'pos': [-2, 0, 0.5]}, {'id': 'PP1', 'type': 'pick_place', 'pos': [-1, -1, 0]},
    {'id': 'LP1', 'type': 'lamp', 'pos': [-2.6, 1.5, 0.95], 'params': {'color': 'red'}}]}
cell['io'] = catalog.auto_io(cell, keep=[])
for style in ('pnp', 'npn'):
    a, b = CellSim(layered(cell, style)), CellSim(plain(cell))
    ok(f'other part types ({style}): valid diagram, inputs at rest equal', a.link is not None and a.inputs() == b.inputs()
       and not [m for lv, m in N.validate(a.link.ckt.nl) if lv == 'error'], (a.link and a.link.error, a.inputs() == b.inputs()))
a = CellSim(layered(cell, 'pnp'))
sa1, sa2 = dev_of(a, 'SW1'), dev_of(a, 'SW2_LEFT')
ok('selector switches: SA with 2 positions, SA with L / 0 / R and two contacts', sa1.type == 'selector' and sa2.positions == ['L', '0', 'R']
   and dev_of(a, 'SW2_RIGHT') is sa2, (sa1.type, sa2.positions))
a.panel('SW2', 'set', -1)
i1 = a.inputs()
a.panel('SW2', 'set', 1)
i2 = a.inputs()
a.panel('SW1', 'toggle')
i3 = a.inputs()
ok('3-position switch: left / right reach the PLC through contacts 13-14 / 23-24; 2-position switch', i1['SW2_LEFT'] and not i1['SW2_RIGHT'] and i2['SW2_RIGHT']
   and not i2['SW2_LEFT'] and sa2.pos == 'R' and i3['SW1'] and sa1.pos == '1', (i1, i2))
ok('turntable / lift positions are position switches SQ, gripper and pick-and-place ends are 2-wire switches',
   dev_of(a, 'T1_HOME').id.startswith('SQ') and dev_of(a, 'L1_BOTTOM').id.startswith('SQ') and dev_of(a, 'G1_CLOSED').p['wires'] == 2
   and dev_of(a, 'PP1_X_BACK').p['wires'] == 2 and dev_of(a, 'T1_PART').p['wires'] == 3, [dev_of(a, n).id for n in ('T1_HOME', 'G1_CLOSED', 'T1_PART')])

# ---------------------------------------------------------------- link: buttons, outputs
for style in ('pnp', 'npn'):
    a = CellSim(layered(s01['cell'], style))
    ck, sb = a.link.ckt, dev_of(a, 'START')
    plcd = ck.devs['PLC']
    a.panel('START', 'press', None, None)
    i1 = a.inputs()
    st1 = (sb.pressed, plcd.ins['START'])
    a.panel('START', 'release')
    a.panel('STOP', 'press', None, None)
    i2 = a.inputs()
    a.panel('STOP', 'release')
    ok(f'{style}: pressing START closes SB1 and sets the PLC input; pressing STOP (NC) clears STOP', i1['START'] and st1 == (True, True) and not i2['STOP']
       and a.inputs()['STOP'], (i1, i2))
    a.apply_outputs({'M1_RUN': True, 'LAMP_RUN': True})
    km, hl = dev_of(a, 'M1_RUN'), dev_of(a, 'LAMP_RUN')
    cmd1 = (a.comps['M1'].cmd.get('run'), a.comps['LAMP_RUN'].cmd.get('on'), km.want, hl.lit)
    for _ in range(5):
        a.step()
    ok(f'{style}: a PLC output closes its relay contact, KM1 picks up (24 V DC coil), the lamp lights, the motor runs', cmd1 == (True, True, True, True)
       and km.pos and a.comps['M1'].energized and abs(km.vc - 24) < 1.5, (cmd1, km.pos, round(km.vc, 1)))
    a.apply_outputs({'M1_RUN': False, 'LAMP_RUN': False})
    ok(f'{style}: output off: coil released', not a.comps['M1'].cmd.get('run') and not km.want and not hl.lit)
    if style == 'pnp':
        v = ck.measure('PLC:I0.2', 'PLC:1M', 'dcv')
        a.panel('START', 'press', None, None)
        a.inputs()
        v2 = ck.measure('PLC:I0.2', 'PLC:1M', 'dcv')
        a.panel('START', 'release')
        ok('multimeter on the input: 0 V released, 24 V pressed', abs(v['value']) < 1 and abs(v2['value'] - 24) < 1.5, (v.get('display'), v2.get('display')))

# ---------------------------------------------------------------- sensors
for style in ('pnp', 'npn'):
    a = CellSim(layered(s16['cell'], style))
    ck = a.link.ckt
    b = dev_of(a, 'S_FILL')
    a.comps['S_FILL'].sig['detect'] = True
    i1 = a.inputs()
    a.comps['S_FILL'].sig['detect'] = False
    i0 = a.inputs()
    ok(f'{style}: 3-wire sensor powered from L+/M, its output sets the PLC input', b.powered and i1['S_FILL'] and not i0['S_FILL'] and b.npn == (style == 'npn'),
       (b.powered, i1['S_FILL'], i0['S_FILL']))
    bn = next(w['id'] for w in ck.wires.values() if w['to'] == f'{b.id}:BN')
    ck.inject('open_wire', bn)
    a.comps['S_FILL'].sig['detect'] = True
    i2 = a.inputs()
    ok(f'{style}: brown wire open: the sensor has no supply, the PLC input stays off', not b.powered and not i2['S_FILL'], b.view())
    ck.clear()
    a.comps['S_FILL'].sig['detect'] = False
    rd = dev_of(a, 'P_NG_BACK')
    i3 = a.inputs()
    t = a.link.lin['P_NG_FRONT']['wire']
    vleak = ck.measure(f'PLC:{t}', 'PLC:1M', 'dcv')['value']
    ok(f'{style}: 2-wire switch: at the back end the input is on; the open one leaks a few volts, below the input threshold', rd.p['wires'] == 2 and i3['P_NG_BACK']
       and not i3['P_NG_FRONT'] and 2 < abs(vleak) < 15, round(vleak, 2))

# ---------------------------------------------------------------- faults
a = CellSim(scenes.get_scene('s01_motor_latch')['cell'])
ck = a.link.ckt
r = a.inject('START', 'wire_break')
fl = a.fault_list()
a.panel('START', 'press', None, None)
ok('wire_break on a part: an open wire I0.2 in the diagram, nothing in the cell, START stays off when pressed', r == '' and not a.faults and not a.io_faults
   and [f['target'] for f in ck.fault_list()] == ['I0.2'] and fl == [{'comp': 'START', 'kind': 'wire_break', 'label': catalog.FAULTS['wire_break'], 'circuit': fl[0]['circuit'], 'via': 'EIO'}]
   and not a.inputs()['START'], (r, fl, ck.fault_list()))
ok('the same fault again: still one open wire', a.inject('START', 'wire_break') == '' and len(ck.fault_list()) == 1)
a.clear_faults('START')
ok('clear_faults(START) closes the wire again', not ck.fault_list() and not a.fault_list() and a.inputs()['START'])
a.panel('START', 'release')
r = a.inject('M1_RUN', 'wire_break')
a.apply_outputs({'M1_RUN': True})
fl = a.fault_list()
ok('wire_break on an output point: wire Q0.0 open, the output is on but the contactor stays out', r == '' and fl[0]['comp'] == 'M1_RUN' and fl[0].get('io')
   and a.outputs['M1_RUN'] is True and not a.comps['M1'].cmd.get('run') and a.link_faults_of(a.io_by_name['M1_RUN']) == {'wire_break'}, fl)
a.clear_link_fault('M1_RUN', 'wire_break')
a.apply_outputs({'M1_RUN': True})
ok('clear_link_fault (work order / teacher clears one fault): the contactor picks up', a.comps['M1'].cmd.get('run') and not a.fault_list())
r = a.inject('M1', 'wire_break')
a.apply_outputs({'M1_RUN': True})
ok('wire_break on the motor: its output and both feedback wires open', r == '' and sorted(f['target'] for f in ck.fault_list()) == ['I0.0', 'I0.1', 'Q0.0']
   and len(a.fault_list()) == 1 and not a.comps['M1'].cmd.get('run') and not a.inputs()['M1_OL_OK'], ck.fault_list())
a.clear_faults()
ok('clear_faults() clears the diagram too', not ck.fault_list() and not a.fault_list() and a.inputs()['M1_OL_OK'])
r = a.inject('EIO', 'circuit:coil_open@' + a.link.lout['M1_RUN']['dev'])
a.apply_outputs({'M1_RUN': True})
ok('a circuit fault in the diagram (KM1 coil open): the motor does not run', r == '' and not a.comps['M1'].cmd.get('run')
   and a.fault_list()[0]['kind'].startswith('circuit:coil_open'), a.fault_list())
a.clear_faults()
err = a.circuit_operate(a.link, 'QF1', 'off')
a.apply_outputs({'M1_RUN': True})
ok('QF1 off: the PLC is dark, no inputs, no outputs', err == '' and not ck.devs['PLC'].powered and not a.inputs()['STOP'] and not a.comps['M1'].cmd.get('run'))
a.circuit_operate(a.link, 'QF1', 'on')
a.apply_outputs({'M1_RUN': False})

# ---------------------------------------------------------------- operating field devices in the circuit panel
sb = a.link.lin['START']['dev']
e1 = a.circuit_operate(a.link, sb, 'press')
p1 = (a.comps['START'].state, a.inputs()['START'], ck.devs[sb].pressed)
e2 = a.circuit_operate(a.link, sb, 'release')
e3 = a.circuit_operate(a.link, a.link.lin['M1_OL_OK']['dev'], 'actuate')
ev = [e for e in ck.events if e['kind'] == 'operate']
ok('pressing SB1 in the circuit panel presses the cell button START (the diagram follows); FR1 refuses', e1 == e2 == '' and p1 == (1, True, True)
   and a.comps['START'].state == 0 and e3 and ev and ev[-1]['dev'] == sb, (e1, p1, e3))

# ---------------------------------------------------------------- wiring check against the generated netlist
cc = a.link
from vfactory.circuit import wiring  # noqa: E402
r = wiring.check(cc.base(), cc.ckt.nl | {'wires': list(cc.ckt.wires.values())}, run_tests=True)
ok('wiring check against the generated reference: equivalent', r['ok'] and r['equivalent'], r.get('msg'))

# ---------------------------------------------------------------- scoring with the layer on
if not QUICK:
    from vfactory.control import scoring
    t0 = time.time()
    bad = []
    for i, sid in enumerate(ids):
        sc = scenes.get_scene(sid)
        sc['cell'] = layered(sc['cell'], 'pnp' if i % 2 == 0 or sc['cell'].get('sensor_bench') else 'npn')
        r = scoring.score_scene(sc, sc['reference']['st'])
        if not (r['score'] == r['max'] == 100):
            bad.append((sid, r['score'], [d['text'] for d in r['details'] if not d['ok']][:3] or r.get('error')))
    ok('the 16 reference programs score 100 with the PLC wiring diagram on (PNP / NPN alternating)', not bad, bad)
    sc = scenes.get_scene('s02_fwd_rev')
    r = scoring.score_scene(sc, {'lang': 'ST', 'vars': [], 'source': 'M1_FWD := (FWD OR M1_FWD) AND STOP;\nM1_REV := (REV OR M1_REV) AND STOP;'})
    ok('s02 with the diagram: a program without interlock still loses the interlock points (no hardware interlock drawn)',
       r['score'] < 70 and not next(d for d in r['details'] if d['key'] == 'interlock_ok')['ok'], r['score'])
    print(f'   scoring {time.time() - t0:.1f}s')

bad = [n for n, g in res if not g]
print(f'\n{len(res) - len(bad)}/{len(res)} passed', ('; failed: ' + ', '.join(bad)) if bad else '')
sys.exit(1 if bad else 0)
