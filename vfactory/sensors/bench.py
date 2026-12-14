"""Sensor bench (7.0 S9): the stations of a control cell whose sensors the student picks and sets.

The cell definition carries cell['sensor_bench'] = {'stations': [station, ...]}; a station is
  comp       the sensor part at this station (its type and params follow the part number chosen here)
  job        what the sensor has to do (task text)
  models     part numbers the student can choose from (models.MODELS)
  fields     what the student may change: model, range (diffuse sensitivity), gap (proximity mounting gap), mode (light-on /
             dark-on of photoelectric sensors), nc (NO / NC of proximity switches), out (PNP / NPN)
  pos, rot   where a photoelectric sensor is mounted (the lens) and which way it looks (local -y, as every side-mounted sensor)
  ref        proximity sensors: a point [x, y] on the line the near surfaces of the passing parts follow; the sensing face is
             'gap' metres from it, the part's mounting point FACE_PROX behind the face
  gap, gap_max   proximity mounting gap when the student does not set it, and the most the bracket allows
  beam_len   retro-reflective / through-beam: distance to the reflector or the receiver
  bg, bg_refl    diffuse: distance to the background on the beam (guide rail, frame) and its reflectance
The student's settings travel with a submitted program under 'sensor_cell' (capture / apply, like the drive's 'vf_cell'):
  {'v': 1, 'set': {comp: settings}, 'edits': {wiring diagram part: wiring edits}}
so the grading run builds the cell exactly as the student left it, wiring of the PLC I/O diagram included.
"""
from __future__ import annotations

import copy
import math

from . import models as M
from .parts import FACE_PROX

FIELDS = ('model', 'range', 'gap', 'mode', 'nc', 'out')


def _f(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def stations(cell):
    b = (cell or {}).get('sensor_bench') or {}
    return [s for s in b.get('stations') or [] if isinstance(s, dict) and s.get('comp')]


def has_bench(cell):
    return bool(stations(cell))


def _comp(cell, cid):
    return next((c for c in (cell or {}).get('components') or [] if str(c.get('id')) == str(cid)), None)


def mode_of(typ, nc):
    """Light-on 'L' / dark-on 'D' of a photoelectric sensor from its NC flag: a diffuse sensor receives light when it sees a part,
    a retro-reflective or through-beam sensor when the beam is clear."""
    if typ == 'diffuse_sensor':
        return 'D' if nc else 'L'
    return 'L' if nc else 'D'


def nc_of(typ, mode):
    if typ == 'diffuse_sensor':
        return mode == 'D'
    return mode == 'L'


def settings(c):
    """The current settings of a station's sensor part."""
    p = c.get('params') or {}
    typ = c.get('type')
    k = M.KINDS.get(typ)
    out = {'model': str(p.get('model') or ''), 'out': 'npn' if str(p.get('out') or '').lower() == 'npn' else 'pnp'}
    if k == 'diffuse':
        out['range'] = round(_f(p.get('range'), 0.0), 4)
    if k == 'prox':
        out['gap'] = round(_f(p.get('gap'), 0.0), 5)
        out['nc'] = bool(p.get('nc'))
    if k in ('diffuse', 'beam'):
        out['mode'] = mode_of(typ, bool(p.get('nc')))
    return out


def _axis(rot):
    th = math.radians(_f(rot))
    return math.sin(th), -math.cos(th)                      # local -y in the cell


def check(st, cur, new):
    """None, or (reason, value) when the student may not make this change at this station."""
    fields = set(st.get('fields', ['model']) or [])
    for k in FIELDS:
        if k in new and new[k] != cur.get(k) and k not in fields:
            return 'field', k
    mid = new.get('model', cur.get('model'))
    m = M.model_of(mid)
    if m is None or (st.get('models') and mid not in st['models']):
        return 'model', mid
    k = M.KINDS[m['type']]
    if 'range' in new and k == 'diffuse':
        r = _f(new['range'], -1)
        if not 0 < r <= m.get('range_max', 1.0) + 1e-9:
            return 'range', m.get('range_max', 1.0)
    if 'gap' in new and k == 'prox':
        g = _f(new['gap'], -1)
        if not 0 <= g <= _f(st.get('gap_max'), 0.02) + 1e-9:
            return 'gap', _f(st.get('gap_max'), 0.02)
    if 'mode' in new and new['mode'] not in ('L', 'D'):
        return 'mode', new['mode']
    if 'out' in new and new['out'] not in ('pnp', 'npn'):
        return 'out', new['out']
    return None


def effective(st, s):
    """Full settings of a station from what the student set (s): fields the station does not let the student change take the
    station's starting value (when the part number is of the same kind) or the default, so the result never depends on the order
    in which things were tried."""
    fields = set(st.get('fields', ['model']) or [])
    start = st.get('start') or {}
    mid = s.get('model') if 'model' in fields and M.model_of(s.get('model')) else start.get('model')
    if st.get('models') and mid not in st['models'] and mid != start.get('model'):
        mid = start.get('model')
    m = M.model_of(mid)
    if m is None:
        return {}
    k = M.KINDS[m['type']]
    same = M.model_of(start.get('model')) is not None and M.KINDS[M.model_of(start['model'])['type']] == k

    def pick(f, d):
        if f in fields and s.get(f) is not None:
            return s[f]
        if f == 'out' or same:
            if start.get(f) is not None:
                return start[f]
        return d
    out = {'model': mid, 'out': 'npn' if pick('out', 'pnp') == 'npn' else 'pnp'}
    if k == 'diffuse':
        rmax = m.get('range_max', 1.0)
        out['range'] = round(min(rmax, max(0.001, _f(pick('range', st.get('range') or rmax / 2), rmax / 2))), 4)
        out['mode'] = 'D' if pick('mode', 'L') == 'D' else 'L'
    elif k == 'beam':
        out['mode'] = 'L' if pick('mode', 'D') == 'L' else 'D'
    else:
        out['gap'] = round(min(_f(st.get('gap_max'), 0.02), max(0.0, _f(pick('gap', st.get('gap', 0.002)), 0.002))), 5)
        out['nc'] = bool(pick('nc', False))
    return out


def apply_one(c, st, s):
    """Put settings s (see effective) on the station's sensor part c (type, params, position) in place."""
    s = effective(st, s)
    m = M.model_of(s.get('model'))
    if m is None:
        return
    typ = m['type']
    k = M.KINDS[typ]
    p = M.params_of(s['model'])
    p['out'] = s['out']
    pos = list(st.get('pos') or c.get('pos') or [0, 0, 0]) + [0, 0, 0]
    rot = _f(st.get('rot', c.get('rot')))
    if k == 'diffuse':
        p['range'] = s['range']
        if _f(st.get('bg')) > 0:
            p['bg'], p['bg_refl'] = _f(st['bg']), _f(st.get('bg_refl'), 0.5)
    elif k == 'beam':
        p['range'] = _f(st.get('beam_len'), 0.8)
    if k == 'prox':
        p['gap'] = s['gap']
        ref = st.get('ref')
        if ref:
            ax, ay = _axis(rot)
            back = s['gap'] + FACE_PROX
            pos = [round(_f(ref[0]) - ax * back, 5), round(_f(ref[1]) - ay * back, 5), pos[2]]
        p['nc'] = s['nc']
    else:
        p['nc'] = nc_of(typ, s['mode'])
    c['type'] = typ
    c['params'] = p
    c['pos'] = pos[:3]
    c['rot'] = rot


def set_station(cell, comp, new):
    """Change one station in a cell definition (in place). Returns None, or (reason, value) when refused."""
    st = next((x for x in stations(cell) if str(x['comp']) == str(comp)), None)
    c = _comp(cell, comp)
    if st is None or c is None:
        return 'station', comp
    cur = settings(c)
    new = {k: v for k, v in (new or {}).items() if k in FIELDS and v is not None}
    err = check(st, cur, new)
    if err:
        return err
    apply_one(c, st, dict(cur, **new))
    _annotate(cell)
    return None


def _annotate(cell):
    from ..control.catalog import annotate_io
    if isinstance(cell.get('io'), list):
        cell['io'] = annotate_io(cell, cell['io'])


def init_cell(cell):
    """Scene build: put every station's starting settings on its part (in place)."""
    for st in stations(cell):
        c = _comp(cell, st['comp'])
        if c is not None:
            apply_one(c, st, {})
    _annotate(cell)
    return cell


# ---------------- grading: the bench settings and the wiring are part of the submitted work ----------------
def capture(cell):
    """{'v', 'set', 'edits'} of a cell definition (None when it has no bench)."""
    if not has_bench(cell):
        return None
    out = {'v': 1, 'set': {}, 'edits': {}}
    for st in stations(cell):
        c = _comp(cell, st['comp'])
        if c is not None:
            out['set'][str(c['id'])] = settings(c)
    from ..circuit import iodiagram
    for c in cell.get('components') or []:
        if iodiagram.is_layer(c):
            out['edits'][str(c['id'])] = copy.deepcopy((c.get('params') or {}).get('edits') or {})
    return out


def apply_cell_state(cell, sc):
    """Put captured settings (and the wiring of the I/O diagram) into a cell definition before a grading run builds its CellSim."""
    if not isinstance(sc, dict) or not has_bench(cell):
        return
    sets = sc.get('set') or {}
    for st in stations(cell):
        c = _comp(cell, st['comp'])
        s = sets.get(str(st['comp']))
        if c is None or not isinstance(s, dict):
            continue
        apply_one(c, st, {k: v for k, v in s.items() if k in FIELDS})
    from ..circuit import iodiagram
    for c in cell.get('components') or []:
        ed = (sc.get('edits') or {}).get(str(c.get('id')))
        if iodiagram.is_layer(c) and isinstance(ed, dict):
            c.setdefault('params', {})['edits'] = copy.deepcopy(ed)
    _annotate(cell)
