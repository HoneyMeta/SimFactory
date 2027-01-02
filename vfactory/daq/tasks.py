"""Acquisition tasks: control scenes 'daq_<task>' without a PLC; the work handed in is the gateway configuration.

A task file (jobs/<id>.json, English texts in jobs/i18n/) says which field devices there are and which points to collect:
  {id, name, desc, level, intro, hints, run_s?, script?: [[t, device, operation], …] (what happens at the devices while it is graded), devices: [{id, type, label, net, init?}],
   points: [{key, name, dev, reg, bit?, label, unit, period_ms}]}
  Tasks can start with a configuration somebody else made:
   start: {conns?: {device: changes}, points?: {name: changes}, more?: {conns, points}, up?: changes | null, drop?: {conns: [device], points: [name]}}
          how it differs from the right one ({}: not at all; up null: no upload yet; drop: not set up yet)
  Troubleshooting tasks (broken is given) have faults in it and at the devices:
   found: {device: {power, battery, module, unit, baud, was?}}   what is wrong at the devices (field.py SITE)
   fix: {site?, conns?, points?}   what the reference does besides;  broken: [point names that do not work at the start]
  Upload tasks (see upload.py):
   platform: {label, net: {ip, port, client, user, password, topic}, every_s, hold_h?}     script lines [t, 'wan', 'off' | 'on'] cut its line
  weights: {rule: points}   how the 100 points are divided, see rules()
   clients: [{ip, port, client}]   other programs on an MQTT server;  kept: [{ip, port, topic, age_s, payload}]   old messages it still holds
  points[].name is the point code the student has to use; reg / bit point into the register map of the device type (manuals/devices.json).

    get_scene(sid)       the scene (cell with the gateway and the devices, task text, rules)
    work(cell_def)       -> {'daq': configuration} (None: nothing configured yet)
    install(cfg, x)      put a handed-in configuration into a sandbox model
    full_work(scene)     the reference configuration (full marks)
    score(scene, x)      run the configuration against the devices and grade it, same shape as control/scoring.py
"""
from __future__ import annotations

import copy
import glob
import json
import math
import os

from ..i18n import _tr, content, label
from . import codec as C
from . import engine as E
from . import field as F
from . import own as O
from . import sessions as N
from . import upload as U

HERE = os.path.dirname(os.path.abspath(__file__))
TASK_DIR = os.path.join(HERE, 'jobs')
PREFIX = 'daq_'
RUN_S = 60                                # simulated seconds of one grading run
WEIGHTS = {'conn': 20, 'value': 60, 'period': 10, 'clean': 10}
_cache: dict = {}


def task_ids():
    return sorted(os.path.basename(p)[:-5] for p in glob.glob(os.path.join(TASK_DIR, '*.json')))


def load(tid, translated=True):
    p = O.path_of(tid) or os.path.join(TASK_DIR, os.path.basename(str(tid)) + '.json')
    if not os.path.isfile(p):
        return None
    mt = os.path.getmtime(p)
    c = _cache.get(p)
    if not c or c[0] != mt:
        with open(p, encoding='utf-8') as f:
            c = _cache[p] = (mt, json.load(f))
    t = copy.deepcopy(c[1])
    return t if not translated else O.localize(t) if t.get('own') else content(t, p)


def ref_reg(task, pt):
    """Register map entry behind a required point."""
    dev = next(d for d in task['devices'] if d['id'] == pt['dev'])
    return dev, next(r for r in F.device_type(dev['type'])['regs'] if r['key'] == pt['reg'])


def proto_of(d):
    n = d.get('net') or {}
    return 'modbus_rtu' if 'com' in n else n.get('proto') or 'modbus_tcp'


# ---------------------------------------------------------------- the scene
def _layout(task):
    """The gateway cabinet at the back, the devices in a row in front of it."""
    n = len(task['devices'])
    L = max(4.0, n * 1.5 + 1.0)
    comps = [{'id': 'GW1', 'type': 'daq_gateway', 'label': _tr('采集网关'), 'pos': [0, -1.1, 0], 'size': [0.8, 0.4], 'params': {'task': task['id'], 'work': start_work(task)}}]
    for i, d in enumerate(task['devices']):
        comps.append({'id': d['id'], 'type': 'field_device', 'label': d['label'], 'pos': [round((i - (n - 1) / 2) * 1.5, 2), 0.7, 0], 'size': [0.9, 0.7],
                      'params': {'kind': F.device_type(d['type'])['model'], 'link': 'rs485' if 'com' in (d.get('net') or {}) else 'air' if proto_of(d) == 'mqtt' else 'net'}})
    return {'size': [L, 3.6], 'components': comps, 'io': []}


def added(task):
    """Names of the points the student has to set up: all of them, or those a given configuration does not have yet."""
    st = task.get('start')
    if st is None:
        return [p['name'] for p in task['points']]
    drop = st.get('drop') or {}
    return [p['name'] for p in task['points'] if p['name'] in (drop.get('points') or []) or p['dev'] in (drop.get('conns') or [])]


def weights(task):
    """{rule: points}, 100 in all: as the task says, or by what it asks for."""
    if task.get('weights'):
        return task['weights']
    w = {'fix': 80, 'clean': 20} if task.get('broken') else dict(WEIGHTS)
    if task.get('broken') and added(task):
        w = {'fix': 40, 'value': 45, 'clean': 15}
    if task.get('platform'):
        south = 0 if task.get('start') is not None and not task.get('broken') and not added(task) else 60          # a given configuration without faults earns nothing
        w = {k: round(v * south / 100) for k, v in w.items() if k != 'clean'} if south else {}
        left = 90 - sum(w.values())
        up = {'link': 20, 'up': 50, 'gap': 20, 'hold': 10} if task['platform'].get('hold_h') else {'link': 20, 'up': 80}
        for k, v in up.items():
            w[k] = round(v * left / 100)
        w['clean'] = 100 - sum(w.values())
    return w


def rules(task):
    W = weights(task)
    n, m, k = len(task['devices']), len(added(task)), len(task.get('broken') or [])
    pl = task.get('platform') or {}
    part = m < len(task['points'])
    R = {'fix': (_tr('故障都排除了'), k, _tr('原来不正常的点现在数值对、更新及时，按修好的点数给分（{n} 个点）', n=k), _tr('把"采集值"和设备表头上的读数对一对，再看"实际周期"')),
         'conn': (_tr('设备都连上'), n, _tr('每台设备都有连接，而且在线（{n} 台）', n=n), _tr('看网关窗口左边"连接"里的状态')),
         'value': (_tr('新加的点正确') if part else _tr('采到的值正确'), m, _tr('每个点的数值和设备表头上显示的一样，按采对的点数给分（{n} 个点）', n=m), _tr('把"采集值"和设备表头上的读数对一对；点"检查"会说明哪里不对')),
         'period': (_tr('采集周期达到要求'), m, _tr('每个点实际多久采一次，不能慢于任务单上的周期'), _tr('看点表里的"实际周期"')),
         'link': (_tr('连上平台'), 1, _tr('网关用平台给的参数登录，状态是"在线"'), _tr('看网关窗口左边"上传到平台"里的状态')),
         'up': (_tr('平台上的数据正确'), len(task['points']), _tr('每个点都用点名出现在平台上，数值和时间都对，至少 {s} s 一次', s=f"{pl.get('every_s') or 0:g}"), _tr('看窗口下方的"平台"')),
         'gap': (_tr('断网期间的数据补上了'), None, _tr('外网断开又恢复以后，平台上那段时间的数据没有缺口'), _tr('在"平台"里断开外网，等一会儿再接通，看曲线')),
         'hold': (_tr('缓存够用'), 1, _tr('断网 {h} 小时以内，缓存不会存满', h=f"{pl.get('hold_h') or 0:g}"), _tr('算一算断网这么久有多少条消息')),
         'clean': ((_tr('没有留下问题'), 1, _tr('原来正常的点没有弄坏，也没有出错的点和连不上的连接'), _tr('不用的连接和点要删掉')) if task.get('start') is not None else
                   (_tr('没有出错的连接和点'), 1, _tr('点表里没有报错的点、没有重名的点，也没有连不上的连接'), _tr('不用的连接和点要删掉')))}
    out = []
    for key, wt in W.items():
        lab, val, goal, how = R[key]
        if key == 'gap':
            val = sum(int((b - a) / float(pl['every_s']) + 1e-6) for a, b in U.outages(task))
        if wt and val:
            out.append({'key': key, 'label': lab, 'op': '==' if key in ('clean', 'link', 'hold') else '>=', 'value': val, 'weight': wt, 'goal': goal, 'how': how})
    return out


def _net_text(net):
    if net.get('proto') == 'opcua':
        return _tr('OPC UA，{ip}，端口 {port}', ip=net['ip'], port=net['port'])
    if net.get('proto') == 'mqtt':
        return _tr('MQTT 服务器 {ip}，端口 {port}，主题 `{topic}`', ip=net['ip'], port=net['port'], topic=net['topic'])
    if 'com' in net:
        return _tr('串口 {com}，站号 {unit}', com=net['com'], unit=net.get('unit', 1))
    return _tr('网络 {ip}，端口 {port}，单元号 {unit}', ip=net.get('ip'), port=net.get('port', 502), unit=net.get('unit', 1))


def _steps(task):
    pl = task.get('platform')
    ship = () if not pl else (_tr('点左边"上传到平台"下面的平台，按右边"平台"里的接入参数填写，状态变成"在线"就是登录成功了。'),
                              _tr('窗口下方的"平台"是平台那一头看到的数据。看每个点的数值和时间对不对。')) + ((
                              _tr('在"平台"里点"断开外网"，等一会儿再接通，看断网那段时间的曲线有没有补上。'),) if pl.get('hold_h') else ())
    end = (_tr('点"检查"看还有哪里不对。都对了就回到本课点"提交评分"，没做完也可以交。'),)
    if task.get('start') is not None and not task.get('broken') and not added(task):
        return (_tr('打开"数据采集网关"窗口（左侧图标栏里的"数据采集网关"）。连接和点表都配好了，不用改。'), *ship, *end)
    if task.get('broken') and (pl or added(task)):
        return (_tr('打开"数据采集网关"窗口（左侧图标栏里的"数据采集网关"）。里面有前一个人做了一半的配置。'),
                _tr('先看已有的点哪些不正常，从现象找原因。现场的事在右边每台设备下面的"现场检查"里做。'),
                *((_tr('再把还没有的点补上：建连接、加点，和设备表头上的读数对一对。'),) if added(task) else ()), *ship, *end)
    if task.get('broken'):
        return (_tr('打开"数据采集网关"窗口（左侧图标栏里的"数据采集网关"）。连接和点表都是现成的，不用重建。'),
                _tr('先看哪些点不正常：没有数，数不动，还是数不对。把采集值和右边设备表头上的读数对一对。'),
                _tr('从现象找原因：看连接的状态、报文和寄存器。原因可能在网关的设置里，也可能在现场。'),
                _tr('现场的事在右边每台设备下面的"现场检查"里做：合电源、改站号、重启通信模块、换电池。'),
                _tr('点"检查"看还有哪些点不正常。它只说现象，不说原因。'), _tr('都正常了就回到本课点"提交评分"。没做完也可以交，按修好的点数给分。'))
    kinds = {proto_of(d) for d in task['devices']}
    modbus = kinds & {'modbus_tcp', 'modbus_rtu'}
    if any(F.device_type(d['type']).get('book') for d in task['devices']):
        how = _tr('用窗口下方的"寄存器查看"把一段寄存器读出来，操作设备，看哪个数跟着变；再打开一个点，点一下那个数，地址和类型就填好了。倍率自己填。')
    elif kinds == modbus:
        how = _tr('再按任务单加点：填寄存器地址、数据类型、字节顺序和倍率。改完马上生效，不用另外保存。')
    elif kinds == {'opcua'}:
        how = _tr('再按任务单加点：打开一个点，在右边的地址空间里点变量，节点标识就填好了。改完马上生效，不用另外保存。')
    elif kinds == {'mqtt'}:
        how = _tr('再按任务单加点：打开一个点，在右边的消息里点要取的数，主题和字段就填好了。改完马上生效，不用另外保存。')
    else:
        how = _tr('再按任务单加点：Modbus 的点填寄存器地址、数据类型、字节顺序和倍率；OPC UA 的点选变量，MQTT 的点选消息里的字段。改完马上生效，不用另外保存。')
    return (_tr('打开"数据采集网关"窗口（左侧图标栏里的"数据采集网关"）。右边的设备手册写着每台设备的通信参数和寄存器表。') if kinds == modbus
            else _tr('打开"数据采集网关"窗口（左侧图标栏里的"数据采集网关"）。右边的设备手册写着每台设备的通信参数。'),
            _tr('先建连接：按手册填地址和通信参数，状态变成"在线"就说明设备有应答。'), how,
            _tr('把采集值和设备表头上的读数对一对，点"检查"看还有哪里不对。'), *ship,
            _tr('都对了就回到本课点"提交评分"。没做完也可以交，按采对的点数给分。'))


def task_text(name, intro, task):
    """Task text: the introduction, the devices, the points to collect, how to do it."""
    head = '| ' + ' | '.join((_tr('点名'), _tr('含义'), _tr('单位和周期'))) + ' |\n|---|---|---|\n'
    parts = []
    for d in task['devices']:                                                   # one short table per device: the side panel is narrow
        rows = [f"| `{p['name']}` | {p['label']} | {' · '.join(x for x in (p.get('unit'), format(p['period_ms'] / 1000, 'g') + ' s') if x)} |" for p in task['points'] if p['dev'] == d['id']]
        parts += [_tr('{a}：{b}', a=f"**{d['label']}**", b=_net_text(d.get('net') or {}))] + ([head + '\n'.join(rows)] if rows else [])
    pl = task.get('platform')
    ship = ['## ' + _tr('上传到平台'), '\n'.join(['- ' + _tr('上面的点全部上传，至少 {s} s 一次。', s=f"{pl['every_s']:g}")] + ([
        '- ' + _tr('外网断开 {h} 小时以内，恢复以后平台上的数据不能有缺口。', h=f"{pl['hold_h']:g}")] if pl.get('hold_h') else []))] if pl else []
    return '\n\n'.join(['# ' + name] + ([intro] if intro else []) + [
        '## ' + _tr('设备和要采的点'), *parts,
        _tr('点名要和任务单一样，数值要换算成表里的单位。'), *ship,
        '## ' + _tr('怎么做'),
        '\n'.join(f'{i}. {x}' for i, x in enumerate(_steps(task), 1))])


def get_scene(sid):
    sid = str(sid or '')
    if not sid.startswith(PREFIX):
        return None
    t = load(sid[len(PREFIX):])
    if t is None:
        return None
    return {'id': sid, 'name': t['name'], 'level': t.get('level') or 1, 'desc': t.get('desc') or '', 'kind': 'daq', 'cell': _layout(t), 'io': [],
            'plc': {'mode': 'none'}, 'test': {'duration': 30, 'steps': []}, 'scoring': {'rules': rules(t)}, 'daq_task': t,
            'task_md': task_text(t['name'], t.get('intro') or t.get('desc') or '', t), 'hints': list(t.get('hints') or [])}


def scene_ids():
    return [PREFIX + t for t in task_ids()]


# ---------------------------------------------------------------- the work handed in
def is_daq(s):
    return bool((s or {}).get('daq_task'))


def is_work(x):
    return isinstance(x, dict) and isinstance(x.get('daq'), dict)


def _part(cell_def):
    return next((c for c in (cell_def or {}).get('components') or [] if c.get('type') == 'daq_gateway'), None)


def work(cell_def, scene=None):
    c = _part(cell_def)
    w = E.clean((c.get('params') or {}).get('work')) if c is not None else None
    return {'daq': w} if w and (w['conns'] or w['points']) else None


def set_work(cell_def, w):
    """Put a configuration into the gateway of a cell definition, in place."""
    c = _part(cell_def)
    if c is None:
        return False
    c.setdefault('params', {})['work'] = E.clean(w)
    return True


def install(cfg, x, scene=None):
    """Put a handed-in configuration into a sandbox model (plant config), in place."""
    return is_work(x) and any(set_work((b.get('params') or {}).get('cell'), x['daq']) for b in cfg.get('blocks') or [])


def full_work(scene):
    """The reference configuration (full marks)."""
    t = scene['daq_task']
    w, cid = _ref(t)
    return {'daq': E.clean(_patched(w, cid, t.get('fix') or {}))}


def start_work(t):
    """What is in the gateway at the start: nothing, or (troubleshooting) somebody else's configuration."""
    return E.clean(_patched(*_ref(t), t['start'])) if t.get('start') is not None else {}


def _patched(w, cid, x):
    for dev, ch in (x.get('conns') or {}).items():
        next(c for c in w['conns'] if c['id'] == cid[dev]).update(ch)
    for name, ch in (x.get('points') or {}).items():
        next(p for p in w['points'] if p['name'] == name).update(ch)
    more, drop = x.get('more') or {}, x.get('drop') or {}
    gone = {cid[d] for d in drop.get('conns') or []}
    up = w.get('up') and ({**w['up'], **x['up']} if x.get('up') else w['up'] if 'up' not in x else None)
    return {'conns': [c for c in w['conns'] if c['id'] not in gone] + (more.get('conns') or []),
            'points': [p for p in w['points'] if p['conn'] not in gone and p['name'] not in (drop.get('points') or [])] + (more.get('points') or []),
            'site': x.get('site') or {}, 'up': up}


def _ref(t):
    """One connection per device (one for all devices of an MQTT broker), every required point as the manual says; -> work, {device: connection id}."""
    conns, points, cid = [], [], {}
    for d in t['devices']:
        n, pr = d.get('net') or {}, proto_of(d)
        c = {'id': f'C{len(conns) + 1}', 'name': d['label'], 'unit': n.get('unit', 1), 'timeout_ms': 500}
        if pr in ('opcua', 'mqtt'):
            c.update(proto=pr, host=n['ip'], port=n['port'], user=n.get('user') or '', password=n.get('password') or '')
            if pr == 'mqtt':
                c['name'] = _tr('MQTT 服务器')
                old = next((x for x in conns if x['proto'] == 'mqtt' and (x['host'], x['port']) == (c['host'], c['port'])), None)
                if old:
                    cid[d['id']] = old['id']
                    continue
            conns.append(c)
            cid[d['id']] = c['id']
            continue
        if 'com' in n:
            c.update(proto='modbus_rtu', com=n['com'], baud=n.get('baud', 9600), parity=n.get('parity', 'N'), stop=n.get('stop', 1))
        else:
            c.update(proto='modbus_tcp', host=n['ip'], port=n.get('port', 502))
        conns.append(c)
        cid[d['id']] = c['id']
    for i, p in enumerate(t['points']):
        points.append({'id': f'P{i + 1}', 'conn': cid[p['dev']], 'name': p['name'], 'unit': p.get('unit') or '', 'period_ms': p['period_ms'], **ref_point(t, p)})
    pl = t.get('platform')
    up = None
    if pl:
        s, n = pl['every_s'], pl['net']
        up = {'host': n['ip'], **{k: n[k] for k in ('port', 'client', 'user', 'password', 'topic')}, 'every_s': s, 'qos': 1, 'ts': 'ms',
              'cache': min(U.MAX_CACHE, math.ceil(float(pl.get('hold_h') or 0) * 3600 / s / 100) * 100 + 100)}
    return {'conns': conns, 'points': points, 'up': up}, cid


def ref_point(t, p):
    """Address, type, order, bit and scale (or node, or topic and field) of a required point as the manual gives them."""
    dev, r = ref_reg(t, p)
    if r['area'] in ('UA', 'MQ'):
        return {**({'node': r['node']} if r['area'] == 'UA' else {'topic': dev['net']['topic'], 'path': r['path']}), 'scale': r.get('scale') or 1, 'offset': r.get('offset') or 0}
    bit = p.get('bit') is not None
    return {'area': r['area'], 'addr': r['addr'], 'dtype': 'bool' if r['area'] in C.BIT_AREAS else 'bit' if bit else r['dtype'],
            'order': r.get('order') or 'ABCD', 'bit': p.get('bit') or 0, 'scale': 1 if bit else r.get('scale') or 1, 'offset': r.get('offset') or 0}


# ---------------------------------------------------------------- scoring
def true_value(field, t, p):
    dev = field.devs[p['dev']]
    r = dev.regs[p['reg']]
    return float(dev.model.v.get(r['bits'].get(str(p['bit']))) or 0) if p.get('bit') is not None else float(dev.true(p['reg']))


def tolerance(t, p):
    _d, r = ref_reg(t, p)
    if p.get('bit') is not None or r['area'] in C.BIT_AREAS:
        return 0.01
    if r['area'] == 'MQ':
        return abs(r.get('scale') or 1) * 0.51 * 10 ** -int(r.get('digits') or 0)
    return abs(r.get('scale') or 1) * (0.51 if r['dtype'][0].lower() in 'iu' else 1e-3)


def run(t, w, seconds=None, seed=1):
    """Run a configuration against the task's devices -> [{name, ok, why, n, gap, …} per required point], gateway."""
    fld = F.Field(t['devices'], seed, task=t)
    gw = E.Gateway(fld, w, log=False)
    want = {}
    dup = set()
    names: dict = {}
    for p in gw.points.values():
        k = p.d['name'].strip().lower()
        if k and k in names:
            dup.add(p.d['name'])
        names.setdefault(k, p)
    res = []
    for p in t['points']:
        g = names.get(p['name'].strip().lower())
        x = {'key': p['key'], 'name': p['name'], 'point': g, 'n': 0, 'good': 0, 'last': None, 'true': None, 't0': 0.0, 'gap': None}
        res.append(x)
        if g is not None:
            want[id(g)] = (x, p, tolerance(t, p))

    def sample(pt):
        h = want.get(id(pt))
        if h is None:
            return
        x, p, tol = h
        tv = true_value(fld, t, p)
        x['n'] += 1
        x['last'], x['true'] = pt.value, tv
        if x['n'] == 1:
            x['t0'] = fld.t
        else:
            x['gap'] = (fld.t - x['t0']) / (x['n'] - 1)                # the average over the whole run: pauses count as well
        if pt.value is not None and abs(pt.value - tv) <= tol + 1e-9 + abs(tv) * 1e-6:
            x['good'] += 1
    gw.on_sample = sample
    dt = 0.05
    todo = sorted(t.get('script') or [], key=lambda x: x[0])           # a value that only happens to fit while nothing moves must not pass
    for _ in range(int((seconds or t.get('run_s') or RUN_S) / dt)):
        while todo and fld.t >= todo[0][0]:
            _at, dev, op = todo.pop(0)
            if dev == 'wan':
                fld.wan = op == 'on'
            else:
                fld.devs[dev].model.operate(op)
        fld.step(dt)
        gw.step(dt)
    return res, gw, fld, dup


def conn_fits(c, dev):
    """Does a connection reach this device (address and serial settings right)?"""
    n = dev.net
    if c['proto'] != dev.proto:
        return False
    if dev.proto in ('opcua', 'mqtt'):
        return n['ip'] == c['host'] and int(n['port']) == c['port']
    if int(n.get('unit', 1)) != c['unit']:
        return False
    if dev.serial:
        return n.get('com') == c['com'] and (n.get('baud', 9600), n.get('parity', 'N'), n.get('stop', 1)) == (c['baud'], c['parity'], c['stop'])
    return n.get('ip') == c['host'] and int(n.get('port') or 502) == c['port']


def why_wrong(t, p, x, gw, fld):
    """What is wrong with one required point, in one sentence. It names the setting to look at, not the right value."""
    g = x['point']
    if t.get('broken') and p['name'] not in added(t):
        return _symptom(x, gw)
    if g is None:
        return _tr('点表里还没有这个点')
    c = gw.conns.get(g.d['conn'])
    if c is None:
        return _tr('这个点还没有选连接')
    if g.err:
        return E.err_text(g.err)
    d, dev = g.d, fld.devs[p['dev']]
    if not x['n']:
        if c.proto == 'mqtt' and c.open:
            return _tr('还没有填主题') if not d.get('topic') else _tr('这个主题上没有消息：检查主题有没有写错，要分清大小写')
        return E.err_text(c.err) or _tr('还没有采到数据')
    if not conn_fits(c.d, dev):
        return _tr('选错了连接：这个点应该从"{d}"采', d=dev.d['label'])
    r = ref_point(t, p)
    lost = bool(dev.typ.get('book'))                                    # nobody has described these registers, so do not send them to the manual
    if dev.proto == 'opcua' and d.get('node') != r['node']:
        return _tr('采的是另一个变量（{x}），看清名字和所在的文件夹', x=d.get('node'))
    if dev.proto == 'mqtt' and d.get('topic') != r['topic']:
        return _tr('主题里有通配符，会收到好几台设备的消息，要写完整的主题') if N.matches(d.get('topic'), r['topic']) else _tr('订阅的是另一台设备的主题')
    if dev.proto == 'mqtt' and N.keys(d.get('path')) != N.keys(r['path']):
        return _tr('取的是另一个字段（{x}），对照消息的内容再看一遍', x=d.get('path'))
    if dev.proto in ('opcua', 'mqtt'):
        return _scale_text(x, d, r)
    if lost and (d['area'], d['addr']) != (r['area'], r['addr']):
        return _tr('这个寄存器里不是要找的数：操作一下设备，看它会不会跟着变')
    if d['area'] != r['area']:
        return _tr('寄存器区不对：看手册写的是线圈、离散输入、保持寄存器还是输入寄存器')
    if d['addr'] != r['addr']:
        return _tr('读到的是相邻的寄存器：手册的地址可能从 1 开始编号，网关里从 0 开始') if abs(d['addr'] - r['addr']) == 1 else _tr('寄存器地址不对，对照手册再看一遍')
    if (d['dtype'] == 'bit') != (r['dtype'] == 'bit'):
        return _tr('要的是状态字里的一位，数据类型要选"位"') if r['dtype'] == 'bit' else _tr('要的是整个寄存器的值，不是其中一位')
    if r['dtype'] == 'bit' and d['bit'] != r['bit']:
        return _tr('位号不对：操作一下设备，看是哪一位跟着变') if lost else _tr('位号不对：手册写着每一位的含义，最低位是第 0 位')
    if d['dtype'] != r['dtype']:
        if C.regs_of(d['dtype']) == C.regs_of(r['dtype']):
            return _tr('数据类型不对：看清是有符号还是无符号，是整数还是浮点数')
        return _tr('数据类型不对：看它占一个寄存器还是两个') if lost else _tr('数据类型不对：看手册写的是多少位，占几个寄存器')
    if C.regs_of(r['dtype']) > 1 and d['order'] != r['order']:
        return _tr('字节顺序不对：换一种顺序，看哪一种读出来的数说得通') if lost else _tr('字节顺序不对：这个数占几个寄存器，先后顺序要按手册')
    return _scale_text(x, d, r)


def _symptom(x, gw):
    """Troubleshooting: what can be seen at a point, not why."""
    g = x['point']
    if g is None:
        return _tr('点表里没有这个点了')
    c = gw.conns.get(g.d['conn'])
    if c is None:
        return _tr('这个点还没有选连接')
    if g.err:
        return E.err_text(g.err)
    if not x['n']:
        return E.err_text(c.err) or _tr('一直没有收到新的数据')
    if x['good'] == x['n']:
        return _tr('数是对的，但是很久才更新一次')
    return _tr('采集值和表头读数对不上：采到 {a}，表头是 {b}', a='{:.6g}'.format(x['last'] if x['last'] is not None else 0), b='{:.6g}'.format(x['true'] or 0))


def _scale_text(x, d, r):
    if x['true'] and x['last'] and abs(d['offset'] - r['offset']) < 1e-9:
        return _tr('倍率不对：采集值是表头读数的 {k} 倍', k='{:.4g}'.format(x['last'] / x['true']))
    return _tr('倍率或偏移量不对，和表头读数对一对')


def score(scene, x):
    """Grade a configuration -> the same shape as control/scoring.py score_scene, plus 'points': what is right and wrong per point."""
    t = scene['daq_task']
    w = E.clean(x.get('daq') if is_work(x) else None)
    res, gw, fld, dup = run(t, w)
    used = {p.d['conn'] for p in gw.points.values()}
    rows = []
    n_val = n_per = 0
    for p, r in zip(t['points'], res):
        ok = r['n'] >= 3 and r['good'] >= r['n'] * 0.95 and not (r['point'].err if r['point'] else True)
        gap = max(r['point'].gap or 0, r['gap']) if r['point'] and r['gap'] else r['point'].gap if r['point'] else None
        per = ok and gap is not None and gap <= p['period_ms'] / 1000 * 1.2 + 0.05
        n_val += ok
        n_per += per
        why = '' if ok and per else why_wrong(t, p, r, gw, fld) if not ok else _tr('采得太慢：平均 {a} s 一次，要求 {b} s', a=round(gap, 1), b=f"{p['period_ms'] / 1000:g}")
        rows.append({'key': p['key'], 'name': p['name'], 'ok': bool(ok), 'period_ok': bool(per), 'why': why})
    n_conn = sum(any(conn_fits(c.d, dev) and c.state == 'online' for c in gw.conns.values()) for dev in fld.devs.values())
    idle = [label(c.d['name']) or c.d['id'] for c in gw.conns.values() if c.state != 'online' or c.kicks or c.d['id'] not in used]
    bad = [p.d['name'] or p.d['id'] for p in gw.points.values() if p.err or p.n == 0]
    was, new = set(t.get('broken') or []), set(added(t))                # the points that did not work at the start; the points to set up
    mine = [r for r in rows if r['name'] in new]
    n_fix = sum(r['ok'] and r['period_ok'] for r in rows if r['name'] in was)
    hurt = [r['name'] for r in rows if r['name'] not in was and r['name'] not in new and not (r['ok'] and r['period_ok'])]
    J = U.judge(t, rows, gw, fld) if fld.plat else None
    done = n_fix or sum(r['ok'] for r in mine) or (J and (J['got'] if J['all'] else J['up']))
    clean = 1 if done and not idle and not bad and not dup and not hurt else 0
    total = {'conn': len(t['devices']), 'value': len(mine), 'period': len(mine), 'clean': 1, 'fix': len(was)}
    got = {'conn': n_conn, 'value': sum(r['ok'] for r in mine), 'period': sum(r['period_ok'] for r in mine), 'clean': clean, 'fix': n_fix}
    if J:
        total.update(link=1, up=len(rows), gap=J['all'], hold=1)
        got.update(link=J['link'], up=J['up'], gap=J['got'], hold=J['hold'])
    wrong = [r for r in mine if not r['ok']]
    sep = _tr('；')
    why = {'conn': _tr('还有 {n} 台设备没连上', n=total['conn'] - n_conn) if n_conn < total['conn'] else '',
           'value': sep.join(_tr('{a}：{b}', a=r['name'], b=r['why']) for r in wrong[:4]) + (_tr('，等 {n} 个点', n=len(wrong)) if len(wrong) > 4 else ''),
           'period': sep.join(_tr('{a}：{b}', a=r['name'], b=r['why']) for r in mine if r['ok'] and not r['period_ok'])[:300],
           'clean': '' if clean else _tr('重名的点：{x}', x=_tr('、').join(sorted(dup))) if dup else _tr('连不上或者没有用到的连接：{x}', x=_tr('、').join(idle)) if idle
           else _tr('出错的点：{x}', x=_tr('、').join(bad)) if bad else _tr('原来正常的点现在不对了：{x}', x=_tr('、').join(hurt)) if hurt else _tr('平台上还没有正确的数据') if J and not mine and not was else _tr('还没有采对的点')}
    if J:
        why.update(link='' if J['link'] else J['why_up'] or E.err_text(gw.up.err), up=J['why_up'], gap=J['why_gap'], hold=J['why_hold'])
    slow = [r for r in rows if r['name'] in was and not (r['ok'] and r['period_ok'])]
    why['fix'] = sep.join(_tr('{a}：{b}', a=r['name'], b=r['why']) for r in slow[:4]) + (_tr('，等 {n} 个点', n=len(slow)) if len(slow) > 4 else '')
    det, tot, mx = [], 0.0, 0.0
    for rule in (scene.get('scoring') or {}).get('rules') or []:
        k, wt = rule.get('key'), float(rule.get('weight') or 0)
        if not total.get(k):
            continue
        full, v = total[k], got[k]
        pt = round(wt * v / full, 2)
        mx += wt
        tot += pt
        good = v >= full
        txt = _tr('{a} / {b} 台', a=v, b=full) if k == 'conn' else _tr('{a} / {b} 条', a=v, b=full) if k == 'gap' else \
            (_tr('通过') if good else _tr('没通过')) if k in ('clean', 'link', 'hold') else _tr('{a} / {b} 个点', a=v, b=full)
        det.append({'key': k, 'label': rule.get('label') or k, 'op': rule.get('op'), 'target': full, 'value': v, 'weight': wt, 'score': pt, 'ok': good,
                    'goal': rule.get('goal') or '', 'value_text': txt, 'desc': why[k], 'text': _tr('{a}：{b}', a=rule.get('label') or k, b=txt)})
    msg = _tr('全部采对了') if n_val == len(rows) and clean and n_per == len(rows) and all(d['ok'] for d in det) else \
        _tr('平台上有 {a} / {b} 个点的数据正确', a=J['up'], b=len(rows)) if J else _tr('采对 {a} / {b} 个点', a=n_val, b=len(rows))
    return {'ok': True, 'score': round(tot, 2), 'max': round(mx, 2) or 100, 'details': det, 'points': rows,
            'stats': {'conn': n_conn, 'value': n_val, 'total': len(rows)}, 'checks': {}, 'log': [{'t': 0, 'msg': msg}]}
