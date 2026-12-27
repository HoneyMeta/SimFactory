"""HTTP API of the circuit parts in control cells (registered by server.py next to control/api.py).

Every route takes ?comp=<circuit part id> (or "comp" in the body); without it the first circuit part of the cell is used.

  GET    /api/circuit/library                               netlists on the search path (open examples + add-on machines)
  GET    /api/circuit/netlists/{nid}                        one netlist with cross references (not for students)
  GET    /api/circuit/scenes                                circuit lessons 'circuit_<id>' (not for students)
  GET    /api/p/{pid}/cells/{bid}/circuit                   {comp, comps, netlist (translated, + xref, terminals), state, labels}
  GET    /api/p/{pid}/cells/{bid}/circuit/state             live state (devices, contacts, energised nodes, machine strip, event seq)
  POST   /api/p/{pid}/cells/{bid}/circuit/operate           {dev, action, value?, hold?}     press / release / on / off / toggle / select / reset / push / actuate
  POST   /api/p/{pid}/cells/{bid}/circuit/measure           {a, b, mode: acv|dcv|ohm|cont}
  POST   /api/p/{pid}/cells/{bid}/circuit/power             {on, source?}                    source: one source of several (default main)
  POST   /api/p/{pid}/cells/{bid}/circuit/lockout           {on, tag, source?}
  POST   /api/p/{pid}/cells/{bid}/circuit/meter             {swap: true}                     a working multimeter from the tool store
  POST   /api/p/{pid}/cells/{bid}/circuit/cabinet           {open}
  POST   /api/p/{pid}/cells/{bid}/circuit/repair            {target, action, value?}
  POST   /api/p/{pid}/cells/{bid}/circuit/wires             {from, to, no?, via?}            add a wire (kept in the part's params.edits)
  DELETE /api/p/{pid}/cells/{bid}/circuit/wires/{wid}                                          remove a wire
  GET    /api/p/{pid}/cells/{bid}/circuit/events?since=&limit=                                 event log (actions, measurements, safety events)
  POST   /api/p/{pid}/cells/{bid}/circuit/check             {tests?: bool}                   wiring check against the reference netlist
  POST   /api/p/{pid}/cells/{bid}/circuit/reset             {wiring?: bool}                  devices back to rest (wiring=true: drop the edits too)
  GET    /api/p/{pid}/cells/{bid}/circuit/faults            active faults, kinds, fault points    teacher / engineer / admin
  POST   /api/p/{pid}/cells/{bid}/circuit/faults            {kind, target, b?} | {point}         teacher / engineer / admin
  DELETE /api/p/{pid}/cells/{bid}/circuit/faults[?id=]                                            teacher / engineer / admin
  POST   /api/p/{pid}/cells/{bid}/circuit/flags             {energised: bool}                    teacher / engineer / admin
  POST   /api/p/{pid}/cells/{bid}/circuit/io_layer          {on: bool, style?: pnp|npn}          teacher / engineer / admin: the PLC I/O
                                                                                                  wiring diagram of the cell on / off
Students reach only their own sandboxes (teach.guard); fault routes refuse students here.
While a circuit work order runs on the sandbox (teach/workorder.py), the panel's operations, measurements, power switching and lockout go
into the work order's event log, and students cannot repair, rewire, reset or wiring-check here (the work order's "fix" does the repair).
"""
from __future__ import annotations

import copy

from fastapi import Body, HTTPException, Request

from ..i18n import _tr, content
from . import faults as F
from . import netlist as N

STAFF = ('teacher', 'engineer', 'admin', 'orgadmin')


def _user(request):
    return getattr(request.state, 'user', None) or {}


def _need(request, staff=False):
    u = _user(request)
    role = u.get('role')
    if staff:
        if role not in STAFF:
            raise HTTPException(403, _tr('当前账号没有这个权限'))
    elif role in (None, 'viewer'):
        raise HTTPException(403, _tr('当前账号没有这个权限'))
    return u


def _actor(request):
    return _user(request).get('username') or None


def _wo_active(pid):
    try:
        from ..teach.workorder import active_run_for_pid
        return bool(active_run_for_pid(pid))
    except Exception:                                    # noqa: BLE001  no teaching database (bare engine, tests)
        return False


def _wo(pid, st, kind, target=None, **data):
    """A panel action into the work order running on this sandbox, if there is one."""
    try:
        from ..teach.workorder import device_event
        return device_event(pid, kind, target=target, sim_t=round(getattr(st.sim, 't', 0.0) or 0.0, 3), **data)
    except Exception:                                    # noqa: BLE001
        return None


def _no_wo(request, pid):
    """Students in a work order repair through the work order (fault point + action), not on the panel."""
    if _user(request).get('role') not in STAFF and _wo_active(pid):
        raise HTTPException(400, _tr('排故工单进行中：修理用工单里的"处理"（选好故障点和处理方法），这里不能修理、改线或复位'))


def _circuit(mgr, pid, bid, comp=None):
    from ..control.api import _cell
    from ..control.sim import CircuitComp
    rt, st = _cell(mgr, pid, bid)
    cands = [c for c in st.sim.comps.values() if isinstance(c, CircuitComp)]
    if comp:
        cands = [c for c in cands if c.id == comp]
    if not cands:
        raise HTTPException(404, _tr('控制单元 {bid} 里没有电气控制电路 {c}', bid=bid, c=comp or ''))
    cc = cands[0]
    if cc.ckt is None:
        raise HTTPException(400, _tr('电路网表加载失败：{e}', e=cc.error))
    return rt, st, cc


def _wiring_task(rt):
    """The wiring task this sandbox was made from (circuit/scenes.py), None for any other plant."""
    from .scenes import get_scene
    return (get_scene((getattr(rt, 'cfg', None) or {}).get('scene')) or {}).get('wiring_task')


def _task(rt, cc):
    """For the panel: a wiring task opens on the sheet to be wired -> {'sheet', 'n'}."""
    tk = _wiring_task(rt)
    if not tk:
        return None
    from .wiring import term_sheet
    ref = cc.base()
    w = next((w for w in ref['wires'] if w['id'] in tk['remove']), None)
    return {'sheet': term_sheet(ref, w['from']) if w else None, 'n': tk['n']}


def _persist(rt, st, cc):
    """Wiring edits go into the part's params (cell definition + model), so they survive a reload."""
    ckt = cc.ckt
    base = cc.base()
    base_ids = {w['id']: w for w in base['wires']}
    add = [{k: v for k, v in w.items() if k in ('id', 'from', 'to', 'no', 'via')} for w in ckt.wires.values() if w['id'] not in base_ids]
    remove = [wid for wid in base_ids if wid not in ckt.wires]
    cc.d.setdefault('params', {})['edits'] = {'add': add, 'remove': remove} if (add or remove) else {}
    cc.p['edits'] = cc.d['params']['edits']
    st.cfg['cell'] = copy.deepcopy(st.cell_def)
    from ..control.api import _model_set_cell
    _model_set_cell(rt.cfg, st.id, st.cell_def)
    rt.dirty = True


def netlist_view(nl, wires=None):
    """The netlist for the schematic: translated texts, terminal lists, coil contact index, sheet zones.
    wires: the circuit's current wires (with the student's edits) instead of the netlist's."""
    d = N.translated(copy.deepcopy(nl))                 # translated() returns the object itself in Chinese: never touch the live netlist
    d.pop('_src', None)
    if wires is not None:
        d['wires'] = [dict(w) for w in wires.values()]
    d['terminals'] = N.terminals(nl)
    d['xref'] = N.xref(nl)
    from . import devices as D
    parts = {}
    for c, x in zip(nl['components'], d['components']):
        p = N.proto(c)
        if p is None:
            continue
        parts[c['id']] = p.parts()
        x['ops'] = p.ops()
        x['cat'] = p.cat
        x['operator'] = bool(p.operator)
        x['std'], x['std_review'] = D.std_code(c['id'], c.get('std'))
        x['std_review'] = bool(x['std_review'] or c.get('review_std'))
    d['parts'] = parts
    return d


def _labels():
    from . import devices as D
    return {'faults': {k: F.label(k) for k in F.KINDS}, 'fault_targets': {k: v[1] for k, v in F.KINDS.items()},
            'repairs': {k: _tr(v) for k, v in F.REPAIR_LABEL.items()}, 'fix': {k: list(v) for k, v in F.FIX.items()},
            'types': {k: _tr(v) for k, v in D.TYPE_LABEL.items()}, 'std': dict(D.STD_CODE)}


def _comps(st):
    from ..control.sim import CircuitComp
    return [{'id': c.id, 'label': c.d.get('label') or c.id, 'netlist': ('(io)' if c.p.get('io_link') else c.p.get('netlist') if isinstance(c.p.get('netlist'), str)
             else '(inline)'), 'error': c.error} for c in st.sim.comps.values() if isinstance(c, CircuitComp)]


def register(app, mgr):
    # ---------------- library ----------------
    @app.get('/api/circuit/library')
    async def circuit_library():
        return N.library()

    @app.get('/api/circuit/netlists/{nid}')
    async def circuit_netlist(nid: str, request: Request):
        _need(request, staff=True)
        try:
            nl = N.load(nid)
        except N.NetlistError as e:
            raise HTTPException(404, str(e)) from e
        return netlist_view(nl)

    @app.get('/api/circuit/scenes')
    async def circuit_scenes(request: Request):
        _need(request, staff=True)
        from . import scenes
        return scenes.list_scenes()

    # ---------------- one circuit part ----------------
    @app.get('/api/p/{pid}/cells/{bid}/circuit')
    async def circuit_get(pid: str, bid: str, request: Request, comp: str = ''):
        rt, st, cc = _circuit(mgr, pid, bid, comp)
        d = {'comp': cc.id, 'comps': _comps(st), 'task': _task(rt, cc), 'netlist': netlist_view(cc.ckt.nl, cc.ckt.wires), 'state': cc.ckt.state(), 'labels': _labels(),
             'staff': _user(request).get('role') in STAFF, 'io_link': cc.link is not None, 'wo': _wo_active(pid)}
        if _user(request).get('role') not in STAFF:
            d['netlist'].pop('fault_points', None)
            d['netlist'].pop('tests', None)
        return d

    @app.get('/api/p/{pid}/cells/{bid}/circuit/state')
    async def circuit_state(pid: str, bid: str, comp: str = ''):
        _, _st, cc = _circuit(mgr, pid, bid, comp)
        return cc.ckt.state()

    @app.post('/api/p/{pid}/cells/{bid}/circuit/operate')
    async def circuit_operate(pid: str, bid: str, request: Request, body: dict = Body(...)):
        _need(request)
        _, st, cc = _circuit(mgr, pid, bid, body.get('comp'))
        act = body.get('action') or 'press'
        err = st.sim.circuit_operate(cc, body.get('dev'), act, body.get('value'), body.get('hold'), actor=_actor(request))
        if err:
            raise HTTPException(400, err)
        if act != 'release':
            _wo(pid, st, 'observe', target=str(body.get('dev') or '')[:60], what='operate', value=act,
                **({'arg': body.get('value')} if body.get('value') is not None else {}))
        d = cc.ckt.devs.get(str(body.get('dev') or ''))
        if act == 'reset' and type(d).__name__ == 'FR' and not d.tripped:        # 7.0 S11: resetting the overload relay (counted)
            _wo(pid, st, 'reset_trip', target=d.id)
        return {'ok': True, 'state': cc.ckt.state()}

    @app.post('/api/p/{pid}/cells/{bid}/circuit/measure')
    async def circuit_measure(pid: str, bid: str, request: Request, body: dict = Body(...)):
        _need(request)
        _, st, cc = _circuit(mgr, pid, bid, body.get('comp'))
        r = cc.ckt.measure(body.get('a'), body.get('b'), body.get('mode') or 'acv', actor=_actor(request))
        if r.get('error'):
            raise HTTPException(400, r['error'])
        _wo(pid, st, 'observe', target=f"{r['a']} {r['b']}"[:60], what='measure', mode=r['mode'], value=r['display'])
        if r.get('violation'):                          # ohms on a live circuit: a safety violation of the work order
            _wo(pid, st, 'safety', target=f"{r['a']} {r['b']}"[:60], code=r['violation'])
        else:                                           # checking the meter, testing for dead at a point, the drive's DC link
            from .wofaults import measure_events
            for kind, tgt, data in measure_events(cc.ckt, r):
                _wo(pid, st, kind, target=tgt, **data)
        return r

    @app.post('/api/p/{pid}/cells/{bid}/circuit/power')
    async def circuit_power(pid: str, bid: str, request: Request, body: dict = Body(...)):
        _need(request)
        _, st, cc = _circuit(mgr, pid, bid, body.get('comp'))
        src = str(body.get('source') or '') or None
        err = cc.ckt.power(bool(body.get('on')), actor=_actor(request), source=src)
        if err:
            if cc.ckt.locks.get(src or 'main') and body.get('on'):        # switching on a locked-out supply (refused, but it counts)
                _wo(pid, st, 'safety', code='power_on_locked')
            raise HTTPException(400, err)
        _wo(pid, st, 'power', on=bool(body.get('on')), **({'source': src} if src and src != 'main' else {}))
        return {'ok': True, 'state': cc.ckt.state()}

    @app.post('/api/p/{pid}/cells/{bid}/circuit/lockout')
    async def circuit_lockout(pid: str, bid: str, request: Request, body: dict = Body(...)):
        _need(request)
        _, st, cc = _circuit(mgr, pid, bid, body.get('comp'))
        src = str(body.get('source') or '') or None
        err = cc.ckt.lockout(bool(body.get('on')), body.get('tag') or _actor(request) or '', actor=_actor(request), source=src)
        if err:
            raise HTTPException(400, err)
        _wo(pid, st, 'tag', on=bool(body.get('on')), **({'source': src} if src and src != 'main' else {}))
        return {'ok': True, 'state': cc.ckt.state()}

    @app.post('/api/p/{pid}/cells/{bid}/circuit/meter')
    async def circuit_meter(pid: str, bid: str, request: Request, body: dict = Body(default={})):
        """7.0 S11: fetch a working multimeter (the one in hand failed its check on the known live point)."""
        _need(request)
        _, st, cc = _circuit(mgr, pid, bid, body.get('comp'))
        cc.ckt.swap_meter(actor=_actor(request))
        _wo(pid, st, 'tester_swap')
        return {'ok': True, 'state': cc.ckt.state()}

    @app.post('/api/p/{pid}/cells/{bid}/circuit/cabinet')
    async def circuit_cabinet(pid: str, bid: str, request: Request, body: dict = Body(...)):
        _need(request)
        _, _st, cc = _circuit(mgr, pid, bid, body.get('comp'))
        cc.ckt.open_cabinet(bool(body.get('open')), actor=_actor(request))
        return {'ok': True}

    @app.post('/api/p/{pid}/cells/{bid}/circuit/repair')
    async def circuit_repair(pid: str, bid: str, request: Request, body: dict = Body(...)):
        _need(request)
        _no_wo(request, pid)
        _, _st, cc = _circuit(mgr, pid, bid, body.get('comp'))
        return cc.ckt.repair(body.get('target'), body.get('action'), body.get('value'), actor=_actor(request))

    @app.post('/api/p/{pid}/cells/{bid}/circuit/wires')
    async def circuit_wire_add(pid: str, bid: str, request: Request, body: dict = Body(...)):
        _need(request)
        _no_wo(request, pid)
        rt, st, cc = _circuit(mgr, pid, bid, body.get('comp'))
        w, err = cc.ckt.add_wire(body.get('from'), body.get('to'), body.get('no'), body.get('via'), actor=_actor(request))
        if err:
            raise HTTPException(400, err)
        _persist(rt, st, cc)
        return {'ok': True, 'wire': w}

    @app.delete('/api/p/{pid}/cells/{bid}/circuit/wires/{wid}')
    async def circuit_wire_del(pid: str, bid: str, wid: str, request: Request, comp: str = ''):
        _need(request)
        _no_wo(request, pid)
        rt, st, cc = _circuit(mgr, pid, bid, comp)
        err = cc.ckt.remove_wire(wid, actor=_actor(request))
        if err:
            raise HTTPException(400, err)
        _persist(rt, st, cc)
        return {'ok': True}

    @app.get('/api/p/{pid}/cells/{bid}/circuit/events')
    async def circuit_events(pid: str, bid: str, request: Request, since: int = 0, limit: int = 500, comp: str = ''):
        _, _st, cc = _circuit(mgr, pid, bid, comp)
        ev = cc.ckt.events_since(since, max(1, min(2000, limit)))
        if _user(request).get('role') not in STAFF:            # students do not see what was injected
            ev = [e for e in ev if e['kind'] not in ('fault_inject', 'fault_clear')]
        src = cc.ckt.nl.get('_src')                       # 7.0 S11: other workers' names on their tags, in the request language
        ev = [dict(e, **{k: content(e[k], src) for k in ('tag', 'owner') if isinstance(e.get(k), str)}) if ('tag' in e or 'owner' in e) else e for e in ev]
        return {'seq': cc.ckt.eseq, 't': round(cc.ckt.t, 3), 'events': ev}

    @app.post('/api/p/{pid}/cells/{bid}/circuit/check')
    async def circuit_check(pid: str, bid: str, request: Request, body: dict = Body(default={})):
        _need(request)
        _no_wo(request, pid)
        _, _st, cc = _circuit(mgr, pid, bid, body.get('comp'))
        from . import wiring
        ref = cc.base()
        r = wiring.check(ref, cc.ckt.nl | {'wires': list(cc.ckt.wires.values())}, run_tests=body.get('tests', True))
        cc.ckt.ev('wiring_check', ok=r['ok'], equivalent=r['equivalent'], missing=len(r['missing']), extra=len(r['extra']),
                  tests_ok=r.get('tests_ok'), actor=_actor(request))
        return r

    @app.post('/api/p/{pid}/cells/{bid}/circuit/reset')
    async def circuit_reset(pid: str, bid: str, request: Request, body: dict = Body(default={})):
        _need(request)
        _no_wo(request, pid)
        rt, st, cc = _circuit(mgr, pid, bid, body.get('comp'))
        if body.get('wiring'):
            _need(request, staff=True)
            tk = _wiring_task(rt)                         # a wiring task goes back to its start (its wires missing), not to the finished drawing
            cc.d.setdefault('params', {})['edits'] = {'add': [], 'remove': list(tk['remove'])} if tk else {}
            cc.p['edits'] = cc.d['params']['edits']
            faults, tags = cc.ckt.fault_list(), dict(cc.tags)
            cc.init()
            for f in faults:                              # faults stay
                cc.ckt.inject(f['kind'], f['target'], b=f.get('b'), symptom=f.get('symptom'))
            cc.tags = tags
            _persist(rt, st, cc)
        else:
            cc.ckt.reset_state()
        cc.ckt.ev('reset', wiring=bool(body.get('wiring')) or None, actor=_actor(request))
        return {'ok': True, 'state': cc.ckt.state()}

    # ---------------- staff only ----------------
    @app.get('/api/p/{pid}/cells/{bid}/circuit/faults')
    async def circuit_faults(pid: str, bid: str, request: Request, comp: str = ''):
        _need(request, staff=True)
        _, _st, cc = _circuit(mgr, pid, bid, comp)
        src = cc.ckt.nl.get('_src')                       # fault-point symptoms in the request language (content map of the netlist)
        return {'active': content(cc.ckt.fault_list(), src), 'kinds': [{'kind': k, 'label': F.label(k), 'target': v[1]} for k, v in F.KINDS.items()],
                'points': content(cc.ckt.nl.get('fault_points') or [], src)}

    @app.post('/api/p/{pid}/cells/{bid}/circuit/faults')
    async def circuit_fault_add(pid: str, bid: str, request: Request, body: dict = Body(...)):
        _need(request, staff=True)
        rt, _st, cc = _circuit(mgr, pid, bid, body.get('comp'))
        if body.get('point') is not None:
            kind = f"circuit:point@{body['point']}"
        else:
            kind = f"circuit:{body.get('kind')}@{body.get('target') or ''}" + (f"|{body['b']}" if body.get('b') else '')
        err = cc.inject(kind, actor=_actor(request))
        if err:
            raise HTTPException(400, err)
        rt.plant.log(bid, 'fault', _tr('电路故障：{c} {k}', c=cc.id, k=kind), comp=cc.id, fault=kind)
        return {'ok': True, 'active': cc.ckt.fault_list()}

    @app.delete('/api/p/{pid}/cells/{bid}/circuit/faults')
    async def circuit_fault_clear(pid: str, bid: str, request: Request, id: str = '', comp: str = ''):   # noqa: A002
        _need(request, staff=True)
        rt, _st, cc = _circuit(mgr, pid, bid, comp)
        cc.ckt.clear(id or None, actor=_actor(request))
        if id:
            cc.tags.pop(id, None)
        else:
            cc.tags.clear()
        rt.plant.log(bid, 'repair', _tr('电路故障已清除'))
        return {'ok': True, 'active': cc.ckt.fault_list()}

    @app.post('/api/p/{pid}/cells/{bid}/circuit/io_layer')
    async def circuit_io_layer(pid: str, bid: str, request: Request, body: dict = Body(...)):
        """The PLC I/O wiring diagram (iodiagram.py) of a control cell on or off: a circuit part generated from the cell's I/O table."""
        _need(request, staff=True)
        import json
        from ..control.api import _cell, _model_set_cell
        from . import iodiagram
        rt, st = _cell(mgr, pid, bid)
        cell = iodiagram.remove_layer(copy.deepcopy(st.cell_def))
        on = bool(body.get('on'))
        if on:
            if not any((e.get('type') or 'BOOL') == 'BOOL' and e.get('addr') for e in cell.get('io') or []):
                raise HTTPException(400, _tr('这个控制单元没有带地址的开关量 I/O，画不出 PLC 接线图'))
            iodiagram.add_layer(cell, {'style': body.get('style') or 'pnp'})
        st.reload(cell)
        _model_set_cell(rt.cfg, st.id, st.cell_def)
        rt.dirty = True
        try:
            from .. import editor_api
            d = editor_api.load_draft(pid)
            if d and _model_set_cell(d['model'], st.id, st.cell_def):
                with open(editor_api.draft_path(pid), 'w', encoding='utf-8') as f:
                    json.dump(d, f, ensure_ascii=False)
        except Exception:                                # noqa: BLE001  the draft is only a convenience
            pass
        rt.plant.log(bid, 'layout', _tr('PLC I/O 接线图：{v}', v=_tr('打开') if on else _tr('关闭')))
        return {'ok': True, 'on': iodiagram.has_layer(st.cell_def), 'comps': _comps(st), 'cell': st.cell_def}

    @app.post('/api/p/{pid}/cells/{bid}/circuit/flags')
    async def circuit_flags(pid: str, bid: str, request: Request, body: dict = Body(...)):
        _need(request, staff=True)
        _, _st, cc = _circuit(mgr, pid, bid, body.get('comp'))
        if 'energised' in body:
            cc.ckt.flags['energised'] = bool(body['energised'])
        cc.ckt.ev('flags', energised=cc.ckt.flags['energised'], actor=_actor(request))
        return {'ok': True, 'flags': dict(cc.ckt.flags)}
