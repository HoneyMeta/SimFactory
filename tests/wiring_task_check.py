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
bad_short = bad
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

# ready-made tasks declared in the netlists (wiring_tasks), opened as scenes circuit_<netlist>__<task>
from vfactory.circuit import scenes  # noqa: E402
tasks = wiring.tasks()
ok('>= 8 ready-made wiring tasks over >= 8 circuits', len(tasks) >= 8 and len({t['netlist'] for t in tasks}) >= 8, [t['key'] for t in tasks])
ids = scenes.scene_ids()
for t in tasks:
    key, nid = t['key'], t['netlist']
    sc = scenes.get_scene('circuit_' + key)
    p = (sc or {}).get('cell', {}).get('components', [{}])[0].get('params', {})
    ok(f'task {key}: opens as a scene with the task wires removed ({t["n"]} wires)', sc and sc['netlist'] == nid and p.get('netlist') == nid
       and p.get('edits', {}).get('remove') == t['remove'] and sc['wiring_task']['n'] == t['n'] >= 4 and t['name'] and 'circuit_' + key in ids,
       (sc or {}).get('wiring_task'))
    ref = N.load(nid)
    eff = N.effective(p)
    ok(f'task {key}: the part starts without those wires', len(eff['wires']) == len(ref['wires']) - t['n']
       and not ({w['id'] for w in eff['wires']} & set(t['remove'])))
    r = wiring.check(ref, eff)
    ok(f'task {key}: nothing wired -> not ok', not r['ok'] and r['missing'], r['msg'])
    removed = [w for w in ref['wires'] if w['id'] in t['remove']]
    r = wiring.check(ref, N.effective({**p, 'edits': {'remove': t['remove'], 'add': [{'from': w['to'], 'to': w['from']} for w in reversed(removed)]}}))
    ok(f'task {key}: wired as drawn (ends swapped, other order) -> ok, power-on test passes', r['ok'] and r['tests_ok'], (r['msg'], r['missing'][:2]))
ok('unknown task -> no scene', scenes.get_scene('circuit_start_stop__nope') is None and wiring.task('start_stop__nope') is None)

# ---------------- a wiring task as a lesson: the wiring is handed in and graded (no PLC) ----------------
from vfactory.teach import package as pk, scenes as TS  # noqa: E402
from vfactory.teach.tasks import CellTask  # noqa: E402


CW = wiring.work


def sheet(r):
    return [(d['key'], d['score'], d['weight'], d['value_text'], d['desc']) for d in r['details']]


for t in tasks:
    sid = 'circuit_' + t['key']
    s = TS.load_scene(sid)
    rs = TS.rules_of(s)
    pub = CellTask(s).public()
    ok(f'lesson {t["key"]}: rules add up to 100, task text, marked as wiring', TS.is_wiring(s) and sum(r['weight'] for r in rs) == 100 and rs[0]['key'] == 'wiring'
       and len(pub['task_md']) > 150 and pub['wiring'] and pub['rules'][0]['goal'] and pub['plc'] is None, [(r['key'], r['weight']) for r in rs])
    ok(f'lesson {t["key"]}: untouched = nothing to hand in', CW(s['cell'], s) is None)
    ref = N.load(t['netlist'])
    removed = [w for w in ref['wires'] if w['id'] in t['remove']]
    full = {'wiring': {'remove': t['remove'], 'add': [{'id': f'U{i}', 'from': w['to'], 'to': w['from']} for i, w in enumerate(removed)]}}
    r = TS.score_job(sid, full)
    ok(f'lesson {t["key"]}: wired as drawn -> 100', r['ok'] and r['score'] == 100 == r['max'] and all(d['ok'] for d in r['details']), sheet(r))
    r = TS.score_job(sid, {'wiring': {'remove': t['remove'], 'add': []}})
    ok(f'lesson {t["key"]}: nothing wired -> 0 (tests an idle panel passes give nothing)', r['ok'] and r['score'] == 0, sheet(r))
    half = {'wiring': {'remove': t['remove'], 'add': full['wiring']['add'][:len(removed) // 2]}}
    r = TS.score_job(sid, half)
    ok(f'lesson {t["key"]}: half wired -> part of the points', r['ok'] and 15 <= r['score'] < 60, sheet(r))
lw = TS.list_wiring()
ok('publish wizard list: every wiring task once, with the number of connections; not in task_ids (exams, course editor)', [x['wiring'] for x in lw] and
   {x['id'] for x in lw} == {'circuit_' + t['key'] for t in tasks} and len(lw) == len(tasks) and not {x['id'] for x in lw} & set(TS.task_ids())
   and TS.list_wiring() == lw and all(sum(r['weight'] for r in x['rules']) == 100 and not TS.check_scene(TS.load_scene(x['id'])) for x in lw), [(x['name'], x['wiring']) for x in lw][:4])
S0 = 'circuit_start_stop__ctrl'
fn, args = CellTask(TS.load_scene(S0)).score_call({'wiring': {'remove': task['remove'], 'add': good}})
r = fn(*args[:3], 'en')
ok('lesson: graded in the language of the one who hands in', r['score'] == 100 and '7 of 7 connections right' == r['details'][0]['value_text'] and not any('一' <= ch <= '龥' for d in r['details'] for ch in d['text']),
   [d['text'] for d in r['details']])
s = TS.load_scene(S0)
r = TS.score_job(S0, {'wiring': {'remove': task['remove'], 'add': bad_short}})
ok('lesson: a short blows FU2 -> tests lost, the reason is named', r['ok'] and r['score'] < 60 and 'FU2' in r['details'][1]['desc'], sheet(r))
for junk in (None, {}, {'wiring': None}, {'wiring': {'add': 'x', 'remove': 3}}, {'wiring': {'add': [None, {'from': 'NOPE:1', 'to': 'SB1:11'}, {'from': 1}], 'remove': [None]}}):
    try:
        r = TS.score_job(S0, junk)
        good_ = isinstance(r.get('score'), float) and (r['ok'] or r.get('error')) and r['score'] == 0
    except Exception as e:                                  # noqa: BLE001
        good_, r = False, {'exc': repr(e)}
    ok(f'lesson: hand-in {str(junk)[:50]} gets no points and does not crash the grading', good_, {k: r.get(k) for k in ('ok', 'score', 'error', 'exc')})
work = {'wiring': {'remove': task['remove'], 'add': good}}
ok('wires added by the student stay marked as such when the sandbox is loaded again', sum(1 for w in N.effective({'netlist': 'start_stop', 'edits': work['wiring']})['wires'] if w.get('user')) == len(good))
cfg, progs = TS.review_cfg(CellTask(s), 'review', work)
cell = next(b for b in cfg['blocks'] if b['type'] == 'cell')['params']['cell']
ok('review sandbox: the student wiring is in the circuit, no program', progs is None and CW(cell, s)['wiring']['remove'] == task['remove']
   and len(CW(cell, s)['wiring']['add']) == len(good))
p = pk.read(pk.build({'kind': 'cell', 'scene': S0}, {'CELL1': work}))
ok('assignment package: wiring in, wiring out, 100 points', TS.score_job(S0, pk.artifact(p, CellTask(s)))['score'] == 100)
try:
    pk.artifact(pk.read(pk.build({'kind': 'cell', 'scene': S0}, {'CELL1': {'lang': 'st', 'source': 'A := B;'}})), CellTask(s))
    ok('assignment package with a program instead of a wiring is refused', False)
except pk.PackageError as e:
    ok('assignment package with a program instead of a wiring is refused', True, e)
ok('a PLC scene is not a wiring lesson', not TS.is_wiring(TS.load_scene('s01_motor_latch')) and not CellTask(TS.load_scene('s01_motor_latch')).wiring)

bad = [n for n, g in res if not g]
print(f'\n{len(res) - len(bad)}/{len(res)} passed', ('; failed: ' + ', '.join(bad)) if bad else '')
sys.exit(1 if bad else 0)
