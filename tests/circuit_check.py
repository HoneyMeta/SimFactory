"""Circuit simulator (vfactory/circuit) offline checks: solver voltages, relay logic, protection, meter, faults, repair,
determinism, pickling, the cell part, and speed (40 circuits in real time on one core).

    python tests/circuit_check.py            # everything
    python tests/circuit_check.py perf       # only the speed test
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import i18n_pin  # noqa: E402,F401
import copy
import os
import pickle
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding='utf-8')

from vfactory.circuit import Circuit, functest, netlist as N  # noqa: E402
from vfactory.circuit import faults as F  # noqa: E402

res = []
only = sys.argv[1:]


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:240])


def near(a, b, tol):
    return a is not None and b is not None and abs(a - b) <= tol


def want(part):
    return not only or part in only


# ---------------------------------------------------------------- small netlists
def nl_dc():
    return {'id': 't_dc', 'components': [
        {'id': 'G', 'type': 'supply_dc', 'params': {'v': 24}},
        {'id': 'R1', 'type': 'resistor', 'params': {'ohm': 100}}, {'id': 'R2', 'type': 'resistor', 'params': {'ohm': 200}},
        {'id': 'R3', 'type': 'resistor', 'params': {'ohm': 100}}, {'id': 'R4', 'type': 'resistor', 'params': {'ohm': 100}}],
        'wires': [{'from': 'G:+', 'to': 'R1:1'}, {'from': 'R1:2', 'to': 'R2:1'}, {'from': 'R2:2', 'to': 'G:-'},
                  {'from': 'G:+', 'to': 'R3:1'}, {'from': 'G:+', 'to': 'R4:1'}, {'from': 'R3:2', 'to': 'G:-'}, {'from': 'R4:2', 'to': 'G:-'}]}


def nl_tc():
    """380 V -> TC 110 / 24 / 6 V; 24 V -> bridge VC -> 100 ohm; 6 V lamp HL1; 110 V lamp HL2 via SA1."""
    return {'id': 't_tc', 'components': [
        {'id': 'L', 'type': 'supply3'}, {'id': 'QS', 'type': 'switch', 'params': {'poles': 2, 'on': True}},
        {'id': 'TC', 'type': 'transformer', 'params': {'vp': 380, 'va': 200, 'secondaries': [{'t': '3-4', 'v': 110}, {'t': '5-6', 'v': 24}, {'t': '7-8', 'v': 6}]}},
        {'id': 'VC', 'type': 'rectifier'}, {'id': 'RL', 'type': 'resistor', 'params': {'ohm': 100}},
        {'id': 'HL1', 'type': 'lamp', 'params': {'vn': 6, 'w': 1}}, {'id': 'HL2', 'type': 'lamp', 'params': {'vn': 110, 'w': 5}},
        {'id': 'SA1', 'type': 'selector', 'params': {'positions': ['0', '1'], 'contacts': [{'t': '1-2', 'on': ['1']}]}}],
        'wires': [{'from': 'L:L1', 'to': 'QS:1'}, {'from': 'L:L2', 'to': 'QS:3'}, {'from': 'QS:2', 'to': 'TC:1'}, {'from': 'QS:4', 'to': 'TC:2'},
                  {'from': 'TC:4', 'to': 'L:PE'},
                  {'from': 'TC:5', 'to': 'VC:AC1'}, {'from': 'TC:6', 'to': 'VC:AC2'}, {'from': 'VC:+', 'to': 'RL:1'}, {'from': 'VC:-', 'to': 'RL:2'},
                  {'from': 'TC:7', 'to': 'HL1:1'}, {'from': 'TC:8', 'to': 'HL1:2'},
                  {'from': 'TC:3', 'to': 'SA1:1'}, {'from': 'SA1:2', 'to': 'HL2:1'}, {'from': 'HL2:2', 'to': 'TC:4'}]}


def nl_plug():
    """Reverse-current (plugging) braking with a speed relay: SB1 combo stop -> KM2 through KS 1-2 until the motor is nearly stopped."""
    return {'id': 't_plug', 'components': [
        {'id': 'L', 'type': 'supply3'}, {'id': 'QS', 'type': 'switch', 'params': {'poles': 3}},
        {'id': 'FU1', 'type': 'fuse', 'params': {'poles': 3, 'rating': 25}},
        {'id': 'KM1', 'type': 'contactor', 'params': {'vn': 380, 'contacts': ['13-14:NO', '21-22:NC']}},
        {'id': 'KM2', 'type': 'contactor', 'params': {'vn': 380, 'contacts': ['13-14:NO', '21-22:NC']}},
        {'id': 'M1', 'type': 'motor', 'params': {'conn': 'D', 'kw': 4}},
        {'id': 'KS', 'type': 'speed_relay', 'params': {'src': 'M1', 'contacts': [{'t': '1-2', 'kind': 'NO', 'dir': 'fwd'}]}},
        {'id': 'FU2', 'type': 'fuse', 'params': {'poles': 2, 'rating': 2}},
        {'id': 'SB1', 'type': 'button', 'params': {'kind': 'combo'}}, {'id': 'SB2', 'type': 'button', 'params': {'kind': 'no'}}],
        'wires': [{'from': 'L:L1', 'to': 'QS:1'}, {'from': 'L:L2', 'to': 'QS:3'}, {'from': 'L:L3', 'to': 'QS:5'},
                  {'from': 'QS:2', 'to': 'FU1:1'}, {'from': 'QS:4', 'to': 'FU1:3'}, {'from': 'QS:6', 'to': 'FU1:5'},
                  {'from': 'FU1:2', 'to': 'KM1:1'}, {'from': 'FU1:4', 'to': 'KM1:3'}, {'from': 'FU1:6', 'to': 'KM1:5'},
                  {'from': 'KM1:2', 'to': 'M1:U'}, {'from': 'KM1:4', 'to': 'M1:V'}, {'from': 'KM1:6', 'to': 'M1:W'},
                  {'from': 'FU1:2', 'to': 'KM2:5'}, {'from': 'FU1:4', 'to': 'KM2:3'}, {'from': 'FU1:6', 'to': 'KM2:1'},
                  {'from': 'KM2:2', 'to': 'M1:U'}, {'from': 'KM2:4', 'to': 'M1:V'}, {'from': 'KM2:6', 'to': 'M1:W'},
                  {'from': 'FU1:2', 'to': 'FU2:1'}, {'from': 'FU1:4', 'to': 'FU2:3'},
                  {'from': 'FU2:2', 'to': 'SB1:21'}, {'from': 'SB1:22', 'to': 'SB2:13'}, {'from': 'SB2:14', 'to': 'KM2:21'}, {'from': 'KM2:22', 'to': 'KM1:A1'},
                  {'from': 'SB1:22', 'to': 'KM1:13'}, {'from': 'KM1:14', 'to': 'SB2:14'}, {'from': 'KM1:A2', 'to': 'FU2:4'},
                  {'from': 'FU2:2', 'to': 'SB1:13'}, {'from': 'SB1:14', 'to': 'KS:1'}, {'from': 'KS:2', 'to': 'KM1:21'}, {'from': 'KM1:22', 'to': 'KM2:A1'},
                  {'from': 'FU2:2', 'to': 'KM2:13'}, {'from': 'KM2:14', 'to': 'SB1:14'}, {'from': 'KM2:A2', 'to': 'FU2:4'}]}


def nl_axis():
    """Feed motor M1 drives axis X (0..100 mm, 5 mm/rev); SQ1 (NC) opens at >= 80 mm and stops KM1."""
    return {'id': 't_axis', 'components': [
        {'id': 'L', 'type': 'supply3'}, {'id': 'QS', 'type': 'switch', 'params': {'poles': 3, 'on': True}},
        {'id': 'KM1', 'type': 'contactor', 'params': {'vn': 380, 'contacts': ['13-14:NO']}},
        {'id': 'M1', 'type': 'motor', 'params': {'conn': 'Y', 'kw': 0.75, 'rpm': 1400, 'tau_coast': 0.2}},
        {'id': 'SB1', 'type': 'button', 'params': {'kind': 'nc'}}, {'id': 'SB2', 'type': 'button', 'params': {'kind': 'no'}},
        {'id': 'SQ1', 'type': 'limit', 'params': {'act': {'axis': 'X', 'ge': 80}, 'contacts': ['11-12:NC']}},
        {'id': 'HL1', 'type': 'lamp', 'params': {'vn': 380, 'w': 3}}],
        'mech': [{'id': 'X', 'type': 'axis', 'motor': 'M1', 'mm_per_rev': 0.5, 'range': [0, 100], 'pos': 10}],
        'wires': [{'from': 'L:L1', 'to': 'QS:1'}, {'from': 'L:L2', 'to': 'QS:3'}, {'from': 'L:L3', 'to': 'QS:5'},
                  {'from': 'QS:2', 'to': 'KM1:1'}, {'from': 'QS:4', 'to': 'KM1:3'}, {'from': 'QS:6', 'to': 'KM1:5'},
                  {'from': 'KM1:2', 'to': 'M1:U'}, {'from': 'KM1:4', 'to': 'M1:V'}, {'from': 'KM1:6', 'to': 'M1:W'},
                  {'from': 'QS:2', 'to': 'SB1:11'}, {'from': 'SB1:12', 'to': 'SB2:13'}, {'from': 'SB2:14', 'to': 'SQ1:11'}, {'from': 'SQ1:12', 'to': 'KM1:A1'},
                  {'from': 'SB1:12', 'to': 'KM1:13'}, {'from': 'KM1:14', 'to': 'SB2:14'}, {'from': 'KM1:A2', 'to': 'QS:4'},
                  {'from': 'QS:2', 'to': 'HL1:1'}, {'from': 'HL1:2', 'to': 'QS:4'}]}


def nl_plc():
    """PLC: SB1 on I0.0 (24 V from L+, sink input, 1M to M); Q0.0 relay output (1L from L1 via FU) drives KM1 (220 V coil to N)."""
    return {'id': 't_plc', 'components': [
        {'id': 'L', 'type': 'supply3'}, {'id': 'FU', 'type': 'fuse', 'params': {'poles': 1, 'rating': 2}},
        {'id': 'PLC', 'type': 'plc', 'params': {'di': [{'t': 'I0.0', 'name': 'SB1', 'addr': '%I0.0'}],
                                                'dq': [{'t': 'Q0.0', 'name': 'KM1', 'addr': '%Q0.0', 'com': '1L'}]}},
        {'id': 'SB1', 'type': 'button', 'params': {'kind': 'no'}},
        {'id': 'KM1', 'type': 'contactor', 'params': {'vn': 220, 'contacts': ['13-14:NO']}}],
        'wires': [{'from': 'PLC:L+', 'to': 'SB1:13'}, {'from': 'SB1:14', 'to': 'PLC:I0.0'}, {'from': 'PLC:1M', 'to': 'PLC:M'},
                  {'from': 'L:L1', 'to': 'FU:1'}, {'from': 'FU:2', 'to': 'PLC:1L'}, {'from': 'PLC:Q0.0', 'to': 'KM1:A1'}, {'from': 'KM1:A2', 'to': 'L:N'}]}


def nl_mach(transit=0.05):
    """Machine parts: QF with a shunt trip fed through the cabinet door switch SQ2 (NC, held open while the door is closed);
    KM1 start/stop with a change-speed jog switch SQ1 (NC in the holding branch, NO across it, break before make);
    spindle SP with brake YB (SB3); feed handle H drives axis X and is knocked back to the middle at 50 mm."""
    return {'id': 't_mach', 'components': [
        {'id': 'L', 'type': 'supply3'}, {'id': 'QF', 'type': 'switch', 'params': {'poles': 3, 'breaker': True, 'shunt': {'vn': 380}}},
        {'id': 'SQ2', 'type': 'limit', 'params': {'act': {'cabinet': False}, 'contacts': ['11-12:NC']}},
        {'id': 'KM1', 'type': 'contactor', 'params': {'vn': 380, 'contacts': ['13-14:NO']}},
        {'id': 'M1', 'type': 'motor', 'params': {'conn': 'D', 'kw': 1.5, 'rpm': 1400}},
        {'id': 'SB1', 'type': 'button', 'params': {'kind': 'nc'}}, {'id': 'SB2', 'type': 'button', 'params': {'kind': 'no'}},
        {'id': 'SB3', 'type': 'button', 'params': {'kind': 'no'}},
        {'id': 'SQ1', 'type': 'limit', 'params': {'contacts': ['11-12:NC', '13-14:NO'], 'transit': transit}},
        {'id': 'YB', 'type': 'solenoid', 'params': {'role': 'brake', 'vn': 380, 'supply': 'ac'}},
        {'id': 'H', 'type': 'handle', 'params': {'positions': ['l', 'm', 'r'], 'pos': 'm',
                                                 'stops': [{'when': {'all': [{'dev': 'H', 'pos': ['r']}, {'axis': 'X', 'ge': 50}]}, 'to': 'm'}]}}],
        'mech': [{'id': 'SP', 'type': 'shaft', 'motor': 'M1', 'ratio': 1, 'brake': 'YB', 'tau_brake': 0.2},
                 {'id': 'X', 'type': 'axis', 'motor': 'M1', 'mm_per_rev': 1, 'range': [0, 100], 'pos': 10, 'dir_by': {'dev': 'H', 'map': {'l': -1, 'r': 1}}}],
        'wires': [{'from': 'L:L1', 'to': 'QF:1'}, {'from': 'L:L2', 'to': 'QF:3'}, {'from': 'L:L3', 'to': 'QF:5'},
                  {'from': 'QF:2', 'to': 'SQ2:11'}, {'from': 'SQ2:12', 'to': 'QF:C1'}, {'from': 'QF:C2', 'to': 'QF:4'},
                  {'from': 'QF:2', 'to': 'KM1:1'}, {'from': 'QF:4', 'to': 'KM1:3'}, {'from': 'QF:6', 'to': 'KM1:5'},
                  {'from': 'KM1:2', 'to': 'M1:U'}, {'from': 'KM1:4', 'to': 'M1:V'}, {'from': 'KM1:6', 'to': 'M1:W'},
                  {'from': 'QF:2', 'to': 'SB1:11'}, {'from': 'SB1:12', 'to': 'SQ1:11'}, {'from': 'SQ1:12', 'to': 'SB2:13'}, {'from': 'SB2:14', 'to': 'KM1:A1'},
                  {'from': 'SQ1:12', 'to': 'KM1:13'}, {'from': 'KM1:14', 'to': 'KM1:A1'}, {'from': 'SB1:12', 'to': 'SQ1:13'}, {'from': 'SQ1:14', 'to': 'KM1:A1'},
                  {'from': 'KM1:A2', 'to': 'QF:4'},
                  {'from': 'QF:2', 'to': 'SB3:13'}, {'from': 'SB3:14', 'to': 'YB:1'}, {'from': 'YB:2', 'to': 'QF:4'}]}


def nl_arm():
    """7.0 E2 radial-drill arm: reversing motor M1 (SB1 -> KM1 up, SB2 -> KM2 down, no hold) turns a two-way clamp CL and moves the arm A
    only while CL is released; one position switch SQ1 with a contact per end (11-12 opens at >= 80 mm, 21-22 at <= 20 mm)."""
    return {'id': 't_arm', 'components': [
        {'id': 'L', 'type': 'supply3'}, {'id': 'QS', 'type': 'switch', 'params': {'poles': 3, 'on': True}},
        {'id': 'KM1', 'type': 'contactor', 'params': {'vn': 380}}, {'id': 'KM2', 'type': 'contactor', 'params': {'vn': 380}},
        {'id': 'M1', 'type': 'motor', 'params': {'conn': 'Y', 'kw': 1.1, 'rpm': 1400, 'tau_coast': 0.2}},
        {'id': 'SB1', 'type': 'button', 'params': {'kind': 'no'}}, {'id': 'SB2', 'type': 'button', 'params': {'kind': 'no'}},
        {'id': 'SQ1', 'type': 'limit', 'params': {'contacts': [{'t': '11-12', 'kind': 'NC', 'act': {'axis': 'A', 'ge': 80}},
                                                              {'t': '21-22', 'kind': 'NC', 'act': {'axis': 'A', 'le': 20}}]}}],
        'mech': [{'id': 'CL', 'type': 'clamp', 'motor': 'M1', 'two_way': True, 'time': 1.0},
                 {'id': 'A', 'type': 'axis', 'motor': 'M1', 'speed': 20, 'range': [0, 100], 'pos': 50, 'enable': {'mech': 'CL', 'state': 'released'}}],
        'wires': [{'from': 'L:L1', 'to': 'QS:1'}, {'from': 'L:L2', 'to': 'QS:3'}, {'from': 'L:L3', 'to': 'QS:5'},
                  {'from': 'QS:2', 'to': 'KM1:1'}, {'from': 'QS:4', 'to': 'KM1:3'}, {'from': 'QS:6', 'to': 'KM1:5'},
                  {'from': 'QS:2', 'to': 'KM2:5'}, {'from': 'QS:4', 'to': 'KM2:3'}, {'from': 'QS:6', 'to': 'KM2:1'},
                  {'from': 'KM1:2', 'to': 'M1:U'}, {'from': 'KM1:4', 'to': 'M1:V'}, {'from': 'KM1:6', 'to': 'M1:W'},
                  {'from': 'KM2:2', 'to': 'M1:U'}, {'from': 'KM2:4', 'to': 'M1:V'}, {'from': 'KM2:6', 'to': 'M1:W'},
                  {'from': 'QS:2', 'to': 'SB1:13'}, {'from': 'SB1:14', 'to': 'SQ1:11'}, {'from': 'SQ1:12', 'to': 'KM1:A1'}, {'from': 'KM1:A2', 'to': 'QS:4'},
                  {'from': 'QS:2', 'to': 'SB2:13'}, {'from': 'SB2:14', 'to': 'SQ1:21'}, {'from': 'SQ1:22', 'to': 'KM2:A1'}, {'from': 'KM2:A2', 'to': 'QS:4'}]}


def started(name='start_stop'):
    c = Circuit(name)
    c.operate('QS', 'on')
    c.operate('SB2', 'press', hold=0.3)
    c.run(3)
    return c


# ---------------------------------------------------------------- 1 solver voltages
if want('solver'):
    c = Circuit(nl_dc())
    r = c.measure('R2:1', 'R2:2', 'dcv')
    ok('series: 24 V over 100 + 200 ohm, 2/3 on R2', near(r['value'], 16.0, 0.1), r)
    r1 = c.measure('R1:1', 'R1:2', 'dcv')
    vg = c.measure('G:+', 'G:-', 'dcv')['value']
    ok('series: KVL (R1 + R2 = terminal voltage of the loaded supply)', near(r1['value'] + r['value'], vg, 0.03) and vg < 24.0, (r1['value'], r['value'], vg))
    r = c.measure('R3:1', 'R3:2', 'dcv')
    ok('parallel: full supply voltage on each branch', near(r['value'], 23.9, 0.15), r)
    ok('dc meter polarity: reversed probes read negative', near(c.measure('R2:2', 'R2:1', 'dcv')['value'], -16.0, 0.1))
    ok('acv on a dc circuit reads 0', c.measure('R2:1', 'R2:2', 'acv')['value'] == 0.0)
    c = Circuit(nl_tc())
    v110, v24, v6 = (c.measure(f'TC:{a}', f'TC:{b}', 'acv')['value'] for a, b in (('3', '4'), ('5', '6'), ('7', '8')))
    ok('transformer 380 V -> 110 / 24 / 6 V', near(v110, 110, 3) and near(v24, 24, 1.2) and near(v6, 6, 0.4), (v110, v24, v6))
    ok('6 V lamp lit, 110 V lamp off until SA1 = 1', c.get('HL1') and not c.get('HL2'))
    c.operate('SA1', 'select', '1')
    c.run(0.1)
    ok('selector cam contact lights HL2', c.get('HL2') is True, c.devs['HL2'].view())
    vdc = c.measure('VC:+', 'VC:-', 'dcv')['value']
    ok('bridge rectifier: 0.9 x 24 V - 2 diode drops', near(vdc, 0.9 * 24 - 1.4, 0.8), vdc)
    c.inject('diode_open', 'VC:D1')
    vh = c.measure('VC:+', 'VC:-', 'dcv')['value']
    ok('one diode open: half-wave, about 0.45 x', near(vh, 0.45 * 24 - 1.4, 0.6) and vh < 0.6 * vdc, vh)
    c.inject('tc_secondary_open', 'TC:7-8')
    c.run(0.1)
    ok('transformer secondary open: 0 V, lamp out', c.measure('TC:7', 'TC:8', 'acv')['value'] < 0.5 and not c.get('HL1'))
    c = Circuit('start_stop')
    c.operate('QS', 'on')
    r = c.measure('FU2:2', 'FU2:4', 'acv')
    ok('control supply 380 V across L1 - L2 after FU2', near(r['value'], 380, 2), r)
    r = c.measure('L:L1', 'L:N', 'acv')
    ok('phase voltage 220 V', near(r['value'], 219.4, 2), r)

# ---------------------------------------------------------------- 2 relay logic
if want('logic'):
    for nid in ('start_stop', 'fwd_rev', 'star_delta'):
        nl = N.load(nid)
        ok(f'{nid}: netlist valid', N.validate(nl) == [], N.validate(nl))
        rs = functest.run_tests(lambda nid=nid: Circuit(nid), nl['tests'])
        ok(f'{nid}: {len(rs)} netlist functional tests', all(r['ok'] for r in rs), [(r['name'], r['failed'][:2], r['errors']) for r in rs if not r['ok']])
    c = started()
    ok('latch: KM1 stays in after SB2 is released', c.get('KM1') and not c.get('SB2') and c.get('M1.running'))
    c.operate('SB1', 'press', hold=0.3)
    c.run(0.05)
    ok('stop: KM1 drops out', not c.get('KM1'))
    # interlock: never both
    c = Circuit('fwd_rev')
    c.operate('QS', 'on')
    c.operate('SB2', 'press', hold=0.3)
    both = False
    for k in range(250):
        if k == 100:
            c.operate('SB3', 'press', hold=0.3)
        if k == 180:
            c.operate('SB2', 'press', hold=0.3)
        c.advance(0.02)
        both = both or (c.get('KM1') and c.get('KM2'))
    ok('double interlock: KM1 and KM2 never in together, no fuse blown', not both and not c.get('FU1'), c.state()['devs']['FU1'])
    # interlocks bridged -> phase-to-phase short through both contactors
    c = Circuit('fwd_rev')
    for a, b in (('KM1:21', 'KM1:22'), ('KM2:21', 'KM2:22'), ('SB2:21', 'SB2:22'), ('SB3:21', 'SB3:22')):
        c.add_wire(a, b)
    c.operate('QS', 'on')
    c.operate('SB2', 'press', hold=0.3)
    c.run(2)
    c.operate('SB3', 'press', hold=0.3)
    c.run(0.5)
    sc = [e for e in c.events if e['kind'] == 'safety' and e['code'] == 'short_circuit']
    ok('interlocks bridged: both in, FU1 blows within half a second (short-circuit event)', c.get('FU1') and sc, (c.devs['FU1'].view(), sc[:1]))
    ok('no bypass event for interlock jumpers', not [e for e in c.events if e.get('code') == 'bypass'])
    # KT timing
    c = Circuit('star_delta')
    c.operate('QS', 'on')
    c.operate('SB2', 'press', hold=0.3)
    t0, t_sw = c.t, None
    for _ in range(400):
        c.advance(0.02)
        if t_sw is None and c.get('KMD'):
            t_sw = c.t - t0
    ok('KT on-delay 5 s: KMD in about 5.05 s after SB2', t_sw is not None and near(t_sw, 5.05, 0.06), t_sw)
    ok('star-delta: motor in delta, no short in the change-over', c.get('M1.mode') == 'D' and not c.get('FU1'))
    # KS plugging brake
    c = Circuit(nl_plug())
    c.operate('QS', 'on')
    c.operate('SB2', 'press', hold=0.3)
    c.run(3)
    n0 = c.get('M1.rpm')
    c.operate('SB1', 'press', hold=0.3)
    t_stop = None
    minrpm = 0.0
    for _ in range(150):
        c.advance(0.02)
        minrpm = min(minrpm, c.get('M1.rpm'))
        if t_stop is None and c.get('M1.rpm') < 100:
            t_stop = c.t
    c.run(1)
    ok('speed relay: plugging brakes the motor to < 100 rpm within 1 s', n0 > 1300 and t_stop is not None and t_stop - 3.0 < 1.0, (n0, t_stop))
    ok('speed relay: KM2 out after the brake, motor does not turn backwards', not c.get('KM2') and minrpm > -150 and not c.get('KS'), (minrpm, c.get('KM2')))
    c2 = Circuit('start_stop')
    c2.operate('QS', 'on')
    c2.operate('SB2', 'press', hold=0.3)
    c2.run(3)
    c2.operate('SB1', 'press', hold=0.3)
    c2.run(1)
    ok('without a brake the motor is still turning after 1 s', c2.get('M1.rpm') > 300, c2.get('M1.rpm'))
    # FR trip
    c = started()
    c.repair('FR1', 'adjust', 3.0)
    t_trip = None
    for _ in range(int(150 / 0.02)):
        c.advance(0.02)
        if c.get('FR1'):
            t_trip = c.t
            break
    c.run(0.1)
    ok('FR: running 5.2 A on a 3 A setting trips in 40 - 120 s and stops KM1', t_trip is not None and 40 < t_trip < 120 and not c.get('KM1'), t_trip)
    ok('FR: reset refused while hot', c.operate('FR1', 'reset') != '' and c.get('FR1'))
    c.run(20)
    ok('FR: reset after cooling', c.operate('FR1', 'reset') == '' and not c.get('FR1'))
    # motor single phasing
    c = Circuit('start_stop')
    c.inject('motor_phase_open', 'M1:V')
    c.operate('QS', 'on')
    c.operate('SB2', 'press', hold=0.3)
    c.run(2)
    ok('motor phase open at standstill: hums, does not start, high current', c.get('M1.hum') and not c.get('M1.running') and c.get('M1.i') > 20, c.devs['M1'].view())
    c = started()
    c.inject('motor_phase_open', 'M1:V')
    c.run(2)
    ok('motor phase open while running: keeps turning slower with more current', c.get('M1.single') and c.get('M1.running') and c.get('M1.i') > 6,
       c.devs['M1'].view())
    # axis + limit switch + safety at mechanical end
    c = Circuit(nl_axis())
    c.operate('SB2', 'press', hold=0.3)
    c.run(20)
    x = c.get('mech.X.pos')
    ok('limit switch SQ1 stops the feed at 80 mm', 79 < x < 84 and not c.get('KM1'), x)
    c = Circuit(nl_axis())
    c.inject('sq_misaligned', 'SQ1')
    c.operate('SB2', 'press', hold=0.3)
    c.run(25)
    ok('SQ1 misaligned: axis runs into the end stop (safety event axis_end)', c.get('mech.X.pos') >= 99.9 and any(e.get('code') == 'axis_end' for e in c.events))

# ---------------------------------------------------------------- 3 meter
if want('meter'):
    c = Circuit('start_stop')
    c.operate('QS', 'on')
    c.power(False)
    r = c.measure('SB1:11', 'SB1:12', 'ohm')
    ok('ohm: closed NC button about 0 ohm, power off, no violation', r['value'] is not None and r['value'] < 0.5 and not r.get('violation') and not r['live'], r)
    r = c.measure('SB2:13', 'SB2:14', 'ohm')
    ok('ohm: open NO button OL', r['value'] is None and r['display'] == 'OL', r)
    r = c.measure('KM1:A1', 'KM1:A2', 'ohm')
    ok('ohm: contactor coil a few kilo-ohm', r['value'] is not None and 500 < r['value'] < 20000, r)
    ok('continuity: beeps on a closed contact, not on an open one', c.measure('SB1:11', 'SB1:12', 'cont')['beep'] and not c.measure('SB2:13', 'SB2:14', 'cont')['beep'])
    c.operate('SB2', 'press')
    r = c.measure('SB2:13', 'SB2:14', 'cont')
    c.operate('SB2', 'release')
    ok('probe while holding a button: SB2 pressed beeps, released does not', r['beep'] and not c.measure('SB2:13', 'SB2:14', 'cont')['beep'])
    c.power(True)
    r = c.measure('SB1:11', 'SB1:12', 'ohm')
    ok('ohm on a live circuit: reading + violation + safety event', r.get('violation') == 'ohm_live' and r['live']
       and c.events[-1]['kind'] == 'safety' and c.events[-1]['code'] == 'ohm_live', r)
    c.operate('SB2', 'press')
    c.run(0.1)
    v = c.measure('KM1:A1', 'KM1:A2', 'acv')['value']
    ok('acv across the coil with SB2 held: about 380 V; meter does not load the circuit', near(v, 379, 3) and c.get('KM1'), v)
    t1 = c.measure('SB1:11', 'SB1:12', 'acv')
    ok('acv across a closed contact: 0 V', t1['value'] < 0.5, t1)
    c.operate('SB1', 'press')
    c.run(0.05)
    t2 = c.measure('SB1:11', 'SB1:12', 'acv')
    c.operate('SB1', 'release')
    c.operate('SB2', 'release')
    ok('acv across an open contact in a live circuit: full voltage', near(t2['value'], 379, 4), t2)
    ok('bad mode and bad terminal give an error', 'error' in c.measure('SB1:11', 'SB1:12', 'hz') and 'error' in c.measure('SB1:99', 'SB1:12', 'acv'))
    ev = [e for e in c.events if e['kind'] == 'measure']
    ok('every measurement is logged with mode and reading', len(ev) >= 8 and all({'a', 'b', 'mode', 'display'} <= set(e) for e in ev))

# ---------------------------------------------------------------- 4 faults and repair
if want('faults'):
    def fresh(name='start_stop'):
        c = Circuit(name)
        c.operate('QS', 'on')
        return c

    def start(c):
        c.operate('SB2', 'press', hold=0.3)
        c.run(2)
        return c
    seen = set()

    def fault_case(kind, target, effect, fix, name='start_stop', b=None, pre=None, **kw):
        c = fresh(name)
        if pre:
            pre(c)
        f, err = c.inject(kind, target, b=b, **kw)
        seen.add(kind)
        if err:
            ok(f'fault {kind}: inject', False, err)
            return c
        good, det = effect(c)
        ok(f'fault {kind} {target}: symptom', good, det)
        c.power(False)
        c.lockout(True, 'test')
        wrong = c.repair(target, next(a for a in ('insulate', 'tighten', 'clean', 'reconnect') if a not in F.FIX[kind]))
        r = c.repair(target, fix[0], fix[1] if len(fix) > 1 else None)
        c.lockout(False)
        c.power(True)
        ok(f'fault {kind}: wrong repair fixes nothing, right one ({fix[0]}) clears it', not wrong['ok'] and r['ok'] and f['id'] in r['fixed'] and not c.faults,
           (wrong, r))
        return c

    def km1_out(c):
        start(c)
        return (not c.get('KM1'), c.state()['devs']['KM1'])

    def open_wire_fx(c):
        start(c)
        c.power(False)
        r = c.measure('SB1:12', 'SB2:13', 'ohm')
        return (not c.get('KM1') and r['value'] is None, r)
    fault_case('open_wire', 'C3', open_wire_fx, ('reconnect',))
    ok('open_wire by wire number no:3 targets the right wire', fresh().inject('open_wire', 'no:3')[0] is not None)

    def loose_fx(c):
        start(c)
        c.power(False)
        r = c.measure('SB2:14', 'KM1:A1', 'ohm')
        return (not c.get('KM1') and r['value'] is not None and 40000 < r['value'] < 60000, r)
    fault_case('loose_terminal', 'KM1:A1', loose_fx, ('tighten',), r=50000)

    def no_close_fx(c):
        start(c)
        return (not c.get('KM1') and c.state()['contacts']['KM1']['13-14'] is False, 'only jog')
    fault_case('contact_no_close', 'KM1:13-14', no_close_fx, ('replace',))

    def welded_fx(c):
        start(c)
        c.operate('SB1', 'press', hold=0.3)
        c.run(2)
        return (not c.get('KM1') and c.get('M1.running') and c.state()['contacts']['KM1']['1-2'] is False, c.devs['M1'].view())
    fault_case('contact_welded', 'KM1:main', welded_fx, ('replace',))

    def coil_fx(c):
        c.operate('SB2', 'press')
        c.run(0.1)
        v = c.measure('KM1:A1', 'KM1:A2', 'acv')['value']
        c.operate('SB2', 'release')
        c.power(False)
        r = c.measure('KM1:A1', 'KM1:A2', 'ohm')
        c.power(True)
        return (not c.get('KM1') and v > 370 and r['value'] is None, (v, r))
    fault_case('coil_open', 'KM1', coil_fx, ('replace',))

    def fuse_fx(c):
        start(c)
        c.power(False)
        r = c.measure('FU2:1', 'FU2:2', 'ohm')
        c.power(True)
        return (not c.get('KM1') and r['value'] is None and c.get('FU2'), r)
    fault_case('fuse_blown', 'FU2:1-2', fuse_fx, ('replace',))

    def phase_fx(c):
        start(c)
        return (c.get('M1.hum') and not c.get('M1.running'), c.devs['M1'].view())
    fault_case('motor_phase_open', 'M1:V', phase_fx, ('repair',))

    fault_case('fr_tripped', 'FR1', km1_out, ('reset',))
    c = fresh()
    c.inject('fr_tripped', 'FR1')
    c.operate('FR1', 'reset')
    ok('fr_tripped: the reset button on the relay also clears it (fault_fixed event)', not c.faults and any(e['kind'] == 'fault_fixed' for e in c.events), c.events[-3:])

    def low_fx(c):
        start(c)
        c.run(120)
        return (c.get('FR1') and not c.get('KM1'), c.devs['FR1'].view())
    fault_case('fr_low', 'FR1', low_fx, ('adjust', 8.8), factor=0.3)

    def sq_fx(c):
        c.operate('SB2', 'press', hold=0.3)
        c.run(25)
        return (c.get('mech.X.pos') > 99, c.get('mech.X.pos'))
    fault_case('sq_misaligned', 'SQ1', sq_fx, ('adjust',), name=nl_axis())

    def tc_fx(c):
        c.run(0.1)
        return (not c.get('HL1') and c.measure('TC:7', 'TC:8', 'acv')['value'] < 0.5, c.devs['HL1'].view())
    fault_case('tc_secondary_open', 'TC:7-8', tc_fx, ('replace',), name=nl_tc())

    def diode_fx(c):
        v = c.measure('VC:+', 'VC:-', 'dcv')['value']
        return (5 < v < 12, v)
    fault_case('diode_open', 'VC:D2', diode_fx, ('replace',), name=nl_tc())

    def short_fx(c):
        c.run(0.2)
        return (c.get('FU2') and any(e['kind'] == 'fuse_blown' for e in c.events), c.devs['FU2'].view())
    c = fault_case('short', 'FU2:2', short_fx, ('insulate',), b='FU2:4')
    c.repair('FU2', 'replace')
    c.run(0.2)
    ok('short removed + fuse replaced: control circuit works again', not c.get('FU2') and start(c).get('KM1'))

    def load_fx(c):
        c.run(0.1)
        return (not c.get('HL1'), c.devs['HL1'].view())
    fault_case('load_open', 'HL1', load_fx, ('replace',), name=nl_tc())

    # 7.0 S11: a wire landed on the wrong terminal, a replacement sensor of the wrong type, a jammed load
    def miswire_fx(c):                                   # wire 3 lands on SB2:14 instead of SB2:13: the start button is bridged
        c.run(0.3)
        return (c.get('KM1'), c.state()['devs']['KM1'])
    fault_case('miswire', 'C3', miswire_fx, ('reconnect',), b='SB2:14')

    def nl_sensor():
        return {'id': 't_sensor', 'components': [
            {'id': 'G', 'type': 'supply_dc', 'params': {'v': 24}}, {'id': 'B1', 'type': 'sensor', 'params': {'wires': 3, 'out': 'pnp'}},
            {'id': 'RL', 'type': 'resistor', 'params': {'ohm': 2400}}],
            'wires': [{'from': 'G:+', 'to': 'B1:BN'}, {'from': 'G:-', 'to': 'B1:BU'}, {'from': 'B1:BK', 'to': 'RL:1'}, {'from': 'RL:2', 'to': 'G:-'}]}

    def sensor_fx(c):                                    # PNP wiring, an NPN sensor fitted: its output never drives the input
        c.operate('B1', 'actuate')
        c.run(0.1)
        v = c.measure('B1:BK', 'G:-', 'dcv')['value']
        return (v is not None and v < 2, v)
    sn = Circuit(nl_sensor())
    sn.operate('B1', 'actuate')
    sn.run(0.1)
    ok('sensor (PNP) actuated: about 24 V on its output', near(sn.measure('B1:BK', 'G:-', 'dcv')['value'], 24, 1.5))
    fault_case('sensor_wrong', 'B1', sensor_fx, ('replace',), name=nl_sensor(), out='npn')

    def jam_fx(c):                                       # the motor draws far more than rated; the thermal relay trips
        start(c)
        for _ in range(30):                              # about 1.5 x the setting: the relay trips within a few minutes
            c.run(10)
            if c.get('FR1'):
                break
        return (c.get('FR1') and not c.get('KM1'), (c.devs['FR1'].view(), c.devs['M1'].view()))
    fault_case('motor_jam', 'M1', jam_fx, ('mech',))
    ok('every fault kind has a case', seen == set(F.KINDS), set(F.KINDS) - seen)
    # fault points of the examples: each changes the outcome of some functional test, clears with clear()
    for nid in ('start_stop', 'fwd_rev', 'star_delta'):
        nl = N.load(nid)
        bad = []
        for fp in nl['fault_points']:
            hits = 0
            for t in nl['tests']:
                c = Circuit(nid)
                f, err = c.inject(point=fp['no'])
                if err:
                    bad.append((fp['no'], err))
                    break
                if not functest.run(c, t['steps'])['ok']:
                    hits += 1
            if hits == 0 and fp['kind'] not in ('contact_welded',):
                bad.append((fp['no'], 'no test notices it'))
        ok(f'{nid}: every fault point breaks a functional test', not bad, bad)
    # welded main contact: stop does not stop
    c = Circuit('fwd_rev')
    c.inject(point=5)
    rs = functest.run(c, [{'do': ['QS', 'on']}, {'do': ['SB2', 'press', None, 0.3]}, {'wait': 2}, {'do': ['SB1', 'press', None, 0.3]}, {'wait': 2},
                          {'expect': {'M1.running': True, 'KM1': False}}])
    ok('fwd_rev fault point 5 (welded): motor keeps running after stop', rs['ok'], rs['checks'])
    # safety
    c = Circuit('start_stop')
    ok('lockout needs the power off', c.lockout(True, 'ly') != '')
    c.power(False)
    c.lockout(True, 'ly')
    ok('power on while locked out is refused and logged', c.power(True) != '' and c.events[-1]['code'] == 'power_on_locked')
    c.lockout(False)
    c.power(True)
    c.repair('KM1', 'replace')
    ok('repair with the power on: safety event live_repair', any(e.get('code') == 'live_repair' for e in c.events))
    c.add_wire('FR1:95', 'FR1:96')
    ok('jumper across the FR contact: safety event bypass', c.events[-1].get('code') == 'bypass')
    ok('fault list and clear', len(c.fault_list()) == 0 and c.inject('coil_open', 'KM1')[0] and len(c.fault_list()) == 1 and c.clear() == '' and not c.fault_list())
    ok('bad fault target is refused', c.inject('coil_open', 'FU1')[1] != '' and c.inject('open_wire', 'nope')[1] != '' and c.inject('xx', 'KM1')[1] != '')

# ---------------------------------------------------------------- 4b machine parts (shunt trip, door switch, jog switch, brake, handle)
if want('mach'):
    c = Circuit(nl_mach())
    ok('door switch held by the closed cabinet from the start: QF can be switched on', c.operate('QF', 'on') == '' and (c.run(0.5) or True) and c.get('QF.on') is True,
       c.state()['devs']['QF'])
    c.open_cabinet(True)
    c.run(0.3)
    ok('cabinet opened: door switch closes, shunt trip trips QF', c.get('QF.on') is False and c.state()['devs']['QF'].get('tripped')
       and any(e['kind'] == 'trip' and e.get('shunt') for e in c.events), c.state()['devs']['QF'])
    c.open_cabinet(False)
    c.operate('QF', 'reset')
    c.operate('QF', 'on')
    c.run(0.3)
    ok('cabinet closed again: QF stays on', c.get('QF.on') is True, c.state()['devs']['QF'])
    ok('shunt trip coil accepts the coil_open fault', c.inject('coil_open', 'QF')[1] == '')
    c = Circuit(nl_mach())
    c.operate('QF', 'on')
    c.operate('SQ1', 'actuate')
    c.run(0.2)
    on1 = c.get('KM1')
    c.operate('SQ1', 'release')
    c.run(0.3)
    ok('jog switch (break before make): KM1 pulses and does not latch', on1 is True and c.get('KM1') is False, (on1, c.get('KM1')))
    c = Circuit(nl_mach(transit=0))
    c.operate('QF', 'on')
    c.operate('SQ1', 'actuate')
    c.run(0.2)
    c.operate('SQ1', 'release')
    c.run(0.3)
    ok('the same jog switch without transit latches KM1 through its holding contact', c.get('KM1') is True)
    c = Circuit(nl_mach())
    c.operate('QF', 'on')
    c.operate('SB2', 'press', hold=0.3)
    c.run(3)
    r0 = c.get('mech.SP.rpm')
    c.operate('SB1', 'press', hold=0.3)
    c.operate('SB3', 'press', hold=1.0)
    c.run(1.0)
    r1, m1 = c.get('mech.SP.rpm'), c.get('M1.rpm')
    c.run(1.5)
    ok('brake stops the shaft and the unpowered motor with it; no spin-up after release', r0 > 1300 and abs(r1) < 20 and abs(m1) < 20
       and abs(c.get('mech.SP.rpm')) < 5 and abs(c.get('M1.rpm')) < 5, (r0, r1, m1, c.get('M1.rpm')))
    c = Circuit(nl_mach())
    c.operate('QF', 'on')
    c.operate('SB2', 'press', hold=0.3)
    c.run(1.5)
    ok('handle in the middle: the axis does not move', c.get('mech.X.pos') == 10)
    c.operate('H', 'select', 'r')
    c.run(4)
    ok('dog knocks the handle back to the middle at 50 mm and the axis stops', c.get('H') == 'm' and 50 <= c.get('mech.X.pos') <= 51.5
       and any(e['kind'] == 'operate' and e.get('dev') == 'H' and e.get('actor') == 'machine' for e in c.events), (c.get('H'), c.get('mech.X.pos')))
    c.operate('H', 'select', 'r')
    c.run(0.5)
    ok('handle pushed again at the end: knocked back at once', c.get('H') == 'm' and c.get('mech.X.pos') <= 51.5)
    c.operate('H', 'select', 'l')
    c.run(1)
    ok('the other direction is free', c.get('H') == 'l' and c.get('mech.X.pos') < 40)
    ok('handle has no contacts of its own and is not a fault target', c.devs['H'].parts() == [] and c.inject('contact_no_close', 'H:1-2')[1] != '')

# ---------------------------------------------------------------- 4c (7.0 E2) two-way clamp, axis enable, one switch with a contact per position
if want('mach'):
    c = Circuit(nl_arm())
    c.operate('SB1', 'press', hold=4)
    c.run(0.6)
    x1, p1 = c.get('mech.CL.x'), c.get('mech.A.pos')
    ok('the motor turns the clamp first; the axis waits until it is released', c.get('KM1') and 0.1 < x1 < 0.9 and p1 == 50 and not c.get('mech.CL.released'), (x1, p1))
    c.run(1.4)
    ok('clamp released (forward side), then the axis moves', c.get('mech.CL.released') and c.get('mech.CL.open_pos') and c.get('mech.A.v') > 5,
       (c.get('mech.CL.x'), c.get('mech.A.v')))
    c.run(2.0)
    sq = c.state()['devs']['SQ1']
    ok('contact 11-12 opens at the upper end and stops KM1; 21-22 stays closed', not c.get('KM1') and sq.get('contacts') == {'11-12': True, '21-22': False}
       and 80 <= c.get('mech.A.pos') <= 90, (sq, c.get('mech.A.pos')))
    ok('a coasting motor does not move the two-way clamp', c.get('mech.CL.x') == 1.0, c.get('mech.CL.x'))
    c.operate('SB2', 'press', hold=8)
    seen = set()
    for _ in range(12):
        c.run(0.1)
        seen.add('clamped' if c.get('mech.CL.clamped') else 'neg' if c.get('mech.CL.open_neg') else 'pos')
    ok('reversed: the clamp moves back and the axis stops at once', not c.get('mech.CL.released') and c.get('mech.A.v') == 0, (c.get('mech.CL.x'), c.get('mech.A.v')))
    for _ in range(35):
        c.run(0.2)
        seen.add('clamped' if c.get('mech.CL.clamped') else 'neg' if c.get('mech.CL.open_neg') else 'pos')
    ok('held on, it passes through clamped to released on the other side and the axis runs down to the lower end (21-22 opens)',
       {'clamped', 'neg'} <= seen and not c.get('KM2') and c.get('mech.CL.x') == -1.0 and c.get('mech.A.pos') <= 20
       and c.state()['devs']['SQ1'].get('contacts') == {'11-12': False, '21-22': True}, (seen, c.get('mech.CL.x'), c.get('mech.A.pos')))
    c = Circuit(nl_arm())
    ok('per-contact switch: sq_misaligned leaves both contacts unoperated', c.inject('sq_misaligned', 'SQ1')[1] == '')
    c.run(0.1)
    ok('... (view)', c.state()['devs']['SQ1'].get('contacts') == {'11-12': False, '21-22': False}, c.state()['devs']['SQ1'])

# ---------------------------------------------------------------- 5 determinism, copies
if want('det'):
    def script(c):
        c.operate('QS', 'on')
        c.operate('SB2', 'press', hold=0.3)
        c.run(5.5)
        c.operate('SB1', 'press', hold=0.3)
        c.run(1)
        c.operate('SB2', 'press', hold=0.3)
        c.run(2)
        return c
    a, b = script(Circuit('star_delta')), script(Circuit('star_delta'))
    ok('deterministic: same script, same state and events', a.state() == b.state() and a.events == b.events)
    c = Circuit('star_delta')
    c.order.reverse()
    c.p1.reverse()
    c.p3.reverse()
    c = script(c)
    sa, sc = a.state(), c.state()
    same = all(sa['contacts'][k] == sc['contacts'][k] for k in sa['contacts']) and near(sa['devs']['M1']['rpm'], sc['devs']['M1']['rpm'], 0.5)
    ok('order independent: reversed device order gives the same result', same and [e['kind'] for e in a.events] == [e['kind'] for e in c.events])
    c = Circuit('fwd_rev')
    c.operate('QS', 'on')
    c.operate('SB2', 'press', hold=0.3)
    c.run(1)
    d1, d2 = copy.deepcopy(c), pickle.loads(pickle.dumps(c))
    for x in (c, d1, d2):
        x.operate('SB3', 'press', hold=0.3)
        x.run(3)
    ok('deepcopy and pickle mid-run continue identically', c.state() == d1.state() == d2.state(), (c.get('M1.rpm'), d1.get('M1.rpm'), d2.get('M1.rpm')))
    c = started()
    n0 = c.n_solves
    c.run(5)
    ok('steady running: no re-solve when nothing switches', c.n_solves - n0 <= 1, c.n_solves - n0)
    ok('state is JSON-safe', __import__('json').dumps(c.state()) is not None)

# ---------------------------------------------------------------- 6 cell part, PLC I/O, scenes
if want('cell'):
    import numpy as np
    from vfactory.control import catalog, scenes, scoring
    from vfactory.control.sim import CellSim
    cell = {'size': [3, 2], 'components': [{'id': 'EC1', 'type': 'circuit', 'pos': [0, 0, 0], 'params': {'netlist': nl_plc()}}]}
    io = catalog.auto_io(cell, keep=[])
    ok('PLC terminals become cell I/O with the netlist names and addresses',
       [(e['name'], e['dir'], e['addr']) for e in io] == [('SB1', 'in', '%I0.0'), ('KM1', 'out', '%Q0.0')], io)
    cell['io'] = io
    sim = CellSim(cell, np.random.default_rng(1))
    sim.step()
    ok('PLC input off at rest', sim.inputs()['SB1'] is False)
    sim.panel('EC1:SB1', 'press')
    sim.step()
    ok('button on the 24 V input -> cell input true', sim.inputs()['SB1'] is True)
    sim.apply_outputs({'KM1': True})
    for _ in range(5):
        sim.step()
    ok('cell output -> PLC relay output -> contactor picks up', sim.circuit_get('KM1') is True)
    ok('scoring condition circ', scoring.eval_cond({'circ': 'KM1', 'eq': True}, sim, {}, dict) and not scoring.eval_cond({'circ': 'KM1', 'eq': False}, sim, {}, dict))
    cell2 = {'size': [3, 2], 'components': [{'id': 'EC1', 'type': 'circuit', 'pos': [0, 0, 0], 'params': {'netlist': 'start_stop'}}]}
    sim = CellSim(cell2, np.random.default_rng(1))
    sim.panel('QS', 'on')
    ok('cell fault circuit:point@3 and circuit:open_wire@C3', sim.inject('EC1', 'circuit:point@3') == '' and sim.inject('EC1', 'circuit:open_wire@C3') == ''
       and [f['kind'] for f in sim.fault_list()] == ['circuit:point@3', 'circuit:open_wire@C3'])
    ok('bad cell circuit fault refused', sim.inject('EC1', 'circuit:nope@x') != '' and sim.inject('XX', 'circuit:point@1') != '')
    sim.clear_faults('EC1')
    sim.panel('SB2', 'press', hold=0.3)
    for _ in range(100):
        sim.step()
    ok('cell clear_faults + panel by device id: motor runs', not sim.fault_list() and sim.circuit_get('M1.running') is True)
    cc = sim.comps['EC1']
    ok('cell part deep-copies with its circuit', copy.deepcopy(sim).comps['EC1'].ckt.get('M1.running') is True and cc in sim.actuators and cc in sim.sensors)
    bad = CellSim({'size': [3, 2], 'components': [{'id': 'EC9', 'type': 'circuit', 'params': {'netlist': 'no_such_netlist'}}]})
    bad.step()
    ok('missing netlist: part reports the error, cell still runs', bad.comps['EC9'].error and bad.comps['EC9'].view().get('err'))
    s = scenes.get_scene('circuit_star_delta')
    ok('circuit lesson scene through control.scenes.get_scene', s and s['cell']['components'][0]['type'] == 'circuit' and s['plc']['mode'] == 'none', s and s['id'])
    ok('PLC scene list has no circuit tasks', len(scenes.scene_ids()) >= 18 and not any(i.startswith('circuit') for i in scenes.scene_ids())
       and scenes.get_scene('circuit_nope') is None)
    ok('netlist search path: examples first', N.search_dirs()[0].endswith('examples') and {x['id'] for x in N.library()} >= {'start_stop', 'fwd_rev', 'star_delta'})
    ok('YAML 1.2 booleans: wire number "no" stays a key', all('no' in w for w in N.load('start_stop')['wires']))
    ok('std code mapping', __import__('vfactory.circuit.devices', fromlist=['std_code']).std_code('KM1') == ('QA1', False))
    # 7.0 E2: a netlist with PLC terminals and a plc_lesson opens as a gradable PLC scene (machine retrofits in the Training Edition)
    import tempfile
    import yaml
    from vfactory.circuit import scenes as CS
    les = dict(nl_plc(), id='t_lesson', name='PLC lesson', plc_lesson={
        'reference': {'st': {'lang': 'ST', 'vars': [], 'source': 'KM1 := SB1;'}},
        'test': {'duration': 3, 'steps': [{'t': 0.5, 'op': ['EC1:SB1', 'press', None, 1.0]}, {'t': 1.0, 'key': 'on', 'check': {'circ': 'KM1', 'eq': True}},
                                          {'t': 2.5, 'key': 'off', 'check': {'circ': 'KM1', 'eq': False}}]},
        'scoring': {'rules': [{'key': 'on', 'value': 1, 'weight': 50}, {'key': 'off', 'value': 1, 'weight': 50}]}, 'task_md': 'KM1 follows SB1.'})
    tmp = tempfile.mkdtemp(prefix='vf_lesson_')
    with open(os.path.join(tmp, 't_lesson.yaml'), 'w', encoding='utf-8') as f:
        yaml.safe_dump(les, f, allow_unicode=True)
    old_path = os.environ.get('VF_CIRCUIT_PATH')
    os.environ['VF_CIRCUIT_PATH'] = tmp
    try:
        s = scenes.get_scene('circuit_t_lesson')
        ok('plc_lesson: the circuit scene carries the reference, test, scoring and task', s and s.get('plc_lesson') and s['plc']['mode'] == 'internal'
           and s['reference']['st']['source'] == 'KM1 := SB1;' and len(s['scoring']['rules']) == 2 and s['task_md'], s and sorted(s))
        x = [e for e in CS.list_scenes() if e['id'] == 'circuit_t_lesson']
        ok('plc_lesson: listed with its number of scoring rules', x and x[0].get('plc_lesson') == 2, x)
        r = scoring.score_scene(s)
        ok('plc_lesson: the reference program scores full marks (test step "op" operates a circuit device)', r['ok'] and r['score'] == r['max'] == 100, r)
        r = scoring.score_scene(s, {'lang': 'ST', 'vars': [], 'source': 'KM1 := FALSE;'})
        ok('plc_lesson: a wrong program loses the marks', r['ok'] and r['score'] == 50, r['score'])
    finally:
        if old_path is None:
            os.environ.pop('VF_CIRCUIT_PATH', None)
        else:
            os.environ['VF_CIRCUIT_PATH'] = old_path

# ---------------------------------------------------------------- 7 speed
if want('perf') or not only:
    names = ['start_stop', 'fwd_rev', 'star_delta', nl_plug()]
    cs = []
    for k in range(40):
        c = Circuit(names[k % 4])
        c.operate('QS', 'on')
        c.operate('SB2', 'press', hold=0.3)
        cs.append(c)
    t0 = time.perf_counter()
    n = 500                                     # 10 s simulated
    worst = 0.0
    for k in range(n):
        ts = time.perf_counter()
        if k % 100 == 50:                       # someone presses stop / start somewhere every 2 s
            for c in cs[::5]:
                c.operate('SB1', 'press', hold=0.3)
        if k % 100 == 80:
            for c in cs[::5]:
                c.operate('SB2', 'press', hold=0.3)
        for c in cs:
            c.advance(0.02)
        worst = max(worst, time.perf_counter() - ts)
    el = time.perf_counter() - t0
    ms = el / n * 1000
    solves = sum(c.n_solves for c in cs)
    ok(f'speed: 40 circuits, {ms:.2f} ms per 20 ms tick (worst {worst * 1000:.1f} ms), {ms / 40 * 1000:.0f} us per circuit step, {solves} solves',
       ms < 20.0, f'{el:.2f} s for {n} ticks')
    c = Circuit('star_delta')
    c.operate('QS', 'on')
    t0 = time.perf_counter()
    for _ in range(50):
        c.measure('KM:A1', 'KM:A2', 'acv')
    mt = (time.perf_counter() - t0) / 50 * 1000
    ok(f'speed: one meter reading {mt:.2f} ms', mt < 20, mt)

bad = [n for n, g in res if not g]
print(f'\n{len(res) - len(bad)}/{len(res)} passed', ('; failed: ' + ', '.join(bad)) if bad else '')
sys.exit(1 if bad else 0)
