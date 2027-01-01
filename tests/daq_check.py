"""7.2: the virtual data acquisition gateway (vfactory/daq), its tasks and the built-in course "Industrial Data Acquisition". Offline.

    python tests/daq_check.py
"""
import copy
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('VF_NO_PLUGINS', '1')
sys.stdout.reconfigure(encoding='utf-8')

from vfactory import courses, i18n  # noqa: E402
from vfactory.control import catalog  # noqa: E402
from vfactory.control.sim import CellSim  # noqa: E402
from vfactory.courses import verify  # noqa: E402
from vfactory.daq import api, codec as C, engine as E, field as F, sessions as N, tasks as T  # noqa: E402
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

# ---------------------------------------------------------------- the course
C_ = courses.get_course('data_acquisition')
LS = [l for _ch, l in courses.lessons(C_)]
ok('the course is built in: 6 chapters, 15 labs, 7 quizzes', len(C_['chapters']) == 6 and sum(courses.bench_of(l) == 'daq' for l in LS) == 15 and sum(l['kind'] == 'quiz' for l in LS) == 7)
rows = verify.verify(['data_acquisition'], quiet=True)
ok('every lesson: untouched 0, reference full marks', len(rows) == 22 and all(r['ok'] and r['start'] == 0 for r in rows), [(r['lesson'], r['start'], r['ref']) for r in rows if not r['ok']])
ok('course card: data acquisition and quiz', courses.course_card(C_)['kinds'] == ['daq', 'quiz'])
b = verify._baseline(next(l for l in LS if l['id'] == 'd03'))
ok('trial run in the course editor: 0 and 100', b['start']['pct'] == 0 and b['ref']['pct'] == 100 and b['ref_source'] == 'daq', b)
print(f'\n{n - len(bad)}/{n} passed' + (f'; failed: {bad}' if bad else ''))
sys.exit(1 if bad else 0)
