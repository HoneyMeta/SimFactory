"""K4 西门子编程软件往返（2026-12 在试用版里实测，见 tests/gold/tia_k4/README.md）：
所有参考程序导出的 SCL 在西门子编程软件里导入、编译（0 错误）、再导出；这里把它导出的源文件导回本软件，
要能编译，随机输入下的输出要和原程序一样。参考程序改过（哈希对不上）的只列出来，不算失败——试用版到期后没法重录。
    python tests/tia_roundtrip_check.py
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import i18n_pin  # noqa: E402,F401
import json
import os
import random
import sys

from vfactory.plc import PlcRuntime, compile_program, sclio  # noqa: E402
from vfactory.plc import project as P  # noqa: E402
from ref_programs import shipped  # noqa: E402

sys.stdout.reconfigure(encoding='utf-8')
GOLD = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'gold', 'tia_k4')
res = []


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name, '' if cond else str(detail)[:600])


def norm(x):
    return P.normalize(x if P.is_project(x) else P.from_program(x))


def target(pj):
    return P.to_program(pj) if P.is_legacy(pj) else pj


def inputs_for(io, rnd):
    d = {}
    for r in io:
        if r.get('dir') != 'in':
            continue
        t = str(r.get('type') or '').upper()
        a = str(r.get('addr') or '').upper()
        if t in ('REAL', 'LREAL'):
            d[r['name']] = round(rnd.uniform(0, 100), 3)
        elif t in ('INT', 'DINT', 'WORD', 'UINT', 'SINT', 'BYTE') or (not t and ('W' in a[2:3] or 'D' in a[2:3] or 'B' in a[2:3])):
            d[r['name']] = rnd.randint(0, 27648)
        else:
            d[r['name']] = rnd.random() < 0.35
    return d


def same_behaviour(a_proj, b_proj, io, scans=300, seed=7):
    a = PlcRuntime(target(a_proj), io=io)
    b = PlcRuntime(target(b_proj), io=io)
    if not a.last_compile['ok'] or not b.last_compile['ok']:
        return False, ('compile', a.last_compile['errors'][:2], b.last_compile['errors'][:2])
    rnd = random.Random(seed)
    last = None
    for i in range(scans):
        ins = inputs_for(io, rnd) if rnd.random() < 0.6 or i == 0 else None
        if ins is not None:
            last = ins
        a.scan(last, 0.02)
        b.scan(last, 0.02)
        if a.outputs != b.outputs:
            return False, (i, last, a.outputs, b.outputs)
    return True, None


idx = json.load(open(os.path.join(GOLD, 'index.json'), encoding='utf-8'))
by_hash = {e['hash']: e for e in idx}
seen, checked, bad, stale, timers = set(), 0, [], [], 0
for where, prog, pio in shipped():
    o = norm(prog)
    h = P.project_hash(o)
    if h in seen:
        continue
    seen.add(h)
    e = by_hash.get(h)
    if e is None:
        if compile_program(target(o), pio).ok:
            stale.append(where)
        continue
    d = os.path.join(GOLD, e['id'])
    files = {'tia/' + f: open(os.path.join(d, f), 'rb').read() for f in sorted(os.listdir(d))}
    timers += sum(1 for b in files.values() if b'IEC_TIMER' in b or b'IEC_COUNTER' in b)
    files['PLC_Tags.xlsx'] = sclio.export_files(o, pio)['PLC_Tags.xlsx']
    r = sclio.import_files(files, pio)
    same, why = same_behaviour(o, r['project'], pio) if r['ok'] else (False, r['errors'][:2])
    checked += 1
    if not same:
        bad.append((e['id'], where, why))
ok(f'西门子编程软件导出的参考程序（{checked} 个，含 {timers} 个 IEC_TIMER / IEC_COUNTER 数据块）：导回来能编译，随机输入输出和原程序一样',
   checked >= 1 and timers >= 10 and not bad, bad[:3])
if stale:
    print(f'NOTE 这些参考程序录制以后改过，没有对应的西门子软件导出（有试用版时重跑 tests/gold/tia_k4/README.md 里的步骤）：{stale}')
n_ok = sum(1 for _, c in res if c)
print(f'\n{n_ok}/{len(res)} 通过')
sys.exit(0 if n_ok == len(res) else 1)
