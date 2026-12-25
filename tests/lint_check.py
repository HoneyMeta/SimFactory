"""7.0 规范检查（离线，不需要服务）：python tests/lint_check.py [-v]

覆盖：15 条规则每条至少一个正例（该报的报）和反例（不该报的不报）；规则设置（开关、级别、格式检查）；
编译不过时只做 I/O 表检查；发布门槛：所有随软件发的参考程序（15 个场景的参考答案、课程/模板/工厂里的程序、练习 PLC 示例）
没有高于"提示"的结果。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import i18n_pin  # noqa: E402,F401
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding='utf-8')
from vfactory.plc import lint as LT  # noqa: E402
from vfactory.plc import project as P  # noqa: E402

VERBOSE = '-v' in sys.argv
res = []


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    if VERBOSE or not cond:
        print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:400])


IO = [{'name': 'Start', 'dir': 'in', 'addr': '%I0.0', 'comp': 'B1', 'contact': 'NO'},
      {'name': 'Stop', 'dir': 'in', 'addr': '%I0.1', 'comp': 'B2', 'contact': 'NC', 'comment': '停止按钮'},
      {'name': 'EStop', 'dir': 'in', 'addr': '%I0.2', 'comp': 'ES1', 'contact': 'NC'},
      {'name': 'FwdBtn', 'dir': 'in', 'addr': '%I0.3', 'contact': 'NO'},
      {'name': 'RevBtn', 'dir': 'in', 'addr': '%I0.4', 'contact': 'NO'},
      {'name': 'Sensor', 'dir': 'in', 'addr': '%I0.5', 'contact': 'NO'},
      {'name': 'Level', 'dir': 'in', 'type': 'INT', 'addr': '%IW64'},
      {'name': 'M1_FWD', 'dir': 'out', 'addr': '%Q0.0', 'comp': 'M1', 'signal': 'fwd'},
      {'name': 'M1_REV', 'dir': 'out', 'addr': '%Q0.1', 'comp': 'M1', 'signal': 'rev'},
      {'name': 'KM_Y', 'dir': 'out', 'addr': '%Q0.2', 'comment': '星形接触器'},
      {'name': 'KM_D', 'dir': 'out', 'addr': '%Q0.3', 'comment': '三角形接触器'},
      {'name': 'Lamp', 'dir': 'out', 'addr': '%Q0.4'},
      {'name': 'Lamp2', 'dir': 'out', 'addr': '%Q0.5'},
      {'name': 'LAMP_FWD', 'dir': 'out', 'addr': '%Q0.6', 'comp': 'LP1', 'signal': 'on'},
      {'name': 'LAMP_REV', 'dir': 'out', 'addr': '%Q0.7', 'comp': 'LP2', 'signal': 'on'},
      {'name': 'AO_Speed', 'dir': 'out', 'type': 'INT', 'addr': '%QW64', 'comment': '变频器转速给定'},
      {'name': 'Display', 'dir': 'out', 'type': 'INT', 'addr': '%QW66', 'comment': '数码管'}]
COMPS = {'B1': {'id': 'B1', 'type': 'button'}, 'B2': {'id': 'B2', 'type': 'button', 'params': {'nc': True, 'label': '停止'}},
         'ES1': {'id': 'ES1', 'type': 'estop'}, 'M1': {'id': 'M1', 'type': 'motor'},
         'LP1': {'id': 'LP1', 'type': 'lamp'}, 'LP2': {'id': 'LP2', 'type': 'lamp'}}


def st(src, vars_=None):
    return {'lang': 'ST', 'vars': vars_ or [], 'source': src}


def ld(rungs, vars_=None):
    return {'lang': 'LD', 'vars': vars_ or [], 'source': {'rungs': [{'elements': r} for r in rungs]}}


def E(t, var=None, **kw):
    d = {'t': t}
    if var is not None:
        d['var'] = var
    d.update(kw)
    return d


def run(prog, io=None, rules=None):
    r = LT.lint(prog, IO if io is None else io, COMPS, rules)
    if not r['ok']:
        print('  (编译不过)', r['errors'][:2])
    return r


def has(r, rule):
    return [f for f in r['findings'] if f['rule'] == rule]


def case(rule, label, prog, expect, io=None, **kw):
    r = run(prog, io)
    fs = has(r, rule)
    ok(f'{rule} {"正例" if expect else "反例"}：{label}', bool(fs) == bool(expect) and r['ok'], [(f['msg'], f.get('rung', f.get('line'))) for f in r['findings']])
    if fs and kw.get('check'):
        ok(f'{rule}：{label} 的结果字段', kw['check'](fs[0]), fs[0])
    return fs


def proj(blocks, tags=None, dialect='iec'):
    pj = P.blank_project(dialect, 'SCL')
    pj['blocks'] = blocks
    if tags:
        pj['tags'] = tags
    return pj


def blk(name, kind, src, number=None, lang='SCL', vars_=None):
    b = {'name': name, 'kind': kind, 'lang': lang, 'vars': vars_ or [], 'source': src}
    if number is not None:
        b['number'] = number
    return b


# ============================================================ 目录、设置
cat = LT.catalogue()
ok('目录：15 条规则，编号不重复', len(cat) == 15 and len({c['id'] for c in cat}) == 15, [c['id'] for c in cat])
ok('目录：每条有名称、说明、默认级别', all(c['title'] and c['desc'] and c['severity'] in LT.SEVERITIES for c in cat))
ok('目录：停止按钮那条只看 I/O 表、默认只提示', next(c for c in cat if c['id'] == 'stop_button_no')['severity'] == 'hint'
   and next(c for c in cat if c['id'] == 'stop_button_no')['scope'] == 'io')
ok('目录：替换后的两条（边沿存储位重复使用、Temp 先读后写）在，旧的两条不在',
   {'edge_bit_reuse', 'temp_read_before_write'} <= {c['id'] for c in cat} and not {'const_compare', 'no_fault_reset'} & {c['id'] for c in cat})
ok('设置：只留和默认不同的项', LT.clean_config({'double_coil': {'enabled': True, 'severity': 'warning'}, 'write_only': 'error', 'unused_var': 'off',
                                              'addr_overlap': False}) == {'write_only': {'severity': 'error'}, 'unused_var': {'enabled': False},
                                                                          'addr_overlap': {'enabled': False}})
for bad in ({'no_such_rule': True}, {'double_coil': {'severity': 'fatal'}}, ['double_coil'], {'double_coil': 3}):
    try:
        LT.clean_config(bad)
        ok(f'设置：不合法的 {bad} 报错', False)
    except ValueError as e:
        ok(f'设置：不合法的 {json.dumps(bad, ensure_ascii=False)} 报错', bool(str(e)))
eff = LT.effective({'double_coil': {'enabled': False}})
ok('设置：effective 每条都有 enabled / severity', len(eff) == 15 and eff['double_coil'] == {'enabled': False, 'severity': 'warning'}
   and eff['stop_button_no'] == {'enabled': True, 'severity': 'hint'})

# ============================================================ 1 双线圈
DC_BAD = ld([[E('NO', 'Start'), E('COIL', 'Lamp')], [E('NO', 'Sensor'), E('COIL', 'Lamp')]])
fs = case('double_coil', '两个梯级都用线圈输出 Lamp', DC_BAD, True,
          check=lambda f: f['rung'] == 1 and f['var'] == 'Lamp' and f['elems'] == ['r1e1'] and f['severity'] == 'warning' and f['others'] == [{'block': 'Main', 'rung': 0}])
case('double_coil', '条件并联到一个线圈', ld([[{'par': [[E('NO', 'Start')], [E('NO', 'Sensor')]]}, E('COIL', 'Lamp')]]), False)
case('double_coil', '置位 / 复位线圈分在两个梯级', ld([[E('NO', 'Start'), E('SET', 'Lamp')], [E('NO', 'Sensor'), E('RESET', 'Lamp')]]), False)
case('double_coil', 'SCL 里多处赋值不算', st('Lamp := Start;\nIF Sensor THEN Lamp := FALSE; END_IF;'), False)
case('double_coil', '同一梯级两个并联线圈', ld([[E('NO', 'Start'), {'par': [[E('COIL', 'Lamp')], [E('COIL', 'Lamp2')]]}]]), False)
case('double_coil', '传送 / 运算盒子写同一个变量', ld([[E('NO', 'Start'), {'t': 'MOVE', 'in': '1', 'out': 'Display'}],
                                                  [E('NO', 'Sensor'), {'t': 'MATH', 'op': 'ADD', 'a': 'Display', 'b': '1', 'out': 'Display'}]]), False)
_pj = proj([blk('Main', 'OB', {'rungs': [{'elements': [E('NO', 'Start'), E('COIL', '"D".x')]}, {'elements': [E('NO', 'Sensor'), E('COIL', '"D".x')]},
                                         {'elements': [E('NO', 'Start'), E('COIL', '"D".y')]}]}, 1, lang='LAD')],
           tags=[{'name': 'Start', 'type': 'Bool', 'addr': '%I0.0'}, {'name': 'Sensor', 'type': 'Bool', 'addr': '%I0.5'}], dialect='siemens')
_pj['dbs'] = [{'name': 'D', 'number': 5, 'kind': 'global', 'vars': [{'name': 'x', 'type': 'Bool'}, {'name': 'y', 'type': 'Bool'}]}]
_dc = has(LT.lint(_pj, [], {}, None), 'double_coil')
ok('double_coil：DB 成员只报同一个成员，名字按 "D".x 显示（7.0.1）', len(_dc) == 1 and _dc[0]['var'] == '"D".x', [(f['var'], f['msg']) for f in _dc])
r = run(DC_BAD, rules={'double_coil': {'enabled': False}})
ok('设置：关掉的规则不报', not has(r, 'double_coil'), r['findings'])
r = run(DC_BAD, rules={'double_coil': 'error'})
ok('设置：改级别后按新级别报', has(r, 'double_coil') and has(r, 'double_coil')[0]['severity'] == 'error' and r['counts']['error'] == 1, r['counts'])

# ============================================================ 2 停止按钮接常开（只看 I/O 表）
io_no = [dict(e, contact='NO') if e['name'] == 'Stop' else e for e in IO]
SEAL = st('Lamp := (Start OR Lamp) AND Stop;')
fs = case('stop_button_no', 'I/O 表里停止按钮是常开', SEAL, True, io=io_no,
          check=lambda f: f['severity'] == 'hint' and f.get('io') == 'Stop' and f['block'] == '' and 'rung' not in f and 'line' not in f)
case('stop_button_no', '停止按钮是常闭', SEAL, False)
case('stop_button_no', '只看接线：程序里用常闭触点也不报', ld([[E('NO', 'Start'), E('NC', 'Stop'), E('COIL', 'Lamp')]]), False)
io_name = [{'name': 'STOP_PB', 'dir': 'in', 'addr': '%I1.0', 'contact': 'NO'}, {'name': 'Lamp', 'dir': 'out', 'addr': '%Q0.4'}]
case('stop_button_no', '没有部件时按名字认出停止按钮', st('Lamp := NOT STOP_PB;'), True, io=io_name)
io_s_top = [{'name': 'S_TOP', 'dir': 'in', 'addr': '%I1.0', 'contact': 'NO', 'comp': 'S1'}, {'name': 'Lamp', 'dir': 'out', 'addr': '%Q0.4'}]
case('stop_button_no', '传感器 S_TOP 不是停止按钮', st('Lamp := S_TOP;'), False, io=io_s_top)

# ============================================================ 3 急停接常开
io_es = [dict(e, contact='NO') if e['name'] == 'EStop' else e for e in IO]
case('estop_no', 'I/O 表里急停是常开', st('Lamp := Start AND EStop;'), True, io=io_es, check=lambda f: f['severity'] == 'warning' and f['io'] == 'EStop')
case('estop_no', '急停是常闭', st('Lamp := Start AND EStop;'), False)
case('estop_no', '没有部件时按名字认出急停（不当成停止按钮）', st('Lamp := NOT E_STOP;'), True,
     io=[{'name': 'E_STOP', 'dir': 'in', 'addr': '%I1.0', 'contact': 'NO'}, {'name': 'Lamp', 'dir': 'out', 'addr': '%Q0.4'}])
r = run(st('Lamp := NOT E_STOP;'), io=[{'name': 'E_STOP', 'dir': 'in', 'addr': '%I1.0', 'contact': 'NO'}, {'name': 'Lamp', 'dir': 'out', 'addr': '%Q0.4'}])
ok('急停不重复报成停止按钮', not has(r, 'stop_button_no'), r['findings'])

# ============================================================ 4 正反转互锁
FR_BAD = st('M1_FWD := (FwdBtn OR M1_FWD) AND Stop;\nM1_REV := (RevBtn OR M1_REV) AND Stop;')
case('fwd_rev_interlock', 'SCL 自锁但没有互锁', FR_BAD, True, check=lambda f: f['severity'] == 'warning' and f.get('line') in (1, 2))
case('fwd_rev_interlock', 'SCL 串了对方的 NOT', st('M1_FWD := (FwdBtn OR M1_FWD) AND Stop AND NOT M1_REV;\nM1_REV := (RevBtn OR M1_REV) AND Stop AND NOT M1_FWD;'), False)
case('fwd_rev_interlock', 'LD 没有互锁触点',
     ld([[{'par': [[E('NO', 'FwdBtn')], [E('NO', 'M1_FWD')]]}, E('NO', 'Stop'), E('COIL', 'M1_FWD')],
         [{'par': [[E('NO', 'RevBtn')], [E('NO', 'M1_REV')]]}, E('NO', 'Stop'), E('COIL', 'M1_REV')]]), True,
     check=lambda f: f['rung'] in (0, 1) and f['elems'])
case('fwd_rev_interlock', 'LD 串了对方的常闭触点',
     ld([[{'par': [[E('NO', 'FwdBtn')], [E('NO', 'M1_FWD')]]}, E('NO', 'Stop'), E('NC', 'M1_REV'), E('COIL', 'M1_FWD')],
         [{'par': [[E('NO', 'RevBtn')], [E('NO', 'M1_REV')]]}, E('NO', 'Stop'), E('NC', 'M1_FWD'), E('COIL', 'M1_REV')]]), False)
case('fwd_rev_interlock', '一边有互锁一边没有', ld([[E('NO', 'FwdBtn'), E('NC', 'M1_REV'), E('COIL', 'M1_FWD')], [E('NO', 'RevBtn'), E('COIL', 'M1_REV')]]), True)
case('fwd_rev_interlock', '状态机：同一个步号变量取不同值（互斥）', st('M1_FWD := Step = 1 OR Step = 3;\nM1_REV := Step = 2;', [{'name': 'Step', 'type': 'INT'}]), False)
case('fwd_rev_interlock', '状态机：两个输出都可能在第 3 步', st('M1_FWD := Step = 1 OR Step = 3;\nM1_REV := Step = 2 OR Step = 3;', [{'name': 'Step', 'type': 'INT'}]), True)
case('fwd_rev_interlock', 'CASE 里置位没有检查对方', st('CASE Step OF\n 1: IF FwdBtn THEN M1_FWD := TRUE; END_IF;\n 2: IF RevBtn THEN M1_REV := TRUE; END_IF;\n'
                                                  ' 3: M1_FWD := FALSE; M1_REV := FALSE;\nEND_CASE;', [{'name': 'Step', 'type': 'INT'}]), True)
case('fwd_rev_interlock', 'CASE 里置位前检查对方', st('CASE Step OF\n 1: IF FwdBtn AND NOT M1_REV THEN M1_FWD := TRUE; END_IF;\n'
                                                ' 2: IF RevBtn AND NOT M1_FWD THEN M1_REV := TRUE; END_IF;\n 3: M1_FWD := FALSE; M1_REV := FALSE;\nEND_CASE;',
                                                [{'name': 'Step', 'type': 'INT'}]), False)
case('fwd_rev_interlock', '换向：同一分支里先复位对方', st('IF FwdBtn THEN M1_REV := FALSE; M1_FWD := TRUE; END_IF;\n'
                                                   'IF RevBtn THEN M1_FWD := FALSE; M1_REV := TRUE; END_IF;\nIF NOT Stop THEN M1_FWD := FALSE; M1_REV := FALSE; END_IF;'), False)
case('fwd_rev_interlock', '只写了一个方向不报', st('M1_FWD := (FwdBtn OR M1_FWD) AND Stop;'), False)
case('fwd_rev_interlock', '指示灯 LAMP_FWD / LAMP_REV 不是正反转', st('LAMP_FWD := FwdBtn;\nLAMP_REV := RevBtn;'), False)
case('fwd_rev_interlock', '没有部件时按名字配对（变量表的 Q 区变量）',
     proj([blk('Main', 'OB', 'Conv_FWD := FwdBtn;\nConv_REV := RevBtn;', 1)],
          tags=[{'name': 'Conv_FWD', 'type': 'BOOL', 'addr': '%Q2.0'}, {'name': 'Conv_REV', 'type': 'BOOL', 'addr': '%Q2.1'}]), True)

# ============================================================ 5 星三角
SD_TON = [{'name': 'T1', 'type': 'TON'}, {'name': 'Run', 'type': 'BOOL'}]
case('star_delta', '没有互锁（只靠定时器切换）', st('Run := (Start OR Run) AND Stop;\nT1(IN := Run, PT := T#5s);\nKM_Y := Run AND NOT T1.Q;\nKM_D := Run AND T1.Q;', SD_TON), True,
     check=lambda f: f['var'] == 'KM_D' and f.get('line') in (3, 4))
case('star_delta', '互锁 + 延时', st('Run := (Start OR Run) AND Stop;\nT1(IN := Run, PT := T#5s);\nKM_Y := Run AND NOT T1.Q AND NOT KM_D;\nKM_D := Run AND T1.Q AND NOT KM_Y;',
                                   SD_TON), False)
case('star_delta', '有互锁但没有延时', st('Run := (Start OR Run) AND Stop;\nKM_Y := Run AND NOT Sensor AND NOT KM_D;\nKM_D := Run AND Sensor AND NOT KM_Y;',
                                        [{'name': 'Run', 'type': 'BOOL'}]), True)
case('star_delta', 'LD：互锁触点 + 定时器',
     ld([[{'par': [[E('NO', 'Start')], [E('NO', 'Run')]]}, E('NO', 'Stop'), E('COIL', 'Run')],
         [E('NO', 'Run'), {'t': 'FB', 'fb': 'TON', 'inst': 'T1', 'in': {'PT': 'T#5s'}}, E('COIL', 'Tdone')],
         [E('NO', 'Run'), E('NC', 'Tdone'), E('NC', 'KM_D'), E('COIL', 'KM_Y')],
         [E('NO', 'Run'), E('NO', 'Tdone'), E('NC', 'KM_Y'), E('COIL', 'KM_D')]], [{'name': 'Run', 'type': 'BOOL'}, {'name': 'Tdone', 'type': 'BOOL'}]), False)

# ============================================================ 6 背景数据重复使用
case('instance_reuse', 'SCL 同一个 TON 调用两次', st('T1(IN := Start, PT := T#1s);\nLamp := T1.Q;\nT1(IN := Sensor, PT := T#2s);\nLamp2 := T1.Q;',
                                                   [{'name': 'T1', 'type': 'TON'}]), True,
     check=lambda f: f['var'] == 'T1' and f['line'] == 3)
case('instance_reuse', '两个定时器各用各的', st('T1(IN := Start, PT := T#1s);\nLamp := T1.Q;\nT2(IN := Sensor, PT := T#2s);\nLamp2 := T2.Q;',
                                               [{'name': 'T1', 'type': 'TON'}, {'name': 'T2', 'type': 'TON'}]), False)
case('instance_reuse', 'LD 两个功能块框用同一个计数器',
     ld([[E('NO', 'Start'), {'t': 'FB', 'fb': 'CTU', 'inst': 'C1', 'in': {'PV': '5'}}, E('COIL', 'Lamp')],
         [E('NO', 'Sensor'), {'t': 'FB', 'fb': 'CTU', 'inst': 'C1', 'in': {'PV': '3'}}, E('COIL', 'Lamp2')]]), True,
     check=lambda f: f['rung'] == 1)
case('instance_reuse', '读背景数据的输出不算调用', st('T1(IN := Start, PT := T#1s);\nLamp := T1.Q;\nLamp2 := T1.Q AND Sensor;', [{'name': 'T1', 'type': 'TON'}]), False)
FB_M = blk('MotorFB', 'FB', 'FUNCTION_BLOCK "MotorFB"\nVAR_INPUT s : BOOL; END_VAR\nVAR_OUTPUT q : BOOL; END_VAR\n#q := #s;\nEND_FUNCTION_BLOCK')
case('instance_reuse', '用户 FB 的背景数据块调用两次',
     proj([blk('Main', 'OB', 'M1(s := Start, q => Lamp);\nM1(s := Sensor, q => Lamp2);', 1, vars_=[{'name': 'M1', 'type': '"MotorFB"'}]), FB_M]), True)
case('instance_reuse', '用户 FB 两个实例',
     proj([blk('Main', 'OB', 'M1(s := Start, q => Lamp);\nM2(s := Sensor, q => Lamp2);', 1,
               vars_=[{'name': 'M1', 'type': '"MotorFB"'}, {'name': 'M2', 'type': '"MotorFB"'}]), FB_M]), False)

# ============================================================ 7 只写不读
case('write_only', '计数结果写了没人用', st('IF Start THEN n := n + 1; END_IF;\nm := 5;', [{'name': 'n', 'type': 'INT'}, {'name': 'm', 'type': 'INT'}]), True,
     check=lambda f: f['var'] == 'm' and f['severity'] == 'hint' and f['line'] == 2)
case('write_only', '写了也读了', st('m := 5;\nLamp := m > 3;', [{'name': 'm', 'type': 'INT'}]), False)
case('write_only', '输出不算只写不读', st('Lamp := Start;'), False)
case('write_only', 'FB 的输出参数不算', proj([blk('Main', 'OB', 'M1(s := Start, q => Lamp);', 1, vars_=[{'name': 'M1', 'type': '"MotorFB"'}]), FB_M]), False)

# ============================================================ 8 写了输入
case('input_write', 'SCL 给输入赋值', st('Start := FALSE;\nLamp := Start;'), True, check=lambda f: f['var'] == 'Start' and f['line'] == 1)
case('input_write', 'LD 用线圈写输入', ld([[E('NO', 'Sensor'), E('COIL', 'Start')]]), True)
case('input_write', '直接写 I 区地址', st('%I1.0 := TRUE;\nLamp := %I1.0;'), True, check=lambda f: f['var'] == '%I1.0')
case('input_write', '只读输入', st('Lamp := Start AND Stop;'), False)

# ============================================================ 9 未使用的变量
case('unused_var', '声明了没用', st('Lamp := Start;', [{'name': 'spare', 'type': 'BOOL'}]), True,
     check=lambda f: f['var'] == 'spare' and f['severity'] == 'hint' and f.get('decl'))
case('unused_var', 'SCL 里声明的局部变量没用', proj([blk('Main', 'OB', 'Lamp := Start;', 1),
                                                   blk('Calc', 'FC', 'FUNCTION "Calc" : VOID\nVAR_TEMP t : INT; u : INT; END_VAR\n#t := 1;\n%MW20 := #t;\nEND_FUNCTION')]), True,
     check=lambda f: f['var'] == 'u' and f['block'] == 'Calc' and f.get('line') == 2)
case('unused_var', '都用到了', st('m := 5;\nLamp := m > 3;', [{'name': 'm', 'type': 'INT'}]), False)
case('unused_var', '变量表里的变量', proj([blk('Main', 'OB', 'Lamp := Start;', 1)], tags=[{'name': 'Spare', 'type': 'BOOL', 'addr': '%M5.0'}]), True,
     check=lambda f: f['var'] == 'Spare' and f['block'] == '')

# ============================================================ 10 FB 里直接用全局 I/O
case('fb_global_io', 'FB 里直接写输出', proj([blk('Main', 'OB', 'M1(s := Start);', 1, vars_=[{'name': 'M1', 'type': '"MotorFB"'}]),
                                            blk('MotorFB', 'FB', 'FUNCTION_BLOCK "MotorFB"\nVAR_INPUT s : BOOL; END_VAR\n"Lamp" := #s AND "Sensor";\nEND_FUNCTION_BLOCK')]), True,
     check=lambda f: f['block'] == 'MotorFB' and f['line'] == 3)
case('fb_global_io', 'FC 里直接读 I 区地址', proj([blk('Main', 'OB', 'Lamp := Check();', 1),
                                               blk('Check', 'FC', 'FUNCTION "Check" : BOOL\n#Check := %I0.5;\nEND_FUNCTION')]), True)
case('fb_global_io', 'FB 通过参数接 I/O', proj([blk('Main', 'OB', 'M1(s := Start, q => Lamp);', 1, vars_=[{'name': 'M1', 'type': '"MotorFB"'}]), FB_M]), False)
case('fb_global_io', 'OB 里用 I/O 不算', st('Lamp := Start;'), False)

# ============================================================ 11 地址重叠
case('addr_overlap', 'MW10 和 MD10', st('%MW10 := 1;\n%MD10 := 2;\nLamp := %MW10 > 0 AND %MD10 > 0;'), True,
     check=lambda f: {f['var'], f['other']} == {'%MW10', '%MD10'})
case('addr_overlap', 'M10.0 和 MB10', st('%M10.0 := Start;\n%MB10 := 3;\nLamp := %M10.0 AND %MB10 > 0;'), True)
case('addr_overlap', 'I/O 变量和它所在的字', st('Lamp2 := %QW0 > 0;\nLamp := Start;'), True)
case('addr_overlap', 'MW10 和 MW12 不重叠，同一字节的两个位也不算', st('%MW10 := 1;\n%MW12 := 2;\n%M20.0 := Start;\n%M20.1 := Sensor;\n'
                                                                 'Lamp := %MW10 > %MW12 AND %M20.0 AND %M20.1;'), False)

# ============================================================ 12 边沿存储位
case('edge_bit_reuse', '两个上升沿触点共用 M20.0',
     ld([[E('P', 'Start', mem='%M20.0'), E('SET', 'Lamp')], [E('P', 'Sensor', mem='%M20.0'), E('RESET', 'Lamp')]]), True,
     check=lambda f: f['rung'] == 1 and f['var'] == '%M20.0' and f['others'][0]['rung'] == 0)
case('edge_bit_reuse', '边沿存储位在别处被线圈写',
     ld([[E('P', 'Start', mem='%M20.0'), E('SET', 'Lamp')], [E('NO', 'Sensor'), E('COIL', '%M20.0')], [E('NO', '%M20.0'), E('COIL', 'Lamp2')]]), True,
     check=lambda f: f['rung'] == 1)
case('edge_bit_reuse', '每个触点自己的存储位',
     ld([[E('P', 'Start', mem='%M20.0'), E('SET', 'Lamp')], [E('N', 'Sensor', mem='%M20.1'), E('RESET', 'Lamp')]]), False)
FB_E = blk('EdgeFB', 'FB', '', lang='LAD', vars_=[{'name': 'x', 'type': 'BOOL', 'section': 'VAR_INPUT'}, {'name': 'q', 'type': 'BOOL', 'section': 'VAR_OUTPUT'}])
FB_E['source'] = {'rungs': [{'elements': [E('P', '#x', mem='%M30.0'), E('COIL', '#q')]}]}
case('edge_bit_reuse', 'FB 两个实例共用全局边沿存储位',
     proj([blk('Main', 'OB', 'E1(x := Start, q => Lamp);\nE2(x := Sensor, q => Lamp2);', 1, vars_=[{'name': 'E1', 'type': '"EdgeFB"'}, {'name': 'E2', 'type': '"EdgeFB"'}]),
           FB_E]), True, check=lambda f: f['block'] == 'EdgeFB')
FB_E2 = json.loads(json.dumps(FB_E))
FB_E2['vars'].append({'name': 'm', 'type': 'BOOL'})
FB_E2['source']['rungs'][0]['elements'][0]['mem'] = '#m'
case('edge_bit_reuse', 'FB 用静态变量做边沿存储位',
     proj([blk('Main', 'OB', 'E1(x := Start, q => Lamp);\nE2(x := Sensor, q => Lamp2);', 1, vars_=[{'name': 'E1', 'type': '"EdgeFB"'}, {'name': 'E2', 'type': '"EdgeFB"'}]),
           FB_E2]), False)
r = run(proj([blk('Main', 'OB', 'E1(x := Start, q => Lamp);\nE2(x := Sensor, q => Lamp2);', 1, vars_=[{'name': 'E1', 'type': '"EdgeFB"'}, {'name': 'E2', 'type': '"EdgeFB"'}]),
              FB_E2]))
ok('边沿存储位不算"只写不读"', not r['findings'], r['findings'])

# ============================================================ 13 Temp 先读后写
case('temp_read_before_write', 'FC 里临时变量先读', proj([blk('Main', 'OB', 'Lamp := Calc(a := Start);', 1),
                                                       blk('Calc', 'FC', 'FUNCTION "Calc" : BOOL\nVAR_INPUT a : BOOL; END_VAR\nVAR_TEMP t : BOOL; END_VAR\n'
                                                           '#Calc := #t OR #a;\n#t := #a;\nEND_FUNCTION')]), True,
     check=lambda f: f['block'] == 'Calc' and f['var'] == 't' and f['line'] == 4)
case('temp_read_before_write', '先赋值再用', proj([blk('Main', 'OB', 'Lamp := Calc(a := Start);', 1),
                                                  blk('Calc', 'FC', 'FUNCTION "Calc" : BOOL\nVAR_INPUT a : BOOL; END_VAR\nVAR_TEMP t : BOOL; END_VAR\n'
                                                      '#t := #a;\n#Calc := #t OR #a;\nEND_FUNCTION')]), False)
case('temp_read_before_write', '自己加自己（t := t + 1）', proj([blk('Main', 'OB', 'VAR_TEMP t : INT; END_VAR\n#t := #t + 1;\n%MW40 := #t;', 1)]), True)
case('temp_read_before_write', 'LD：先用触点读、后面梯级才写',
     ld([[E('NO', 'tmp'), E('COIL', 'Lamp')], [E('NO', 'Start'), E('COIL', 'tmp')]], [{'name': 'tmp', 'type': 'BOOL', 'section': 'VAR_TEMP'}]), True,
     check=lambda f: f['rung'] == 0 and f['elems'] == ['r0e0'])
case('temp_read_before_write', 'LD：先写后读',
     ld([[E('NO', 'Start'), E('COIL', 'tmp')], [E('NO', 'tmp'), E('COIL', 'Lamp')]], [{'name': 'tmp', 'type': 'BOOL', 'section': 'VAR_TEMP'}]), False)
case('temp_read_before_write', '静态变量先读不算', st('Lamp := m;\nm := Start;', [{'name': 'm', 'type': 'BOOL'}]), False)
case('temp_read_before_write', 'FOR 循环变量：循环头先赋值', proj([blk('Main', 'OB', 'VAR_TEMP i : INT; END_VAR\nFOR #i := 1 TO 3 DO\n  %MW40 := #i;\nEND_FOR;', 1)]), False)

# ============================================================ 14 模拟量限幅
case('analog_no_limit', '算式直接送模拟量输出', st('AO_Speed := Level * 2;'), True, check=lambda f: f['var'] == 'AO_Speed' and f['line'] == 1)
case('analog_no_limit', 'LIMIT 限幅后输出', st('AO_Speed := LIMIT(MN := 0, IN := Level * 2, MX := 27648);'), False)
case('analog_no_limit', '中间变量用 IF 限幅', st('v := Level * 2;\nIF v > 27648 THEN v := 27648; END_IF;\nIF v < 0 THEN v := 0; END_IF;\nAO_Speed := v;',
                                              [{'name': 'v', 'type': 'INT'}]), False)
case('analog_no_limit', '中间变量没有限幅', st('v := Level * 2;\nAO_Speed := v;', [{'name': 'v', 'type': 'INT'}]), True)
case('analog_no_limit', '常数', st('IF Start THEN AO_Speed := 13824; ELSE AO_Speed := 0; END_IF;'), False)
case('analog_no_limit', 'LD：运算框直接输出', ld([[E('NO', 'Start'), {'t': 'MATH', 'op': 'MUL', 'a': 'Level', 'b': '2', 'out': 'AO_Speed'}]]), True,
     check=lambda f: f['rung'] == 0 and f['elems'] == ['r0e1'])
case('analog_no_limit', 'LD：LIMIT 函数框', ld([[E('NO', 'Start'), {'t': 'FUNC', 'fn': 'LIMIT', 'in': {'MN': '0', 'IN': 'Level', 'MX': '27648'}, 'out': 'AO_Speed'}]]), False)
case('analog_no_limit', '数码管不是模拟量输出', st('Display := Level * 2;'), False)
dev_pj = proj([blk('Main', 'OB', '%QW96 := %IW96 * 2;\n%QW100 := %IW96 * 2;', 1)], dialect='siemens')
dev_pj['device'] = {'cpu': '1214C', 'modules': [{'slot': 2, 'type': 'ai4aq2'}]}
r = LT.lint(dev_pj, [], {})
aq = has(r, 'analog_no_limit')
ok('analog_no_limit 正例：按硬件组态认出模拟量输出模块的地址（QW96），组态外的 QW100 不算', r['ok'] and [f['var'] for f in aq] == ['%QW96'],
   (r['ok'], r['errors'][:1], r['findings']))

# ============================================================ 15 PID 停在手动（7.1）
PV = [{'name': 'PID1', 'type': 'PID_Compact'}, {'name': 'Pv', 'type': 'REAL'}, {'name': 'Y', 'type': 'REAL'}]
case('pid_manual', 'SCL 调用了 PID_Compact，没有写 Mode', st('PID1(Setpoint := 50.0, Input := Pv, Output => Y);\nPv := Y;', PV), True,
     check=lambda f: f['var'] == 'PID1' and f['line'] == 1 and f['severity'] == 'warning' and 'PID1.Mode := 3;' in f['fix_hint'])
case('pid_manual', 'SCL 先写 PID1.Mode := 3', st('PID1.Mode := 3;\nPID1(Setpoint := 50.0, Input := Pv, Output => Y);\nPv := Y;', PV), False)
case('pid_manual', 'SCL 调用时接了 Mode', st('PID1(Setpoint := 50.0, Input := Pv, Mode := 3, Output => Y);\nPv := Y;', PV), False)
case('pid_manual', '只接 ModeActivate 不够（切换到的还是 Mode 的值）', st('PID1(Setpoint := 50.0, Input := Pv, ModeActivate := Start, Output => Y);\nPv := Y;', PV), True)
case('pid_manual', '声明了没调用不报', st('Pv := PID1.Output;', PV), False)
case('pid_manual', 'LD：PID 盒子没接 Mode',
     ld([[{'t': 'FB', 'fb': 'PID_Compact', 'inst': 'PID1', 'in': {'Setpoint': '50.0', 'Input': 'Pv'}, 'out': {'Output': 'Y'}}]], PV), True,
     check=lambda f: f['rung'] == 0 and f['elems'] == ['r0e0'])
case('pid_manual', 'LD：PID 盒子接了 Mode',
     ld([[{'t': 'FB', 'fb': 'PID_Compact', 'inst': 'PID1', 'in': {'Setpoint': '50.0', 'Input': 'Pv', 'Mode': '3'}, 'out': {'Output': 'Y'}}]], PV), False)
case('pid_manual', 'LD：传送盒子写 PID1.Mode',
     ld([[{'t': 'MOVE', 'in': '3', 'out': 'PID1.Mode'}],
         [{'t': 'FB', 'fb': 'PID_Compact', 'inst': 'PID1', 'in': {'Setpoint': '50.0', 'Input': 'Pv'}, 'out': {'Output': 'Y'}}]], PV), False)
_PIDTAGS = [{'name': 'Y', 'type': 'Real', 'addr': '%MD20'}]
_pjp = proj([blk('Main', 'OB', '"PID_P"(Setpoint := 4.0, Input := 3.0);\n"Y" := "PID_P".Output;', 1)], tags=_PIDTAGS, dialect='siemens')
_pjp['dbs'] = [{'name': 'PID_P', 'number': 1, 'kind': 'instance', 'of': 'PID_Compact'}]
r = LT.lint(_pjp, [], {})
_pm = has(r, 'pid_manual')
ok('pid_manual 正例：项目里的背景数据块，改法是在 OB100 里写 "PID_P".Mode := 3;',
   r['ok'] and len(_pm) == 1 and _pm[0]['var'] == 'PID_P' and _pm[0]['block'] == 'Main' and '"PID_P".Mode := 3;' in _pm[0]['fix_hint']
   and 'OB100' in _pm[0]['fix_hint'], (r['ok'], r['errors'][:1], r['findings']))
_pjp['blocks'].append(blk('Startup', 'OB', '"PID_P".Mode := 3;', 100))
r = LT.lint(_pjp, [], {})
ok('pid_manual 反例：OB100 里写了 "PID_P".Mode := 3', r['ok'] and not has(r, 'pid_manual'), (r['ok'], r['errors'][:1], r['findings']))
FB_P = blk('Loop', 'FB', 'FUNCTION_BLOCK "Loop"\nVAR pid : PID_Compact; END_VAR\nVAR_OUTPUT y : REAL; END_VAR\n'
           '#pid(Setpoint := 50.0, Input := 20.0, Output => #y);\nEND_FUNCTION_BLOCK')
case('pid_manual', '功能块里的多重背景（改法写 #pid.Mode）',
     proj([blk('Main', 'OB', 'L1();\n"Y" := L1.y;', 1, vars_=[{'name': 'L1', 'type': '"Loop"'}]), FB_P], tags=_PIDTAGS), True,
     check=lambda f: f['block'] == 'Loop' and f['var'] == 'pid' and '#pid.Mode := 3;' in f['fix_hint'])

# ============================================================ 编译不过
r = LT.lint(st('Lamp := ;'), io_no, COMPS)
ok('编译不过：ok=false，带编译错误，只做 I/O 表检查', not r['ok'] and r['errors'] and [f['rule'] for f in r['findings']] == ['stop_button_no'], r)

# ============================================================ 结果结构
r = run(DC_BAD)
f = r['findings'][0]
ok('结果字段：rule severity block rung elems var msg fix_hint', all(k in f for k in ('rule', 'severity', 'block', 'rung', 'elems', 'var', 'msg', 'fix_hint')), f)
ok('结果：counts 按级别计数，rules 是生效的设置', r['counts'] == {'error': 0, 'warning': 1, 'hint': 0} and len(r['rules']) == 15, r['counts'])


# ============================================================ 发布门槛：参考程序没有高于"提示"的结果
def shipped():
    import plc_golden as G
    import yaml
    from vfactory.control import scenes as SC
    out = []
    comps_of = {}
    for sid in G.scene_ids():
        comps_of[sid] = (SC.get_scene(sid).get('cell') or {}).get('components') or []
    for where, prog, io in G._find_programs():
        sid = where.split()[1].split('.')[0] if where.startswith('scene ') else None
        out.append((where, prog, io, comps_of.get(sid) or []))

    def walk(x, where, io=None, comps=None):
        if isinstance(x, dict):
            cell = x.get('cell') if isinstance(x.get('cell'), dict) else None
            io2 = (cell or {}).get('io') if isinstance((cell or {}).get('io'), list) else x.get('io') if isinstance(x.get('io'), list) else io
            c2 = (cell or {}).get('components') if isinstance((cell or {}).get('components'), list) else x.get('components') if isinstance(x.get('components'), list) else comps
            if ('lang' in x and 'source' in x and str(x.get('lang')).upper() in ('ST', 'LD')) or P.is_project(x):
                out.append((where, x, io2 or [], c2 or []))
                return
            for v in x.values():
                walk(v, where, io2, c2)
        elif isinstance(x, list):
            for v in x:
                walk(v, where, io, comps)
    for d in ('templates', 'plants'):
        for dp, _dn, fn in os.walk(os.path.join(ROOT, d)):
            for f in fn:
                p = os.path.join(dp, f)
                try:
                    if f.endswith(('.yaml', '.yml')):
                        with open(p, encoding='utf-8') as fh:
                            walk(yaml.safe_load(fh), os.path.relpath(p, ROOT))
                    elif f.endswith('.json'):
                        with open(p, encoding='utf-8') as fh:
                            walk(json.load(fh), os.path.relpath(p, ROOT))
                except Exception:                                   # noqa: BLE001
                    continue
    return out


progs = shipped()
n_scene = sum(1 for w, *_ in progs if w.startswith('scene ') and not w.endswith('io table'))
ok('门槛：找到所有参考程序（15 个场景至少 15 个参考答案，另有课程 / 模板程序）', n_scene >= 15 and len(progs) > 40, (n_scene, len(progs)))
above, hints, compiled = [], 0, 0
for where, prog, io, comps in progs:
    r = LT.lint(prog, io, comps)
    compiled += 1 if r['ok'] else 0
    for f in r['findings']:
        if f['severity'] == 'hint':
            hints += 1
        else:
            above.append((where, f['rule'], f.get('block'), f.get('rung', f.get('line')), f['msg']))
ok(f'门槛：{len(progs)} 个参考程序（{compiled} 个能单独编译）没有高于"提示"的结果（提示 {hints} 条）', not above, above[:6])
if VERBOSE:
    for x in above:
        print('  ', x)

# ============================================================ 结果
n_ok = sum(1 for _, x in res if x)
print(f'{n_ok}/{len(res)} 通过')
for name, x in res:
    if not x:
        print('FAIL', name)
sys.exit(0 if n_ok == len(res) else 1)
