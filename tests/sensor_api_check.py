"""Sensor bench API check (7.0 S9; needs a running server; use a temporary one: VF_URL, VF_DEMO=1, never the live 8800 / 8900).

A teacher publishes the sensor tasks; students set the bench through the HTTP API (part number, sensing distance, mounting gap), the
settings are kept in the cell definition, the live state shows the lamps, and the submission (program + bench settings + wiring of
the PLC I/O diagram) is graded as the student left the cell: untouched benches score low, the fixed ones full marks.
    python tests/sensor_api_check.py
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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding='utf-8')
B = os.environ.get('VF_URL', 'http://127.0.0.1:8800')
STAMP = time.strftime('%m%d%H%M%S')
res = []


def call(method, url, body=None, tok='', timeout=180):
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
    print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:240], flush=True)


def login(u, pw='honey123'):
    return call('POST', '/api/login', {'username': u, 'password': pw})['token']


A = login('admin')
users = {u['username'] for u in call('GET', '/api/admin/users', tok=A)['users']}
if 'sn_teacher' not in users:
    call('POST', '/api/admin/users', {'username': 'sn_teacher', 'name': 'Teacher S', 'role': 'teacher', 'password': 'teach123'}, tok=A)
T = login('sn_teacher', 'teach123')
cid = call('POST', '/api/teach/classes', {'name': f'sensors {STAMP}'}, tok=T)['id']
call('POST', f'/api/teach/classes/{cid}/roster', {'csv': '学号,姓名,密码\nsn_s1,Student 1,stu123\nsn_s2,Student 2,stu123\n'}, tok=T)
S1, S2 = login('sn_s1', 'stu123'), login('sn_s2', 'stu123')

models = call('GET', '/api/sensors/models', tok=S1)
ok('part number list: 11 part numbers with label and kind', len(models) == 11 and all(m['label'] and m['kind'] for m in models), [m['id'] for m in models][:4])
ok('the four sensor scenes in the teaching scene list', {'s21_sensor_select', 's22_sensor_wiring', 's23_sensor_distance', 's24_sensor_commission'}
   <= {s['id'] for s in call('GET', '/api/teach/scenes', tok=T)})


def assign(scene):
    return call('POST', '/api/teach/assignments', {'class_id': cid, 'scene': scene, 'title': f'{scene} {STAMP}', 'due': '2030-01-01 18:00', 'show_details': 1},
                tok=T)['id']


def sandbox(aid, tok):
    sb = call('POST', f'/api/teach/assignments/{aid}/sandbox', tok=tok)
    call('POST', f"/api/p/{sb['pid']}/sim", {'paused': False}, tok=tok)
    return sb['pid'], sb['bid']


def submit(aid, tok):
    s = call('POST', f'/api/teach/assignments/{aid}/submit', {}, tok=tok, timeout=300)
    return s.get('score'), s.get('max')


# ---------------- s23: distances and gap ----------------
aid = assign('s23_sensor_distance')
pid, bid = sandbox(aid, S1)
U = f'/api/p/{pid}/cells/{bid}/sensors'
g = call('GET', U, tok=S1)
st = {s['comp']: s for s in g['stations']}
ok('student opens the bench: three stations with job, fields and the starting settings', list(st) == ['B1', 'B2', 'B3'] and st['B1']['fields'] == ['range']
   and st['B1']['set']['range'] == 0.3 and st['B3']['set']['gap'] == 0.005 and st['B1']['job'] and st['B1']['io'] == 'B1', {k: v['set'] for k, v in st.items()})
ok('live state: output lamp, stability lamp, PLC input, distance', all('led' in s['live'] and 'input' in s['live'] for s in g['stations'])
   and 'stable' in st['B1']['live'] and st['B3']['gap_max'] == 0.01)
ok('another student cannot open this bench', code('GET', U, tok=S2) == 403)
ok('a field the station does not offer is refused (400)', code('POST', U, {'comp': 'B1', 'model': 'PD-300'}, tok=S1) == 400)
ok('a sensing distance beyond the part number is refused (400)', code('POST', U, {'comp': 'B1', 'range': 2.0}, tok=S1) == 400)
ok('unknown station refused (400)', code('POST', U, {'comp': 'X9', 'range': 0.5}, tok=S1) == 400)
for comp, chg in (('B1', {'range': 0.5}), ('B2', {'range': 0.78}), ('B3', {'gap': 0.0013})):
    v = call('POST', U, {'comp': comp, **chg}, tok=S1)
st = {s['comp']: s for s in v['stations']}
ok('settings taken and returned', st['B1']['set']['range'] == 0.5 and st['B2']['set']['range'] == 0.78 and st['B3']['set']['gap'] == 0.0013,
   {k: x['set'] for k, x in st.items()})
ok('the changed part comes back with its definition (the web panel patches the editor model)', st['B3']['def']['type'] == 'inductive'
   and abs(st['B3']['def']['pos'][1] - (-1.42 + 0.0013 + 0.05)) < 1e-6, st['B3']['def'])
cell = call('GET', f'/api/p/{pid}/cells/{bid}', tok=S1)['cell']
b3 = next(c for c in cell['components'] if c['id'] == 'B3')
ok('settings kept in the cell definition', b3['params'].get('gap') == 0.0013 and abs(b3['pos'][1] + 1.3687) < 1e-6, (b3['params'], b3['pos']))
seen = set()
t0 = time.time()
while time.time() - t0 < 25 and len(seen) < 2:
    for s in call('GET', U, tok=S1)['stations']:
        if s['live']['led'] and s['live']['input']:
            seen.add(s['comp'])
    time.sleep(0.3)
ok('while the line runs, lamps and PLC inputs come on at the stations', len(seen) >= 2, seen)
sc1 = submit(aid, S1)
ok('submission with the fixed bench scores full marks', sc1[0] is not None and sc1[0] == sc1[1], sc1)
sandbox(aid, S2)
sc2 = submit(aid, S2)
ok('submission of the untouched bench scores low (20 of 100: only the "face not rubbed" rule)', sc2[0] == 20, sc2)

# ---------------- s22: wiring through the circuit API ----------------
from vfactory.circuit import iodiagram  # noqa: E402
from vfactory.circuit import netlist as N  # noqa: E402
from vfactory.control import scenes  # noqa: E402
aid = assign('s22_sensor_wiring')
pid, bid = sandbox(aid, S1)
sc = scenes.get_scene('s22_sensor_wiring')
nl, _link = iodiagram.build(sc['cell'], sc['io'], 'pnp')
wires = {w['id']: w for w in N.load(nl)['wires']}
strip = iodiagram.strip_ids(sc['cell'], 'pnp', ['S1', 'IND1', 'P1', '1M'])
g = call('GET', f'/api/p/{pid}/cells/{bid}/sensors', tok=S1)
ok('s22 bench: two stations, nothing to set (fields empty), PLC inputs dead before wiring', [s['comp'] for s in g['stations']] == ['IND1', 'S1']
   and all(s['fields'] == [] for s in g['stations']) and not any(s['live']['input'] for s in g['stations']), [(s['comp'], s['live']) for s in g['stations']])
sandbox(aid, S2)
sc0 = submit(aid, S2)
ok('s22 untouched (nothing wired) scores 0', sc0[0] == 0, sc0)
C = f'/api/p/{pid}/cells/{bid}/circuit'
errs = []
for i in strip:
    try:
        call('POST', C + '/wires', {'comp': 'EIO', 'from': wires[i]['from'], 'to': wires[i]['to'], 'no': wires[i].get('no')}, tok=S1)
    except urllib.error.HTTPError as e:
        errs.append((i, e.code))
ok('student wires the sensors, magnetic switches and 1M in the PLC I/O diagram', not errs and len(strip) == 11, errs)
time.sleep(1.0)
g = call('GET', f'/api/p/{pid}/cells/{bid}/sensors', tok=S1)
s1 = next(s for s in g['stations'] if s['comp'] == 'S1')
ok('retro sensor S1 at rest: beam clear, output off, PLC input 0 (dark-on)', not s1['live']['led'] and s1['live']['input'] is False, s1['live'])
sc3 = submit(aid, S1)
ok('s22 submission after wiring scores full marks (wiring travels with the program)', sc3[0] is not None and sc3[0] == sc3[1], sc3)

# ---------------- s24: troubleshooting ----------------
aid = assign('s24_sensor_commission')
pid, bid = sandbox(aid, S1)
U = f'/api/p/{pid}/cells/{bid}/sensors'
st = {s['comp']: s for s in call('GET', U, tok=S1)['stations']}
ok('s24 starting faults visible: IND1 is NPN, S1 light-on, S2 at 1000 mm', st['IND1']['set']['out'] == 'npn' and st['S1']['set']['mode'] == 'L'
   and st['S2']['set']['range'] == 1.0, {k: v['set'] for k, v in st.items()})
ok('s24: S2 sees the rail (lamp and PLC input on with no part)', st['S2']['live']['led'] and st['S2']['live']['input'], st['S2']['live'])
for comp, chg in (('S0', {'range': 0.6}), ('IND1', {'out': 'pnp'}), ('S1', {'mode': 'D'}), ('S2', {'range': 0.5})):
    call('POST', U, {'comp': comp, **chg}, tok=S1)
st = {s['comp']: s for s in call('GET', U, tok=S1)['stations']}
ok('s24 after the fixes: every PLC input follows its sensor lamp at once (all PNP now)', all(s['live']['input'] == s['live']['led'] for s in st.values()),
   {k: s['live'] for k, s in st.items()})
t0, off = time.time(), None
while time.time() - t0 < 5 and off is None:
    s2 = next(s for s in call('GET', U, tok=S1)['stations'] if s['comp'] == 'S2')['live']
    off = s2 if not s2['led'] and s2['input'] is False else None
    time.sleep(0.2)
ok('s24 after the fixes: S2 no longer sees the rail (off with no part in front)', off is not None, off)
sc4 = submit(aid, S1)
ok('s24 submission after the fixes scores full marks', sc4[0] is not None and sc4[0] == sc4[1], sc4)

n_ok = sum(1 for _, c in res if c)
print(f'\n{n_ok}/{len(res)} passed')
sys.exit(0 if n_ok == len(res) else 1)
