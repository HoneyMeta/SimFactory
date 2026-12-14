"""7.0 S11 safety and commissioning: the core parts, offline (no server, no add-ons):

    set VF_NO_PLUGINS=1
    python tests/wo_safety_core_check.py

The circuit engine (test socket XS, a failed meter and a fresh one, several power sources, other workers' locks, turning a motor by
hand, the drive's DC link after the mains are off) and the work-order safety block (state from events, deductions, the checkout
item, switching on, the e-stop test); work orders without a "safety" block are not touched. The scenarios themselves (Training
Edition wo_safe_*) are checked by the add-on's tests/wo_safety_check.py.
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
_os.environ.setdefault('VF_NO_PLUGINS', '1')
import i18n_pin  # noqa: E402,F401
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding='utf-8')

from vfactory.circuit import Circuit, netlist as N  # noqa: E402
from vfactory.teach import workorder as W  # noqa: E402
from vfactory.teach import wo_safety as S  # noqa: E402
from vfactory import i18n  # noqa: E402

res = []


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:240])


def near(a, b, tol):
    return a is not None and b is not None and abs(a - b) <= tol


# ---------------------------------------------------------------- circuit: test socket, meter, sources, locks, hand turning
nl = N.load('start_stop', raw=True)
nl['id'] = 't_safe'
nl['components'] += [{'id': 'XS1', 'type': 'prover', 'label': '验电器检验插座'},
                     {'id': 'G', 'type': 'supply3', 'label': 'UPS', 'params': {'source': 'ctrl', 'source_label': '控制电源（UPS）'}}]
c = Circuit(nl)
r = c.measure('XS1:L', 'XS1:N', 'acv')
ok('test socket XS: about 230 V AC, the reading says it is the test socket', near(r['value'], 230, 10) and r.get('prover') == 'XS1', r)
ok('test socket XS: about 24 V DC on + / -', near(c.measure('XS1:+', 'XS1:-', 'dcv')['value'], 24, 2))
c.power(False)
ok('test socket XS: still live with the circuit switched off', near(c.measure('XS1:L', 'XS1:N', 'acv')['value'], 230, 10))
ok('switched off: the control circuit reads dead', (c.measure('FU2:2', 'FU2:4', 'acv')['value'] or 0) < 1)
c.meter_ok = False
r = c.measure('XS1:L', 'XS1:N', 'acv')
ok('a failed meter reads nothing, even on the test socket', not r['value'], r)
c.swap_meter(actor='t')
ok('a fresh meter from the tool store reads again', near(c.measure('XS1:L', 'XS1:N', 'acv')['value'], 230, 10))
ok('the swap is in the event log', any(e['kind'] == 'meter_swap' for e in c.events))
srcs = c.sources()
ok('two sources: main first, then the UPS with its own label', [x['id'] for x in srcs] == ['main', 'ctrl'] and srcs[1]['label'] == '控制电源（UPS）', srcs)
c.power(False, source='ctrl')
srcs = {x['id']: x for x in c.sources()}
ok('switching the UPS off leaves main as it was', srcs['ctrl']['on'] is False and srcs['main']['on'] is False and 'G' in srcs['ctrl']['devs'], srcs)
c.power(True)
ok('main back on, the UPS still off', c.powered('main') and not c.powered('ctrl'))
c.power(False)
c.lockout(True, '张师傅', source='main', foreign=True, note='检修出水阀')
ok("another worker's lock: switching on refused", c.power(True) != '' and not c.powered('main'))
ok('... logged as a safety event (power_on_locked)', any(e['kind'] == 'safety' and e.get('code') == 'power_on_locked' for e in c.events))
c.lockout(False, actor='me')
ok("taking one's own locks off leaves the other worker's", any(x.get('foreign') for x in c.locks.get('main', [])))
ok('ask him: he comes and takes it off after the given time', c.ask_release('main', '张师傅', after=2.0, actor='me') == '')
c.run(1.0)
ok('... not yet after 1 s', bool(c.locks.get('main')))
c.run(1.5)
ok('... gone after 2 s, logged as taken off by the owner', not c.locks.get('main') and any(e['kind'] == 'unlock' and e.get('by_owner') for e in c.events))
c.lockout(True, '张师傅', source='main', foreign=True)
ok("taking somebody else's lock off works, and is a safety event (other_tag)", c.remove_lock('main', '张师傅', actor='me') == ''
   and any(e['kind'] == 'safety' and e.get('code') == 'other_tag' for e in c.events))
ok('nothing left to take off: an error', c.remove_lock('main', '张师傅') != '')
st = c.state()
ok('live state carries the sources and the meter', [x['id'] for x in st['sources']] == ['main', 'ctrl'] and st['meter_ok'] is True)
ok('the motor can be turned by hand (ops)', 'turn' in c.devs['M1'].ops())
ok('turning a free motor: turns freely', c.operate('M1', 'turn') == '' and c.devs['M1'].view().get('hand') == 'free')
c.inject('motor_jam', 'M1')
c.operate('M1', 'turn')
ok('turning a jammed motor: stiff', c.devs['M1'].view().get('hand') == 'stiff' and any(e['kind'] == 'hand_turn' and e.get('result') == 'stiff' for e in c.events))
c2 = Circuit('start_stop')
c2.operate('QS', 'on')
c2.operate('SB2', 'press', hold=0.3)
c2.run(3)
ok('a running motor cannot be turned by hand', c2.operate('M1', 'turn') != '')

# ---------------------------------------------------------------- drive: the DC link after the mains are off
try:
    from vfactory.drive import circuit_dev
    circuit_dev.register()
    dnl = {'id': 't_vfd', 'components': [
        {'id': 'L', 'type': 'supply3'}, {'id': 'QS', 'type': 'switch', 'params': {'poles': 3}},
        {'id': 'VF1', 'type': 'vfd', 'params': {'motor': 'M1', 'kw': 4, 'pv': {'F00': 1, 'F02': 40}, 'bleed_s': 15}},
        {'id': 'M1', 'type': 'motor', 'params': {'conn': 'D', 'kw': 4, 'rpm': 1440}}],
        'wires': [{'from': 'L:L1', 'to': 'QS:1'}, {'from': 'L:L2', 'to': 'QS:3'}, {'from': 'L:L3', 'to': 'QS:5'},
                  {'from': 'QS:2', 'to': 'VF1:L1'}, {'from': 'QS:4', 'to': 'VF1:L2'}, {'from': 'QS:6', 'to': 'VF1:L3'},
                  {'from': 'VF1:U', 'to': 'M1:U'}, {'from': 'VF1:V', 'to': 'M1:V'}, {'from': 'VF1:W', 'to': 'M1:W'}]}
    d = Circuit(dnl)
    d.operate('QS', 'on')
    d.run(2)
    v0 = d.measure('VF1:P+', 'VF1:N-', 'dcv')['value']
    ok('drive on: DC link about 1.35 x 380 V, CHARGE lamp lit', v0 and v0 > 450 and d.devs['VF1'].view()['charge'], v0)
    d.operate('QS', 'off')
    d.run(5)
    v5 = d.measure('VF1:P+', 'VF1:N-', 'dcv')['value']
    ok('5 s after the mains are off: still well above 36 V, CHARGE lit', v5 and v5 > 60 and d.devs['VF1'].view()['charge'], v5)
    d.run(25)
    v30 = d.measure('VF1:P+', 'VF1:N-', 'dcv')['value'] or 0
    ok('30 s after: below 36 V, CHARGE out', v30 < 36 and not d.devs['VF1'].view()['charge'], v30)
except Exception as ex:                                  # noqa: BLE001
    ok('drive DC link checks ran', False, repr(ex))


# ---------------------------------------------------------------- the work-order safety block
def ev(kind, at, target=None, sim=None, **data):
    return {'kind': kind, 'target': target, 'at_ts': float(at), 'sim_t': sim, 'data': data}


s = W.state_of([ev('accept', 0), ev('power', 1, on=False), ev('tag', 2, on=True), ev('power', 3, on=False, source='ctrl'),
                ev('tag', 4, on=True, source='ctrl'), ev('tester_proof', 5, 'XS1', ok=True), ev('dead_check', 6, 'KM1:A1 KM1:A2', dead=True, devs=['KM1']),
                ev('tester_proof', 7, 'XS1', ok=True)])
ok('state: main and the UPS off and tagged, each on its own', s['power'] is False and s['src_power'] == {'main': False, 'ctrl': False}
   and s['src_tag'] == {'main': True, 'ctrl': True} and s['tag'] is True, (s['power'], s['src_power'], s['src_tag']))
ok('state: tester proofs and the test for dead collected', len(s['proofs']) == 2 and s['dead_checks'][0]['devs'] == ['KM1'])
c0, good = S._valid_check(s, {'KM1'}, {'verify_at': 'work'})
ok('test for dead at the work point (KM1) is valid; at another part it is not', good and not S._valid_check(s, {'SB2'}, {'verify_at': 'work'})[1])
ok('meter checked before and after the test for dead', S._proven(s, c0, 8.0))
s2 = W.state_of([ev('power', 1, on=False), ev('dead_check', 2, 'x', dead=True, devs=['KM1']), ev('tester_proof', 3, 'XS1', ok=True)])
ok('... not when checked only afterwards', not S._proven(s2, s2['dead_checks'][0], 4.0))
s3 = W.state_of([ev('power', 1, on=False), ev('dead_check', 2, 'x', dead=True, meter_ok=False, devs=['KM1'])])
ok('a test for dead with a failed meter is not valid', not S._valid_check(s3, {'KM1'}, {'verify_at': 'work'})[1])
s4 = W.state_of([ev('power', 1, on=False), ev('dead_check', 2, 'x', dead=True, devs=['KM1']), ev('power', 3, on=True), ev('power', 4, on=False)])
ok('switching on again makes the earlier test for dead stale', not S._valid_check(s4, {'KM1'}, {'verify_at': 'work'})[1])

wsafe = {'id': 't_wo', 'safety': {'prestart': True, 'estop_test': 'SB0', 'checkout': ['A', 'B'],
                                  'zones': [{'id': 'Z1', 'label': '剔除工位', 'person': '王师傅', 'leave_s': 8}]}}
v = {'id': 'v1', 'inject': []}
cfg = S.cfg_of(wsafe, v)
ok('a variant without its own block uses the work order\'s', cfg.get('estop_test') == 'SB0' and S.enabled(wsafe, v))
ok('a variant can override a key', S.cfg_of(wsafe, {'safety': {'estop_test': 'SB9'}}).get('estop_test') == 'SB9')
s5 = W.state_of([ev('power', 10, on=False)])
ded, codes, why = S.power_check(wsafe, v, s5, None, True)
ok('switching on without the pre-start check: deduction prestart_skip', ded == ['prestart_skip'], ded)
s6 = W.state_of([ev('power', 10, on=False), ev('prestart', 11, items=['tools'])])
ok('... with it done since switching off: none', S.power_check(wsafe, v, s6, None, True)[0] == [])
ok('somebody in a zone until asked to leave, gone leave_s later', [z['id'] for z in S.occupied(cfg, s6, 0.0)] == ['Z1']
   and not S.occupied(cfg, W.state_of([ev('zone', 1, 'Z1', sim=2.0, id='Z1')]), 10.5) and S.occupied(cfg, W.state_of([ev('zone', 1, 'Z1', sim=2.0, id='Z1')]), 9.0))
ok('e-stop tried while running and the machine stopped: no deduction',
   S.test_end_ded(wsafe, v, {'seen_at': {'SB0 & M1.running': 3.0, 'SB0 & !M1.running': 4.0}}, True) == [])
ok('e-stop not tried: estop_untested', S.test_end_ded(wsafe, v, {'seen_at': {}}, True) == ['estop_untested'])


def det0():
    return [{'key': 'diagnose', 'weight': 25, 'got': 25, 'text': ''}, {'key': 'fix', 'weight': 20, 'got': 20, 'text': ''},
            {'key': 'safety', 'weight': 20, 'got': 20, 'text': ''}, {'key': 'test', 'weight': 15, 'got': 15, 'text': ''}]


s7 = W.state_of([ev('power', 1, on=True, ded=['prestart_skip']), ev('io_check', 2, 'A', result='ok', truth=False),
                 ev('io_check', 3, 'B', result='ok', truth=True), ev('reset_trip', 4, 'FR1', cause_left=True), ev('reset_trip', 5, 'FR1', cause_left=True)])
dt = det0()
out = S.score(wsafe, v, s7, dt, {'checkout': 15})
by = {x['key']: x for x in dt}
ok('scoring: the checkout item before the test run, 1 of 2 points right', [x['key'] for x in dt].index('checkout') == [x['key'] for x in dt].index('test') - 1
   and by['checkout']['weight'] == 15, [(x['key'], x['got']) for x in dt])
ok('scoring: deductions prestart_skip, reset_blind, io_wrong_ok', sorted(out) == ['io_wrong_ok', 'prestart_skip', 'reset_blind'], out)
ok('scoring: each takes half of its item', by['safety']['got'] == 10 and by['fix']['got'] == 10 and by['checkout']['got'] == 0, [(x['key'], x['got']) for x in dt])
dt = det0()
ok('a work order without a safety block: nothing added or taken off', S.score({'id': 'x'}, v, s7, dt, {}) == [] and [x['got'] for x in dt] == [25, 20, 20, 15])

# ---------------------------------------------------------------- the other work orders are untouched; texts translated
core = W.all_defs()
ok('core work orders: none has a safety block (the scenarios are the add-on\'s)', core and not any(S.enabled(w, (w.get('variants') or [{}])[0]) for w in core),
   [w['id'] for w in core if w.get('safety')])
ok('a non-safety work order drops the safety-only device events', S.on_device({'wo': core[0]['id'], 'variant': ''}, 'tester_proof', 'XS1', {'ok': True}) is None
   and S.on_device({'wo': core[0]['id'], 'variant': ''}, 'power', None, {'on': True}) == {'on': True})
from vfactory.circuit.wofaults import measure_events  # noqa: E402
c0 = Circuit('start_stop')
c0.power(False)
ev0 = measure_events(c0, c0.measure('FU2:2', 'FU2:4', 'acv'))
ok('switched off, a voltage reading is the test for dead as before (verify_dead), whatever the work order', ('verify_dead', 'FU2:2 FU2:4', {'dead': True}) in ev0, ev0)
ok('...kept for a work order without a safety block', S.on_device({'wo': core[0]['id'], 'variant': ''}, 'verify_dead', 'FU2:2 FU2:4', {'dead': True}) == {'dead': True})
wsafe = {'id': 'wo_t_safe', 'safety': {'tester': True, 'verify_at': 'work'}, 'variants': [{'id': 'a'}]}
get0 = W.get
W.get = lambda wid: wsafe if wid == wsafe['id'] else get0(wid)
try:
    ok('...dropped where the safety block wants the test at the work point (dead_check with a proven meter)',
       S.on_device({'wo': wsafe['id'], 'variant': 'a', 'pid': 'x', 'id': 0}, 'verify_dead', 'FU2:2 FU2:4', {'dead': True}) is None)
finally:
    W.get = get0
en = i18n._load('en')
miss = [t for t in list(S.VETO.values()) + [x[1] for x in S.DEDUCT.values()] if t not in en]
ok('every ★ and deduction label has an English text', not miss, miss)

bad = [n for n, g in res if not g]
print(f'\n{len(res) - len(bad)}/{len(res)} passed', ('; failed: ' + ', '.join(bad)) if bad else '')
sys.exit(1 if bad else 0)
