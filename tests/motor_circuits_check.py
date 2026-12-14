"""Motor control circuits of the open-source library (vfactory/circuit/examples): every circuit checked on its own.

For each of the ten textbook circuits (start-stop, forward-reverse, star-delta, jog and run, sequence start, two places,
DC injection braking, two-speed motor, automatic back-and-forth, plug braking):
  - the netlist validates; main and control sheets; every wire has a wire number;
  - the circuit's own functional tests pass;
  - >= 4 fault points, numbered, each with a symptom; injecting one breaks at least one test and the first repair action of its
    kind ('replace', 'reconnect', ...) makes all tests pass again;
  - it opens as the circuit scene circuit_<id>; the English map covers every displayed Chinese text and has no unused entries.
Plus a few behaviours the tests above rely on: the split main poles of a contactor, the braking current of DC injection,
an open lead of a two-speed motor at high speed, the speed relay of plug braking, the limit switches of the back-and-forth table.

    python tests/motor_circuits_check.py
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import i18n_pin  # noqa: E402,F401
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding='utf-8')

from vfactory import i18n  # noqa: E402
from vfactory.circuit import faults as F, functest, scenes  # noqa: E402
from vfactory.circuit import netlist as N  # noqa: E402
from vfactory.circuit.engine import Circuit  # noqa: E402

IDS = ('start_stop', 'fwd_rev', 'star_delta', 'jog_run', 'seq_start', 'two_place', 'dc_brake', 'two_speed', 'auto_return', 'plug_brake')
EX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'vfactory', 'circuit', 'examples')
CJK = re.compile(r'[　-〿一-鿿＀-￯]')
R = []


def ok(name, cond, info=''):
    R.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name + (f'  {str(info)[:400]}' if info and not cond else ''), flush=True)


def run(nl, steps, inject=None, repair=None):
    c = Circuit(nl)
    if inject is not None:
        _, err = c.inject(point=inject)
        if err:
            return {'ok': False, 'errors': [err], 'checks': []}
    if repair:
        c.repair(*repair)
    return functest.run(c, steps)


def bad(r):
    return [(x['path'], x['want'], x['got']) for x in r.get('checks') or [] if not x['ok']][:4] + list(r.get('errors') or [])[:2]


lib = {x['id']: x for x in N.library()}
ok('library: all ten motor control circuits are core examples', all(lib.get(i, {}).get('core') for i in IDS), sorted(lib))
EN = i18n._load('en')
for nid in IDS:
    t0 = time.time()
    nl = N.load(nid)
    ok(f'{nid}: validates, has a main and a control sheet', N.validate(nl) == [] and {'main', 'ctrl'} <= {s['id'] for s in nl['sheets']}, N.validate(nl))
    ok(f'{nid}: every wire has a wire number', all(w.get('no') for w in nl['wires']), [w['id'] for w in nl['wires'] if not w.get('no')][:5])
    res = [(t['name'], run(nl, t['steps'])) for t in nl['tests']]
    ok(f'{nid}: {len(res)} functional tests pass', res and all(r['ok'] for _, r in res), [(n, bad(r)) for n, r in res if not r['ok']])
    fps = nl['fault_points']
    ok(f'{nid}: >= 4 fault points, numbered, each with a symptom', len(fps) >= 4 and all(fp.get('no') and fp.get('symptom') for fp in fps)
       and len({fp['no'] for fp in fps}) == len(fps))
    for fp in fps:
        broken = [t['name'] for t in nl['tests'] if not run(nl, t['steps'], inject=fp['no'])['ok']]
        fix = F.FIX[fp['kind']][0]
        still = [t['name'] for t in nl['tests'] if not run(nl, t['steps'], inject=fp['no'], repair=(fp['target'], fix))['ok']]
        ok(f"{nid}: fault {fp['no']} ({fp['kind']} {fp['target']}) breaks a test, '{fix}' repairs it", broken and not still,
           {'broken': broken, 'still': still})
    s = scenes.get_scene('circuit_' + nid)
    ok(f'{nid}: opens as the scene circuit_{nid}', s and s['netlist'] == nid and s['cell']['components'][0]['params']['netlist'] == nid)
    # English map
    with open(os.path.join(EX, 'i18n', nid + '.en.json'), encoding='utf-8') as f:
        m = json.load(f)
    raw = N.load(nid, raw=True)
    seen, miss = set(), []

    def walk(x, key=None):
        if isinstance(x, str):
            if key not in i18n.CONTENT_SKIP and CJK.search(x):
                seen.add(x)
                if not m.get(x) and not EN.get(x):
                    miss.append(x)
        elif isinstance(x, list):
            for v in x:
                walk(v, key)
        elif isinstance(x, dict):
            for k, v in x.items():
                walk(v, k)
    walk(raw)
    ok(f'{nid}: English map covers every displayed text, no unused entries, no Chinese in values',
       not miss and not (set(m) - seen) and not [v for v in m.values() if CJK.search(v)], {'missing': miss[:4], 'unused': sorted(set(m) - seen)[:4]})
    with i18n.use('en'):
        en = scenes.get_scene('circuit_' + nid)
    ok(f'{nid}: English scene name ({time.time() - t0:.1f} s)', en and not CJK.search(en['name']), en and en['name'])

# ---------------------------------------------------------------- behaviours behind the tests
nl = N.load('dc_brake')
parts = {p['name']: p for p in N.proto(next(c for c in nl['components'] if c['id'] == 'KM2')).parts()}
ok('split contactor: three single main poles (1-2, 3-4, 5-6) and no combined part', {'1-2', '3-4', '5-6'} <= set(parts) and 'main' not in parts
   and all(parts[k]['sym'] == 'km' and parts[k]['kind'] == 'main' for k in ('1-2', '3-4', '5-6')))
xr = N.xref(nl)['KM2']
ok('split contactor: the contact index lists every main pole', len(xr['main']) == 3, xr)


def stop_time(nl, inject=None):
    c = Circuit(nl)
    if inject:
        c.inject(*inject)
    c.operate('QS', 'on')
    c.operate('SB2', 'press', hold=0.3)
    c.run(3)
    c.operate('SB1', 'press', hold=0.3)
    for k in range(300):
        c.advance(0.02)
        if abs(c.get('M1.rpm')) < 5:
            return (k + 1) * 0.02, c
    return None, c


t_full, c = stop_time(nl)
t_half, _ = stop_time(nl, ('diode_open', 'VC:D1'))
ok('DC injection: full-wave braking stops the motor within 3 s', t_full is not None and t_full < 3.0, t_full)
ok('DC injection: half-wave (open diode) brakes clearly slower', t_half is None or t_half > 1.5 * t_full, (t_full, t_half))
c = Circuit(nl)
c.operate('QS', 'on')
c.operate('SB2', 'press', hold=0.3)
c.run(3)
c.operate('SB1', 'press', hold=0.3)
c.run(0.3)
ok('DC injection: braking current about the rated motor current (6-12 A), AC off the motor', 6 <= c.devs['M1'].i_dc * 1.5 <= 12 and c.get('M1.i') < 0.5,
   (c.devs['M1'].i_dc, c.get('M1.i')))
c.run(4)
ok('DC injection: KT ends the braking, nothing energised afterwards', not c.get('KM2') and not c.get('KT') and abs(c.get('M1.rpm')) < 5)

two = N.load('two_speed')
c = Circuit(two)
c.operate('QS', 'on')
c.operate('SB3', 'press', hold=0.3)
c.run(1.5)
low = (c.get('M1.mode'), c.get('M1.dir'), c.get('M1.rpm'))
c.run(6)
high = (c.get('M1.mode'), c.get('M1.dir'), c.get('M1.rpm'))
ok('two-speed: low speed delta then high speed double star, same direction', low[0] == 'D' and high[0] == 'YY' and low[1] == high[1] == 1
   and 1300 < low[2] < 1500 and high[2] > 2700, (low, high))
c = Circuit(two)
c.inject('motor_phase_open', 'M1:2V')
c.operate('QS', 'on')
c.operate('SB3', 'press', hold=0.3)
c.run(5)
r1 = (c.get('M1.single'), c.get('M1.rpm'))
c.run(3)
ok('two-speed: an open high-speed lead (2V) single-phases the motor at high speed, then FR2 trips', r1[0] and r1[1] < 2700 and c.get('FR2')
   and not c.get('KM2'), (r1, c.get('FR2')))

pb = N.load('plug_brake')
c = Circuit(pb)
c.operate('QS', 'on')
c.operate('SB2', 'press', hold=0.3)
c.run(3)
c.operate('SB1', 'press', hold=0.3)
mn, t_ks = 1e9, None
for k in range(150):
    c.advance(0.02)
    mn = min(mn, c.get('M1.rpm'))
    if t_ks is None and not c.get('KS'):
        t_ks = (k + 1) * 0.02
ok('plug braking: KS opens within 1.5 s, the motor never turns backwards', t_ks is not None and t_ks < 1.5 and mn > -30 and not c.get('KM2'), (t_ks, mn))

ar = N.load('auto_return')
c = Circuit(ar)
c.operate('QS', 'on')
c.operate('SB2', 'press', hold=0.3)
lo, hi, rev = 1e9, -1e9, 0
last = 1
for k in range(1100):
    c.advance(0.02)
    p, d = c.get('mech.X.pos'), c.get('mech.X.dir')
    lo, hi = min(lo, p), max(hi, p)
    if d and d != last:
        rev += 1
        last = d
ok('back-and-forth: the table reverses at both ends and stays between the end limit switches for 22 s', rev >= 3 and 100 < lo and hi < 1100,
   (rev, lo, hi))
ok('back-and-forth: no end-stop or safety event', not [e for e in c.events if e['kind'] == 'safety'])

n_ok = sum(1 for _, x in R if x)
print(f'\n{n_ok}/{len(R)} motor circuit checks passed')
sys.exit(0 if n_ok == len(R) else 1)
