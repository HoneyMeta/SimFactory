"""Golden scan traces of the soft PLC (7.0 kernel regression guard).

    python tests/plc_golden.py record     # write tests/golden/plc/<scene>.<lang>.json from the current code
    python tests/plc_golden.py check      # compare the current code against the recorded traces (PASS/FAIL lines)
    python tests/plc_golden.py overlaps   # list address overlaps in every shipped reference program

For each control scene (vfactory/control/scenes/s*.json) and each reference program (reference.st / reference.ld)
the scene's test.steps run through the soft PLC and CellSim exactly like control.scoring.score_scene does.
Recorded per scene and language:
  - every PLC output vector, as a change list [[scan, {name: value, ...}], ...] (scan 0 holds the full vector),
  - the outputs at every test step that checks something,
  - the final score, check results and statistics snapshot.
Floats are compared with a relative tolerance of 1e-5 (REAL in the byte image is single precision).
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import i18n_pin  # noqa: E402,F401
import glob
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding='utf-8')
from vfactory.control import scenes as SC  # noqa: E402
from vfactory.control import scoring  # noqa: E402

GOLD = os.path.join(ROOT, 'tests', 'golden', 'plc')
VERBOSE = '-v' in sys.argv
res = []


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    if VERBOSE or not cond:
        print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:400])


def _jv(v):
    if isinstance(v, float):
        return round(v, 9)
    if isinstance(v, (list, tuple)):
        return [_jv(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _jv(x) for k, x in v.items()}
    return v


def scene_ids():
    return [s for s in SC.scene_ids() if s[:1] == 's' and s[1:3].isdigit()]


def trace(scene, prog):
    """Run one scene with one program; return the trace dict."""
    from vfactory import plc as plcmod
    scans = []
    last = {}
    rec = {'changes': [], 'n': 0}

    def factory(cell, program):
        p = plcmod.for_cell(cell, program)
        orig = p.scan

        def scan(inputs=None, dt=None):
            out = orig(inputs, dt)
            i = rec['n']
            rec['n'] += 1
            ch = {k: _jv(v) for k, v in out.items() if k not in last or last[k] != v or type(last[k]) is not type(v)}
            if ch:
                last.update(out)
                rec['changes'].append([i, ch])
            return out
        p.scan = scan
        return p
    r = scoring.Run(scene, program=prog, plc_factory=factory)
    # outputs seen at each test step (the time the step fires)
    at_steps = []
    orig_do = r._do

    def do(s, ins):
        orig_do(s, ins)
        if 'check' in s or 'watch' in s:
            vs = {}
            if r.plc is not None and hasattr(r.plc, 'online'):
                vs = {k: _jv(v) for k, v in sorted((r.plc.online(ld=False).get('vars') or {}).items())}
            at_steps.append([round(r.sim.t, 3), s.get('key'), {k: _jv(v) for k, v in sorted(r.sim.outputs.items())}, vs])
    r._do = do
    r.run()
    vals = r.values()
    sc, mx, det = scoring.grade(scene, vals)
    del scans
    return {'scans': rec['n'], 'changes': rec['changes'], 'steps': at_steps, 'score': sc, 'max': mx,
            'checks': {k: (1 if v and all(v) else 0) for k, v in sorted(r.checks.items())}, 'error': r.error or '',
            'stats': _jv(r.snap or {}), 'plc_state': getattr(r.plc, 'state', None)}


def programs_of(scene):
    ref = scene.get('reference') or {}
    out = []
    for k in ('st', 'ld'):
        if isinstance(ref.get(k), dict):
            out.append((k, ref[k]))
    return out


def _close(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b and type(a) is type(b)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if isinstance(a, int) and isinstance(b, int):
            return a == b
        return math.isclose(a, b, rel_tol=1e-5, abs_tol=1e-6)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_close(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_close(a[k], b[k]) for k in a)
    return a == b


def _expand(changes, n):
    """change list → generator of (scan, full vector) at each change."""
    cur = {}
    for i, ch in changes:
        cur.update(ch)
        yield i, dict(cur)


def compare(gold, now):
    """→ '' when equal, otherwise a short description of the first difference."""
    if gold['scans'] != now['scans']:
        return f"scan count {now['scans']} != {gold['scans']}"
    if not _close(gold['changes'], now['changes']):
        g = list(_expand(gold['changes'], gold['scans']))
        c = list(_expand(now['changes'], now['scans']))
        for (gi, gv), (ci, cv) in zip(g, c):
            if gi != ci or not _close(gv, cv):
                diff = {k: (gv.get(k), cv.get(k)) for k in set(gv) | set(cv) if not _close(gv.get(k), cv.get(k))}
                return f'first output difference near scan {min(gi, ci)}: {diff}'
        return f'change list length {len(c)} != {len(g)}'
    for k in ('steps', 'score', 'max', 'checks', 'error', 'stats', 'plc_state'):
        if not _close(gold.get(k), now.get(k)):
            return f'{k}: {str(now.get(k))[:200]} != {str(gold.get(k))[:200]}'
    return ''


def record():
    os.makedirs(GOLD, exist_ok=True)
    n = 0
    for sid in scene_ids():
        sc = SC.get_scene(sid)
        for lang, prog in programs_of(sc):
            t = trace(sc, prog)
            with open(os.path.join(GOLD, f'{sid}.{lang}.json'), 'w', encoding='utf-8', newline='\n') as f:
                json.dump(t, f, ensure_ascii=False, separators=(',', ':'), sort_keys=True)
            print(f'recorded {sid}.{lang}: scans={t["scans"]} changes={len(t["changes"])} score={t["score"]}/{t["max"]} error={t["error"]!r}')
            n += 1
    print('recorded', n)


def check():
    files = sorted(glob.glob(os.path.join(GOLD, '*.json')))
    ok('golden traces exist (15 scenes)', len({os.path.basename(f).split('.')[0] for f in files}) >= 15, len(files))
    have = set()
    for sid in scene_ids():
        sc = SC.get_scene(sid)
        for lang, prog in programs_of(sc):
            fn = os.path.join(GOLD, f'{sid}.{lang}.json')
            have.add(fn)
            if not os.path.exists(fn):
                ok(f'golden {sid}.{lang} recorded', False, fn)
                continue
            with open(fn, encoding='utf-8') as f:
                gold = json.load(f)
            now = json.loads(json.dumps(trace(sc, prog), sort_keys=True))
            why = compare(gold, now)
            ok(f'golden {sid}.{lang} (score {gold["score"]}/{gold["max"]}, {gold["scans"]} scans)', not why, why)
    for f in files:
        if f not in have:
            ok(f'golden file without a reference program: {os.path.basename(f)}', False)


# ---------------------------------------------------------------- address overlap scan
_W = {'X': 0, 'B': 1, 'W': 2, 'D': 4, 'L': 8}


def _ranges(addrs):
    from vfactory.plc.st import norm_addr
    out = []
    for a in sorted(addrs):
        na = norm_addr(a)
        if not na:
            continue
        _, area, size, n, bit = na
        out.append((a, area, size, n, bit))
    return out


def overlaps_of(addrs):
    """Pairs of different addresses that share storage in a byte image (two bits of one byte do not overlap)."""
    rs = _ranges(addrs)
    hits = []
    for i in range(len(rs)):
        for j in range(i + 1, len(rs)):
            a, b = rs[i], rs[j]
            if a[1] != b[1] or a[0] == b[0]:
                continue
            if a[2] == 'X' and b[2] == 'X':
                continue
            a0, a1 = a[3], a[3] + max(1, _W[a[2]])
            b0, b1 = b[3], b[3] + max(1, _W[b[2]])
            if a0 < b1 and b0 < a1:
                hits.append((a[0], b[0]))
    return hits


def _find_programs():
    """(where, program, io) for every shipped program: scene references, course plants, demo/sandbox programs, models."""
    import yaml
    out = []
    for sid in scene_ids():
        sc = SC.get_scene(sid)
        io = (sc.get('cell') or {}).get('io') or []
        for lang, prog in programs_of(sc):
            out.append((f'scene {sid}.{lang}', prog, io))
        out.append((f'scene {sid} io table', {'lang': 'ST', 'vars': [], 'source': ''}, io))

    def walk(x, where, io=None):
        if isinstance(x, dict):
            cell = x.get('cell') if isinstance(x.get('cell'), dict) else None
            io2 = (cell or {}).get('io') or x.get('io') if isinstance((cell or {}).get('io') or x.get('io'), list) else io
            if 'lang' in x and 'source' in x and str(x.get('lang')).upper() in ('ST', 'LD'):
                out.append((where, x, io2 or []))
                return
            for k, v in x.items():
                walk(v, where, io2)
        elif isinstance(x, list):
            for v in x:
                walk(v, where, io)
    skip = ('web', 'node_modules', 'scenes', 'locale', 'i18n')
    for dp, dn, fn in os.walk(os.path.join(ROOT, 'vfactory')):
        dn[:] = [d for d in dn if d not in skip]
        for f in fn:
            p = os.path.join(dp, f)
            try:
                if f.endswith('.json') and os.path.getsize(p) < 3_000_000:
                    with open(p, encoding='utf-8') as fh:
                        walk(json.load(fh), os.path.relpath(p, ROOT))
                elif f.endswith(('.yaml', '.yml')) and os.path.getsize(p) < 3_000_000:
                    with open(p, encoding='utf-8') as fh:
                        walk(yaml.safe_load(fh), os.path.relpath(p, ROOT))
            except Exception:                                   # noqa: BLE001
                continue
    try:
        from vfactory.plc.demo import SANDBOX_DEMO_PROGRAM
        from vfactory.plc.api import SANDBOX_IO
        out.append(('plc sandbox demo', SANDBOX_DEMO_PROGRAM, SANDBOX_IO))
    except Exception:                                           # noqa: BLE001
        pass
    return out


def overlaps():
    from vfactory.plc.program import compile_program
    total = 0
    progs = _find_programs()
    for where, prog, io in progs:
        c = compile_program(prog, io)
        addrs = set(c.used_addrs)
        if not c.ok:                       # I/O comes from wiring elsewhere: take the addresses written in the text
            import re
            from vfactory.plc.st import norm_addr as _na
            for m_ in re.finditer(r'%[IQM][XBWDL]?\d+(?:\.\d+)?', json.dumps(prog, ensure_ascii=False)):
                na_ = _na(m_.group(0))
                if na_:
                    addrs.add(na_[0])
        for s in c.syms:
            if s.addr:
                addrs.add(s.addr)
        for e in io:
            from vfactory.plc.st import norm_addr
            na = norm_addr(str(e.get('addr') or '')) if e.get('addr') else None
            if na:
                addrs.add(na[0])
        hits = overlaps_of(addrs)
        widths = []
        for s in c.syms:
            if s.addr and s.addr[2] in 'BWDL':
                t = s.type if isinstance(s.type, str) else 'ARRAY'
                need = {'BYTE': 1, 'SINT': 1, 'USINT': 1, 'INT': 2, 'UINT': 2, 'WORD': 2, 'DINT': 4, 'UDINT': 4, 'DWORD': 4, 'REAL': 4,
                        'TIME': 4, 'LINT': 8, 'ULINT': 8, 'LWORD': 8, 'LREAL': 8}.get(t)
                if need != _W[s.addr[2]]:
                    widths.append(f'{s.name}:{t}@{s.addr}')
        if hits or widths:
            total += len(hits)
            print(f'{where}: overlaps={hits} width_mismatch={widths} compile_ok={c.ok}')
        elif VERBOSE:
            print(f'{where}: {len(addrs)} addresses, no overlap (compile_ok={c.ok})')
    print(f'scanned {len(progs)} programs, {total} overlapping address pairs')
    return total


if __name__ == '__main__':
    mode = next((a for a in sys.argv[1:] if not a.startswith('-')), 'check')
    if mode == 'record':
        record()
    elif mode == 'overlaps':
        overlaps()
    else:
        check()
        overlaps_n = overlaps()
        ok('no overlapping addresses in shipped reference programs', overlaps_n == 0, overlaps_n)
        print(f'golden: {sum(1 for _, x in res if x)}/{len(res)} passed')
        sys.exit(0 if all(x for _, x in res) else 1)
