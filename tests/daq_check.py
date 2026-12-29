"""7.2.0: the virtual data acquisition gateway (vfactory/daq), its tasks and the built-in course "Industrial Data Acquisition". Offline.

    python tests/daq_check.py
"""
import copy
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
from vfactory.daq import api, codec as C, engine as E, field as F, tasks as T  # noqa: E402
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

# ---------------------------------------------------------------- the gateway
g = E.Gateway(F.Field(t5['devices']), T.full_work(T.get_scene('daq_m05_rs485'))['daq'])
for _ in range(400):
    g.field.step(.05)
    g.step(.05)
v = g.view()
ok('serial line: all online, 30-60 ms per request, bus load shown', all(c['state'] == 'online' and 25 < c['ms'] < 80 and c['load'] > 3 for c in v['conns'].values()), v['conns'])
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
ok('the course is built in: 3 chapters, 6 labs, 3 quizzes', len(C_['chapters']) == 3 and sum(courses.bench_of(l) == 'daq' for l in LS) == 6 and sum(l['kind'] == 'quiz' for l in LS) == 3)
rows = verify.verify(['data_acquisition'], quiet=True)
ok('every lesson: untouched 0, reference full marks', len(rows) == 9 and all(r['ok'] and r['start'] == 0 for r in rows), [(r['lesson'], r['start'], r['ref']) for r in rows if not r['ok']])
ok('course card: data acquisition and quiz', courses.course_card(C_)['kinds'] == ['daq', 'quiz'])
b = verify._baseline(next(l for l in LS if l['id'] == 'd03'))
ok('trial run in the course editor: 0 and 100', b['start']['pct'] == 0 and b['ref']['pct'] == 100 and b['ref_source'] == 'daq', b)
print(f'\n{n - len(bad)}/{n} passed' + (f'; failed: {bad}' if bad else ''))
sys.exit(1 if bad else 0)
