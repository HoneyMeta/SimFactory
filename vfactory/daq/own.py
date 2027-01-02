"""Acquisition tasks made by teachers in the course editor.

A lesson keeps the definition (lesson['daq']); a task file is built from it when the course is saved and loaded, and the lesson uses it
like a built-in task (scene daq_u_<hash>). The name of the file is a hash of its content, so a published lesson never changes.

  {devices: [{id, type, label, net}], points: [{dev, reg, bit?, name, period_ms}],
   begin: 'empty' | 'given'          what students find: nothing, or connections and points that are set up already
   faults: [{kind, dev | point}]     what is wrong with them (given only), see FAULTS
   upload: {every_s, hold_h} | null  the points have to go to a platform; hold_h: how long an outage it has to get through (0: none)}
"""
from __future__ import annotations

import hashlib
import json
import os
import re

from .. import paths
from ..i18n import _tr
from . import codec as C
from . import engine as E
from . import field as F
from . import upload as U

VERSION = 1                                # part of the hash: raise it when build() makes something different out of the same definition
MAX_DEVICES, MAX_POINTS, MAX_FAULTS = 8, 60, 8
PREFIX = 'u_'
NAME = re.compile(r'^[A-Za-z0-9_.\-\u4e00-\u9fa5]{1,40}$')
IP = re.compile(r'^(25[0-5]|2[0-4]\d|1?\d?\d)(\.(25[0-5]|2[0-4]\d|1?\d?\d)){3}$')
# what can be wrong: at the device, in its connection, in one point. key -> label
FAULTS = {'power': '设备断电', 'unit': '设备的站号被改过', 'baud': '设备的波特率被改过', 'module': '设备的通信模块卡住', 'battery': '传感器没电',
          'host': '连接的 IP 地址不对', 'login': '连接的密码不对',
          'addr': '点的寄存器地址多加了 1', 'dtype': '32 位的点只读了 16 位', 'order': '点的字节顺序不对', 'scale': '点的倍率差 10 倍', 'slow': '点的采集周期太长'}
AT_POINT = ('addr', 'dtype', 'order', 'scale', 'slow')


def folder():
    return paths.data('teach', 'daq_tasks')


def family(typ):
    return 'mqtt' if typ.get('payload') else 'opcua' if any(r.get('node') for r in typ['regs']) else 'modbus'


def signals(typ):
    """What can be collected from a device type: [{reg, bit?, name, label, unit}]. Bits of a status word are listed one by one."""
    out = []
    names = {r['key']: r for r in typ['regs']}
    for r in typ['regs']:
        if r['dtype'] in ('Folder', 'String') or 'text' in r or typ.get('ranges') and r['area'] not in typ['ranges']:
            continue
        if r.get('bits'):
            for b, k in r['bits'].items():
                lab = (r.get('bit_labels') or {}).get(b) or (names.get(k) or {}).get('label')
                if lab:
                    out.append({'reg': r['key'], 'bit': int(b), 'name': k, 'label': lab, 'unit': ''})
        else:
            out.append({'reg': r['key'], 'name': r['key'], 'label': r['label'], 'unit': r.get('unit') or ''})
    return out


def min_ms(typ):
    """The shortest interval that makes sense: an MQTT sensor sends when it wants to."""
    return int(float(typ.get('every_s') or 2) * 1000) if typ.get('payload') else 200


def faults_for(typ, serial, login, r=None):
    """Which faults fit a device (r None) or one of its points."""
    fam = family(typ)
    if r is None:
        return [*(['power'] if fam != 'mqtt' else ['battery']), *(['unit', 'baud'] if serial else ['host']), *(['module'] if fam == 'modbus' else []), *(['login'] if login else [])]
    if r.get('bit') is not None:
        return ['slow'] if fam != 'mqtt' else []
    g = next(x for x in typ['regs'] if x['key'] == r['reg'])
    out = ['scale'] if (g.get('unit') or '') else []
    if fam == 'modbus':
        wide = g['area'] not in C.BIT_AREAS and C.regs_of(g['dtype']) == 2
        out += (['dtype', 'order'] if wide else []) + ['addr']
    return out + (['slow'] if fam != 'mqtt' else [])


def of_task(t):
    """A built-in task as a definition to start from: its devices, points and upload, without what is special about it."""
    p = t.get('platform')
    return clean({**t, 'upload': {'every_s': p['every_s'], 'hold_h': p.get('hold_h') or 0} if p else None})


def library():
    """For the editor: device types with what can be collected from them, translated."""
    from . import tasks as T
    out = []
    for k in F.device_types():
        t = F.device_type(k, translated=True)
        out.append({'type': k, 'label': t['label'], 'desc': t.get('desc') or '', 'family': family(t), 'blind': bool(t.get('book')), 'signals': signals(t), 'min_ms': min_ms(t),
                    'faults': {f"{s['reg']}:{s.get('bit', '')}": faults_for(t, False, False, s) for s in signals(t)}})
    return {'types': out, 'samples': {T.PREFIX + i: of_task(T.load(i)) for i in T.task_ids()}, 'faults': {k: _tr(v) for k, v in FAULTS.items()}, 'at_point': list(AT_POINT), 'bauds': list(E.BAUDS), 'max': {'devices': MAX_DEVICES, 'points': MAX_POINTS, 'faults': MAX_FAULTS, 'cache': U.MAX_CACHE}}


def _net(fam, n, i):
    s = lambda k, d, m=60: str(n.get(k) if n.get(k) is not None else d).strip()[:m]  # noqa: E731
    if fam == 'modbus' and 'com' in n:
        return {'com': n['com'] if re.match(r'^COM[1-9]$', str(n['com'])) else 'COM1', 'unit': E._i(n.get('unit'), i + 1, 1, 247), 'baud': n['baud'] if n.get('baud') in E.BAUDS else 9600, 'parity': 'N', 'stop': 1}
    ip = s('ip', f'192.168.10.{21 + i}')
    if fam == 'modbus':
        return {'ip': ip, 'port': E._i(n.get('port'), 502, 1, 65535), 'unit': E._i(n.get('unit'), 1, 1, 247)}
    out = {'proto': fam, 'ip': ip, 'port': E._i(n.get('port'), E.PORTS[fam], 1, 65535)}
    if fam == 'mqtt':
        out['topic'] = s('topic', f'plant1/device{i + 1}/data', 160)
    if s('user', '', 40):
        out.update(user=s('user', '', 40), password=s('password', '', 60))
    return out


def clean(d):
    """A definition from outside: known keys only, numbers in range."""
    d = d if isinstance(d, dict) else {}
    lst = lambda k, n: [x for x in d.get(k) or [] if isinstance(x, dict)][:n] if isinstance(d.get(k), list) else []  # noqa: E731
    devs, pts, flt = [], [], []
    for i, x in enumerate(lst('devices', MAX_DEVICES)):
        t = F.device_type(x.get('type'))
        if t:
            devs.append({'id': f'D{i + 1}', '_id': str(x.get('id') or f'D{i + 1}'), 'type': x['type'], 'label': str(x.get('label') or t['label']).strip()[:40],
                         'net': _net(family(t), x['net'] if isinstance(x.get('net'), dict) else {}, i)})
    new = {x['_id']: x for x in devs}
    for p in lst('points', MAX_POINTS):
        v = new.get(str(p.get('dev')))
        r = next((s for s in signals(F.device_type(v['type'])) if s['reg'] == p.get('reg') and s.get('bit') == p.get('bit')), None) if v else None
        if r:
            pts.append({'dev': v['id'], 'reg': r['reg'], **({'bit': r['bit']} if 'bit' in r else {}), 'name': str(p.get('name') or '').strip()[:40], 'period_ms': max(min_ms(F.device_type(v['type'])), E._i(p.get('period_ms'), 1000, 200, 60000))})
    for f in lst('faults', MAX_FAULTS):
        if f.get('kind') in AT_POINT:
            flt.append({'kind': f['kind'], 'point': str(f.get('point') or '')[:40]})
        elif f.get('kind') in FAULTS and str(f.get('dev')) in new:
            flt.append({'kind': f['kind'], 'dev': new[str(f['dev'])]['id']})
    for x in devs:
        del x['_id']
    u = d.get('upload')
    up = {'every_s': E._i(u.get('every_s'), 5, 1, 10), 'hold_h': E._i(u.get('hold_h'), 0, 0, 168)} if isinstance(u, dict) else None
    given = d.get('begin') == 'given'
    return {'devices': devs, 'points': pts, 'begin': 'given' if given else 'empty', 'faults': flt if given else [], 'upload': up}


def problems(c):
    """What keeps a (clean) definition from being used, as sentences for the teacher."""
    out = []
    if not c['devices']:
        return [_tr('还没有设备')]
    by = {d['id']: d for d in c['devices']}
    for d in c['devices']:
        n = d['net']
        if not any(p['dev'] == d['id'] for p in c['points']):
            out.append(_tr('"{d}"还没有要采的点', d=d['label']))
        if 'ip' in n and not IP.match(n['ip']):
            out.append(_tr('"{d}"的 IP 地址不对：{ip}', d=d['label'], ip=n['ip']))
        if n.get('proto') == 'mqtt' and (not n['topic'] or '#' in n['topic'] or '+' in n['topic']):
            out.append(_tr('"{d}"的主题不能为空，也不能有通配符', d=d['label']))
    seen = {}
    for d in c['devices']:
        n = d['net']
        key = ('com', n['com'], n['unit']) if 'com' in n else ('topic', n['ip'], n['topic']) if n.get('proto') == 'mqtt' else ('ip', n['ip'], n['port'])
        if key in seen:
            out.append(_tr('"{a}"和"{b}"的地址一样', a=seen[key], b=d['label']))
        seen.setdefault(key, d['label'])
    for com in sorted({d['net']['com'] for d in c['devices'] if 'com' in d['net']}):
        if len({d['net']['baud'] for d in c['devices'] if d['net'].get('com') == com}) > 1:
            out.append(_tr('{com} 上的设备波特率要一样', com=com))
    brokers = {}
    for d in c['devices']:
        n = d['net']
        if n.get('proto') == 'mqtt' and brokers.setdefault((n['ip'], n['port']), (n.get('user'), n.get('password'))) != (n.get('user'), n.get('password')):
            out.append(_tr('同一个 MQTT 服务器只能有一组用户名和密码：{ip}', ip=n['ip']))
    low = [p['name'].lower() for p in c['points']]
    for p in c['points']:
        if not NAME.match(p['name']):
            out.append(_tr('点名只能用字母、数字、汉字、_ . -，不能为空：{x}', x=p['name'] or _tr('（空）')))
        elif low.count(p['name'].lower()) > 1:
            out.append(_tr('点名重复：{x}', x=p['name']))
    if c['begin'] == 'given' and not c['faults'] and not c['upload']:
        out.append(_tr('学生打开就是对的，没有事可做：加上故障，或者要求上传到平台'))
    for f in c['faults']:
        if f['kind'] in AT_POINT:
            p = next((p for p in c['points'] if p['name'] == f['point']), None)
            ok = p and f['kind'] in faults_for(F.device_type(by[p['dev']]['type']), False, False, p)
        else:
            d = by[f['dev']]
            ok = f['kind'] in faults_for(F.device_type(d['type']), 'com' in d['net'], bool(d['net'].get('user')))
        if not ok:
            out.append(_tr('故障"{k}"还没有选好用在哪里', k=_tr(FAULTS[f['kind']])))
    at = [f['point'] for f in c['faults'] if 'point' in f and f['kind'] != 'slow']
    for x in dict.fromkeys(x for x in at if at.count(x) > 1):
        out.append(_tr('一个点只能有一处填错：{x}', x=x))
    u = c['upload']
    if u and u['hold_h'] * 3600 / u['every_s'] > U.MAX_CACHE:
        out.append(_tr('断网 {h} 小时、{s} s 一条，网关的缓存（最多 {n} 条）装不下', h=u['hold_h'], s=u['every_s'], n=U.MAX_CACHE))
    return list(dict.fromkeys(out))


def _wrong(c, regs):
    """The faults of a definition as start / found / fix of a task (tasks.py)."""
    by, conns, points, found, site = {d['id']: d for d in c['devices']}, {}, {}, {}, {}
    for f in c['faults']:
        k = f['kind']
        if k in AT_POINT:
            p = next(p for p in c['points'] if p['name'] == f['point'])
            r = regs[p['name']]
            points.setdefault(p['name'], {}).update({
                'addr': lambda: {'addr': r['addr'] + 1}, 'dtype': lambda: {'dtype': 'uint16', 'addr': r['addr'] + (1 if (r.get('order') or 'ABCD')[:2] == 'AB' else 0)},
                'order': lambda: {'order': 'CDAB' if (r.get('order') or 'ABCD') != 'CDAB' else 'ABCD'}, 'scale': lambda: {'scale': round((r.get('scale') or 1) * 10, 9)}, 'slow': lambda: {'period_ms': 60000}}[k]())
            continue
        d = by[f['dev']]
        n = d['net']
        if k in ('power', 'battery', 'module'):
            found.setdefault(d['id'], {})[k] = 0
            site.setdefault(d['id'], {})[k] = 1
        elif k == 'unit':
            used = {x['net'].get('unit') for x in c['devices'] if x['net'].get('com') == n['com']}
            found.setdefault(d['id'], {})[k] = next(i for i in range(1, 248) if i not in used)
            site.setdefault(d['id'], {})[k] = n['unit']
        elif k == 'baud':
            found.setdefault(d['id'], {})[k] = 19200 if n['baud'] != 19200 else 9600
            site.setdefault(d['id'], {})[k] = n['baud']
        elif k == 'host':
            a, b = n['ip'].rsplit('.', 1)
            used = {x['net'].get('ip') for x in c['devices']}
            conns.setdefault(d['id'], {})['host'] = next(x for x in (f'{a}.{(int(b) + i) % 254 + 1}' for i in range(9, 60)) if x not in used)
        elif k == 'login':
            conns.setdefault(d['id'], {})['password'] = (n.get('password') or '') + '1'
    return conns, points, found, site


def build(d, name=''):
    """-> (task or None, problems). The task is complete and has a hash as its id."""
    c = clean(d)
    bad = problems(c)
    if bad:
        return None, bad
    from . import tasks as T
    raw = json.dumps([VERSION, name, c], ensure_ascii=False, sort_keys=True)
    t = {'id': PREFIX + hashlib.sha256(raw.encode()).hexdigest()[:16], 'name': name or _tr('数据采集'), 'desc': '', 'level': 2, 'intro': '', 'hints': [], 'own': True, 'devices': c['devices'], 'points': []}
    regs = {}
    for p in c['points']:
        typ = F.device_type(next(x for x in c['devices'] if x['id'] == p['dev'])['type'])
        s = next(s for s in signals(typ) if s['reg'] == p['reg'] and s.get('bit') == p.get('bit'))
        regs[p['name']] = next(r for r in typ['regs'] if r['key'] == p['reg'])
        t['points'].append({'key': p['name'], **p, 'label': s['label'], 'unit': s['unit']})
    script = []
    for i, x in enumerate(c['devices']):                       # let things move while it is graded: a value that never changes proves nothing
        ops = F.MODELS[F.device_type(x['type'])['model']].ops
        for a, b in (('stop', 'start'), ('door_open', 'door_close'), ('valve_open', 'valve_close')):
            if a in ops and b in ops:
                script += [[16 + 2 * i, x['id'], a], [34 + 2 * i, x['id'], b]]
                break
    if c['upload']:
        u = c['upload']
        t['platform'] = {'label': _tr('数据平台'), 'net': {'ip': '10.20.0.15', 'port': 1883, 'client': 'gw-line-01', 'user': 'line-01', 'password': 'Up-2750', 'topic': 'v1/gw-line-01/telemetry'}, 'every_s': u['every_s']}
        if u['hold_h']:
            n = 6 * u['every_s']                               # cut for six intervals, at least half a minute, then time to send what was kept
            n = max(30, n)
            t['platform']['hold_h'] = u['hold_h']
            script += [[18, 'wan', 'off'], [18 + n, 'wan', 'on']]
            t['run_s'] = 18 + n + max(27, 3 * u['every_s'])
        else:
            t['run_s'] = max(60, 8 * u['every_s'])
    t['script'] = sorted(script, key=lambda x: x[0])
    if c['begin'] == 'given':
        conns, points, found, site = _wrong(c, regs)
        t['start'] = {**({'conns': conns} if conns else {}), **({'points': points} if points else {}), **({'up': None} if c['upload'] else {})}
        if c['faults']:
            t.update(found=found, fix={'site': site}, broken=[p['name'] for p in t['points']])
            sc = {'daq_task': t, 'scoring': {'rules': []}}
            r = T.score(sc, {'daq': T.start_work(t)})
            t['broken'] = [p['name'] for p in r['points'] if not (p['ok'] and p['period_ok'])]
            for f in c['faults']:
                hit = [f['point']] if 'point' in f else [p['name'] for p in c['points'] if p['dev'] == f['dev']]
                if not set(hit) & set(t['broken']):
                    bad.append(_tr('故障"{k}"看不出影响：{x} 的数还是对的', k=_tr(FAULTS[f['kind']]), x=f.get('point') or next(x['label'] for x in c['devices'] if x['id'] == f['dev'])))
            if bad:
                return None, bad
    r = T.score({'daq_task': t, 'scoring': {'rules': T.rules(t)}}, {'daq': T.full_work({'daq_task': t})['daq']})
    if r['score'] < r['max']:
        return None, [_tr('参考做法只得 {a} 分：{x}', a=round(r['score']), x='; '.join(d_['desc'] for d_ in r['details'] if not d_['ok'])[:200])]
    return t, []


_done: dict = {}           # lessons that have been put on disk: hash of the definition -> scene id


def ensure(lesson):
    """The task file of a lesson with a definition exists afterwards, and the lesson points to it. -> problems"""
    d, name = lesson.get('daq'), str(lesson.get('title') or '')[:60]
    k = hashlib.sha256(json.dumps([VERSION, name, d], ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()
    sid = _done.get(k)
    if sid and os.path.isfile(os.path.join(folder(), sid[4:] + '.json')):
        lesson['scene'] = sid
        return []
    t, bad = build(d, name)
    if t is None:
        lesson['scene'] = 'daq_' + PREFIX + 'none'             # not a task yet: the editor says what is missing
        return bad
    p = os.path.join(folder(), t['id'] + '.json')
    if not os.path.isfile(p):
        os.makedirs(folder(), exist_ok=True)
        tmp = f'{p}.{os.getpid()}.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(t, f, ensure_ascii=False)
        os.replace(tmp, p)
    lesson['scene'] = _done[k] = 'daq_' + t['id']
    return []


def ensure_all(course):
    """Every lesson of a loaded course (published, copied or from a course package) that has a definition of its own."""
    for ch in (course or {}).get('chapters') or []:
        for l in ch.get('lessons') or []:
            if isinstance(l, dict) and l.get('kind') == 'cell' and isinstance(l.get('daq'), dict):
                ensure(l)
    return course


def path_of(tid):
    return os.path.join(folder(), os.path.basename(str(tid)) + '.json') if re.match(r'^u_[0-9a-f]{16}$', str(tid)) else ''


def localize(t):
    """Meaning and unit of the points in the current language (the file has them as written in the device library)."""
    if t.get('platform'):
        t['platform']['label'] = _tr('数据平台')
    dev = {d['id']: d['type'] for d in t['devices']}
    for p in t['points']:
        s = next((s for s in signals(F.device_type(dev[p['dev']], translated=True)) if s['reg'] == p['reg'] and s.get('bit') == p.get('bit')), None)
        if s:
            p.update(label=s['label'], unit=s['unit'])
    return t
