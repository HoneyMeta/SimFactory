"""7.0 顺控转梯形图（离线，不需要服务）：python tests/sfc_check.py [-v]

生成的梯形图放进软 PLC 内核里跑，按扫描检查活动步：
  一个扫描周期最多走一步（倒序 + 循环处的"刚进入"位）、并行分支同时置位、汇合要等前级步全部活动、
  初始步（块自己的初始化位 / 西门子首次扫描位 / OB100）、步计时器（S1.T）、N 输出集中驱动、S / R 保持、正反转自动互锁；
  两种写法（IEC / 西门子）、两种生成方式（FB / OB1）、OB1 是 SCL 时的调用、重新生成不重复；模型检查报错；生成的程序规范检查没有警告。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import i18n_pin  # noqa: E402,F401
import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding='utf-8')
from vfactory.plc import PlcRuntime  # noqa: E402
from vfactory.plc import project as P  # noqa: E402
from vfactory.plc import sfc  # noqa: E402
from vfactory.plc.lint import lint  # noqa: E402

VERBOSE = '-v' in sys.argv
res = []


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    if VERBOSE or not cond:
        print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:500])


IO = [{'name': 'Start', 'dir': 'in', 'addr': '%I0.0'}, {'name': 'S_A', 'dir': 'in', 'addr': '%I0.1'}, {'name': 'S_B', 'dir': 'in', 'addr': '%I0.2'},
      {'name': 'Stop', 'dir': 'in', 'addr': '%I0.3'},
      {'name': 'M1_FWD', 'dir': 'out', 'addr': '%Q0.0', 'comp': 'M1', 'signal': 'fwd'}, {'name': 'M1_REV', 'dir': 'out', 'addr': '%Q0.1', 'comp': 'M1', 'signal': 'rev'},
      {'name': 'Lamp', 'dir': 'out', 'addr': '%Q0.2'}, {'name': 'Valve', 'dir': 'out', 'addr': '%Q0.3'}, {'name': 'Horn', 'dir': 'out', 'addr': '%Q0.4'}]
LD60 = {'lang': 'LD', 'vars': [], 'source': {'rungs': []}}


def T(tid, fr, to, cond):
    return {'id': tid, 'from': fr, 'to': to, 'cond': cond}


def S(sid, *acts, initial=False, time=None):
    d = {'id': sid, 'initial': initial, 'actions': [{'q': q, 'var': v} for q, v in acts]}
    if time:
        d['time'] = time
    return d


LOOP = {'name': 'Seq', 'steps': [S('S0', initial=True), S('S1', ('N', 'Lamp')), S('S2', ('N', 'Valve'))],
        'transitions': [T('T1', 'S0', 'S1', 'TRUE'), T('T2', 'S1', 'S2', 'TRUE'), T('T3', 'S2', 'S0', 'TRUE')]}
PAR = {'name': 'Par', 'steps': [S('S0', initial=True), S('S1', ('N', 'Lamp')), S('S2', ('N', 'Valve')), S('S3'), S('S4'), S('S5', ('N', 'Horn'))],
       'transitions': [T('T1', 'S0', ['S1', 'S2'], 'Start'), T('T2', 'S1', 'S3', 'S_A'), T('T3', 'S2', 'S4', 'S_B'),
                       T('T4', ['S3', 'S4'], 'S5', 'TRUE'), T('T5', 'S5', 'S0', 'NOT Start')]}


class Run:
    def __init__(self, r, io=IO):
        self.r = r
        pj = r['project']
        self.rt = PlcRuntime(P.to_program(pj) if P.is_legacy(pj) else pj, io=io)
        assert self.rt.last_compile['ok'], self.rt.last_compile['errors']
        self.path = {k: v['path'] for k, v in r['map']['steps'].items()}

    def scan(self, inputs=None, dt=0.02):
        self.rt.scan(dict({'Start': False, 'S_A': False, 'S_B': False, 'Stop': False}, **(inputs or {})), dt)
        return self.active()

    def active(self):
        return sorted(k for k, p in self.path.items() if self.rt.value(p))

    def out(self, n):
        return self.rt.outputs.get(n)


def conv(model, project=None, mode='fb', io=IO):
    r = sfc.convert(model, copy.deepcopy(project if project is not None else LD60), io, mode)
    if not r['ok']:
        print('  convert failed', r['errors'][:3])
    return r


# ============================================================ 一个扫描周期最多走一步（含循环）
for mode in ('fb', 'ob1'):
    r = conv(LOOP, mode=mode)
    ok(f'[{mode}] 生成成功、能编译', r['ok'] and r['compile']['ok'], r['errors'][:2])
    if not r['ok']:
        continue
    run = Run(r)
    seq = [run.scan() for _ in range(9)]
    ok(f'[{mode}] 条件一直成立：每个周期正好一个活动步，按 S1 → S2 → S0 → S1 … 一步一步走（循环处不连跳）',
       seq == [['S1'], ['S2'], ['S0'], ['S1'], ['S2'], ['S0'], ['S1'], ['S2'], ['S0']], seq)
    ok(f'[{mode}] N 输出只在步活动时为 1', run.scan() == ['S1'] and run.out('Lamp') is True and run.out('Valve') is False, run.rt.outputs)
    tr = r['map']['transitions']
    blk = next(b for b in r['project']['blocks'] if b['name'] == r['block'])
    rungs = blk['source']['rungs']
    ok(f'[{mode}] 每个转换一个程序段，倒序（T3 → T2 → T1），map 指到对应程序段', tr['T3']['rung'] < tr['T2']['rung'] < tr['T1']['rung']
       and all(tid in rungs[x['rung']]['title'] for tid, x in tr.items()), tr)
    outs = [i for i, rg in enumerate(rungs) if any(str(e.get('t')) == 'COIL' for e in rg['elements'] if isinstance(e, dict))]
    ok(f'[{mode}] 输出线圈集中在最后', outs and min(outs) > max(x['rung'] for x in tr.values()), outs)
    ok(f'[{mode}] 生成的程序规范检查没有提示以上的结果', not [f for f in lint(r['project'], IO)['findings'] if f['severity'] != 'hint'],
       lint(r['project'], IO)['findings'][:3])

r = conv(LOOP, mode='fb')
ok('fb：FB + 背景数据块 + OB1 里调用，I/O 做成块参数', r['block'] == 'Seq' and r['instance'] == 'Seq_DB'
   and any(d['name'] == 'Seq_DB' and d['kind'] == 'instance' and d['of'] == 'Seq' for d in r['project']['dbs'])
   and {(p['name'], p['section']) for p in r['map']['params']} == {('Lamp', 'VAR_OUTPUT'), ('Valve', 'VAR_OUTPUT')}
   and any(e.get('t') == 'CALL' and e.get('inst') == 'Seq_DB' for rg in P.ob1(r['project'])['source']['rungs'] for e in rg['elements']), r['map'])
ok('fb：块里存着顺控模型（可以再编辑）', next(b for b in r['project']['blocks'] if b['name'] == 'Seq').get('sfc', {}).get('steps'))
r2 = conv(LOOP, project=r['project'], mode='fb')
ok('fb：重新生成替换原来的块，OB1 里只有一处调用', r2['ok'] and sum(1 for b in r2['project']['blocks'] if b['name'] == 'Seq') == 1
   and sum(1 for rg in P.ob1(r2['project'])['source']['rungs'] for e in rg['elements'] if e.get('t') == 'CALL') == 1
   and len(r2['project']['dbs']) == 1, [b['name'] for b in r2['project']['blocks']])
r = conv(LOOP, mode='ob1')
ok('ob1：6.0 程序还是 6.0 形状（步位是 OB1 的变量）', P.is_legacy(r['project']) and {'Step_S0', 'SFC_Init'} <= {v['name'] for v in P.ob1(r['project'])['vars']}, P.ob1(r['project'])['vars'])
user = {'lang': 'LD', 'vars': [{'name': 'x', 'type': 'BOOL'}], 'source': {'rungs': [{'elements': [{'t': 'NO', 'var': 'Stop'}, {'t': 'COIL', 'var': 'x'}]}]}}
r = conv(LOOP, project=user, mode='ob1')
r2 = conv(dict(LOOP, steps=LOOP['steps'][:2] + [S('S2', ('N', 'Horn'))]), project=r['project'], mode='ob1')
ob = P.ob1(r2['project'])
ok('ob1：保留自己的梯级和变量；重新生成只换掉生成的部分', r2['ok'] and ob['source']['rungs'][0]['elements'][0]['var'] == 'Stop'
   and sum(1 for rg in ob['source']['rungs'] if rg.get('sfc') == 'Seq') == len([rg for rg in P.ob1(r['project'])['source']['rungs'] if rg.get('sfc')])
   and [v['name'] for v in ob['vars']].count('Step_S0') == 1 and 'x' in [v['name'] for v in ob['vars']]
   and any('Horn' in json.dumps(rg, ensure_ascii=False) for rg in ob['source']['rungs']) and not any('Valve' in json.dumps(rg) for rg in ob['source']['rungs']),
   [rg.get('title') for rg in ob['source']['rungs']])
r = conv(LOOP, project={'lang': 'ST', 'vars': [], 'source': 'Lamp := Start;'}, mode='ob1')
ok('ob1：OB1 是 SCL 时报错，要用 fb', not r['ok'] and 'fb' in r['errors'][0]['msg'], r['errors'])

# ============================================================ 并行分支与汇合
for mode in ('fb', 'ob1'):
    r = conv(PAR, mode=mode)
    if not r['ok']:
        ok(f'[{mode}] 并行：生成', False, r['errors'])
        continue
    run = Run(r)
    a0 = run.scan()
    a1 = run.scan({'Start': True})
    ok(f'[{mode}] 并行分支：S0 转换后 S1、S2 同时活动', a0 == ['S0'] and a1 == ['S1', 'S2'] and run.out('Lamp') and run.out('Valve'), (a0, a1))
    a2 = run.scan({'Start': True, 'S_A': True})
    a3 = run.scan({'Start': True, 'S_A': True})
    ok(f'[{mode}] 汇合：只有一路走完（S3、S2）不转换', a2 == ['S2', 'S3'] and a3 == ['S2', 'S3'], (a2, a3))
    a4 = run.scan({'Start': True, 'S_B': True})
    a5 = run.scan({'Start': True})
    ok(f'[{mode}] 汇合：两路都走完（S3、S4）下个周期才到 S5，前级步全部复位', a4 == ['S3', 'S4'] and a5 == ['S5'] and run.out('Horn'), (a4, a5))
    a6 = run.scan({'Start': False})
    ok(f'[{mode}] 回到初始步', a6 == ['S0'] and not run.out('Horn'), a6)

# ============================================================ 初始步：首次扫描位 / OB100，两种写法
dev = {'cpu': 'c14', 'board': None, 'modules': [], 'sysmem': {'enable': True, 'byte': 1}, 'clockmem': {'enable': False, 'byte': 0}, 'retain_mb': 0,
       'on_error': 'diag'}
pj = P.blank_project('siemens', 'SCL')
pj['device'] = dev
pj['blocks'][0]['source'] = 'Horn := Stop;'
r = conv(LOOP, project=pj, mode='fb')
fb = next(b for b in r['project']['blocks'] if b['name'] == 'Seq') if r['ok'] else {'source': {'rungs': [{'elements': []}]}}
ok('西门子写法 + 系统存储器：初始步用首次扫描位 %M1.0', r['ok'] and fb['source']['rungs'][0]['elements'][0]['var'] == '%M1.0'
   and 'SFC_Init' not in [v['name'] for v in fb['vars']], fb['source']['rungs'][0])
src = P.ob1(r['project'])['source']
ok('OB1 是 SCL：调用写在 REGION SFC Seq 里，原来的程序保留', 'REGION SFC Seq' in src and '"Seq_DB"(' in src and 'Horn := Stop;' in src, src)
run = Run(r)
seq = [run.scan() for _ in range(4)]
ok('西门子写法：首次扫描置位初始步，之后一步一步走', seq == [['S1'], ['S2'], ['S0'], ['S1']], seq)
r2 = conv(LOOP, project=r['project'], mode='fb')
ok('重新生成：OB1 里的 REGION 只有一个', P.ob1(r2['project'])['source'].count('REGION SFC Seq') == 1, P.ob1(r2['project'])['source'])
for lang in ('LAD', 'SCL'):
    pj = P.blank_project('iec', 'LAD')
    ob100 = {'name': 'Startup', 'kind': 'OB', 'number': 100, 'lang': lang, 'vars': [],
             'source': {'rungs': [{'elements': [{'t': 'NO', 'var': 'Stop'}, {'t': 'SET', 'var': 'Horn'}]}]} if lang == 'LAD' else 'Horn := Stop;'}
    pj['blocks'].append(ob100)
    r = conv(LOOP, project=pj, mode='fb')
    r = conv(LOOP, project=r['project'], mode='fb')
    ob = next(b for b in r['project']['blocks'] if b['name'] == 'Startup')
    txt = json.dumps(ob['source'], ensure_ascii=False)
    fb = next(b for b in r['project']['blocks'] if b['name'] == 'Seq')
    ok(f'有 OB100（{lang}）：初始步在 OB100 里置位（重新生成不重复），FB 里没有初始化程序段', r['ok'] and txt.count('Seq_DB') == 1 and 'Horn' in txt
       and 'SFC_Init' not in json.dumps(fb['source']), txt)
    run = Run(r)
    seq = [run.scan() for _ in range(3)]
    ok(f'有 OB100（{lang}）：第一个周期初始步已经活动', seq == [['S1'], ['S2'], ['S0']], seq)

# ============================================================ 步计时器、S / R、互锁
TM = {'name': 'Tm', 'steps': [S('S0', initial=True), S('S1', ('N', 'M1_FWD'), ('S', 'Lamp')), S('S2', ('N', 'M1_REV'), time='T#200ms'),
                              S('S3', ('R', 'Lamp'))],
      'transitions': [T('T1', 'S0', 'S1', 'Start'), T('T2', 'S1', 'S2', 'S1.T >= T#100ms'), T('T3', 'S2', 'S3', 'S2.T >= T#200ms'),
                      T('T4', 'S3', 'S0', 'NOT Start')]}
r = conv(TM, mode='fb')
run = Run(r)
seq = [run.scan({'Start': True}, 0.05) for _ in range(10)]
i1 = seq.index(['S2']) if ['S2'] in seq else -1
i2 = seq.index(['S3']) if ['S3'] in seq else -1
ok('步计时器：S1.T >= 100ms 后到 S2，S2.T >= 200ms 后到 S3（每周期 50ms）', i1 in (2, 3) and i2 - i1 in (4, 5), seq)
fb = next(b for b in r['project']['blocks'] if b['name'] == 'Tm')
src = json.dumps(fb['source'], ensure_ascii=False)
ok('S1.T 换成步计时器的 ET，S2 的计时器用 time 设定值', 'Step_S1_T.ET' in src and '"T#200ms"' in src and 'Step_S2_T.ET' in src, src[:300])
run = Run(r)
run.scan({'Start': True})
lamp1 = run.out('Lamp')
for _ in range(4):
    run.scan({'Start': True}, 0.05)
lamp2 = run.out('Lamp')
for _ in range(8):
    run.scan({'Start': True}, 0.05)
ok('S 置位后离开这一步还保持，R 动作复位', lamp1 is True and lamp2 is True and run.active() == ['S3'] and run.out('Lamp') is False, (lamp1, lamp2, run.active()))
il = [rg for rg in fb['source']['rungs'] if any(e.get('t') == 'COIL' and e.get('var') == 'M1_FWD' for e in rg['elements'])][0]
ok('正反转一对输出：线圈前自动串对方的常闭触点', any(e.get('t') == 'NC' and e.get('var') == 'M1_REV' for e in il['elements']), il)
ok('生成的程序规范检查没有警告（互锁、I/O 参数化）', not [f for f in lint(r['project'], IO)['findings'] if f['severity'] != 'hint'], lint(r['project'], IO)['findings'])
NN = {'name': 'Nn', 'steps': [S('S0', ('N', 'Lamp'), initial=True), S('S1'), S('S2', ('N', 'Lamp'))],
      'transitions': [T('T1', 'S0', 'S1', 'Start'), T('T2', 'S1', 'S2', 'S_A'), T('T3', 'S2', 'S0', 'S_B')]}
r = conv(NN, mode='ob1')
coils = [rg for rg in P.ob1(r['project'])['source']['rungs'] if any(e.get('t') == 'COIL' for e in rg['elements'] if isinstance(e, dict))]
ok('同一个输出在两步里 N：只有一个线圈，两步并联', len(coils) == 1 and coils[0]['elements'][0].get('par'), coils)
run = Run(r)
v = [(run.scan(i), run.out('Lamp')) for i in ({}, {'Start': True}, {'S_A': True}, {'S_B': True})]
ok('并联驱动：S0、S2 时 Lamp 亮，S1 时灭', [x[1] for x in v] == [True, False, True, True] and v[3][0] == ['S0'], v)

# ============================================================ 条件转触点
r = conv({'name': 'Cx', 'steps': [S('S0', initial=True), S('S1')],
          'transitions': [T('T1', 'S0', 'S1', 'NOT (Start AND S_A) OR (S_B XOR Stop)'), T('T2', 'S1', 'S0', '"Start" = FALSE AND NOT (S_A <> S_B)')]}, mode='ob1')
ob = P.ob1(r['project'])
t1 = ob['source']['rungs'][r['map']['transitions']['T1']['rung']]
ok('条件：NOT (a AND b) → 两个常闭并联；XOR 展开；比较取反换符号', r['ok'] and 'NC' in json.dumps(t1) and json.dumps(t1).count('"par"') >= 2,
   t1['elements'])
run = Run(r)
cases = [({'Start': True, 'S_A': True, 'S_B': False, 'Stop': False}, ['S0']), ({'Start': True, 'S_A': True, 'S_B': True, 'Stop': False}, ['S1'])]
got = []
for ins, _exp in cases:
    run = Run(r)
    got.append(run.scan(ins))
ok('条件：和 SCL 的值一样（a AND b 且 XOR 不成立时不转换，XOR 成立时转换）', got == [c[1] for c in cases], got)

# ============================================================ 模型检查
def errs(model, project=None, mode='fb'):
    return [e['msg'] for e in sfc.convert(model, copy.deepcopy(project or LD60), IO, mode)['errors']]


bad = {
    '没有初始步': {'name': 'B', 'steps': [S('S0')], 'transitions': []},
    '两个初始步': {'name': 'B', 'steps': [S('S0', initial=True), S('S1', initial=True)], 'transitions': []},
    '步编号重复': {'name': 'B', 'steps': [S('S0', initial=True), S('S0')], 'transitions': []},
    '步编号不合法': {'name': 'B', 'steps': [S('0S', initial=True)], 'transitions': []},
    '转换引用不存在的步': {'name': 'B', 'steps': [S('S0', initial=True)], 'transitions': [T('T1', 'S0', 'S9', 'TRUE')]},
    '条件写错': {'name': 'B', 'steps': [S('S0', initial=True), S('S1')], 'transitions': [T('T1', 'S0', 'S1', 'Start AND')]},
    '条件没写': {'name': 'B', 'steps': [S('S0', initial=True), S('S1')], 'transitions': [T('T1', 'S0', 'S1', '')]},
    '走不到的步': {'name': 'B', 'steps': [S('S0', initial=True), S('S1')], 'transitions': []},
    '自己转到自己': {'name': 'B', 'steps': [S('S0', initial=True)], 'transitions': [T('T1', 'S0', 'S0', 'TRUE')]},
    'N 和 S 混用': {'name': 'B', 'steps': [S('S0', ('N', 'Lamp'), initial=True), S('S1', ('S', 'Lamp'))], 'transitions': [T('T1', 'S0', 'S1', 'TRUE')]},
    '限定符不对': {'name': 'B', 'steps': [S('S0', ('D', 'Lamp'), initial=True)], 'transitions': []},
    '时间写错': {'name': 'B', 'steps': [S('S0', initial=True, time='2 秒')], 'transitions': []},
    '块名不合法': {'name': '1B', 'steps': [S('S0', initial=True)], 'transitions': []},
    '步位和 I/O 重名': {'name': 'B', 'prefix': '', 'steps': [S('Start', initial=True)], 'transitions': []},
    '块名和已有的块重名': {'name': 'Main', 'steps': [S('S0', initial=True)], 'transitions': []},
    '块名和已有的数据块重名': {'name': 'Seq', 'steps': [S('S0', initial=True)], 'transitions': [], '_dbs': [{'name': 'Seq_DB', 'number': 5, 'kind': 'global', 'vars': []}]},
}
for k, mdl in bad.items():
    pj = None
    if '_dbs' in mdl:
        pj = P.blank_project('iec', 'LAD')
        pj['dbs'] = mdl.pop('_dbs')
    e = errs(mdl, pj)
    ok(f'模型检查：{k} → 报错', e and ('重名' not in k or '已经在用了' in e[0]), e)
ok('模型检查：合法的模型没有错误', not errs(LOOP) and not errs(PAR) and not errs(TM))
chk = sfc.check(PAR)
ok('check()：给出步的先后（汇合的后续步排在两路之后）', chk[2]['S5'] == 3 and chk[2]['S1'] == chk[2]['S2'] == 1, chk[2])

# ============================================================ 结果
n_ok = sum(1 for _, x in res if x)
print(f'{n_ok}/{len(res)} 通过')
for name, x in res:
    if not x:
        print('FAIL', name)
sys.exit(0 if n_ok == len(res) else 1)
