"""Wiring tasks (vfactory/circuit/wiring.py): equivalence of node partitions + powered functional test.

    python tests/wiring_task_check.py
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import i18n_pin  # noqa: E402,F401
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding='utf-8')

from vfactory.circuit import netlist as N, wiring  # noqa: E402

res = []


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:240])


def student(nid, task, add):
    return N.effective({'netlist': nid, 'edits': {'remove': task['remove'], 'add': add}})


def chain(groups, rng):
    """Wire every node as a daisy chain in a random order (a different but equivalent wiring)."""
    out = []
    for g in groups:
        g = list(g)
        rng.shuffle(g)
        out += [{'from': a, 'to': b} for a, b in zip(g, g[1:])]
    return out


rng = random.Random(7)
for nid in ('start_stop', 'fwd_rev', 'star_delta'):
    ref = N.load(nid)
    for part in ('ctrl', 'main'):
        task = wiring.make_task(nid, remove=part)
        sheet_ok = all(wiring.term_sheet(ref, w['from']) == part and wiring.term_sheet(ref, w['to']) == part for w in ref['wires'] if w['id'] in task['remove'])
        ok(f'{nid} {part}: task removes the {task["n"]} wires drawn on that sheet', task['n'] > 3 and sheet_ok, task['remove'][:6])
        r = wiring.check(ref, student(nid, task, []))
        ok(f'{nid} {part}: nothing wired -> missing connections, tests fail', not r['ok'] and r['missing'] and r['tests_ok'] is False, r['msg'])
        removed = [w for w in ref['wires'] if w['id'] in task['remove']]
        r = wiring.check(ref, student(nid, task, [{'from': w['from'], 'to': w['to']} for w in removed]))
        ok(f'{nid} {part}: wired as drawn -> ok', r['ok'] and r['equivalent'] and r['tests_ok'], r['msg'])
        # a different daisy chain over the same nodes
        kept = [w for w in ref['wires'] if w['id'] not in task['remove']]
        full = wiring.groups(ref['wires'])
        alt = [{'from': w['from'], 'to': w['to']} for w in kept] + chain(full, rng)
        r = wiring.check(ref, N.effective({'netlist': nid, 'edits': {'remove': [w['id'] for w in ref['wires']], 'add': alt}}))
        ok(f'{nid} {part}: same nodes in another order -> still equivalent', r['equivalent'] and r['tests_ok'], (r['missing'][:2], r['extra'][:2]))

# typical student mistakes on start_stop
ref = N.load('start_stop')
task = wiring.make_task('start_stop', remove='ctrl')
good = [{'from': w['from'], 'to': w['to']} for w in ref['wires'] if w['id'] in task['remove']]
hold = [w for w in good if {w['from'], w['to']} == {'KM1:14', 'KM1:A1'}]
r = wiring.check(ref, student('start_stop', task, [w for w in good if w not in hold]))
ok('forgot the hold-in wire: one missing connection, start test fails', not r['ok'] and len(r['missing']) == 1 and r['tests_ok'] is False and not r['blown'], r['missing'])
bad = [w if w not in hold else {'from': 'KM1:14', 'to': 'KM1:A2'} for w in good]
r = wiring.check(ref, student('start_stop', task, bad))
ok('hold-in contact to the wrong coil end: short of the control supply, FU2 blows in the power-on test', not r['ok'] and 'FU2' in r['blown'] and r['extra'],
   (r['blown'], r['extra'], r['msg']))
r = wiring.check(ref, student('start_stop', task, good + [{'from': 'SB1:11', 'to': 'SB1:12'}]))
ok('jumper across the stop button: extra connection, stop test fails', not r['ok'] and r['extra'] and r['tests_ok'] is False, r['extra'])
r = wiring.check(ref, student('start_stop', task, good), run_tests=False)
ok('equivalence only (no power-on test)', r['ok'] and r['tests_ok'] is None and r['tests'] == [])
t = wiring.make_task('start_stop', remove=['C3', 'W20'])
ok('task from a list of wire ids', t['remove'] == ['C3', 'W20'] and t['edits'] == {'remove': ['C3', 'W20']})
ok('task "all" removes every wire', wiring.make_task('fwd_rev', remove='all')['n'] == len(N.load('fwd_rev')['wires']))
m, e = wiring.compare([{'from': 'A:1', 'to': 'B:1'}, {'from': 'B:1', 'to': 'C:1'}], [{'from': 'C:1', 'to': 'A:1'}, {'from': 'A:1', 'to': 'B:1'}])
ok('compare: a triangle equals a chain', not m and not e)
m, e = wiring.compare([{'from': 'A:1', 'to': 'B:1'}], [{'from': 'A:1', 'to': 'C:1'}])
ok('compare: wrong terminal = one missing + one extra', m == [['A:1', 'B:1']] and e == [['A:1', 'C:1']], (m, e))

bad = [n for n, g in res if not g]
print(f'\n{len(res) - len(bad)}/{len(res)} passed', ('; failed: ' + ', '.join(bad)) if bad else '')
sys.exit(1 if bad else 0)
