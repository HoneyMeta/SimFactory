"""Reset, run number and clock mode (5.3) against a running demo server:
    VF_URL=http://127.0.0.1:18850 VF_PLANT=foundry-housing python tests/reset_check.py

The plant must have start: now (the showcase). The check changes its speed and clock mode, resets it three times and puts the
speed and clock mode back at the end.
A  /status: run number, clock mode, offset from the real time
B  fast-forward 3 hours (the simulation is ahead), the overview and the status show it
C  "Back to now" (POST /restart): a new run, the clock is the current time again, the speed setting is kept
D  part serials of the new run carry the run number (start at run x 100000), so they never repeat the previous run
E  the first MES message of the new run is the sim_reset event (run, reason, previous sim time); MQTT _status carries the run
F  real-time clock: 1x, stays on the current time; kept over a reset; a speed switches back to the free clock
G  /ctl/reset {} stops in edit mode, {run: true} keeps running; both are new runs on the current time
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
from datetime import datetime

sys.stdout.reconfigure(encoding='utf-8')
B = os.environ.get('VF_URL')
if not B:
    sys.exit('set VF_URL to a test server (this check resets the plant)')
PID = os.environ.get('VF_PLANT', 'foundry-housing')
P = f'{B}/api/p/{PID}'
TOK = ''
res = []


def call(method, url, body=None):
    r = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                               headers={'Content-Type': 'application/json', **({'Authorization': 'Bearer ' + TOK} if TOK else {})})
    with urllib.request.urlopen(r, timeout=300) as f:
        return json.loads(f.read())


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name, '' if cond else str(detail)[:300], flush=True)


def prev_ok(got, before):
    """The sim time the old run ended at: read just before the reset, so at 60x it is up to a few minutes later."""
    try:
        d = (datetime.strptime(got, '%Y-%m-%d %H:%M:%S') - datetime.strptime(before, '%Y-%m-%d %H:%M:%S')).total_seconds()
    except (TypeError, ValueError):
        return False
    return 0 <= d <= 15 * 60


def serial_runs(limit=200):
    """Run numbers in the serials of the plant's recent parts (SH + yymmdd + sequence; sequence // 100000 is the run)."""
    return {int(p['id'][8:]) // 100000 for p in call('GET', P + f'/parts?limit={limit}') if p['id'].startswith('SH') and p['id'][8:].isdigit()}


def mes_since(seq):
    r = call('GET', P + f'/debug/messages?mes=1&since={seq}&limit=2000')
    return r.get('items') or [], r.get('seq', seq), r.get('ok')


TOK = call('POST', B + '/api/login', {'username': 'admin', 'password': 'honey123'})['token']
st0 = call('GET', P + '/status')
ok('A status', isinstance(st0.get('run'), int) and st0['run'] >= 1 and st0['clock'] in ('realtime', 'free') and st0.get('anchored') is True
   and isinstance(st0.get('offset_s'), (int, float)), st0)
keep = {'speed': st0['speed'], 'clock': st0['clock']}

# B: fast-forward 3 hours at the free clock
call('POST', P + '/sim', {'speed': 60})
call('POST', P + '/advance', {'hours': 3})
for _ in range(120):
    st = call('GET', P + '/status')
    if st['offset_s'] > 2.5 * 3600:
        break
    time.sleep(1)
ok('B ahead after a fast-forward', st['offset_s'] > 2.5 * 3600 and st['clock'] == 'free' and st['speed'] == 60, st)
ov = next(x for x in call('GET', B + '/api/overview')['plants'] if x['id'] == PID)
ok('B overview shows the offset', ov.get('offset_s', 0) > 2.5 * 3600 and ov.get('run') == st['run'], {k: ov.get(k) for k in ('offset_s', 'run', 'clock')})

# C + E: back to now
_, seq0, sniff_ok = mes_since(0)
time.sleep(1)
prev_time, run1 = st['sim_time'], st['run']
r = call('POST', P + '/restart', {'reason': 'back_to_now'})
ok('C restart returns the new run', r.get('run') == run1 + 1 and abs(r.get('offset_s') or 1e9) < 120, r)
st = call('GET', P + '/status')
ok('C clock back on the current time', abs(st['offset_s']) < 120, st)
ok('C speed setting kept', st['speed'] == 60 and st['clock'] == 'free', st)
runs = serial_runs()
ok('D serials carry the run number', runs == {run1 + 1}, runs)
if sniff_ok:
    msgs, ev, stat = [], None, None
    for _ in range(30):
        items, seq0, _o = mes_since(seq0)
        msgs += items
        mes = [m for m in msgs if '/_mes/' in m['topic'] and json.loads(m['payload']).get('run') == run1 + 1]   # the old run may still flush a few
        ev = mes[0] if mes else None
        stat = next((m for m in msgs if m['topic'] == f'vfactory/{PID}/_status' and json.loads(m['payload']).get('run') == run1 + 1), None)
        if ev and stat and len(mes) > 1:     # E checks the messages after sim_reset too: wait for one more
            break
        time.sleep(1)
    body = json.loads(ev['payload']) if ev else {}
    ok('E first MES message of the run is sim_reset', ev and ev['topic'].endswith('/_mes/event') and body.get('kind') == 'sim_reset'
       and body.get('run') == run1 + 1 and body.get('reason') == 'back_to_now' and prev_ok(body.get('prev_time'), prev_time),
       {k: body.get(k) for k in ('kind', 'run', 'reason', 'prev_time')} or ev)
    later = [json.loads(m['payload']) for m in mes[1:20]]
    ok('E MES messages carry run and ts', later and all(x.get('run') == run1 + 1 and x.get('ts') for x in later), later[:2])
    sp = json.loads(stat['payload']) if stat else {}
    ok('E _status carries run, clock and offset', sp.get('run') == run1 + 1 and sp.get('clock') == 'free' and 'offset_s' in sp and sp.get('version'), sp)
else:
    print('SKIP E (no MQTT on this server)')

# F: real-time clock
r = call('POST', P + '/sim', {'clock': 'realtime'})
ok('F real time is 1x', r['clock'] == 'realtime' and r['speed'] == 1, r)
r = call('POST', P + '/restart', {})
st = call('GET', P + '/status')
ok('F real time kept over a reset', st['clock'] == 'realtime' and st['speed'] == 1 and r['run'] == run1 + 2 and abs(st['offset_s']) < 60, st)
time.sleep(5)
st = call('GET', P + '/status')
ok('F stays on the current time', abs(st['offset_s']) < 3 and st['clock'] == 'realtime', st)
call('POST', P + '/sim', {'paused': True})
time.sleep(8)
call('POST', P + '/sim', {'paused': False})
time.sleep(3)
st = call('GET', P + '/status')
ok('F catches up after an 8 s pause', abs(st['offset_s']) < 3, st)
r = call('POST', P + '/sim', {'speed': 10})
ok('F a speed switches to the free clock', r['clock'] == 'free' and r['speed'] == 10, r)
try:
    call('POST', P + '/sim', {'clock': 'fast'})
    ok('F bad clock mode refused', False)
except urllib.error.HTTPError as e:
    ok('F bad clock mode refused', e.code == 400, e.code)

# G: run control reset
r = call('POST', P + '/ctl/reset', {})
ok('G reset stops in edit mode', r.get('mode') == 'edit' and r.get('paused') is True and r.get('run') == run1 + 3 and abs(r.get('offset_s') or 1e9) < 120, r)
r = call('POST', P + '/ctl/reset', {'run': True, 'reason': 'check'})
st = call('GET', P + '/status')
ok('G reset {run: true} keeps running', r.get('mode') == 'running' and st['paused'] is False and st['run'] == run1 + 4, r)
r = call('POST', P + '/ctl/reset')
ok('G reset without a body still works', r.get('run') == run1 + 5 and r.get('mode') == 'edit', r)
call('POST', P + '/ctl', {'action': 'play'})

# put the speed and clock mode back
call('POST', P + '/sim', {'clock': 'realtime'} if keep['clock'] == 'realtime' else {'speed': keep['speed']})
st = call('GET', P + '/status')
ok('settings restored', st['clock'] == keep['clock'] and (keep['clock'] == 'realtime' or st['speed'] == keep['speed']), st)

failed = [n for n, c in res if not c]
print(f'{len(res) - len(failed)}/{len(res)} passed' + (f'; FAILED: {failed}' if failed else ''))
sys.exit(1 if failed else 0)
