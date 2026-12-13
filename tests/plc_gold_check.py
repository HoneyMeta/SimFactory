"""7.0 0b 金标对比（离线，不需要服务）：python tests/plc_gold_check.py [-v] [--report]

tests/gold/plcsim/ 里是一个西门子写法的参照程序（SCL 源文件 + 变量表，全部用 M 区地址），以及它在 PLCSIM Advanced（S7-1500）上
录下的金标数据 gold.json（录制工具和步骤见那个目录的 README.md）：
  - vectors：按顺序写一组输入（MB100..MB130）、等几个扫描周期、读全部输出（MB200..MB341）；
  - scenarios：接着在同一台 PLC 上按时间线拨定时器 / 计数器 / 沿的输入（M130.0..3），每 20 ms 左右采一次输出。
本测试把同一份源文件用 SCL 导入（sclio.import_files）变成本软件的项目，在软 PLC 里按同样的顺序 / 时间线跑，逐项和金标比：
  - 整数、字、布尔：完全相等；REAL：相对误差 1e-6（NaN 对 NaN、无穷对无穷）；
  - 定时器：Q 的翻转时刻差不超过 TOL_T（录制时的采样间隔 + 扫描周期），ET 在前后 TOL_T 以内能对上（差不超过 TOL_T）；
    计数器、沿计数：取值序列完全相等；写输入后 RACE 以内的采样不比（和 PLCSIM 的扫描赛跑）。
另外：源文件的哈希和录制时一样；exported/ 是西门子编程软件把同一个程序再导出的源文件，也要能导入、编译。
--report 列出全部不一致（不只是失败的项）。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import i18n_pin  # noqa: E402,F401
import hashlib
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding='utf-8')
from vfactory.plc import PlcRuntime, sclio  # noqa: E402
from vfactory.plc import project as P  # noqa: E402

GOLD = os.path.join(ROOT, 'tests', 'gold', 'plcsim')
VERBOSE = '-v' in sys.argv
REPORT = '--report' in sys.argv
TOL_T = 0.06          # s：定时器翻转时刻 / ET 的容差（录制采样约 20 ms + 扫描周期 + 写入延迟）
DT = 0.005            # s：向量部分软 PLC 的扫描周期
DT_SC = 0.001         # s：场景部分的扫描周期（录制时 PLCSIM 约 1.03 ms 扫描一次）
RACE = 0.004          # s：写输入后这么久以内的采样不比（见下）
res = []


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    if VERBOSE or not cond:
        print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:600])


def fval(x):
    if x == 'NaN':
        return float('nan')
    if x == 'Infinity':
        return float('inf')
    if x == '-Infinity':
        return float('-inf')
    return x


def same(t, a, b):
    """a = 金标, b = 本软件。"""
    if t == 'Real':
        a, b = fval(a), float(b)
        if math.isnan(a) or math.isnan(b):
            return math.isnan(a) and math.isnan(b)
        if math.isinf(a) or math.isinf(b):
            return a == b
        return abs(a - b) <= 1e-6 * max(1.0, abs(a))
    if t == 'Bool':
        return bool(a) == bool(b)
    return int(a) == int(b)


def load_project(sub='Sources'):
    files = {}
    for dp, _, fn in os.walk(os.path.join(GOLD, sub)):
        for f in fn:
            p = os.path.join(dp, f)
            files[os.path.relpath(p, GOLD).replace('\\', '/')] = open(p, 'rb').read()
    tags = []
    with open(os.path.join(GOLD, 'tags.csv'), encoding='utf-8') as fh:
        for line in fh:
            if line.strip():
                n, t, a = line.strip().split(';')
                tags.append({'table': 'Gold', 'name': n, 'type': t.upper(), 'addr': a, 'comment': ''})
    base = P.blank_project('siemens', 'SCL')
    base['tags'] = tags
    return sclio.import_files(files, [], base)


gold = json.load(open(os.path.join(GOLD, 'gold.json'), encoding='utf-8'))
sha = {}
for dp, _, fn in os.walk(GOLD):
    for f in fn:
        p = os.path.join(dp, f)
        rel = os.path.relpath(p, GOLD).replace('\\', '/')
        if rel in gold['sources']:
            sha[rel] = hashlib.sha1(open(p, 'rb').read()).hexdigest()[:16]
ok('源文件和录制时一样（gold.json 里的哈希）', sha == gold['sources'], {k: (sha.get(k), v) for k, v in gold['sources'].items() if sha.get(k) != v})
imp = load_project()
ok('参照程序的 SCL 源文件导入、编译通过', imp.get('ok') and (imp.get('compile') or {}).get('ok'), (imp.get('errors'), imp.get('compile')))
exp = load_project('exported')
ok('西门子编程软件把这个程序再导出的源文件（实例声明带 InstructionName 属性、计数器读 .QU / .QD）也能导入、编译',
   exp.get('ok') and (exp.get('compile') or {}).get('ok') and not exp.get('warnings'), (exp.get('errors'), exp.get('warnings'), exp.get('compile')))
if not imp.get('ok'):
    sys.exit(1)
OUTT = {e[0]: e[1] for e in gold['layout']['out']}
INT_ = {e[0]: e[1] for e in gold['layout']['in']}
DEF = {k: fval(v) for k, v in gold['defaults'].items()}


def runtime():
    r = PlcRuntime(imp['project'], io=[])
    if not r.last_compile['ok']:
        raise AssertionError(r.last_compile['errors'])
    return r


def put(r, d):
    for k, v in d.items():
        t = INT_[k]
        r.write(k, bool(v) if t == 'Bool' else float(v) if t == 'Real' else int(v))


# ------------------------------------------------ 1. 向量（逐条按录制顺序）
r = runtime()
put(r, DEF)
r.scan({}, DT)
bad = {}
for i, v in enumerate(gold['vectors']):
    put(r, {**DEF, **{k: fval(x) for k, x in v['set'].items()}})
    for _ in range(3):
        r.scan({}, DT)
    for k, g in v['out'].items():
        if k.startswith(('out_q_', 'out_qu_', 'out_qd_', 'out_et_', 'out_cv_', 'out_n_')):
            continue                                   # 定时器、计数器在场景里比
        mine = r.value(k)
        if not same(OUTT[k], g, mine):
            bad.setdefault(k, []).append((i, v['set'], g, mine))
groups = {}
for k in sorted({k for v in gold['vectors'] for k in v['out'] if not k.startswith(('out_q_', 'out_qu_', 'out_qd_', 'out_et_', 'out_cv_', 'out_n_'))}):
    groups[k] = bad.get(k, [])
for k, lst in groups.items():
    ok(f'指令 {k[4:]}：{len(gold["vectors"])} 组输入和 PLCSIM 一致', not lst, '; '.join(f'#{i} {s} 金标={g} 本软件={m}' for i, s, g, m in lst[:4]))
if REPORT:
    for k, lst in bad.items():
        for i, s, g, m in lst:
            print(f'  {k:12s} #{i:3d} {s}  PLCSIM={g}  ours={m}')


# ------------------------------------------------ 2. 场景（定时器、计数器、沿）
def flips(samples, key):
    """[(t, 新值)]：采样里值变化的时刻。"""
    out, prev = [], None
    for s in samples:
        v = s['out'][key]
        if prev is not None and v != prev:
            out.append((s['t'], v))
        prev = v
    return out


# 场景是在同一台 PLC 上接着向量部分依次录的（计数器、沿计数不清零），所以用同一个软 PLC 接着跑
put(r, DEF)
r.scan({}, DT)
for sc in gold['scenarios']:
    mine, trace = [], []
    t, ei, si = 0.0, 0, 0
    ev, smp = sc['events'], sc['samples']
    et_keys = [k for k in (smp[0]['out'] if smp else {}) if k.startswith('out_et_')]
    end = max(smp[-1]['t'] if smp else 0, ev[-1]['t'] if ev else 0) + DT_SC
    while t <= end:
        while ei < len(ev) and ev[ei]['t'] <= t + DT_SC:        # 这个扫描周期里写进来的输入，本周期开始时生效
            put(r, {f'in_{k}': bool(v) for k, v in ev[ei]['set'].items()})
            ei += 1
        r.scan({}, DT_SC)
        t += DT_SC
        trace.append((t, {k: r.value(k) for k in et_keys}))
        while si < len(smp) and smp[si]['t'] <= t:
            mine.append({'t': smp[si]['t'], 'out': {k: r.value(k) for k in smp[si]['out']}})
            si += 1
    # 写输入后 4 ms 以内的采样和 PLCSIM 的扫描（约 1 ms 一次）赛跑，可能是写之前的也可能是写之后的状态：两边都不比
    keep = [i for i, x in enumerate(smp) if not any(0 <= x['t'] - e['t'] < RACE for e in ev)]
    smp, mine = [smp[i] for i in keep], [mine[i] for i in keep]
    keys = list(smp[0]['out']) if smp else []
    for k in keys:
        if k.startswith(('out_q_', 'out_qu_', 'out_qd_')):
            a, b = flips(smp, k), flips(mine, k)
            good = len(a) == len(b) and all(x[1] == y[1] and abs(x[0] - y[0]) <= TOL_T for x, y in zip(a, b))
            ok(f'场景 {sc["name"]}：{k[4:]} 翻转时刻和 PLCSIM 一致（±{int(TOL_T * 1000)} ms）', good, f'PLCSIM {a} 本软件 {b}')
        elif k.startswith('out_et_'):
            # 时间和数值都留 TOL_T：PLCSIM 的时钟比录制电脑慢约 4 %（虚拟机里），定时器到点的时刻会差十几毫秒
            def gap(x):
                return min((abs(int(v[k]) - int(x['out'][k])) for tt, v in trace if abs(tt - x['t']) <= TOL_T), default=10 ** 9)
            worst = max((gap(x) for x in smp), default=0)
            ok(f'场景 {sc["name"]}：{k[4:]} 和 PLCSIM 相差不超过 {int(TOL_T * 1000)} ms', worst <= TOL_T * 1000, f'最大差 {worst} ms')
        else:
            a = [x['out'][k] for x in smp]
            b = [y['out'][k] for y in mine]
            fa, fb = flips(smp, k), flips(mine, k)
            good = [v for _, v in fa] == [v for _, v in fb] and a[-1] == b[-1]
            ok(f'场景 {sc["name"]}：{k[4:]} 的取值序列和 PLCSIM 一致', good, f'PLCSIM {[v for _, v in fa]}→{a[-1]} 本软件 {[v for _, v in fb]}→{b[-1]}')

n_ok = sum(1 for _, c in res if c)
print(f'\n{n_ok}/{len(res)} 通过')
sys.exit(0 if n_ok == len(res) else 1)
