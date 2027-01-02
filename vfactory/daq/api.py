"""HTTP API of the acquisition training (the data acquisition gateway window). Registered in server.py next to the sensor bench API.

  GET  /api/p/{pid}/cells/{bid}/daq                 task, required points, field devices with their manuals, the configuration, live state
  GET  /api/p/{pid}/cells/{bid}/daq/state?since=n&rows=m   live state only: connections, points, frames after n, the instruments' own displays, what the
                                                    platform got after message m
  PUT  /api/p/{pid}/cells/{bid}/daq/work            {conns, points}  take over the whole configuration (the window saves by itself)
  POST /api/p/{pid}/cells/{bid}/daq/check           what is right and wrong per required point, the same run as grading
  POST /api/p/{pid}/cells/{bid}/daq/operate         {dev, op}  operate a device (start / stop, open / close the cold room door)
  POST /api/p/{pid}/cells/{bid}/daq/look            {conn, area, addr, qty}  read a range of registers to look at it, once a second; {}: stop
  POST /api/p/{pid}/cells/{bid}/daq/wan             {on}  cut or connect the line to the outside, where the platform of an upload task is
  POST /api/p/{pid}/cells/{bid}/daq/scan            {conn}  which station numbers answer on the serial port of a connection
Students reach only their own sandboxes (teach.guard). The gateway is part of the cell simulation: no network connection is opened.
"""
from __future__ import annotations

import copy
import json
import zlib

from fastapi import Body, HTTPException, Request

from ..i18n import _tr
from . import codec as C
from . import engine as E
from . import field as F
from . import sessions as N
from . import tasks as T

OPS = {'start': '启动', 'stop': '停止', 'door_open': '开库门', 'door_close': '关库门', 'sp_up': '设定 +1 ℃', 'sp_down': '设定 −1 ℃', 'valve_open': '开进料阀', 'valve_close': '关进料阀',
       'mix_on': '开搅拌', 'mix_off': '停搅拌', 'heat_on': '开加热', 'heat_off': '关加热'}
FIRST = {'CO': 1, 'DI': 10001, 'IR': 30001, 'HR': 40001}         # '4x' notation: the number of the first register of each area


def _need(request):
    u = getattr(request.state, 'user', None) or {}
    if u.get('role') in (None, 'viewer'):
        raise HTTPException(403, _tr('当前账号没有这个权限'))


def _gateway(mgr, pid, bid):
    from ..control.api import _cell
    from .parts import GatewayComp
    rt, st = _cell(mgr, pid, bid)
    g = next((c for c in st.sim.comps.values() if isinstance(c, GatewayComp)), None)
    if g is None or g.task is None:
        raise HTTPException(404, _tr('控制单元 {bid} 里没有数据采集网关', bid=bid))
    return rt, st, g


def addr_text(notation, area, addr):
    """A register address the way the manual of this device writes it."""
    if notation == '4x':
        return f'{FIRST[area] + addr:05d}'
    return f'0x{addr:04X}' if notation == 'hex' else str(addr)


def site_items(d, found):
    """What can be done at a device in a troubleshooting task, as it was found. Offered for every device alike, so it does not tell where the fault is."""
    pr, f, n = T.proto_of(d), (found or {}).get(d['id']) or {}, d.get('net') or {}
    if found is None:
        return []
    if pr == 'mqtt':
        return [{'key': 'battery', 'kind': 'do', 'label': _tr('电池'), 'do': _tr('更换'), 'done': _tr('已更换')}]
    out = [{'key': 'power', 'kind': 'switch', 'label': _tr('电源'), 'value': f.get('power', 1)}]
    if pr == 'modbus_rtu':
        out += [{'key': 'unit', 'kind': 'number', 'label': _tr('站号开关'), 'value': f.get('unit', n.get('unit', 1))}, {'key': 'baud', 'kind': 'baud', 'label': _tr('波特率'), 'value': f.get('baud', n.get('baud', 9600))}]
    if pr != 'opcua':
        out.append({'key': 'module', 'kind': 'do', 'label': _tr('通信模块'), 'do': _tr('重启'), 'done': _tr('已重启')})
    return out


def manual(d, found=None):
    """A device of a task (translated) with the manual of its type: how to reach it and its register map."""
    t = F.device_type(d['type'], translated=True)
    note = t.get('notation') or 'dec0'
    pr = T.proto_of(d)
    more = {}
    if pr == 'opcua':                                            # the address space as the gateway finds it when it browses
        more['space'] = [{'node': r['node'], 'path': r['path'].split('/'), 'dtype': r['dtype'], **{k: r.get(k) for k in ('label', 'unit', 'note', 'enum')}} for r in t['regs']]
    elif pr == 'mqtt':
        more.update(topic=d['net']['topic'], every_s=t.get('every_s') or 2,
                    fields=[{k: r.get(k) for k in ('key', 'path', 'label', 'unit', 'scale', 'note')} for r in t['regs']])
    area, (lo, hi) = next(((a, x[0]) for a, x in (t.get('ranges') or {}).items()), ('HR', (0, 19)))
    if pr not in ('opcua', 'mqtt'):
        more['span'] = {'area': area, 'from': lo, 'to': min(hi, lo + 124)}          # which addresses it has: where the register viewer starts
    book = t.get('book')                                         # what is printed about it, if that is not the register map it really has
    if book:
        more.update(book=book.get('title') or '', ranges=[{**x, 'fc': C.AREAS[x['area']]} for x in book.get('ranges') or []])
    regs = [] if pr in ('opcua', 'mqtt') else [{**{k: r.get(k) for k in ('key', 'label', 'area', 'dtype', 'unit', 'note')}, 'fc': C.AREAS[r['area']], 'addr': addr_text(note, r['area'], r['addr']),
             'n': C.regs_of(r['dtype']), 'order': r.get('order') or 'ABCD', 'scale': r.get('scale') or 1, 'offset': r.get('offset') or 0,
             'enum': r.get('enum'), 'bits': r.get('bit_labels')} for r in (book['regs'] if book else t['regs'])]
    by = {r['key']: r for r in t['regs']}
    return {**more, 'site': site_items(d, found), 'proto': pr, 'id': d['id'], 'label': d['label'], 'type': t['label'], 'desc': t.get('desc') or '', 'notes': t.get('notes') or [], 'net': d.get('net') or {},
            'regs': regs, 'panel': [{'key': k, 'label': by[k]['label'], 'unit': by[k].get('unit') or '', 'dec': by[k].get('dec') or 0, 'enum': by[k].get('enum'),
                                     'bool': by[k]['area'] in C.BIT_AREAS or by[k]['dtype'] == 'Boolean'} for k in t.get('panel') or []],
            'ops': [{'op': o, 'label': _tr(OPS[o])} for o in F.MODELS[t['model']].ops]}


def _seen(body):
    """What the page already has: the number of its last frame and of the last message on the platform."""
    return [body.get(k) if isinstance(body.get(k), int) else 0 for k in ('since', 'rows')]


def state(g, since=0, rows=0):
    out = g.gw.view(since)
    if g.field.plat:
        out['plat'] = {**g.field.plat.view(rows), 'wan': g.field.wan}
    if getattr(g, 'rev_of', None) is not g.gw.work:              # changes when somebody else (a teacher who took over) edited it
        g.rev_of, g.rev = g.gw.work, zlib.crc32(json.dumps(g.gw.work, sort_keys=True).encode())
    out['rev'] = g.rev
    out['devices'] = {}
    for d in g.field.devs.values():
        c = g.gw.lookup(lambda s, d=d: T.conn_fits(s, d))
        out['devices'][d.id] = x = {'power': d.power, 'online': c is not None, 'panel': {x['key']: x['value'] for x in g.field.panel(d)}}
        if c is not None and d.proto == 'opcua':
            x['nodes'] = {n: N.show(d.plain(r)) for n, r in d.nodes.items()}      # what browsing the address space shows, only with a session
    return out


def view(g):
    t = T.load(g.task['id'])
    dev = {d['id']: d['label'] for d in t['devices']}
    return {'task': {'id': t['id'], 'name': t['name'],
                     'points': [{**{k: p.get(k) for k in ('key', 'name', 'dev', 'label', 'unit', 'period_ms')}, 'dev_label': dev.get(p['dev'])} for p in t['points']]},
            'faults': bool(t.get('broken')), 'platform': t.get('platform') and {**t['platform'], 'epoch': g.field.epoch}, 'devices': [manual(d, (t.get('found') or {}) if t.get('broken') else None) for d in t['devices']], 'work': g.gw.work, 'state': state(g),
            'options': {'bauds': list(E.BAUDS), 'orders': list(C.ORDERS), 'dtypes': list(C.DTYPES), 'coms': sorted({'COM1', 'COM2'} | {d['net']['com'] for d in t['devices'] if 'com' in d['net']}),
                        'max_conns': E.MAX_CONNS, 'max_points': E.MAX_POINTS}}


def _persist(rt, st, pid):
    """The configuration goes into the station, the model and the editor's draft, so a later save does not undo it."""
    from ..control.api import _model_set_cell
    st.cfg['cell'] = copy.deepcopy(st.cell_def)
    if hasattr(st, '_cell_key'):
        from ..models.cell import _key
        st._cell_ref = st.cfg['cell']
        st._cell_key = _key(st._cell_ref)
    _model_set_cell(rt.cfg, st.id, st.cell_def)
    rt.dirty = True
    try:
        from .. import editor_api
        d = editor_api.load_draft(pid)
        if d and _model_set_cell(d['model'], st.id, st.cell_def):
            with open(editor_api.draft_path(pid), 'w', encoding='utf-8') as f:
                json.dump(d, f, ensure_ascii=False)
    except Exception:                                    # noqa: BLE001  the draft is only a convenience
        pass


def register(app, mgr):
    @app.get('/api/p/{pid}/cells/{bid}/daq')
    async def daq_get(pid: str, bid: str, request: Request):
        _need(request)
        return view(_gateway(mgr, pid, bid)[2])

    @app.get('/api/p/{pid}/cells/{bid}/daq/state')
    async def daq_state(pid: str, bid: str, request: Request, since: int = 0, rows: int = 0):
        _need(request)
        return state(_gateway(mgr, pid, bid)[2], since, rows)

    @app.put('/api/p/{pid}/cells/{bid}/daq/work')
    async def daq_work(pid: str, bid: str, request: Request, body: dict = Body(...)):
        _need(request)
        rt, st, g = _gateway(mgr, pid, bid)
        w = E.clean(body)
        g.load(w)
        T.set_work(st.cell_def, w)
        _persist(rt, st, pid)
        return {'work': w, 'state': state(g, *_seen(body))}

    @app.post('/api/p/{pid}/cells/{bid}/daq/check')
    def daq_check(pid: str, bid: str, request: Request):         # sync: runs in a worker thread, one check takes about 0.1 s
        _need(request)
        g = _gateway(mgr, pid, bid)[2]
        r = T.score(T.get_scene(T.PREFIX + g.task['id']), {'daq': copy.deepcopy(g.gw.work)})
        return {k: r[k] for k in ('score', 'max', 'details', 'points', 'stats')}

    @app.post('/api/p/{pid}/cells/{bid}/daq/look')
    async def daq_look(pid: str, bid: str, request: Request, body: dict = Body(...)):
        _need(request)
        g = _gateway(mgr, pid, bid)[2]
        g.gw.watch(body if body.get('conn') else None)
        return state(g, *_seen(body))

    @app.post('/api/p/{pid}/cells/{bid}/daq/scan')
    async def daq_scan(pid: str, bid: str, request: Request, body: dict = Body(...)):
        _need(request)
        return {'found': _gateway(mgr, pid, bid)[2].gw.scan(str(body.get('conn') or ''))}

    @app.post('/api/p/{pid}/cells/{bid}/daq/wan')
    async def daq_wan(pid: str, bid: str, request: Request, body: dict = Body(...)):
        _need(request)
        rt, st, g = _gateway(mgr, pid, bid)
        if not g.field.plat:
            raise HTTPException(400, _tr('这个任务没有要上传的平台'))
        g.field.wan = bool(body.get('on'))
        rt.plant.log(bid, 'daq', _tr('外网接通') if g.field.wan else _tr('外网断开'))
        return state(g, *_seen(body))

    @app.post('/api/p/{pid}/cells/{bid}/daq/operate')
    async def daq_operate(pid: str, bid: str, request: Request, body: dict = Body(...)):
        _need(request)
        rt, st, g = _gateway(mgr, pid, bid)
        d, op = g.field.devs.get(str(body.get('dev') or '')), str(body.get('op') or '')
        if d is None or op not in d.model.ops:
            raise HTTPException(400, _tr('这台设备没有这个操作'))
        d.model.operate(op)
        rt.plant.log(bid, 'daq', _tr('{d}：{op}', d=d.d['label'], op=_tr(OPS[op])))
        return state(g, *_seen(body))
