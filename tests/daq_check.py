"""7.2: the virtual data acquisition gateway (vfactory/daq), its tasks and the built-in course "Industrial Data Acquisition". Offline.

    python tests/daq_check.py
"""
import copy
import json
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('VF_NO_PLUGINS', '1')
TMP = os.environ['VF_HOME'] = tempfile.mkdtemp(prefix='daq_check_')      # own data folder
sys.stdout.reconfigure(encoding='utf-8')

from vfactory import courses, i18n  # noqa: E402
from vfactory.control import catalog  # noqa: E402
from vfactory.control.sim import CellSim  # noqa: E402
from vfactory.courses import verify  # noqa: E402
from vfactory.courses import coursepkg  # noqa: E402
from vfactory.daq import api, codec as C, engine as E, field as F, own as O, sessions as N, tasks as T, upload as U  # noqa: E402
from vfactory.teach import package, scenes, tasks as teach_tasks  # noqa: E402

bad = []
n = 0


def ok(name, cond, info=''):
    global n
    n += 1
    if not cond:
        bad.append(name)
    print(('PASS ' if cond else 'FAIL ') + name, '' if cond else str(info)[:400], flush=True)


# ---------------------------------------------------------------- bytes
ok('CRC-16 of a known frame', C.rtu_adu(1, bytes.fromhex('030000000A')).hex() == '01030000000ac5cd', C.rtu_adu(1, bytes.fromhex('030000000A')).hex())
abcd = struct.pack('>f', 123.456)
ok('byte orders: ABCD CDAB BADC DCBA', [C.reorder(abcd, o).hex() for o in C.ORDERS] == [bytes(abcd[i] for i in x).hex() for x in ((0, 1, 2, 3), (2, 3, 0, 1), (1, 0, 3, 2), (3, 2, 1, 0))])
ok('every type and order: there and back', all(abs(C.decode(C.encode(v, t, o), t, o) - v) < 1e-4 for t, v in (('int16', -181), ('uint16', 60000), ('int32', -70000), ('uint32', 3_000_000_000), ('float32', 12.5), ('float64', 1e10 / 3)) for o in C.ORDERS))
ok('a value that is not a number is not shown as one', C.decode(b'\x7f\xc0\x00\x00', 'float32') is None)

# ---------------------------------------------------------------- the devices answer like real ones
t5 = T.load('m05_rs485')
f5 = F.Field(t5['devices'])
cl = f5.devs['D1']
ok('no such address: exception 2; no such function: exception 1; too many registers: exception 3', cl.read(4, 0, 1) == ('exc', 2) and cl.read(3, 1, 1) == ('exc', 1) and cl.read(4, 1, 126) == ('exc', 3))
cl.power = False
ok('a device without power does not answer', cl.read(4, 1, 1) is None)

def readable(tid):
    """Every entry of a device type's register map, address space or message has a value behind it."""
    net = {'proto': 'opcua', 'ip': 'a', 'port': 4840} if F.device_type(tid)['regs'][0]['area'] == 'UA' else {'proto': 'mqtt', 'ip': 'a', 'port': 1883, 'topic': 't'} if F.device_type(tid).get('payload') else {'ip': 'a'}
    d_ = F.Device({'id': 'D', 'type': tid, 'label': 'x', 'net': net})
    d_.model.step(.1)
    try:
        for r_ in d_.typ['regs']:
            d_._word_bits(r_) if r_.get('bits') else r_['text'] if 'text' in r_ else d_.true(r_['key'])
            if d_.proto == 'opcua':
                assert d_.node(r_['node'])[0] == 'ok'
        if d_.proto == 'mqtt':
            assert all(N.dig(json.loads(d_.message(1)), r_['path'])[0] == 'ok' for r_ in d_.typ['regs'])
        return ''
    except Exception as e:                               # noqa: BLE001
        return f'{tid}: {e!r}'


ok('every entry of every manual has a value behind it', len(F.device_types()) == 13 and not any(readable(t_) for t_ in F.device_types()), [readable(t_) for t_ in F.device_types()])

# ---------------------------------------------------------------- tasks: nothing set up 0, as the manual says 100, in both languages
for lang in ('zh-CN', 'en'):
    with i18n.use(lang):
        for sid in T.scene_ids():
            s = T.get_scene(sid)
            a, b = T.score(s, None), T.score(s, T.full_work(s))
            ok(f'{lang} {sid}: nothing 0, reference 100', a['score'] == 0 and b['score'] == b['max'] == 100, (a['score'], b['score'], [p for p in b['points'] if p['why']]))
            if lang == 'en':
                txt = str([s['task_md'], s['hints'], s['desc'], a, [api.manual(d) for d in s['daq_task']['devices']]])
                ok(f'en {sid}: no Chinese in the task, the manuals and the result', not any('一' <= ch <= '龥' for ch in txt), [ch for ch in txt if '一' <= ch <= '龥'][:20])
s3 = T.get_scene('daq_m03_meter')
ok('a repeated run gives the same result', T.score(s3, T.full_work(s3)) == T.score(s3, T.full_work(s3)))

# ---------------------------------------------------------------- every wrong setting costs the point and gives a reason of its own
with i18n.use('en'):
    s3 = T.get_scene('daq_m03_meter')
    ref = T.full_work(s3)

    def var(kind, i, scene=s3, base=ref, **kw):
        x = copy.deepcopy(base)
        x['daq'][kind][i].update(kw)
        return T.score(scene, x)
    for kw, word in (({'addr': 7}, 'next to'), ({'area': 'HR'}, 'function code'), ({'dtype': 'int32'}, 'data type'), ({'dtype': 'uint16'}, 'how many bits'), ({'order': 'ABCD'}, 'byte order'),
                     ({'scale': 1}, 'scale'), ({'conn': 'C9'}, 'connection'), ({'addr': 90}, 'no such address'), ({'name': 'x'}, 'not in the point list')):
        r = var('points', 1, **kw)
        ok(f'wrong {kw}: 4 of 5 points, reason names it', r['stats']['value'] == 4 and r['score'] < 100 and word in r['points'][1]['why'].lower(), (r['stats'], r['points'][1]))
    r = var('points', 1, period_ms=5000)
    ok('read too rarely: the value counts, the interval does not', r['stats']['value'] == 5 and not r['points'][1]['period_ok'] and 'slow' in r['points'][1]['why'].lower(), r['points'][1])
    for kw, word in (({'host': '192.168.10.99'}, '192.168.10.99'), ({'port': 503}, 'port 503'), ({'unit': 4}, 'no answer')):
        r = var('conns', 0, **kw)
        ok(f'wrong {kw}: no points, 0 devices, reason names it', r['stats']['value'] == 0 and r['stats']['conn'] == 0 and word in r['points'][0]['why'].lower(), r['points'][0])
    s5 = T.get_scene('daq_m05_rs485')
    r5 = T.full_work(s5)
    r = var('conns', 1, s5, r5, parity='N')
    ok('two settings on one serial port: that connection says so, the others go on', 'COM1' in ''.join(p['why'] for p in r['points']) and r['stats']['conn'] == 2, r['stats'])
    r = var('conns', 1, s5, r5, unit=9)
    ok('a wrong station costs timeouts, the other two still get through', r['stats']['conn'] == 2, r['stats'])
    x = copy.deepcopy(ref)
    x['daq']['points'].append(dict(x['daq']['points'][0], id='P9'))
    r = T.score(s3, x)
    ok('a name twice costs the last item', not next(d for d in r['details'] if d['key'] == 'clean')['ok'] and r['score'] == 90, r['score'])

# ---------------------------------------------------------------- OPC UA and MQTT: login, names, messages
def wrong(sid, kind, i, **kw):
    s_ = T.get_scene(sid)
    x_ = T.full_work(s_)
    x_['daq'][kind][i].update(kw)
    return T.score(s_, x_)


with i18n.use('en'):
    for kw, word in (({'node': 'ns=2;s=Filler.Setpoints.SpeedSet'}, 'another variable'), ({'node': 'ns=2;s=Filler.Status.Speedact'}, 'no such node'), ({'node': ''}, 'no node id'),
                     ({'node': 'ns=2;s=Filler.Production.RecipeName'}, 'is text'), ({'scale': 10}, 'scale'), ({'conn': ''}, 'connection')):
        r = wrong('daq_m07_opcua', 'points', 1, **kw)
        ok(f'OPC UA, wrong {kw}: 5 of 6 points, reason names it', r['stats']['value'] == 5 and word in r['points'][1]['why'].lower(), (r['stats'], r['points'][1]))
    for kw, word in (({'user': '', 'password': ''}, 'anonymous'), ({'password': 'x'}, 'password'), ({'port': 502}, 'port 502'), ({'host': '192.168.30.41', 'port': 502}, 'protocol')):
        r = wrong('daq_m09_moulding', 'conns', 0, **kw)
        ok(f'OPC UA login, wrong {kw}: 5 of 10 points, 2 devices, reason names it', r['stats'] == {'conn': 2, 'value': 5, 'total': 10} and word in r['points'][0]['why'].lower(), (r['stats'], r['points'][0]))
    for kw, word in (({'topic': 'plant1/Pump2/vibration'}, 'spelling'), ({'topic': ''}, 'no topic'), ({'topic': 'plant1/pump1/vibration'}, 'another device'), ({'topic': 'plant1/+/vibration'}, 'wildcard'),
                     ({'path': 'd.vib.peak'}, 'another field'), ({'path': 'rms'}, 'no field'), ({'path': 'd.vib'}, 'a number'), ({'scale': .1}, 'scale')):
        r = wrong('daq_m08_mqtt', 'points', 3, **kw)
        ok(f'MQTT, wrong {kw}: 4 of 5 points, reason names it', r['stats']['value'] == 4 and word in r['points'][3]['why'].lower(), (r['stats'], r['points'][3]))
    r = wrong('daq_m08_mqtt', 'conns', 0, password='x')
    ok('MQTT, wrong password: nothing arrives, reason names it', r['stats']['value'] == r['stats']['conn'] == 0 and 'password' in r['points'][0]['why'], r['points'][0])
    r = wrong('daq_m08_mqtt', 'points', 3, topic='plant1/+/vibration', name='x')
    r2 = wrong('daq_m09_moulding', 'points', 5, path='$.values[0].v')
    ok('other ways to write the same field and a wildcard with one match count', r2['score'] == 100, r2['points'][5])
ok('topics: + one level, # the rest', [N.matches(f, 'plant1/pump1/vibration') for f in ('plant1/+/vibration', 'plant1/#', '#', 'plant1/+', '+/vibration', 'plant1/pump1/vibration/x', 'Plant1/pump1/vibration')] == [True] * 3 + [False] * 4)


def gate(sid, secs, edit=lambda w_: None):
    w_ = T.full_work(T.get_scene(sid))['daq']
    edit(w_)
    g_ = E.Gateway(F.Field(T.load(sid[4:])['devices']), w_)
    for _ in range(int(secs / .05)):
        g_.field.step(.05)
        g_.step(.05)
    return g_


g = gate('daq_m07_opcua', 12)
ops = [f.get('op') for f in g.frames]
ok('OPC UA subscription: session, subscription, then only changes', ops[:4] == ['CreateSession', 'ActivateSession', 'CreateSubscription', 'CreateSubscription'] or ops[:3] == ['CreateSession', 'ActivateSession', 'CreateSubscription'], ops[:6])
pub_ = [f for f in g.frames if f.get('op') == 'Publish']
ok('a value that did not change is not sent again', pub_ and sum('Status.State' in f['body'] for f in pub_) == 1 and sum('SpeedAct' in f['body'] for f in pub_) > 8, [f['body'] for f in pub_][:3])
g = gate('daq_m07_opcua', 5, lambda w_: w_['conns'][0].update(mode='poll'))
rd = [f for f in g.frames if f.get('op') == 'Read']
ok('OPC UA polling: every period a request and an answer', len(rd) >= 8 and all(p.q == 'good' for p in g.points.values()) and not any(f.get('op') == 'Publish' for f in g.frames), len(rd))
g = gate('daq_m07_opcua', 2, lambda w_: w_.update(points=[]))
ok('OPC UA without points: online, so that its variables can be browsed', g.conns['C1'].state == 'online' and len(g.frames) == 2, (g.conns['C1'].state, len(g.frames)))
g = gate('daq_m08_mqtt', 5, lambda w_: w_.update(points=[]))
seen = g.view()['conns']['C1']['seen']
ok('integers in a message have no decimals', '.0' not in g.view()['conns']['C1']['seen']['plant1/pump1/vibration'], g.view()['conns']['C1']['seen'])
ok('MQTT without points: online, the topics on the server are listed', g.conns['C1'].state == 'online' and sorted(seen) == ['plant1/pump1/vibration', 'plant1/pump2/vibration'] and json.loads(seen['plant1/pump1/vibration'])['d']['temp'] > 300, seen)
g = gate('daq_m09_moulding', 3)
p6 = next(p for p in g.points.values() if p.d['name'] == 'water_flow')
n0 = p6.n
w = copy.deepcopy(g.work)
w['points'].append(dict(w['points'][5], id='P99', name='again', topic='plant1/#'))
g.load(w)
g.step(.05)
ok('a new subscription gets the message the server kept right away', g.points['P99'].n == 1 and p6.n == n0, (g.points['P99'].n, p6.n, n0))
ok('it is as old as it is', g.view()['points']['P99']['age'] > 1, g.view()['points']['P99'])
c = E.clean({'conns': [{'proto': 'mqtt'}, {'proto': 'opcua', 'mode': 'x', 'user': 'u' * 99}, {'proto': 'ftp'}], 'points': [{'node': 'n' * 999, 'topic': 5}]})
ok('settings of the new protocols are checked', (c['conns'][0]['port'], c['conns'][0]['client'], c['conns'][1]['port'], c['conns'][1]['mode'], len(c['conns'][1]['user']), c['conns'][2]['proto']) == (1883, 'gateway-01', 4840, 'sub', 40, 'modbus_tcp')
   and len(c['points'][0]['node']) == 160 and c['points'][0]['topic'] == '5', c)

# ---------------------------------------------------------------- 7.2.2: registers nobody has described
def run(gw, s=2.0):
    for _ in range(int(s / .05)):
        gw.field.step(.05)
        gw.step(.05)
    return gw.view()['look']


g = gate('daq_m10_unknown', 2, lambda w_: w_.update(points=[]))
g.watch({'conn': 'C1', 'area': 'HR', 'addr': 0, 'qty': 24})
k = run(g)
regs = struct.unpack('>24H', bytes.fromhex(k['data']))
ok('a range of registers is read without a point', not k['err'] and regs[0] == 263 and regs[4] == 600 and 480 < regs[7] < 620, k)
dev = g.field.devs['D1'].model
dev.operate('sp_up')
k2 = struct.unpack('>24H', bytes.fromhex(run(g, 1.5)['data']))
ok('an operation at the device shows in the register that belongs to it', k2[4] == 610 and k2[0] == 263, (regs, k2))
n0 = sum(f['dir'] == 'tx' for f in g.frames)
run(g, 5)
ok('one request a second', 4 <= sum(f['dir'] == 'tx' for f in g.frames) - n0 <= 6, sum(f['dir'] == 'tx' for f in g.frames) - n0)
g.watch({'conn': 'C1', 'area': 'HR', 'addr': 10, 'qty': 24})
k = run(g)
ok('a range the device does not have: the reason, the connection stays online', k['data'] is None and k['err'] and g.conns['C1'].state == 'online' and not g.conns['C1'].err, (k, g.conns['C1'].state))
g.watch({'conn': 'C1', 'area': 'XX', 'addr': -4, 'qty': 9999})
ok('a range from outside is checked', (g.look['area'], g.look['addr'], g.look['qty']) == ('HR', 0, 125), g.look)
g.watch(None)
n0 = len(g.frames)
run(g, 3)
ok('stop: nothing is read any more', g.look is None and len(g.frames) == n0)
g.watch({'conn': 'C1', 'area': 'HR', 'addr': 0, 'qty': 4})
g.load({'conns': [], 'points': []})
ok('the range goes with its connection', g.look is None and g.view()['look'] is None)
g.watch({'conn': 'C9', 'area': 'HR'})
ok('a connection that is not there: nothing to look at', g.look is None)
g = gate('daq_m11_mixer', 2, lambda w_: w_.update(points=[]))
g.watch({'conn': 'C1', 'area': 'IR', 'addr': 100, 'qty': 24})
raw = bytes.fromhex(run(g)['data'])
ok('32-bit values: low word first', abs(C.decode(raw[4:8], 'float32', 'CDAB') - 412) < 3 and abs(C.decode(raw[12:16], 'uint32', 'CDAB') - 1832645) < 20, raw.hex())
g.field.devs['D1'].model.operate('valve_open')
now = bytes.fromhex(run(g, 1.5)['data'])
ok('the valve is bit 5 of the status word', struct.unpack('>H', raw[:2])[0] ^ struct.unpack('>H', now[:2])[0] == 1 << 5, (raw[:2].hex(), now[:2].hex()))
g = gate('daq_m01_compressor', 2, lambda w_: w_.update(points=[]))
g.watch({'conn': 'C1', 'area': 'DI', 'addr': 0, 'qty': 8})
ok('signals: one byte for each', run(g)['data'] == '01' * 2 + '00' * 6, g.view()['look'])
m10, m11, m12 = (api.manual(T.load(j_)['devices'][0]) for j_ in ('m10_unknown', 'm11_mixer', 'm12_old_manual'))
ok('the window does not give away the register map: only what is printed', m10.get('regs') == [] and m10['ranges'][0]['to'] == 23 and m11['ranges'][0]['fc'] == 4 and [r['addr'] for r in m12['regs']] == ['0', '1', '2', '4', '6'] and 'V1.2' in m12['book'], (m10, m12))


for sid, i, ch, why in (('daq_m10_unknown', 1, {'addr': 4}, 'follows'), ('daq_m10_unknown', 5, {'addr': 12, 'scale': 1}, 'follows'), ('daq_m11_mixer', 0, {'order': 'ABCD'}, 'byte order'), ('daq_m11_mixer', 5, {'bit': 3}, 'which bit'),
                        ('daq_m11_mixer', 2, {'addr': 109}, 'follows'), ('daq_m12_old_manual', 1, {'addr': 0}, 'follows'), ('daq_m12_old_manual', 4, {'order': 'ABCD'}, 'byte order')):
    with i18n.use('en'):
        r = wrong(sid, 'points', i, **ch)
    ok(f'{sid} point {i + 1} {ch}: only this point is lost, with a hint', r['stats']['value'] == len(r['points']) - 1 and why in r['points'][i]['why'], (r['stats'], r['points'][i]))

# ---------------------------------------------------------------- 7.2.3: troubleshooting
def begin(tid, site=None, edit=lambda w_: None, secs=0.0):
    """A gateway as the student finds it, with work done on site and changes."""
    t_ = T.load(tid)
    w_ = T.start_work(t_)
    if site:
        w_['site'] = site
    edit(w_)
    g_ = E.Gateway(F.Field(t_['devices'], task=t_), w_)
    for _ in range(int(secs / .05)):
        g_.field.step(.05)
        g_.step(.05)
    return g_


def partly(tid, site=None, edit=lambda w_: None):
    s_ = T.get_scene('daq_' + tid)
    w_ = T.start_work(s_['daq_task'])
    w_['site'] = site or {}
    edit(w_)
    return T.score(s_, {'daq': w_})


for tid in ('m13_bus_faults', 'm14_wrong_values', 'm15_wireless_faults'):
    t_ = T.load(tid)
    r = partly(tid)
    ok(f'{tid}: at the start exactly the listed points do not work, 0 points', r['score'] == 0 and [p['name'] for p in r['points'] if not (p['ok'] and p['period_ok'])] == t_['broken'], (r['score'], r['points']))
    pub_ = json.dumps(api.manual(t_['devices'][0], t_.get('found')), ensure_ascii=False) + json.dumps(T.get_scene('daq_' + tid)['task_md'], ensure_ascii=False)
    ok(f'{tid}: every device offers the same work on site', len({json.dumps([i_['key'] for i_ in api.site_items(d_, t_['found'])]) for d_ in t_['devices'] if T.proto_of(d_) == T.proto_of(t_['devices'][0])}) == 1)
ok('other tasks have no work on site', all(api.manual(d_, T.load(x_).get('found'))['site'] == [] for x_ in ('m05_rs485', 'm12_old_manual') for d_ in T.load(x_)['devices']))
drop = lambda w_: (w_['conns'].pop(4), w_['points'].pop(8))  # noqa: E731  the flow meter that is gone
g = begin('m13_bus_faults', secs=8)
ok('two instruments with one number: garbled; nobody with the other number: no answer; scan shows it', g.conns['C2'].err['code'] == 'crc' and g.conns['C3'].err['code'] == 'timeout' and g.scan('C1') == [{'unit': 2, 'state': 'mixed'}, {'unit': 4, 'state': 'ok'}], (g.conns['C2'].err, g.scan('C1')))
ok('an instrument without power shows nothing', g.field.panel(g.field.devs['D1']) == [] and g.field.panel(g.field.devs['D2']) != [])
g.load({**g.work, 'site': {'D3': {'unit': 3}, 'D1': {'power': 1}}})
for _ in range(200):
    g.field.step(.05)
    g.step(.05)
ok('station number set and power on: all four answer', g.scan('C1') == [{'unit': u_, 'state': 'ok'} for u_ in (1, 2, 3, 4)] and all(g.conns[c_].state == 'online' for c_ in ('C1', 'C2', 'C3', 'C4')), {k_: c_.state for k_, c_ in g.conns.items()})
r = partly('m13_bus_faults', {'D3': {'unit': 3}, 'D1': {'power': 1}})
ok('the connection to the instrument that is gone still slows the bus down', r['score'] < 40 and any(p['ok'] and not p['period_ok'] for p in r['points']), (r['score'], r['points']))
r = partly('m13_bus_faults', None, drop)
ok('only that connection deleted: the meter is fine again, the others are not', [p['ok'] and p['period_ok'] for p in r['points']] == [False] * 6 + [True] * 2 and r['score'] == 20, (r['score'], r['points']))
r = partly('m13_bus_faults', {'D3': {'unit': 3}, 'D1': {'power': 1}}, drop)
ok('all of it: 100', r['score'] == 100, r['details'])
r = partly('m13_bus_faults', {'D3': {'unit': 7}, 'D1': {'power': 1}}, lambda w_: (drop(w_), w_['conns'][2].update(unit=7)))
ok('another free station number, the same in the gateway: also right', r['score'] == 100, r['details'])
g = begin('m14_wrong_values', secs=30)
f_ = g.field.devs['D2']
v = {p.d['name']: p.value for p in g.points.values()}
ok('the hanging module answers with old values, the display goes on', v['rw_flow'] == 31.4 or abs(v['rw_flow'] - 31.4) < 1e-4 and abs(f_.true('q') - 31.4) > 1, (v['rw_flow'], f_.true('q')))
ok('16 of 32 bits: the running hours start again at 0', abs(v['ac3_hours'] - 337.7) < .2, v['ac3_hours'])
ok('nobody complains: everything online and good', all(c_.state == 'online' and not c_.err for c_ in g.conns.values()) and all(p.q == 'good' for p in g.points.values()))
fix14 = lambda w_: [w_['points'][i_].update(x_) for i_, x_ in ((0, {'dtype': 'int16'}), (4, {'scale': 20}), (5, {'period_ms': 1000}), (9, {'addr': 10, 'dtype': 'uint32'}))]  # noqa: E731
r = partly('m14_wrong_values', None, fix14)
ok('settings right, module still hanging: 4 of 6', r['details'][0]['value'] == 4 and r['details'][1]['value'] == 1, r['details'])
for how in ({'module': 1}, {'power': 1}):
    r = partly('m14_wrong_values', {'D2': how}, fix14)
    ok(f'and the module restarted ({how}): 100', r['score'] == 100, r['details'])
r = partly('m14_wrong_values', {'D2': {'module': 1}}, lambda w_: (fix14(w_), w_['points'][7].update(scale=1)))
ok('a point that worked before is broken now: that costs the second rule', r['score'] == 80 and 'ac3_pressure' in r['details'][1]['desc'], r['details'])
g = begin('m15_wireless_faults', secs=20)
ok('two clients with one ID: the server cuts this one off again and again and says why', g.conns['C1'].kicks >= 2 and any(f['op'] == 'DISCONNECT' for f in g.frames if f.get('op')), g.conns['C1'].kicks)
own = lambda w_: w_['conns'][0].update(client='gateway-02')  # noqa: E731
g = begin('m15_wireless_faults', None, own, 20)
p2, p5 = (next(p for p in g.points.values() if p.d['name'] == n_) for n_ in ('fan2_temp', 'tower_total'))
ok('its own ID: stays online', g.conns['C1'].kicks == 0 and g.conns['C1'].state == 'online')
ok('messages left on the server: a value, but out of date', p2.quality(g.t) == p5.quality(g.t) == 'stale' and p5.value == 48213.6 and g.t - p5.ts > 172800 and g.t - p2.ts > 50000, (p2.quality(g.t), p5.value))
r = partly('m15_wireless_faults', None, own)
ok('fan 1 works, old messages do not count', [p['name'] for p in r['points'] if p['ok']] == ['fan1_temp', 'fan1_vib'], r['points'])
g = begin('m15_wireless_faults', {'D2': {'battery': 1}}, own, 3)
n0 = sum(m_['topic'].endswith('fan2/vibration') for m_ in g.field.mq)
ok('new battery: the sensor sends again, one message at a time', 1 <= n0 <= 2 and g.field.devs['D2'].model.v['bat'] > 99, (n0, g.field.devs['D2'].model.v['bat']))
c = E.clean({'site': {'D1': {'power': 5, 'unit': 'x', 'evil': 1}, 'D2': 7, 'D3': {'unit': 999}}})
ok('work on site from outside is checked', c['site'] == {'D1': {'power': 1, 'unit': 1}, 'D3': {'unit': 247}} and 'site' not in E.clean({'conns': []}), c.get('site'))
g = E.Gateway(F.Field(T.load('m01_compressor')['devices']), {'site': {'D1': {'power': 0}}})
ok('in other tasks work on site does nothing', g.field.devs['D1'].power)

# ---------------------------------------------------------------- the gateway
g = E.Gateway(F.Field(t5['devices']), T.full_work(T.get_scene('daq_m05_rs485'))['daq'])
for _ in range(400):
    g.field.step(.05)
    g.step(.05)
v = g.view()
ok('serial line: all online, 30-60 ms per request, bus load shown', all(c['state'] == 'online' and 25 < c['ms'] < 80 and c['load'] > 3 for c in v['conns'].values()), v['conns'])
ok('devices on a serial line count as online', all(g.lookup(lambda s, d=d: T.conn_fits(s, d)) for d in g.field.devs.values()))
tx = [f for f in v['frames'] if f['dir'] == 'tx']
ok('neighbouring registers are read with one request', any(f['qty'] >= 2 for f in tx), tx[-3:])
ok('frames only after the number asked for', len(g.view(v['seq'])['frames']) == 0 and len(g.view(v['seq'] - 2)['frames']) == 2)
p1 = next(iter(g.points.values()))
keep = p1.n
w = copy.deepcopy(g.work)
w['points'][0]['name'] = 'renamed'
g.load(w)
ok('a changed configuration is taken over without a restart', g.points[p1.d['id']] is p1 and p1.n == keep and p1.d['name'] == 'renamed')
c = E.clean({'conns': [{'id': 'a', 'port': 99999, 'x': 1}, {'id': 'a'}, 5], 'points': [{'area': 'CO', 'dtype': 'float32', 'addr': -5, 'scale': 'nan', 'period_ms': 1}]})
ok('settings from outside are checked', [x['id'] for x in c['conns']] == ['a', 'a_'] and c['conns'][0]['port'] == 65535 and 'x' not in c['conns'][0] and c['points'][0]['dtype'] == 'bool'
   and c['points'][0]['addr'] == 0 and c['points'][0]['scale'] == 1.0 and c['points'][0]['period_ms'] == 100, c)

# ---------------------------------------------------------------- part of the cell simulation, of lessons and of assignment packages
ok('catalogue: gateway and instrument, no PLC points', all(t in catalog.COMP_TYPES for t in ('daq_gateway', 'field_device')) and not catalog.auto_io({'components': [{'id': 'GW1', 'type': 'daq_gateway'}]}, keep=[]))
s = scenes.load_scene('daq_m06_station')
t = teach_tasks.CellTask(s)
pub = t.public()
ok('the lesson: data acquisition, no PLC', pub['bench'] == 'daq' and pub['plc'] is None and pub['wiring'] is False, {k: pub[k] for k in ('bench', 'plc', 'wiring')})
cfg, prog = scenes.review_cfg(t, 'r', T.full_work(s))
cell = cfg['blocks'][0]['params']['cell']
sim = CellSim(copy.deepcopy(cell))
for _ in range(1500):
    sim.step(0.01)
st = sim.stats()['daq']['GW1']
ok('a handed-in configuration opened for review runs in the cell', prog is None and st['online'] == 5 and st['good'] == st['points'] == 12, st)
ok('devices show whether they run', sim.comps['D1'].view()['run'] == 1 and sim.comps['GW1'].view() == {'n': 5, 'on': 5, 'err': 0}, sim.comps['GW1'].view())
fn, args = t.score_call(T.work(cell))
ok('graded through the lesson: 100', fn(*args)['score'] == 100)
raw = package.build({'student': {'username': 'x', 'name': 'x'}, 'kind': 'cell'}, {'CELL1': T.work(cell)}, None, {}, {})
pkg = package.parse(raw) if hasattr(package, 'parse') else package.read(raw)
ok('through an assignment package and back', package.artifact(pkg, t) == T.work(cell))

# ---------------------------------------------------------------- upload to a platform
u_ = U.clean({'host': ' 10.20.0.15 ', 'port': '99999', 'qos': '1', 'ts': 'h', 'cache': 1e9, 'every_s': 0, 'junk': 1})
ok('upload settings from outside are put in order', u_ == {'host': '10.20.0.15', 'port': 65535, 'client': '', 'user': '', 'password': '', 'topic': '', 'every_s': 1, 'qos': 1, 'ts': 'none', 'cache': 10000}, u_)
ok('no settings: nothing in the configuration', U.clean({}) is None and U.clean(None) is None and 'up' not in E.clean({'up': {}}))
for tid in ('m01_compressor', 'm16_platform', 'm17_outage', 'm18_final'):
    t_ = T.load(tid)
    ok(f'{tid}: the rules add up to 100', sum(r_['weight'] for r_ in T.rules(t_)) == 100, T.rules(t_))


def upload(tid, script=(), secs=60, step=None, **ch):
    """The right configuration with changes in the upload; script: [(t, line on or off)]."""
    t_ = T.load(tid)
    w_ = T.full_work(T.get_scene('daq_' + tid))['daq']
    w_['up'].update(ch)
    g_ = E.Gateway(F.Field(t_['devices'], task=t_), w_)
    for i_ in range(int(secs / .05)):
        for at_, on_ in script:
            if abs(i_ * .05 - at_) < 1e-6:
                g_.field.wan = on_
        g_.field.step(.05)
        g_.step(.05)
        if step:
            step(g_)
    return g_


g = upload('m16_platform', secs=31)
pl_ = g.field.plat
ok('one message every 5 s with all points under their names', pl_.n == 7 and set(pl_.rows[-1]['v']) == {'ac1_pressure', 'ac1_temp', 'ac1_run', 'acs_kw', 'acs_kwh'}, (pl_.n, pl_.rows[-1]))
ok('filed under the time it was sampled', all(abs(r_['t'] - r_['at']) < .06 for r_ in pl_.rows))
ok('and the state for the page', g.view()['up'] == {'state': 'online', 'err': '', 'sent': 7, 'kept': 0, 'dropped': 0}, g.view()['up'])
g = upload('m16_platform', secs=5.5)
pay = [json.loads(f['body']) for f in g.frames if f['conn'] == 'UP' and f.get('op') == 'PUBLISH']
ok('the messages are in the list: milliseconds, 13 digits', len(pay) == 2 and all(len(str(m_['ts'])) == 13 for m_ in pay), pay[-1:])
rows = [f for f in g.frames if f['conn'] == 'UP']
ok('login first, with the client ID', [f['op'] for f in rows[:3]] == ['CONNECT', 'CONNACK', 'PUBLISH'] and rows[0]['sum'] == 'gw-air-01', rows[:2])
for ch, code in (({'host': '10.20.0.16'}, 'unreachable'), ({'port': 8883}, 'refused'), ({'client': 'gw'}, 'up_client'), ({'user': 'x'}, 'mq_login'), ({'password': 'up-4417'}, 'mq_login')):
    g = upload('m16_platform', secs=12, **ch)
    ok(f'login refused: {code}', g.up.state == 'offline' and g.up.err['code'] == code and g.field.plat.n == 0 and g.view()['up']['err'], (g.up.state, g.up.err))
g = upload('m16_platform', secs=21, topic='v1/gw-air-01/Telemetry')
ok('wrong topic: online, sent, and nobody reads it', g.up.state == 'online' and g.up.sent == 5 and g.field.plat.n == 0 and g.field.plat.other == 5)
g = upload('m16_platform', secs=21, ts='s')
ok('seconds instead of milliseconds: January 1970', all(1.7e6 < g.field.epoch + r_['t'] < 1.9e6 for r_ in g.field.plat.rows))
cut = [(18, False), (48, True)]
g = upload('m17_outage', cut, 75)
r_ = [x_ for x_ in g.field.plat.rows]
ok('outage: noticed after 8 s, everything sent later, oldest first, with its own time', [round(x_['t']) for x_ in r_] == list(range(0, 76, 5)) and [round(x_['t']) for x_ in r_ if x_['late']] == [20, 25, 30, 35, 40, 45, 50], [(round(x_['t']), round(x_['at']), x_['late']) for x_ in r_])
ok('kept messages go out one after the other, not at once', max(x_['at'] for x_ in r_ if x_['late']) - min(x_['at'] for x_ in r_ if x_['late']) > .5)
seen_ = []
upload('m17_outage', cut, 47, step=lambda g_: seen_.append((g_.up.state, len(g_.up.kept), len(g_.up.wait))))
ok('during the outage: first still "online" with unconfirmed messages, then offline and a growing cache', seen_[int(24 / .05)][0] == 'online' and seen_[int(26 / .05) - 5][2] == 2 and seen_[-1][0] == 'offline' and seen_[-1][1] == 6, (seen_[int(24 / .05)], seen_[-1]))
g = upload('m17_outage', cut, 75, qos=0)
ok('QoS 0: the messages of the first seconds are gone', [round(x_['t']) for x_ in g.field.plat.rows] == [0, 5, 10, 15, 30, 35, 40, 45, 50, 55, 60, 65, 70, 75] and g.up.lost == 2)
g = upload('m17_outage', cut, 75, cache=3)
ok('small cache: only the newest are left', [round(x_['t']) for x_ in g.field.plat.rows if x_['late']] == [40, 45, 50] and g.up.dropped == 4, ([round(x_['t']) for x_ in g.field.plat.rows], g.up.dropped))
g = upload('m17_outage', cut, 75, ts='none')
ok('no time stamp: everything lands at the moment the network came back', sum(48 < x_['t'] < 54 for x_ in g.field.plat.rows) == 7 and not any(16 < x_['t'] < 48 for x_ in g.field.plat.rows))
g = upload('m17_outage', [(18, False), (22, True)], 40, qos=1)
ok('a cut of a few seconds is not even noticed with QoS 1', [round(x_['t']) for x_ in g.field.plat.rows] == list(range(0, 41, 5)) and g.up.state == 'online' and not any(f.get('code') == 'up_lost' for f in g.frames))
w_ = copy.deepcopy(g.work)
w_['up']['cache'] = 50
k_ = g.up.sent
g.load(w_)
ok('changing the cache does not break the connection', g.up.state == 'online' and g.up.sent == k_)
w_['up']['password'] = 'x'
g.load(w_)
g.field.step(.05)
g.step(.05)
ok('changing the login does', g.up.state == 'offline' and g.up.err['code'] == 'mq_login')
del w_['up']
g.load(w_)
ok('upload removed: nothing left of it', g.view()['up'] is None)


def graded(tid, **ch):
    sc_ = T.get_scene('daq_' + tid)
    w_ = T.full_work(sc_)
    w_['daq']['up'].update(ch)
    with i18n.use('zh-CN'):
        return T.score(sc_, w_)


by = lambda r_: {d_['key']: d_ for d_ in r_['details']}  # noqa: E731
r = graded('m16_platform', topic='v1/x/telemetry')
ok('grading: wrong topic: the login counts, the data does not', r['score'] == 18 and '主题' in by(r)['up']['desc'], r['details'])
r = graded('m16_platform', ts='s')
ok('grading: says when the platform thinks it is', '1970-01-21' in by(r)['up']['desc'] and r['score'] == 18, r['details'])
r = graded('m16_platform', every_s=20)
ok('grading: too slow', '上传太慢' in by(r)['up']['desc'], r['details'])
for ch, got, word in (({'qos': 0}, 4, '没有人确认'), ({'cache': 0}, 0, '缓存'), ({'ts': 'none'}, 0, '没有带时间'), ({'every_s': 10}, 2, '上传太慢')):
    r = graded('m17_outage', **ch)
    ok(f'grading an outage with {ch}: {got} of 6', by(r)['gap']['value'] == got and word in by(r)['gap']['desc'], r['details'])
r = graded('m17_outage', every_s=2, cache=10000)
ok('grading: every 2 s the largest cache is too small for 8 hours', r['score'] == 80 and '5.56' in by(r)['hold']['desc'], r['details'])
r = graded('m17_outage', every_s=4, cache=7200)
ok('grading: other settings that work are right as well', r['score'] == 100, r['details'])
r = T.score(T.get_scene('daq_m17_outage'), {'daq': T.start_work(T.load('m17_outage'))})
ok('the settings found at the start: 0', r['score'] == 0, r['details'])
t_ = T.load('m18_final')
w_ = T.start_work(t_)
ok('final exercise: starts with three of five devices, six of ten points and the test upload', len(w_['conns']) == 3 and len(w_['points']) == 6 and w_['up']['client'] == 'gw-test' and T.added(t_) == ['ch2_out', 'ch2_current', 'fan3_temp', 'fan3_vib'], (len(w_['conns']), T.added(t_)))
with i18n.use('zh-CN'):
    r = T.score(T.get_scene('daq_m18_final'), {'daq': w_})
ok('final exercise: symptoms for the given points, help for the new ones, 0 points', r['score'] == 0 and '还没有这个点' in next(p['why'] for p in r['points'] if p['name'] == 'ch2_out') and '对不上' in next(p['why'] for p in r['points'] if p['name'] == 'dry_hours'), r['points'])
f_ = T.full_work(T.get_scene('daq_m18_final'))['daq']
r = T.score(T.get_scene('daq_m18_final'), {'daq': {**w_, 'up': f_['up']}})
ok('final exercise: only the upload repaired: login, cache and the points that are right', by(r)['link']['ok'] and by(r)['hold']['ok'] and by(r)['up']['value'] == 2 and not by(r)['clean']['ok'], r['details'])

# ---------------------------------------------------------------- tasks made by teachers
os.makedirs(courses.authored_dir(), exist_ok=True)
os.makedirs(courses.installed_dir(), exist_ok=True)
lib = O.library()
sig = {t['type']: t['signals'] for t in lib['types']}
ok('library: every device type, something to collect from each, and a start for every ready-made task', len(lib['types']) == 13 and all(sig.values()) and len(lib['samples']) == 18 and all(x['points'] for x in lib['samples'].values()))
with i18n.use('en'):
    ok('library in English', not any('一' <= c <= '龥' for c in json.dumps({**O.library(), 'samples': 0}, ensure_ascii=False)))


def dev(i, typ, **net):
    return {'id': f'D{i}', 'type': typ, 'label': f'{typ} {i}', 'net': net}


def pts(devs, ms=1000):
    return [{'dev': d['id'], 'reg': s['reg'], **({'bit': s['bit']} if 'bit' in s else {}), 'name': f"{d['id']}_{s['name']}", 'period_ms': ms} for d in devs for s in sig[d['type']]]


odd = []
k_ = 0
for typ in sig:                                            # every fault that is offered: the reference gets full marks, the start nothing
    fam = O.family(F.device_type(typ))
    for net in ([{'com': 'COM2', 'unit': 7, 'baud': 19200}, {}] if fam == 'modbus' else [{'user': 'a', 'password': 'b'}]):
        d_ = [dev(1, typ, **net)]
        base = {'devices': d_, 'points': pts(d_)}
        t_, why = O.build(base, 'x')
        k_ += 1
        if not t_:
            odd.append((typ, net, why))
        for f_ in [{'kind': k, 'dev': 'D1'} for k in O.faults_for(F.device_type(typ), 'com' in net, bool(net.get('user')))] + ([] if 'com' in net else [
                {'kind': k, 'point': p['name']} for p, s in {tuple(O.faults_for(F.device_type(typ), False, False, s)): (p, s) for p, s in zip(base['points'], sig[typ])}.values()
                for k in O.faults_for(F.device_type(typ), False, False, s)]):       # one point of each sort
            with i18n.use('zh-CN'):
                t_, why = O.build({**base, 'begin': 'given', 'faults': [f_]}, 'x')
            k_ += 1
            if not t_ and not (f_['kind'] == 'addr' and '看不出影响' in why[0]) or t_ and 'point' in f_ and len(t_['broken']) != 1:
                odd.append((typ, f_, why, t_ and t_['broken']))
ok(f'every fault at every device and point works ({k_} tasks)', not odd and k_ > 100, odd[:4])
devs = [dev(1, 'compressor', ip='192.168.1.5', unit=2), dev(2, 'climate', com='COM1', unit=4), dev(3, 'filler', ip='192.168.1.6', user='u', password='p'), dev(4, 'vib_sensor', ip='192.168.1.7', topic='a/b')]
FL = [{'kind': 'power', 'dev': 'D1'}, {'kind': 'baud', 'dev': 'D2'}, {'kind': 'login', 'dev': 'D3'}, {'kind': 'battery', 'dev': 'D4'}]
D_ = {'devices': devs, 'points': pts(devs), 'begin': 'given', 'faults': FL, 'upload': {'every_s': 2, 'hold_h': 4}}
t_, why = O.build(D_, 'Everything')
sc_ = {'daq_task': t_, 'scoring': {'rules': T.rules(t_)}} if t_ else {}
r = T.score(sc_, T.full_work(sc_))
ok('four kinds of devices, four faults and an upload: reference 100, start 0, weights 100', r['score'] == 100 and T.score(sc_, {'daq': T.start_work(t_)})['score'] == 0 and sum(x['weight'] for x in sc_['scoring']['rules']) == 100, (why, r['details']))
w_ = T.full_work(sc_)['daq']
del w_['site']['D2']
ok('one fault left: only its points are missing', [p['name'] for p in T.score(sc_, {'daq': w_})['points'] if not p['ok']] == ['D2_t', 'D2_h'])


def says(word, **ch):
    with i18n.use('zh-CN'):
        t_, why = O.build({**{k: copy.deepcopy(D_[k]) for k in D_}, **ch}, 'x')
    return t_ is None and any(word in x for x in why)


ok('what is missing or wrong is said', says('还没有设备', devices=[], points=[]) and says('还没有要采的点', points=D_['points'][:3]) and says('IP 地址不对', devices=[dev(1, 'climate', ip='1.2.3')], points=[], faults=[])
   and says('地址一样', devices=[dev(1, 'climate', ip='1.2.3.4'), dev(2, 'climate', ip='1.2.3.4')]) and says('波特率要一样', devices=[dev(1, 'climate', com='COM1', baud=9600), dev(2, 'climate', com='COM1', unit=2, baud=19200)])
   and says('点名重复', points=D_['points'] + [{**D_['points'][0], 'reg': 't'}]) and says('点名只能用', points=[{**D_['points'][0], 'name': 'a b'}]) and says('没有事可做', faults=[], upload=None)
   and says('装不下', upload={'every_s': 1, 'hold_h': 24}) and says('还没有选好', faults=[{'kind': 'scale', 'point': 'nothing'}]) and says('只能有一处填错', faults=[{'kind': k, 'point': 'D1_p'} for k in ('scale', 'addr')]))
ok('rubbish from outside does no harm', all(O.build(x)[0] is None for x in (None, 5, [], {'devices': 1}, {'devices': [{'type': '../x'}, 3], 'points': [None, {'dev': []}], 'faults': [[]], 'upload': 3})) and O.path_of('u_../../x') == '' and T.load('u_../../x') is None)
c_ = O.clean({'devices': [{**dev(1, 'climate', ip='1.2.3.4', port='99999999', evil='<b>'), 'init': {'t': 9}}], 'points': [{'dev': 'D1', 'reg': 't', 'name': 'a', 'period_ms': 1}] * 90, 'extra': 1})
ok('a definition is cut down to known keys and sensible numbers', c_['devices'][0] == {'id': 'D1', 'type': 'climate', 'label': 'climate 1', 'net': {'ip': '1.2.3.4', 'port': 65535, 'unit': 1}} and len(c_['points']) == 60 and c_['points'][0]['period_ms'] == 200 and 'extra' not in c_, c_['devices'])
les = {'id': 'l1', 'title': '四种设备', 'kind': 'cell', 'brief_md': '早上看板上没有数。', 'hints': [], 'rules': [], 'daq': D_, 'scene': 'daq_u_ffffffffffffffff'}
course = {'id': 'tc-own1', 'name': '自己出的题', 'version': 1, 'chapters': [{'id': 'c1', 'title': '一', 'lessons': [les]}]}
with open(os.path.join(courses.authored_dir(), 'tc-own1.json'), 'w', encoding='utf-8') as f_:
    json.dump(course, f_, ensure_ascii=False)
l_ = courses.get_course('tc-own1')['chapters'][0]['lessons'][0]
ok('the lesson of a published course points to its own task', l_['scene'].startswith('daq_u_') and l_['scene'] != les['scene'] and courses.bench_of(l_) == 'daq' and scenes.is_daq(scenes.load_scene(l_['scene'])), l_['scene'])
os.remove(O.path_of(l_['scene'][4:]))
ok('a task file that is gone is made again', courses.peek_lesson('tc-own1', 'l1')[1]['scene'] == l_['scene'] and os.path.isfile(O.path_of(l_['scene'][4:])))
with i18n.use('zh-CN'):
    s_ = scenes.overlay_scene(scenes.load_scene(l_['scene']), l_)
with i18n.use('en'):
    e_ = scenes.load_scene(l_['scene'])
ok('task text: the words of the teacher, the devices and the upload; English for English readers', all(x in s_['task_md'] for x in ('四种设备', '早上看板上没有数', 'D2_h', 'COM1', '断开 4 小时')) and 'Bearing temperature' in e_['task_md'] and 'Data platform' == e_['daq_task']['platform']['label'], e_['task_md'][:300])
b = verify._baseline(l_)
ok('trial run of the lesson: 0 and 100', b['start']['pct'] == 0 and b['ref']['pct'] == 100, b)
pk_ = coursepkg.public_info()
coursepkg.pinned_keys = lambda: {pk_['key_id']: pk_['public_key']}
coursepkg.install(coursepkg.build({**course, 'id': 'tc-own2'}, {}), coursepkg.pinned_keys())
os.remove(O.path_of(l_['scene'][4:]))
i_ = courses.get_lesson('tc-own2', 'l1')[1]
ok('a course package brings the task along', i_ and i_['scene'] == l_['scene'] and scenes.load_scene(i_['scene']) is not None, courses.package_error or i_ and i_['scene'])

# ---------------------------------------------------------------- the course
C_ = courses.get_course('data_acquisition')
LS = [l for _ch, l in courses.lessons(C_)]
ok('the course is built in: 7 chapters, 18 labs, 8 quizzes', len(C_["chapters"]) == 7 and sum(courses.bench_of(l) == "daq" for l in LS) == 18 and sum(l['kind'] == "quiz" for l in LS) == 8)
rows = verify.verify(['data_acquisition'], quiet=True)
ok('every lesson: untouched 0, reference full marks', len(rows) == 26 and all(r['ok'] and r['start'] == 0 for r in rows), [(r['lesson'], r['start'], r['ref']) for r in rows if not r['ok']])
ok('course card: data acquisition and quiz', courses.course_card(C_)['kinds'] == ['daq', 'quiz'])
b = verify._baseline(next(l for l in LS if l['id'] == 'd03'))
ok('trial run in the course editor: 0 and 100', b['start']['pct'] == 0 and b['ref']['pct'] == 100 and b['ref_source'] == 'daq', b)
print(f'\n{n - len(bad)}/{n} passed' + (f'; failed: {bad}' if bad else ''))
sys.exit(1 if bad else 0)
