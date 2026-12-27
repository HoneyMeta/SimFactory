"""Circuit API check (needs a running server; use a temporary one: VF_URL, VF_DEMO=1, never the live 8800 / 8900).

A teacher publishes the lesson circuit_start_stop, a student opens the sandbox and works the circuit: operate, measure, wire,
repair; staff inject faults; students are refused the fault routes.
    python tests/circuit_api_check.py
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import i18n_pin  # noqa: E402,F401
import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.stdout.reconfigure(encoding='utf-8')
B = os.environ.get('VF_URL', 'http://127.0.0.1:8800')
STAMP = time.strftime('%m%d%H%M%S')
res = []


def call(method, url, body=None, tok='', timeout=120):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(B + url, method=method, data=data, headers={'Content-Type': 'application/json', **({'Authorization': 'Bearer ' + tok} if tok else {})})
    with urllib.request.urlopen(r, timeout=timeout) as f:
        return json.loads(f.read() or b'null')


def code(method, url, body=None, tok=''):
    try:
        call(method, url, body, tok)
        return 200
    except urllib.error.HTTPError as e:
        return e.code


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:240])


def login(u, pw='honey123'):
    return call('POST', '/api/login', {'username': u, 'password': pw})['token']


A = login('admin')
users = {u['username'] for u in call('GET', '/api/admin/users', tok=A)['users']}
if 'ce_teacher' not in users:
    call('POST', '/api/admin/users', {'username': 'ce_teacher', 'name': 'Teacher E', 'role': 'teacher', 'password': 'teach123'}, tok=A)
T = login('ce_teacher', 'teach123')
cid = call('POST', '/api/teach/classes', {'name': f'circuit {STAMP}'}, tok=T)['id']
call('POST', f'/api/teach/classes/{cid}/roster', {'csv': '学号,姓名,密码\nce_s1,Student 1,stu123\nce_s2,Student 2,stu123\n'}, tok=T)
S1, S2 = login('ce_s1', 'stu123'), login('ce_s2', 'stu123')

# ---------------- library, lesson ----------------
lib = call('GET', '/api/circuit/library', tok=T)
ok('library lists the three open examples', {'start_stop', 'fwd_rev', 'star_delta'} <= {x['id'] for x in lib}, [x['id'] for x in lib])
ok('netlist detail: staff yes, student no', code('GET', '/api/circuit/netlists/start_stop', tok=T) == 200 and code('GET', '/api/circuit/netlists/start_stop', tok=S1) == 403)
ok('circuit lessons list (staff)', any(s['id'] == 'circuit_fwd_rev' for s in call('GET', '/api/circuit/scenes', tok=T)) and code('GET', '/api/circuit/scenes', tok=S1) == 403)
aid = call('POST', '/api/teach/assignments', {'class_id': cid, 'scene': 'circuit_start_stop', 'title': f'start-stop {STAMP}', 'due': '2030-01-01 18:00'}, tok=T)['id']
sb = call('POST', f'/api/teach/assignments/{aid}/sandbox', tok=S1)
pid, bid = sb['pid'], sb['bid']
C = f'/api/p/{pid}/cells/{bid}/circuit'
call('POST', f'/api/p/{pid}/sim', {'paused': False}, tok=S1)
g = call('GET', C, tok=S1)
nl = g['netlist']
ok('student opens the circuit of the lesson sandbox', g['comp'] == 'EC1' and nl['id'] == 'start_stop' and len(nl['components']) >= 9, (pid, bid, g['comp']))
ok('netlist view: terminals, parts, coil contact index, new GB codes', nl['terminals']['KM1'] and nl['parts']['KM1'] and nl['xref']['KM1']['coil']
   and next(c for c in nl['components'] if c['id'] == 'KM1')['std'] == 'QA1', nl['xref'].get('KM1'))
ok('students do not get fault points or tests', 'fault_points' not in nl and 'tests' not in nl and g['staff'] is False)
ok('staff do', 'fault_points' in call('GET', C, tok=A)['netlist'])
ok('another student cannot open this sandbox', code('GET', C, tok=S2) == 403)

# ---------------- operate, measure ----------------
r = call('POST', C + '/operate', {'dev': 'QS', 'action': 'on'}, tok=S1)
ok('operate QS on', r['ok'] and r['state']['devs']['QS']['on'])
call('POST', C + '/operate', {'dev': 'SB2', 'action': 'press', 'hold': 0.3}, tok=S1)
time.sleep(3)
st = call('GET', C + '/state', tok=S1)
ok('start: KM1 in, motor running (server pumps the circuit in real time)', st['devs']['KM1']['on'] and st['devs']['M1']['running'], st['devs']['M1'])
ok('energised nodes shown', st['energised'] and st['nodes'].get('KM1:A1'), list(st['nodes'])[:4])
m = call('POST', C + '/measure', {'a': 'KM1:A1', 'b': 'KM1:A2', 'mode': 'acv'}, tok=S1)
ok('meter acv across the coil', 370 < m['value'] < 390 and m['display'].endswith('V'), m)
m = call('POST', C + '/measure', {'a': 'SB1:11', 'b': 'SB1:12', 'mode': 'ohm'}, tok=S1)
ok('ohm on a live circuit: violation', m.get('violation') == 'ohm_live', m)
ok('bad meter request is a 400', code('POST', C + '/measure', {'a': 'SB1:99', 'b': 'SB1:12', 'mode': 'acv'}, tok=S1) == 400)
ev = call('GET', C + '/events?since=0', tok=S1)
kinds = [e['kind'] for e in ev['events']]
ok('event log: operate, measure, safety with the student as actor', {'operate', 'measure', 'safety'} <= set(kinds)
   and all(e.get('actor') == 'ce_s1' for e in ev['events'] if e['kind'] in ('operate', 'measure')), kinds)
seq = ev['seq']

# ---------------- faults (staff only) ----------------
ok('student: fault routes refused', code('GET', C + '/faults', tok=S1) == 403 and code('POST', C + '/faults', {'point': 3}, tok=S1) == 403
   and code('DELETE', C + '/faults', tok=S1) == 403 and code('POST', C + '/flags', {'energised': False}, tok=S1) == 403)
ok('teacher without takeover cannot write in the student sandbox', code('POST', C + '/faults', {'point': 3}, tok=T) == 403)
f = call('GET', C + '/faults', tok=A)
ok('staff: fault kinds and fault points', len(f['kinds']) == 17 and len(f['points']) == 6 and f['active'] == [], len(f['kinds']))
call('POST', C + '/operate', {'dev': 'SB1', 'action': 'press', 'hold': 0.3}, tok=S1)
r = call('POST', C + '/faults', {'point': 3}, tok=A)
ok('admin injects fault point 3 (KM1 coil open)', r['ok'] and r['active'][0]['kind'] == 'coil_open', r['active'])
cf = call('GET', f'/api/p/{pid}/cells/{bid}/faults', tok=A)['active']
ok('the cell fault list shows it as circuit:point@3', [x['kind'] for x in cf] == ['circuit:point@3'], cf)
ok('bad fault refused', code('POST', C + '/faults', {'kind': 'coil_open', 'target': 'FU1'}, tok=A) == 400)
time.sleep(0.5)
call('POST', C + '/operate', {'dev': 'SB2', 'action': 'press', 'hold': 0.3}, tok=S1)
time.sleep(1)
st = call('GET', C + '/state', tok=S1)
ok('with the coil open KM1 does not pull in', not st['devs']['KM1']['on'], st['devs']['KM1'])
ev = call('GET', C + f'/events?since={seq}', tok=S1)['events']
ok('students do not see the injection in the log', not [e for e in ev if e['kind'].startswith('fault_')], [e['kind'] for e in ev])

# ---------------- repair, lockout ----------------
r = call('POST', C + '/repair', {'target': 'KM1', 'action': 'clean'}, tok=S1)
ok('wrong repair: nothing fixed', not r['ok'] and r['msg'], r)
r = call('POST', C + '/power', {'on': False}, tok=S1)
r = call('POST', C + '/lockout', {'on': True, 'tag': 'ce_s1'}, tok=S1)
ok('power off + lockout', r['ok'] and r['state']['power']['locked'])
ok('power on refused while locked', code('POST', C + '/power', {'on': True}, tok=S1) == 400)
r = call('POST', C + '/repair', {'target': 'KM1', 'action': 'replace'}, tok=S1)
ok('replace the contactor: fault fixed', r['ok'] and r['fixed'], r)
call('POST', C + '/lockout', {'on': False}, tok=S1)
call('POST', C + '/power', {'on': True}, tok=S1)
call('POST', C + '/operate', {'dev': 'SB2', 'action': 'press', 'hold': 0.3}, tok=S1)
time.sleep(1)
ok('after the repair the motor starts again', call('GET', C + '/state', tok=S1)['devs']['KM1']['on'] and not call('GET', C + '/faults', tok=A)['active'])
ev = call('GET', C + '/events?since=0', tok=A)['events']
rep = [e for e in ev if e['kind'] == 'repair']
ok('repair events: wrong one with power on, right one locked out', len(rep) == 2 and rep[0]['ok'] is False and rep[0]['powered'] and rep[1]['locked'] and not rep[1]['powered'],
   rep)
ok('staff see injection and fix in the log', {'fault_inject', 'fault_fixed', 'lockout', 'unlock'} <= {e['kind'] for e in ev})

# ---------------- wiring ----------------
call('POST', C + '/operate', {'dev': 'SB1', 'action': 'press', 'hold': 0.3}, tok=S1)
w = call('POST', C + '/wires', {'from': 'FR1:95', 'to': 'FR1:96', 'no': '1'}, tok=S1)['wire']
ok('student adds a wire', w['id'].startswith('U'), w)
g = call('GET', C, tok=S1)
ok('the wire is kept in the part (edits)', any(x['id'] == w['id'] for x in g['netlist']['wires']))
ev = call('GET', C + '/events?since=0', tok=S1)['events']
ok('jumper across the overload contact: bypass safety event', any(e.get('code') == 'bypass' for e in ev), [(e['kind'], e.get('code')) for e in ev[-6:]])
r = call('POST', C + '/check', {}, tok=S1)
ok('wiring check: one extra connection reported', not r['equivalent'] and len(r['extra']) == 1 and not r['missing'], r.get('msg'))
ok('remove the wire', call('DELETE', C + f"/wires/{w['id']}", tok=S1)['ok'] and code('DELETE', C + '/wires/NOPE', tok=S1) == 400)
gone = call('POST', C + '/wires', {'from': 'SB1:12', 'to': 'SB1:11'}, tok=S1)
call('DELETE', C + f"/wires/{gone['wire']['id']}", tok=S1)
call('DELETE', C + '/wires/C3', tok=S1)
r = call('POST', C + '/check', {}, tok=S1)
ok('wiring check: the removed wire C3 is missing, the functional tests fail', not r['ok'] and len(r['missing']) == 1 and 'SB2:13' in r['missing'][0] and r['tests_ok'] is False,
   (r['missing'], r['msg']))
call('POST', C + '/wires', {'from': 'SB1:12', 'to': 'SB2:13', 'no': '3'}, tok=S1)
r = call('POST', C + '/check', {}, tok=S1)
ok('student rewires it: wiring check passes', r['ok'] and r['equivalent'] and r['tests_ok'], r['msg'])
cell = call('GET', f'/api/p/{pid}/cells/{bid}', tok=A)['cell']
ed = cell['components'][0]['params'].get('edits')
ok('cell definition carries the edits', ed and ed['remove'] == ['C3'] and len(ed['add']) == 1, ed)
ok('student cannot drop the edits (reset wiring is staff only)', code('POST', C + '/reset', {'wiring': True}, tok=S1) == 403)
r = call('POST', C + '/reset', {'wiring': True}, tok=A)
g = call('GET', C, tok=A)
ed = call('GET', f'/api/p/{pid}/cells/{bid}', tok=A)['cell']['components'][0]['params'].get('edits')
ok('staff reset wiring: back to the reference netlist', r['ok'] and not ed and any(x['id'] == 'C3' for x in g['netlist']['wires']), ed)

# ---------------- flags, viewer ----------------
call('POST', C + '/flags', {'energised': False}, tok=A)
st = call('GET', C + '/state', tok=S1)
ok('energised highlight off for exams: no node voltages', st['energised'] is False and 'nodes' not in st)
call('POST', C + '/flags', {'energised': True}, tok=A)
ok('unknown cell or part: 404', code('GET', f'/api/p/{pid}/cells/NOPE/circuit', tok=A) == 404 and code('GET', C + '?comp=EC9', tok=A) == 404)

# ---------------- PLC I/O wiring diagram (scene flag circuit_layer, io_layer switch) ----------------
ok('a cell without addressed BOOL I/O has no I/O diagram (400)', code('POST', C + '/io_layer', {'on': True}, tok=A) == 400)
aid2 = call('POST', '/api/teach/assignments', {'class_id': cid, 'scene': 's01_motor_latch', 'title': f'latch io {STAMP}', 'due': '2030-01-01 18:00'}, tok=T)['id']
sb2 = call('POST', f'/api/teach/assignments/{aid2}/sandbox', tok=S1)
P2 = f"/api/p/{sb2['pid']}/cells/{sb2['bid']}"
C2 = P2 + '/circuit'
call('POST', f"/api/p/{sb2['pid']}/sim", {'paused': False}, tok=S1)
g = call('GET', C2, tok=S1)
nl = g['netlist']
ok('s01 sandbox: the PLC I/O diagram is on (part EIO, linked, generated netlist plc_io)',
   g['comp'] == 'EIO' and g['io_link'] is True and nl['id'] == 'plc_io' and [s['id'] for s in nl['sheets']] == ['pwr', 'di0', 'dq0']
   and [c['netlist'] for c in g['comps']] == ['(io)'], (g['comp'], nl['id'], [s['id'] for s in nl.get('sheets') or []], g['comps']))
ok('PNP style, PLC and field devices drawn', nl['style'] == 'pnp' and {'PLC', 'SB1', 'SB2', 'FR1', 'KM1'} <= {c['id'] for c in nl['components']})


def io_row(name):
    return next(e for e in call('GET', P2 + '/io', tok=A)['io'] if e['name'] == name)


r = call('POST', C2 + '/operate', {'dev': 'SB1', 'action': 'press'}, tok=S1)
time.sleep(0.5)
ok('student presses SB1 in the diagram: the cell button START is pressed, the PLC input is on',
   r['ok'] and r['state']['devs']['SB1']['pressed'] and io_row('START')['value'] is True, io_row('START'))
call('POST', C2 + '/operate', {'dev': 'SB1', 'action': 'release'}, tok=S1)
time.sleep(0.5)
ok('released: input off again', io_row('START')['value'] is False)
ok('FR1 follows the motor: operating it is refused (400)', code('POST', C2 + '/operate', {'dev': 'FR1', 'action': 'actuate'}, tok=S1) == 400)
ok('students cannot switch the diagram (403)', code('POST', C2 + '/io_layer', {'on': False}, tok=S1) == 403)
r = call('POST', P2 + '/faults', {'comp': 'START', 'kind': 'wire_break'}, tok=A)
cf = r['active']
ck = call('GET', C2 + '/faults', tok=A)['active']
ok('wire_break on START: one cell fault row via EIO, one open wire I0.2 in the diagram, the I/O row shows it',
   [(x['comp'], x['kind'], x.get('via')) for x in cf] == [('START', 'wire_break', 'EIO')] and [(x['kind'], x['target']) for x in ck] == [('open_wire', 'I0.2')]
   and io_row('START')['fault'] == ['wire_break'], (cf, ck, io_row('START')['fault']))
call('POST', C2 + '/operate', {'dev': 'SB1', 'action': 'press'}, tok=S1)
time.sleep(0.5)
ok('with the wire open, pressing SB1 does not reach the PLC', io_row('START')['value'] is False)
call('POST', C2 + '/operate', {'dev': 'SB1', 'action': 'release'}, tok=S1)
r = call('DELETE', P2 + '/faults', tok=A)
ok('clearing the cell faults closes the wire', r['active'] == [] and call('GET', C2 + '/faults', tok=A)['active'] == [] and io_row('START')['fault'] == [])
r = call('POST', C2 + '/io_layer', {'on': False}, tok=A)
ok('admin switches the diagram off: no circuit part left (404)', r['ok'] and r['on'] is False and r['comps'] == [] and code('GET', C2, tok=A) == 404
   and not any(c.get('type') == 'circuit' for c in call('GET', P2, tok=A)['cell']['components']))
r = call('POST', C2 + '/io_layer', {'on': True, 'style': 'npn'}, tok=A)
g = call('GET', C2, tok=A)
ok('and on again, NPN', r['ok'] and r['on'] and g['comp'] == 'EIO' and g['netlist']['style'] == 'npn', g['netlist'].get('style'))

# ---------------- wiring lesson: no PLC, the student hands in the wiring ----------------
aid3 = call('POST', '/api/teach/assignments', {'class_id': cid, 'scene': 'circuit_start_stop__ctrl', 'title': f'wiring {STAMP}', 'due': '2030-01-01 18:00'}, tok=T)['id']
A3 = f'/api/teach/assignments/{aid3}'
d = call('GET', A3 + '/task', tok=S2)
ok('wiring lesson: task text, marked as wiring, rules with points', d['scene'].get('wiring') is True and len(d['scene']['task_md']) > 150
   and [r['key'] for r in d['scene']['rules']] == ['wiring', 'test1', 'test2'] and sum(r['weight'] for r in d['scene']['rules']) == 100, d['scene'].get('rules'))
sb3 = call('POST', A3 + '/sandbox', tok=S2)
C3 = f"/api/p/{sb3['pid']}/cells/{sb3['bid']}/circuit"
lst = call('GET', '/api/teach/scenes', tok=T)
ok('teacher finds the wiring tasks in the scene list, after the PLC scenes', sum(1 for s in lst if s.get('wiring')) >= 11 and not lst[0].get('wiring')
   and next(s for s in lst if s['id'] == 'circuit_start_stop__ctrl')['wiring'] == 7 and call('GET', '/api/teach/scenes/circuit_start_stop__ctrl', tok=T)['wiring'] is True)
ok('the circuit window gets the sheet to wire', call('GET', C3, tok=S2)['task'] == {'sheet': 'ctrl', 'n': 7} and g['task'] is None)
ok('nothing wired: nothing to hand in', call('GET', A3 + '/live', tok=S2)['has_program'] is False)
try:
    call('POST', A3 + '/submit', {}, tok=S2)
    ok('nothing wired: submit is refused and says so', False)
except urllib.error.HTTPError as e:
    msg = json.loads(e.read()).get('detail', '')
    ok('nothing wired: submit is refused and says so', e.code == 400 and '接线' in msg, msg)
r = call('POST', C3 + '/check', {'tests': True}, tok=S2)
todo = r['missing']
ok('wiring check lists the missing connections', len(todo) == 7 and not r['extra'], todo)
for a, b in todo[:3]:
    call('POST', C3 + '/wires', {'from': a, 'to': b}, tok=S2)
ok('some wires on: there is something to hand in', call('GET', A3 + '/live', tok=S2)['has_program'] is True)
r = call('POST', A3 + '/submit', {}, tok=S2)
ok('3 of 7 connections: part of the points', r['status'] == 'scored' and 20 < r['score'] < 30, (r['score'], [d.get('value_text') for d in r['details']]))
for _ in range(8):                                        # the check names the next missing pair until nothing is left
    todo = call('POST', C3 + '/check', {'tests': False}, tok=S2)['missing']
    if not todo:
        break
    call('POST', C3 + '/wires', {'from': todo[0][0], 'to': todo[0][1]}, tok=S2)
r = call('POST', A3 + '/submit', {}, tok=S2)
ok('all connected: 100 points', r['status'] == 'scored' and r['score'] == 100, (r['score'], [(d['key'], d['score'], d.get('value_text')) for d in r['details']]))
sid3 = r['id']
q = urllib.request.Request(B + A3 + '/package', headers={'Authorization': 'Bearer ' + S2})
ok('the wiring can be exported as an assignment package', urllib.request.urlopen(q, timeout=60).read()[:2] == b'PK')
rv = call('POST', f'/api/teach/submissions/{sid3}/open', {}, tok=T)
r = call('POST', f"/api/p/{rv['pid']}/cells/{rv['bid']}/circuit/check", {'tests': True}, tok=T)
ok('teacher opens the submission: the student wiring is there and works', r['ok'] and r['tests_ok'], r.get('msg'))
ok('teacher sees the submission in the class grades', any(s['id'] == sid3 and s['score'] == 100 for s in call('GET', A3 + '/submissions', tok=T)))
call('POST', C3 + '/reset', {'wiring': True}, tok=A)
r = call('POST', C3 + '/check', {'tests': False}, tok=S2)
ok('staff reset wiring in a wiring task: back to its start, not to the finished drawing', len(r['missing']) == 7 and call('GET', A3 + '/live', tok=S2)['has_program'] is False, len(r['missing']))
r = call('POST', A3 + '/sandbox/reset', {'clear_program': True}, tok=S2)
ok('start over: sandbox as at the beginning', len(call('POST', C3 + '/check', {'tests': False}, tok=S2)['missing']) == 7)

bad = [n for n, g in res if not g]
print(f'\n{len(res) - len(bad)}/{len(res)} passed', ('; failed: ' + ', '.join(bad)) if bad else '')
sys.exit(1 if bad else 0)
