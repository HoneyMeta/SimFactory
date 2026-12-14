"""HTTP API of the drive (vfactory/drive). Registered in server.py next to the circuit API.

  GET  /api/drive/dialects                              parameter tables, fault codes, keys (texts translated)
  GET  /api/drive/xref            [?format=csv]         cross-reference table generic / Siemens-style / Mitsubishi-style (CSV download)
  GET  /api/drive/tasks                                 the six drive tasks (scenes drive_*)                       teacher / engineer / admin
  GET  /api/p/{pid}/cells/{bid}/drive[?comp=]           keypad view, monitor values, parameters, fault history of one drive part
  POST /api/p/{pid}/cells/{bid}/drive/key               {comp, key, n?}       a keypad key
  POST /api/p/{pid}/cells/{bid}/drive/param             {comp, id, value}     write a parameter from the parameter list (same rules as the keypad)
  POST /api/p/{pid}/cells/{bid}/drive/dialect           {comp, dialect}       switch the parameter dialect (task start state of that dialect)
Students reach only their own sandboxes (teach.guard). Parameter changes go into the part's params (cell definition + model).
"""
from __future__ import annotations

import copy
import csv
import io

from fastapi import Body, HTTPException, Request
from fastapi.responses import Response

from ..i18n import _tr
from . import dialects as DL
from . import keypad as KP

STAFF = ('teacher', 'engineer', 'admin', 'orgadmin')


def _user(request):
    return getattr(request.state, 'user', None) or {}


def _need(request, staff=False):
    role = _user(request).get('role')
    if (staff and role not in STAFF) or role in (None, 'viewer'):
        raise HTTPException(403, _tr('当前账号没有这个权限'))


def _drive(mgr, pid, bid, comp=None):
    from ..control.api import _cell
    from .parts import VfdComp
    rt, st = _cell(mgr, pid, bid)
    cands = [c for c in st.sim.comps.values() if isinstance(c, VfdComp)]
    if comp:
        cands = [c for c in cands if c.id == comp]
    if not cands:
        raise HTTPException(404, _tr('控制单元 {bid} 里没有变频器 {c}', bid=bid, c=comp or ''))
    return rt, st, cands[0]


def persist(rt, st, comp):
    """The drive's dialect and parameter values go into the part params (cell definition + model), so they survive a reload."""
    if st is None or comp is None:
        return
    d = comp.drive
    p = comp.d.setdefault('params', {})
    p['dialect'] = d.dialect
    p['pv'] = dict(d.pv)
    p['pu'] = bool(d.pu)
    comp.p.update(dialect=d.dialect, pv=p['pv'], pu=p['pu'])
    try:
        st.cfg['cell'] = copy.deepcopy(st.cell_def)
        from ..control.api import _model_set_cell
        _model_set_cell(rt.cfg, st.id, st.cell_def)
        rt.dirty = True
    except Exception:                                   # noqa: BLE001  a sandbox without a model: the live drive is enough
        return
    # The running cell already holds this state (only the drive's own parameters moved into its params): mark the new definition
    # as the current one, or the cell station would hot-reload it (new CellSim) and the running drive and motor would stop.
    if hasattr(st, '_cell_key'):
        from ..models.cell import _key
        st._cell_ref = st.cfg.get('cell')
        st._cell_key = _key(st._cell_ref)


def _param_rows(d):
    vis = set(DL.visible(d.dialect, d.pv))
    out = []
    for sp in DL.table(d.dialect):
        if sp.get('hidden'):
            continue
        r = {'id': sp['id'], 'name': _tr(sp['name']), 'unit': sp.get('unit') or '', 'value': d.pv.get(sp['id']), 'default': sp['default'],
             'visible': sp['id'] in vis, 'run': bool(sp.get('run')), 'review': bool(sp.get('review'))}
        if 'opts' in sp:
            r['opts'] = [{'v': k, 'label': _tr(v)} for k, v in sp['opts'].items()]
        else:
            r.update(lo=sp['lo'], hi=sp['hi'], step=sp['step'])
        if sp.get('needs'):
            r['needs'] = sp['needs']
        out.append(r)
    return out


def drive_view(comp, full=True):
    d = comp.drive
    v = KP.view(d)
    v['msg_text'] = _tr(KP.MSG[v['msg']]) if v.get('msg') in KP.MSG else ''
    if v.get('param'):
        v['param'] = dict(v['param'], name=_tr(v['param']['name']),
                          opts={k: _tr(x) for k, x in v['param']['opts'].items()} if v['param'].get('opts') else None)
    out = {'comp': comp.id, 'label': comp.d.get('label') or comp.id, 'dialect': d.dialect, 'keypad': v, 'stats': d.stats(),
           'mode': d.c.get('mode'), 'fault': dict(d.fault_info) if d.fault else None,
           'fault_name': _tr(DL.FAULT_NAME[d.fault]) if d.fault else '',
           'history': [dict(h, name=_tr(DL.FAULT_NAME.get(h['kind'], h['kind']))) for h in d.history],
           'terminals': {'di': list(d.di), 'di_fn': [x if not isinstance(x, tuple) else f'{x[0]}{x[1]}' for x in d.c['di']],
                         'di_label': [_tr(x) for x in DL.di_labels(d.dialect, d.pv)],
                         'ai': list(d.ai), 'ro': d.relay('ro'), 'do': d.relay('do'), 'ao': round(d.ao(), 4)},
           'has_starts': bool(comp.p.get('starts')),
           'src_text': [_tr(x) for x in DL.src_labels(d.dialect, d.c)]}
    if full:
        out['params'] = _param_rows(d)
    return out


def xref_csv():
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([_tr('功能'), _tr(DL.DIALECT_LABEL['generic']), _tr(DL.DIALECT_LABEL['siemens']), _tr(DL.DIALECT_LABEL['mitsubishi'])])
    for r in DL.xref_rows():
        w.writerow([_tr(r['label'])] + [_tr(r[d]) for d in DL.DIALECTS])
    return '﻿' + buf.getvalue()


def register(app, mgr):
    @app.get('/api/drive/dialects')
    async def drive_dialects():
        return {'dialects': [{'id': k, 'label': _tr(DL.DIALECT_LABEL[k])} for k in DL.DIALECTS],
                'faults': {k: _tr(v) for k, v in DL.FAULT_NAME.items()}, 'codes': DL.FAULT_CODE, 'keys': KP.KEYS,
                'tables': {k: [dict(p, name=_tr(p['name']), opts={str(a): _tr(b) for a, b in p['opts'].items()} if 'opts' in p else None)
                               for p in DL.table(k) if not p.get('hidden')] for k in DL.DIALECTS}}

    @app.get('/api/drive/xref')
    async def drive_xref(format: str = ''):
        if format == 'csv':
            return Response(xref_csv(), media_type='text/csv; charset=utf-8',
                            headers={'Content-Disposition': 'attachment; filename="drive-parameters.csv"'})
        return [dict(r, label=_tr(r['label']), **{d: _tr(r[d]) for d in DL.DIALECTS}) for r in DL.xref_rows()]

    @app.get('/api/drive/tasks')
    async def drive_tasks(request: Request):
        _need(request, staff=True)
        from . import tasks
        return tasks.list_scenes()

    @app.get('/api/p/{pid}/cells/{bid}/drive')
    async def drive_get(pid: str, bid: str, request: Request, comp: str = ''):
        _need(request)
        _rt, st, c = _drive(mgr, pid, bid, comp)
        from .parts import VfdComp
        d = drive_view(c)
        d['comps'] = [{'id': x.id, 'label': x.d.get('label') or x.id} for x in st.sim.comps.values() if isinstance(x, VfdComp)]
        return d

    @app.post('/api/p/{pid}/cells/{bid}/drive/key')
    async def drive_key(pid: str, bid: str, request: Request, body: dict = Body(...)):
        _need(request)
        rt, st, c = _drive(mgr, pid, bid, body.get('comp'))
        before = c.drive.state()
        c.keypad(str(body.get('key') or ''), body.get('n') or 1)
        if c.drive.state() != before:
            persist(rt, st, c)
        return drive_view(c, full=bool(body.get('full')))

    @app.post('/api/p/{pid}/cells/{bid}/drive/param')
    async def drive_param(pid: str, bid: str, request: Request, body: dict = Body(...)):
        _need(request)
        rt, st, c = _drive(mgr, pid, bid, body.get('comp'))
        err = c.drive.set_param(str(body.get('id') or ''), body.get('value'), src='panel')
        if err:
            raise HTTPException(400, _tr(KP.MSG.get(err, err)))
        persist(rt, st, c)
        return drive_view(c)

    @app.post('/api/p/{pid}/cells/{bid}/drive/dialect')
    async def drive_dialect(pid: str, bid: str, request: Request, body: dict = Body(...)):
        _need(request)
        rt, st, c = _drive(mgr, pid, bid, body.get('comp'))
        dl = str(body.get('dialect') or '')
        if c.drive.out:
            raise HTTPException(400, _tr(KP.MSG['running']))
        if c.drive.set_dialect(dl):
            raise HTTPException(400, _tr(KP.MSG['no_dialect']))
        start = (c.p.get('starts') or {}).get(dl) or {}
        for k, v in start.items():
            c.drive.set_param(k, v, src='start', force=True)
        c.drive.log = [e for e in c.drive.log if e.get('src') != 'start']
        persist(rt, st, c)
        return drive_view(c)
