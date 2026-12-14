"""Drive API check (needs a running server; use a temporary one: VF_URL, VF_DEMO=1, never the live 8800 / 8900).

A teacher publishes the drive task drive_keypad; a student works the drive in the sandbox through the keypad API (keys, parameter
list, dialect switch), the parameters are kept in the cell definition, and the submission (program + drive parameters) scores full
marks. Cross-reference table as JSON and CSV.
    python tests/drive_api_check.py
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


def raw(method, url, body=None, tok='', timeout=120):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(B + url, method=method, data=data, headers={'Content-Type': 'application/json', **({'Authorization': 'Bearer ' + tok} if tok else {})})
    with urllib.request.urlopen(r, timeout=timeout) as f:
        return f.read(), f.headers


def call(method, url, body=None, tok='', timeout=120):
    return json.loads(raw(method, url, body, tok, timeout)[0] or b'null')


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
if 'dv_teacher' not in users:
    call('POST', '/api/admin/users', {'username': 'dv_teacher', 'name': 'Teacher V', 'role': 'teacher', 'password': 'teach123'}, tok=A)
T = login('dv_teacher', 'teach123')
cid = call('POST', '/api/teach/classes', {'name': f'drive {STAMP}'}, tok=T)['id']
call('POST', f'/api/teach/classes/{cid}/roster', {'csv': '学号,姓名,密码\ndv_s1,Student 1,stu123\ndv_s2,Student 2,stu123\n'}, tok=T)
S1, S2 = login('dv_s1', 'stu123'), login('dv_s2', 'stu123')

# ---------------- tables ----------------
dl = call('GET', '/api/drive/dialects', tok=S1)
ok('three dialects with parameter tables and fault codes', [d['id'] for d in dl['dialects']] == ['generic', 'siemens', 'mitsubishi']
   and len(dl['tables']['siemens']) > 30 and dl['codes']['siemens']['oc'] and dl['codes']['mitsubishi']['ov'], [d['label'] for d in dl['dialects']])
xr = call('GET', '/api/drive/xref', tok=S1)
ok('cross-reference rows: acceleration time in all three dialects', len(xr) >= 20 and any(r['generic'].startswith('F05') and 'P1120' in r['siemens'] and 'Pr.7' in r['mitsubishi'] for r in xr),
   xr[:2])
body, hd = raw('GET', '/api/drive/xref?format=csv', tok=S1)
txt = body.decode('utf-8')
ok('cross-reference CSV download (BOM, 4 columns)', txt.startswith('﻿') and 'csv' in hd.get('Content-Type', '') and txt.splitlines()[1].count(',') >= 3
   and 'attachment' in hd.get('Content-Disposition', ''), txt.splitlines()[:2])
ok('drive task list: staff yes, student no', len(call('GET', '/api/drive/tasks', tok=T)) == 6 and code('GET', '/api/drive/tasks', tok=S1) == 403)
ok('drive tasks in the teaching scene list', {'drive_keypad', 'drive_fault'} <= {s['id'] for s in call('GET', '/api/teach/scenes', tok=T)})

# ---------------- sandbox, keypad ----------------
aid = call('POST', '/api/teach/assignments', {'class_id': cid, 'scene': 'drive_keypad', 'title': f'keypad {STAMP}', 'due': '2030-01-01 18:00',
                                              'show_details': 1}, tok=T)['id']
sb = call('POST', f'/api/teach/assignments/{aid}/sandbox', tok=S1)
pid, bid = sb['pid'], sb['bid']
D = f'/api/p/{pid}/cells/{bid}/drive'
call('POST', f'/api/p/{pid}/sim', {'paused': False}, tok=S1)
g = call('GET', D, tok=S1)
ok('student opens the drive of the sandbox', g['comp'] == 'VF1' and g['dialect'] == 'generic' and g['keypad']['display'] and g['params'], (g['comp'], g['keypad']['display']))
ok('parameter list: id, name, value, range', any(p['id'] == 'F05' and p['value'] == 10.0 and p['hi'] >= 600 for p in g['params']),
   next((p for p in g['params'] if p['id'] == 'F05'), None))
ok('another student cannot open this sandbox', code('GET', D, tok=S2) == 403)
v = call('POST', D + '/key', {'key': 'mode'}, tok=S1)
ok('keypad key MODE: parameter list', v['keypad']['display'].startswith('F'), v['keypad']['display'])
call('POST', D + '/key', {'key': 'mode'}, tok=S1)
ok('a bad parameter value is refused with a reason', code('POST', D + '/param', {'id': 'F05', 'value': 99999}, tok=S1) == 400)
for pid_, val in (('F02', 30.0), ('F05', 3.0), ('F06', 3.0)):
    v = call('POST', D + '/param', {'id': pid_, 'value': val}, tok=S1)
ok('parameter list write (same rules as the keypad)', next(p for p in v['params'] if p['id'] == 'F06')['value'] == 3.0)
cs = call('GET', f'/api/p/{pid}/cells/{bid}', tok=S1)
vf = next(c for c in cs['cell']['components'] if c['id'] == 'VF1')
ok('drive parameters kept in the cell definition', vf['params']['pv'].get('F05') == 3.0 and vf['params']['dialect'] == 'generic', vf['params'].get('pv'))
v = call('POST', D + '/key', {'key': 'run'}, tok=S1)
time.sleep(2.5)
st = call('GET', D, tok=S1)
ok('keypad RUN starts the drive (panel command source)', st['stats']['run'] and st['stats']['hz'] > 1, st['stats'])
call('POST', D + '/param', {'id': 'F02', 'value': 35.0}, tok=S1)
time.sleep(2.0)
st2 = call('GET', D, tok=S1)
ok('a parameter written while running keeps the drive running (no cell reload)', st2['stats']['run'] and st2['stats']['hz'] > st['stats']['hz'],
   (st['stats']['hz'], st2['stats']['hz']))
call('POST', D + '/param', {'id': 'F02', 'value': 30.0}, tok=S1)
call('POST', D + '/key', {'key': 'stop'}, tok=S1)
sub = call('POST', f'/api/teach/assignments/{aid}/submit', {}, tok=S1)
ok('submission with the drive parameters scores full marks', sub.get('score') is not None and sub.get('score') == sub.get('max'),
   {k: sub.get(k) for k in ('score', 'max', 'status')})

# ---------------- dialect switch ----------------
sb2 = call('POST', f'/api/teach/assignments/{aid}/sandbox', tok=S2)
D2 = f"/api/p/{sb2['pid']}/cells/{sb2['bid']}/drive"
v = call('POST', D2 + '/dialect', {'dialect': 'siemens'}, tok=S2)
ok('switch to Siemens-style: P parameters', v['dialect'] == 'siemens' and any(p['id'] == 'P1120' for p in v['params']), v['keypad']['display'])
v = call('POST', D2 + '/dialect', {'dialect': 'mitsubishi'}, tok=S2)
ok('switch to Mitsubishi-style: Pr. parameters', v['dialect'] == 'mitsubishi' and any(p['id'] == 'Pr.79' for p in v['params']), v['keypad']['display'])
ok('unknown dialect refused', code('POST', D2 + '/dialect', {'dialect': 'nope'}, tok=S2) == 400)
v = call('POST', D2 + '/key', {'key': 'mode'}, tok=S2)
ok('Mitsubishi-style MODE key', v['keypad']['display'] != '', v['keypad']['display'])

n_ok = sum(1 for _, c in res if c)
print(f'\n{n_ok}/{len(res)} passed')
sys.exit(0 if n_ok == len(res) else 1)
