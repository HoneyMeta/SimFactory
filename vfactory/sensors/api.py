"""HTTP API of the sensor bench (7.0 S9). Registered in server.py next to the drive API.

  GET  /api/sensors/models                          part numbers (labels translated)
  GET  /api/p/{pid}/cells/{bid}/sensors             stations of the cell: job, choices, current settings, live state (sensor output
                                                    lamp, stability lamp, the PLC input as the PLC reads it, distance to the part)
  POST /api/p/{pid}/cells/{bid}/sensors             {comp, model?, range?, gap?, mode?, nc?, out?}  change one station
Students reach only their own sandboxes (teach.guard). A change goes into the cell definition (and the model): the cell is rebuilt
with the new sensor, the PLC keeps running its program.
"""
from __future__ import annotations

import copy
import json

from fastapi import Body, HTTPException, Request

from ..i18n import _tr, content
from . import bench as B
from . import models as M

REASON = {'station': '没有这个传感器工位：{v}', 'field': '这个工位不能改这一项：{v}', 'model': '这个工位不能选这个型号：{v}',
          'range': '检测距离要在 0 到 {v} m 之间', 'gap': '安装间隙要在 0 到 {v} m 之间', 'mode': '亮通 / 暗通只能是 L 或 D：{v}',
          'out': '输出类型只能是 PNP 或 NPN：{v}'}


def _user(request):
    return getattr(request.state, 'user', None) or {}


def _need(request):
    if _user(request).get('role') in (None, 'viewer'):
        raise HTTPException(403, _tr('当前账号没有这个权限'))


def model_rows(ids=None):
    return [{'id': k, 'label': _tr(m['label']), 'type': m['type'], 'kind': M.KINDS[m['type']], 'range_max': m.get('range_max'),
             'rated': m.get('rated')} for k, m in M.MODELS.items() if ids is None or k in ids]


def view(st):
    """The bench of a running cell station."""
    sim = st.sim
    cell = st.cell_def
    try:
        ins = st.inputs_last or sim.inputs()
    except Exception:                                   # noqa: BLE001
        ins = {}
    io = {e.get('comp'): e for e in sim.io if e.get('dir') == 'in' and e.get('signal') == 'detect'}
    out = []
    for s in B.stations(cell):
        cid = str(s['comp'])
        c = next((x for x in cell.get('components') or [] if str(x.get('id')) == cid), None)
        if c is None:
            continue
        comp = sim.comps.get(cid)
        e = io.get(cid) or {}
        kind = M.KINDS.get(c.get('type'))
        live = {'led': bool(comp.sig.get('detect')) if comp is not None else False, 'det': bool(getattr(comp, 'det', False)),
                'input': bool(ins.get(e.get('name'))) if e.get('name') else None}
        if kind == 'diffuse' and comp is not None:
            live['stable'] = bool(getattr(comp, 'stable', True))
            live['gain'] = round(float(getattr(comp, 'gain', 0.0)), 2)
        if kind == 'prox' and comp is not None and getattr(comp, 'd_min', None) is not None and comp.d_min <= 0.05:
            live['dist'] = round(comp.d_min, 5)         # a part right in front (parts further along the axis are not 'in front')
        row = {'comp': cid, 'label': content(c.get('label') or cid), 'job': content(s.get('job') or ''), 'kind': kind,
               'fields': list(s.get('fields', ['model']) or []), 'models': model_rows(s.get('models') or None), 'set': B.settings(c),
               'io': e.get('name'), 'addr': e.get('addr'), 'live': live,
               'def': {'type': c.get('type'), 'pos': c.get('pos'), 'rot': c.get('rot', 0), 'params': c.get('params') or {}}}
        if kind == 'prox':
            row['gap_max'] = float(s.get('gap_max') or 0.02)
        if comp is not None and hasattr(comp, 'pulses'):
            row['stats'] = {'pulses': comp.pulses, 'hits': comp.hits, 'chatter': comp.chatter}
        out.append(row)
    from ..circuit import iodiagram
    return {'stations': out, 'layer': iodiagram.has_layer(cell)}


def register(app, mgr):
    @app.get('/api/sensors/models')
    async def sensor_models():
        return model_rows()

    @app.get('/api/p/{pid}/cells/{bid}/sensors')
    async def sensors_get(pid: str, bid: str, request: Request):
        _need(request)
        from ..control.api import _cell
        _rt, st = _cell(mgr, pid, bid)
        if not B.has_bench(st.cell_def):
            raise HTTPException(404, _tr('控制单元 {bid} 里没有传感器台', bid=bid))
        return view(st)

    @app.post('/api/p/{pid}/cells/{bid}/sensors')
    async def sensors_set(pid: str, bid: str, request: Request, body: dict = Body(...)):
        _need(request)
        from ..control.api import _cell, _model_set_cell
        rt, st = _cell(mgr, pid, bid)
        cell = copy.deepcopy(st.cell_def)
        comp = str(body.get('comp') or '')
        err = B.set_station(cell, comp, {k: body.get(k) for k in B.FIELDS if k in body})
        if err:
            raise HTTPException(400, _tr(REASON.get(err[0], '{v}'), v=err[1]))
        st.reload(cell)
        st.inputs_last = {}                           # the last scan's inputs came from the old sensor: view() reads the new cell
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
        s = B.settings(next(c for c in st.cell_def['components'] if str(c.get('id')) == comp))
        rt.plant.log(bid, 'layout', _tr('传感器 {c}：{m}', c=comp, m=s.get('model')))
        return view(st)
