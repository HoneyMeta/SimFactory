"""Netlist files (YAML or JSON, format 'vf-circuit' version 1): loading, search path, normalisation, checks, cross references.

Search path for a netlist id (file stem) or relative path, first hit wins:
  vfactory/circuit/examples (open examples) -> VF_CIRCUIT_PATH (os.pathsep separated) -> add-on hook 'circuit.paths'
  (the Training Edition registers simfactory_pro/machines) -> <VF_HOME>/data/circuits.

Format (see docs in E-contract):
  id, name, desc, level
  sheets:      [{id, name, size: [w, h] grid units, zones: n, zone_labels: [...]}]   default: main + ctrl
  components:  [{id, type, label, params, draw: [{part, sheet, at: [x, y], rot}], review, note}]
  wires:       [{id, from: 'KM1:A1', to: 'X1:3', no: '3', via: [[x, y], ...], review}]
  mech:        [{id, type: shaft|axis|clamp, ...}]                  (mech.py)
  machine:     [{label, src: 'mech.SP.rpm' | 'M1.rpm' | 'YH.on', unit, fmt}]   machine-state strip
  panel:       {size: [w, h], items: [{dev, at: [x, y], label}]}   2-D operating panel
  fault_points:[{no, kind, target, b, symptom, review}]           numbered fault switches
  tests:       [{name, steps: [{do: [dev, action, value?]}, {wait: s}, {expect: {path: value}}, ...]}]
"""
from __future__ import annotations

import copy
import glob
import json
import os

from ..i18n import _tr
from . import devices as D

HERE = os.path.dirname(os.path.abspath(__file__))
EXAMPLES = os.path.join(HERE, 'examples')
FORMAT = 'vf-circuit'
EXTS = ('.yaml', '.yml', '.json')
_cache: dict = {}


class NetlistError(ValueError):
    pass


def search_dirs():
    dirs = [EXAMPLES]
    dirs += [p for p in (os.environ.get('VF_CIRCUIT_PATH') or '').split(os.pathsep) if p.strip()]
    try:
        from .. import plugins
        for r in plugins.call('circuit.paths'):
            if isinstance(r, str):
                dirs.append(r)
            elif isinstance(r, (list, tuple)):
                dirs += [str(x) for x in r]
    except Exception:                                    # noqa: BLE001  add-ons must not break the core
        pass
    try:
        from .. import paths
        dirs.append(paths.data('circuits'))
    except Exception:                                    # noqa: BLE001
        pass
    out = []
    for d in dirs:
        d = os.path.abspath(d)
        if d not in out and os.path.isdir(d):
            out.append(d)
    return out


def find(ref):
    """Netlist id or path -> file path (None if not found)."""
    ref = str(ref or '').strip()
    if not ref:
        return None
    if os.path.isabs(ref) and os.path.isfile(ref):
        return ref
    name = ref.replace('\\', '/')
    if '..' in name.split('/'):
        return None
    for d in search_dirs():
        for cand in ([name] if name.endswith(EXTS) else [name + e for e in EXTS]):
            p = os.path.join(d, cand)
            if os.path.isfile(p):
                return p
    return None


_loader = None


def _yaml_loader():
    """SafeLoader with YAML 1.2 booleans: only true/false are booleans, so keys like `no:` (wire number) and values like
    `on`/`off` (switch positions) stay strings."""
    global _loader
    if _loader is None:
        import re
        import yaml

        class L(yaml.SafeLoader):
            pass
        L.yaml_implicit_resolvers = {k: [r for r in v if r[0] != 'tag:yaml.org,2002:bool'] for k, v in yaml.SafeLoader.yaml_implicit_resolvers.items()}
        L.add_implicit_resolver('tag:yaml.org,2002:bool', re.compile(r'^(?:true|True|TRUE|false|False|FALSE)$'), list('tTfF'))
        _loader = L
    return _loader


def parse_yaml(text):
    import yaml
    return yaml.load(text, Loader=_yaml_loader())          # noqa: S506  SafeLoader subclass


def _read(path):
    with open(path, encoding='utf-8') as f:
        if path.endswith('.json'):
            return json.load(f)
        return parse_yaml(f.read())


def load(ref, raw=False):
    """Netlist (normalised, a fresh copy) from an id, a path or a dict. raw=True: as written in the file."""
    if isinstance(ref, dict):
        return copy.deepcopy(ref) if raw else normalize(ref)
    path = find(ref)
    if path is None:
        raise NetlistError(_tr('找不到电路网表 {ref}', ref=ref))
    mt = os.path.getmtime(path)
    c = _cache.get(path)
    if not c or c[0] != mt:
        d = _read(path)
        if not isinstance(d, dict):
            raise NetlistError(_tr('电路网表 {ref} 格式不对', ref=ref))
        d.setdefault('id', os.path.splitext(os.path.basename(path))[0])
        d['_src'] = path
        c = _cache[path] = (mt, d, normalize(d))
    return copy.deepcopy(c[1] if raw else c[2])


def base(params):
    """The reference netlist of a circuit part (params.netlist: id, path, inline dict or YAML text), without the edits."""
    src = params.get('netlist') or 'start_stop'
    if isinstance(src, str) and '\n' in src:
        src = parse_yaml(src)
        if not isinstance(src, dict):
            raise NetlistError(_tr('电路网表格式不对'))
    return load(src)


def effective(params):
    """The netlist of a circuit part (cell component params): params.netlist (id, path, inline dict or YAML text) with
    params.edits applied ({'add': [wire], 'remove': [wire id]}: the student's wiring changes)."""
    nl = base(params)
    ed = params.get('edits') or {}
    rm = {str(x) for x in ed.get('remove') or []}
    add = [dict(w, user=True) for w in ed.get('add') or [] if isinstance(w, dict)]        # stays marked as wired by the student after a reload
    if rm or add:
        nl['wires'] = [w for w in nl['wires'] if w['id'] not in rm] + add
        nl = normalize(nl)
    return nl


def library():
    """All netlists on the search path: [{id, name, desc, level, kind, dir, n_dev, tests, fault_points}]."""
    out, seen = [], set()
    for d in search_dirs():
        for p in sorted(glob.glob(os.path.join(d, '*'))):
            if not p.endswith(EXTS):
                continue
            sid = os.path.splitext(os.path.basename(p))[0]
            if sid in seen:
                continue
            try:
                nl = load(p)
            except Exception:                            # noqa: BLE001  a broken file is skipped in the list
                continue
            if nl.get('format') not in (None, FORMAT):
                continue
            seen.add(sid)
            out.append({'id': sid, 'name': nl.get('name') or sid, 'desc': nl.get('desc') or '', 'level': nl.get('level'), 'kind': nl.get('kind') or 'example',
                        'variant': nl.get('variant') or '', 'n_dev': len(nl['components']), 'tests': len(nl.get('tests') or []),
                        'fault_points': len(nl.get('fault_points') or []), 'wiring_tasks': len(nl.get('wiring_tasks') or []),
                        'core': os.path.normcase(d) == os.path.normcase(EXAMPLES)})
    return out


# ---------------- normalisation ----------------
DEFAULT_SHEETS = [{'id': 'main', 'name': '主电路', 'size': [60, 40], 'zones': 6}, {'id': 'ctrl', 'name': '控制电路', 'size': [60, 40], 'zones': 6}]


def normalize(nl):
    d = copy.deepcopy(nl)
    d.setdefault('format', FORMAT)
    d.setdefault('version', 1)
    d.setdefault('id', 'circuit')
    d.setdefault('name', d['id'])
    sheets = d.get('sheets') or copy.deepcopy(DEFAULT_SHEETS)
    for k, s in enumerate(sheets):
        s.setdefault('id', f's{k + 1}')
        s.setdefault('name', s['id'])
        s['size'] = list(s.get('size') or [60, 40])
        s['zones'] = int(s.get('zones') or max(1, int(s['size'][0] // 10)))
    d['sheets'] = sheets
    comps = []
    for c in d.get('components') or []:
        if not isinstance(c, dict) or not c.get('id'):
            continue
        c = dict(c)
        c['id'] = str(c['id'])
        c['params'] = dict(c.get('params') or {})
        c['draw'] = [dict(x) for x in (c.get('draw') or []) if isinstance(x, dict)]
        for x in c['draw']:
            x['part'] = str(x.get('part', 'main'))
            x.setdefault('sheet', sheets[0]['id'])
            x['at'] = list(x.get('at') or [0, 0])
            x['rot'] = int(x.get('rot') or 0)
        comps.append(c)
    d['components'] = comps
    wires = []
    used = {str(w.get('id')) for w in d.get('wires') or [] if isinstance(w, dict) and w.get('id')}
    n = 0
    for w in d.get('wires') or []:
        if not isinstance(w, dict) or not w.get('from') or not w.get('to'):
            continue
        w = dict(w)
        if not w.get('id'):
            n += 1
            while f'W{n}' in used:
                n += 1
            w['id'] = f'W{n}'
            used.add(w['id'])
        w['id'] = str(w['id'])
        w['from'], w['to'] = str(w['from']), str(w['to'])
        if w.get('no') is not None:
            w['no'] = str(w['no'])
        w['via'] = [list(p) for p in (w.get('via') or [])]
        wires.append(w)
    d['wires'] = wires
    for k in ('mech', 'machine', 'fault_points', 'tests'):
        d[k] = list(d.get(k) or [])
    d['panel'] = dict(d.get('panel') or {})
    return d


def proto(c):
    """A device object for topology questions only (terminals, parts)."""
    cls = D.TYPES.get(c.get('type'))
    if cls is None:
        return None
    return cls(None, c)


def terminals(nl):
    """{comp id: [terminal names]}."""
    out = {}
    for c in nl['components']:
        p = proto(c)
        out[c['id']] = p.terms() if p is not None else []
    return out


def validate(nl):
    """[(level 'error'|'warn', message)]."""
    out = []
    ids = set()
    terms = {}
    for c in nl.get('components') or []:
        if c['id'] in ids:
            out.append(('error', _tr('元件编号 {id} 重复', id=c['id'])))
        ids.add(c['id'])
        if c.get('type') not in D.TYPES:
            out.append(('error', _tr('元件 {id} 的类型 {t} 不存在', id=c['id'], t=c.get('type'))))
            continue
        try:
            terms[c['id']] = set(proto(c).terms())
        except Exception as e:                           # noqa: BLE001
            out.append(('error', _tr('元件 {id} 的参数不对：{e}', id=c['id'], e=e)))
    sheet_ids = {s['id'] for s in nl.get('sheets') or []}
    for c in nl.get('components') or []:
        for x in c.get('draw') or []:
            if x['sheet'] not in sheet_ids:
                out.append(('warn', _tr('元件 {id} 画在不存在的图纸 {s} 上', id=c['id'], s=x['sheet'])))
    for w in nl.get('wires') or []:
        for end in (w['from'], w['to']):
            cid, _, t = end.partition(':')
            if cid not in terms:
                out.append(('error', _tr('导线 {id} 接到不存在的元件 {c}', id=w['id'], c=cid)))
            elif t not in terms[cid]:
                out.append(('error', _tr('导线 {id} 接到 {c} 不存在的端子 {t}', id=w['id'], c=cid, t=t)))
    mids = set()
    for m in nl.get('mech') or []:
        if m.get('type') not in ('shaft', 'axis', 'clamp'):
            out.append(('error', _tr('机械部件 {id} 的类型 {t} 不认识', id=m.get('id'), t=m.get('type'))))
        mids.add(str(m.get('id')))
    return out


def term_ok(nl, ref):
    cid, _, t = str(ref).partition(':')
    for c in nl['components']:
        if c['id'] == cid:
            p = proto(c)
            return p is not None and t in p.terms()
    return False


# ---------------- schematic helpers ----------------
def zone_of(nl, sheet, x):
    for s in nl['sheets']:
        if s['id'] == sheet:
            w = max(1e-6, float(s['size'][0]) / max(1, s['zones']))
            return max(1, min(s['zones'], int(float(x) // w) + 1))
    return 1


def xref(nl):
    """Contact position index under every coil (GB style): {dev: {'coil': {sheet, zone}, 'main': [...], 'no': [...], 'nc': [...]}}
    entries are {sheet, zone}; computed from where the parts are drawn."""
    out = {}
    for c in nl['components']:
        if c['type'] not in ('contactor', 'relay', 'timer', 'current_relay'):
            continue
        p = proto(c)
        kinds = {pt['name']: pt.get('kind') for pt in p.parts()}
        draw = {x['part']: x for x in c.get('draw') or []}
        r = {'coil': None, 'main': [], 'no': [], 'nc': []}
        for name, kind in kinds.items():
            x = draw.get(name)
            if x is None:
                continue
            z = {'sheet': x['sheet'], 'zone': zone_of(nl, x['sheet'], x['at'][0])}
            if kind == 'coil':
                r['coil'] = z
            elif kind == 'main':
                r['main'].append(z)
            elif kind in ('NO', 'TNO'):
                r['no'].append(z)
            elif kind in ('NC', 'TNC'):
                r['nc'].append(z)
        for k in ('main', 'no', 'nc'):
            r[k].sort(key=lambda z: (z['sheet'], z['zone']))
        out[c['id']] = r
    return out


def plc_points(nl):
    """PLC terminals that become cell I/O: {'in': [(name, addr, desc)], 'out': [...]} (all PLC devices of the netlist)."""
    ins, outs = [], []
    for c in nl['components']:
        if c.get('type') != 'plc':
            continue
        p = c.get('params') or {}
        for e in p.get('di') or []:
            e = e if isinstance(e, dict) else {'t': str(e)}
            ins.append((str(e.get('name') or str(e['t']).replace('.', '_')), e.get('addr') or '', e.get('desc') or str(e['t'])))
        for e in p.get('dq') or []:
            e = e if isinstance(e, dict) else {'t': str(e)}
            outs.append((str(e.get('name') or str(e['t']).replace('.', '_')), e.get('addr') or '', e.get('desc') or str(e['t'])))
    return {'in': ins, 'out': outs}


def translated(nl):
    """The netlist's display texts in the current language (content map <dir>/i18n/<stem>.en.json next to the file)."""
    from ..i18n import content
    return content(nl, nl.get('_src'))
