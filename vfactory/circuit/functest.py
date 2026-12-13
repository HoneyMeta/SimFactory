"""Scripted functional tests of a circuit (netlist `tests:`, wiring-task checks, machine checks).

Steps (run in order):
  {do: [dev, action, value?, hold?]} | {do: {dev, action, value, hold}}      operate a device
  {power: true|false}  {lockout: true|false}  {cabinet: true|false}         supply, cabinet door
  {wait: seconds}                                                           run the clock (20 ms steps)
  {expect: {path: value, ...}}                                              value: bool | number | string | {ge, le, gt, lt, approx, tol, ne}
  {measure: [a, b, mode], expect: {...}}                                    multimeter reading (expect on 'value', 'beep', 'live', 'display')
  {inject: {kind, target, b, point}}  {clear: true}  {repair: [target, action, value?]}
"""
from __future__ import annotations

from ..i18n import _tr


def _cmp(got, want):
    if isinstance(want, dict):
        g = got
        if g is None:
            return 'ol' in want and bool(want['ol'])
        try:
            if 'approx' in want:
                tol = float(want.get('tol', abs(float(want['approx'])) * 0.05 + 0.05))
                if abs(float(g) - float(want['approx'])) > tol:
                    return False
            if 'ge' in want and not float(g) >= float(want['ge']):
                return False
            if 'gt' in want and not float(g) > float(want['gt']):
                return False
            if 'le' in want and not float(g) <= float(want['le']):
                return False
            if 'lt' in want and not float(g) < float(want['lt']):
                return False
        except (TypeError, ValueError):
            return False
        if 'ne' in want and g == want['ne']:
            return False
        if 'ol' in want:
            return not want['ol']
        return True
    if isinstance(want, bool):
        return bool(got) == want
    if isinstance(want, (int, float)) and isinstance(got, (int, float)) and not isinstance(got, bool):
        return abs(float(got) - float(want)) <= 1e-6
    return str(got) == str(want)


def run(ckt, steps, dt=0.02, stop_on_fail=False):
    """-> {'ok': bool, 'checks': [{i, path, want, got, ok}], 'errors': [text]}."""
    checks, errors = [], []
    for i, s in enumerate(steps or []):
        if 'do' in s:
            d = s['do']
            if isinstance(d, dict):
                dev, act, val, hold = d.get('dev'), d.get('action'), d.get('value'), d.get('hold', s.get('hold'))
            else:
                d = list(d) + [None, None]
                dev, act, val, hold = d[0], d[1], d[2], d[3] if d[3] is not None else s.get('hold')
            err = ckt.operate(dev, act, val, hold)
            if err:
                errors.append(f'#{i} {err}')
        if 'power' in s:
            err = ckt.power(bool(s['power']))
            if err:
                errors.append(f'#{i} {err}')
        if 'lockout' in s:
            ckt.lockout(bool(s['lockout']), s.get('tag') or '')
        if 'cabinet' in s:
            ckt.open_cabinet(bool(s['cabinet']))
        if 'inject' in s:
            f = s['inject']
            _, err = ckt.inject(f.get('kind'), f.get('target'), b=f.get('b'), point=f.get('point'))
            if err:
                errors.append(f'#{i} {err}')
        if s.get('clear'):
            ckt.clear()
        if 'repair' in s:
            r = list(s['repair']) + [None]
            ckt.repair(r[0], r[1], r[2])
        if 'wait' in s:
            n = int(round(float(s['wait']) / dt))
            for _ in range(max(0, n)):
                ckt.advance(dt)
        if 'measure' in s:
            a, b, mode = (list(s['measure']) + ['acv'])[:3]
            r = ckt.measure(a, b, mode)
            if r.get('error'):
                errors.append(f"#{i} {r['error']}")
            for k, want in (s.get('expect') or {}).items():
                got = r.get(k)
                ok = _cmp(got, want)
                checks.append({'i': i, 'path': f'measure {a} {b} {mode} {k}', 'want': want, 'got': got, 'ok': ok})
        elif 'expect' in s:
            for path, want in s['expect'].items():
                got = ckt.get(path)
                ok = _cmp(got, want)
                checks.append({'i': i, 'path': path, 'want': want, 'got': got, 'ok': ok, 'desc': s.get('desc', '')})
        if stop_on_fail and any(not c['ok'] for c in checks):
            break
    return {'ok': not errors and all(c['ok'] for c in checks), 'checks': checks, 'errors': errors}


def run_tests(ckt_factory, tests):
    """Every test of a netlist on a fresh circuit: [{name, ok, checks, errors}]."""
    out = []
    for t in tests or []:
        c = ckt_factory()
        r = run(c, t.get('steps') or [])
        out.append({'name': t.get('name') or '', **r, 'failed': [x for x in r['checks'] if not x['ok']]})
    return out


def summary(results):
    bad = [r['name'] for r in results if not r['ok']]
    return _tr('{n} 项功能测试全部通过', n=len(results)) if not bad else _tr('功能测试没通过：{b}', b=_tr('、').join(bad))
