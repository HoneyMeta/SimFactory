"""7.0 西门子写法（dialect: siemens）的指令和在线功能（离线，不需要服务）：python tests/siemens_instr_check.py [-v]

覆盖：SR 复位优先 / RS 置位优先（和 IEC 相反）、P / N 沿触点的沿存储位、TONR、CTUD、MOVE_BLK / FILL_BLK、SWAP、CONVERT（CONV 盒子）、
ROUND / CEIL / FLOOR / TRUNC、NORM_X（不限幅）/ SCALE_X、JMP / LABEL、RET、PID_Compact 子集；
硬件组态（自动地址、槽数限制、下载前检查）、系统存储器 / 时钟存储器字节、暖启动、只能强制外设 I/Q、
除零 / 越界不停机写诊断缓冲区（on_error=diag）和停机（on_error=stop / IEC）、MRES、逐块在线 / 离线比较；
取整、溢出、除零、MIN >= MAX 这些边界按 PLCSIM Advanced 实测（全部数据见 tests/plc_gold_check.py）。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import i18n_pin  # noqa: E402,F401
import copy
import math
import struct
import re
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding='utf-8')
from vfactory.plc import PlcRuntime, compile_program  # noqa: E402
from vfactory.plc import hw as HW  # noqa: E402
from vfactory.plc import project as P  # noqa: E402

VERBOSE = '-v' in sys.argv
res = []


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    if VERBOSE or not cond:
        print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:400])


IO = [{'name': 'Start', 'dir': 'in', 'addr': '%I0.0'}, {'name': 'Stop', 'dir': 'in', 'addr': '%I0.1'},
      {'name': 'B3', 'dir': 'in', 'addr': '%I0.2'}, {'name': 'Level', 'dir': 'in', 'type': 'INT', 'addr': '%IW64'},
      {'name': 'Motor', 'dir': 'out', 'addr': '%Q0.0'}, {'name': 'Lamp', 'dir': 'out', 'addr': '%Q0.1'}]
DEV = {'cpu': 'c14', 'ip': '192.168.0.1', 'board': None, 'modules': [], 'sysmem': {'enable': False, 'byte': 1},
       'clockmem': {'enable': False, 'byte': 0}, 'retain_mb': 0, 'on_error': 'diag'}


def proj(src, vars_=None, lang='SCL', dialect='siemens', device=None, blocks=(), dbs=None, tags=None):
    b0 = {'name': 'Main', 'kind': 'OB', 'number': 1, 'lang': lang, 'vars': vars_ or [], 'source': src}
    return {'format': 'vf-plc-project', 'version': 1, 'dialect': dialect, 'device': device, 'tags': tags or [], 'udts': [],
            'blocks': [b0] + list(blocks), 'dbs': dbs or [], 'watch': [], 'force': []}


def V(name, typ, init=None, retain=False):
    d = {'name': name, 'type': typ}
    if init is not None:
        d['init'] = init
    if retain:
        d['retain'] = True
    return d


def rt(p, io=IO):
    r = PlcRuntime(p, io=io)
    if not r.last_compile['ok']:
        raise AssertionError(f'编译失败：{r.last_compile["errors"]}')
    return r


BASE = {'Start': False, 'Stop': False, 'B3': False, 'Level': 0}


def inp(d=None):
    """完整的输入（PlcRuntime.scan 里没给的输入保持上次的值）。"""
    x = dict(BASE)
    x.update(d or {})
    return x


def scans(r, n, inputs=None, dt=0.02):
    for i in range(n):
        r.scan(inp(inputs(i) if callable(inputs) else inputs), dt)
    return r


# ============================================================ SR / RS（西门子：SR 复位优先，RS 置位优先）
SRC = 'sr1(S := Start, R1 := Stop);\nrs1(R := Stop, S1 := Start);\nMotor := sr1.Q;\nLamp := rs1.Q;'
r = scans(rt(proj(SRC, [V('sr1', 'SR'), V('rs1', 'RS')])), 1, {'Start': True, 'Stop': True})
ok('西门子 SR：S 和 R1 同时为 1 → 复位优先 Q = 0', r.outputs['Motor'] is False, r.outputs)
ok('西门子 RS：R 和 S1 同时为 1 → 置位优先 Q = 1', r.outputs['Lamp'] is True, r.outputs)
scans(r, 1, {'Start': True})
ok('西门子 SR：只有 S → Q = 1', r.outputs['Motor'] is True)
SRC_IEC = 'sr1(S1 := Start, R := Stop);\nrs1(S := Start, R1 := Stop);\nMotor := sr1.Q1;\nLamp := rs1.Q1;'
r = scans(rt(proj(SRC_IEC, [V('sr1', 'SR'), V('rs1', 'RS')], dialect='iec')), 1, {'Start': True, 'Stop': True})
ok('IEC SR 置位优先 / RS 复位优先（6.0 行为不变）', r.outputs['Motor'] is True and r.outputs['Lamp'] is False, r.outputs)
c = compile_program(proj('sr1(S1 := Start, R := Stop);', [V('sr1', 'SR')]), IO)
ok('西门子 SR 没有 S1 / R 引脚（编译报错）', not c.ok, c.errors[:1])

LD_SR = {'rungs': [{'elements': [{'t': 'NO', 'var': 'Start'}, {'t': 'SR', 'var': '%M2.0', 'in': {'R1': 'Stop'}}, {'t': 'COIL', 'var': 'Motor'}]},
                   {'elements': [{'t': 'NO', 'var': 'Start'}, {'t': 'RS', 'var': '%M2.1', 'in': {'S1': 'Stop'}}, {'t': 'COIL', 'var': 'Lamp'}]}]}
r = scans(rt(proj(LD_SR, lang='LAD')), 1, {'Start': True, 'Stop': True})
ok('梯形图 SR / RS 触发器盒子（西门子）：SR 复位优先、RS 置位优先，状态存在 var 位里',
   r.outputs['Motor'] is False and r.outputs['Lamp'] is True and r.value('%M2.1') is True, (r.outputs, r.value('%M2.0')))

# ============================================================ P / N 沿触点（沿存储位）
LD_P = {'rungs': [{'elements': [{'t': 'P', 'var': 'Start', 'mem': '%M10.0'}, {'t': 'MATH', 'op': 'ADD', 'a': 'n', 'b': '1', 'out': 'n'}]},
                  {'elements': [{'t': 'N', 'var': 'Start', 'mem': '%M10.1'}, {'t': 'MATH', 'op': 'ADD', 'a': 'k', 'b': '1', 'out': 'k'}]}]}
r = scans(rt(proj(LD_P, [V('n', 'Int'), V('k', 'Int')], lang='LAD')), 6, lambda i: {'Start': 1 <= i <= 3})
ok('P 触点：上升沿只算一次；N 触点：下降沿只算一次', r.value('n') == 1 and r.value('k') == 1, (r.value('n'), r.value('k')))
scans(r, 1, {'Start': True})
ok('沿存储位里是上一次的状态（%M10.0 = 1）', r.value('%M10.0') is True and r.value('n') == 2)
LD_NOMEM = {'rungs': [{'elements': [{'t': 'P', 'var': 'Start'}, {'t': 'COIL', 'var': 'Motor'}]}]}
c = compile_program(proj(LD_NOMEM, lang='LAD'), IO)
ok('西门子写法的 P 触点必须给沿存储位', not c.ok and any('mem' in e['msg'] for e in c.errors), c.errors[:1])
c = compile_program(proj(LD_NOMEM, lang='LAD', dialect='iec'), IO)
ok('IEC 写法的 P 触点可以不给（6.0 行为）', c.ok, c.errors[:1])

# ============================================================ TONR（时间累加器）
r = rt(proj('t1(IN := Start, R := Stop, PT := T#1S);\nMotor := t1.Q;\net := t1.ET;', [V('t1', 'TONR'), V('et', 'Time')]))
scans(r, 25, {'Start': True})              # 0.5 s
scans(r, 25, {})                           # 断开 0.5 s：保持
et_mid = r.value('et')
scans(r, 20, {'Start': True})              # 再 0.4 s → 0.9 s
q1 = r.outputs['Motor']
scans(r, 6, {'Start': True})               # 1.02 s
ok('TONR：断开时保持已累计的时间', 480 <= et_mid <= 520, et_mid)
ok('TONR：累计到 PT 才接通', q1 is False and r.outputs['Motor'] is True and r.value('et') == 1000, (q1, r.value('et')))
scans(r, 3, {})
ok('TONR：IN 断开后 Q 仍保持（直到 R）', r.outputs['Motor'] is True)
scans(r, 1, {'Stop': True})
ok('TONR：R 复位清零', r.outputs['Motor'] is False and r.value('et') == 0)

# ============================================================ CTUD
r = rt(proj('c1(CU := Start, CD := Stop, R := B3, LD := ld, PV := 3);\nMotor := c1.QU;\nLamp := c1.QD;\ncv := c1.CV;',
            [V('c1', 'CTUD_INT'), V('cv', 'Int'), V('ld', 'Bool')]))
scans(r, 8, lambda i: {'Start': i % 2 == 0})        # 4 个上升沿
ok('CTUD：加计数到 PV 时 QU = 1', r.value('cv') == 4 and r.outputs['Motor'] is True and r.outputs['Lamp'] is False, r.value('cv'))
scans(r, 10, lambda i: {'Stop': i % 2 == 0})        # 5 个下降计数 → -1
ok('CTUD：减计数到 ≤ 0 时 QD = 1', r.value('cv') == -1 and r.outputs['Lamp'] is True and r.outputs['Motor'] is False, r.value('cv'))
r.write('ld', True)
scans(r, 1)
ok('CTUD：LD 装入 PV', r.value('cv') == 3)
r.write('ld', False)
scans(r, 1, {'B3': True})
ok('CTUD：R 清零', r.value('cv') == 0)

# ============================================================ MOVE_BLK / FILL_BLK / 越界
SRC = ('FOR i := 0 TO 4 DO a[i] := i * 10; END_FOR;\n'
       'MOVE_BLK(IN := a[1], COUNT := 3, OUT => b[5]);\n'
       'FILL_BLK(IN := 7, COUNT := 2, OUT => b[0]);\n'
       'IF Start THEN MOVE_BLK(IN := a[3], COUNT := 4, OUT => b[0]); END_IF;\n'
       'x := x + 1;')
VARS = [V('a', 'Array[0..4] of Int'), V('b', 'Array[0..9] of Int'), V('i', 'Int'), V('x', 'Int')]
r = scans(rt(proj(SRC, VARS, device=DEV)), 1)
b = r.value('b')
ok('MOVE_BLK：a[1..3] → b[5..7]；FILL_BLK：b[0..1] := 7', b == [7, 7, 0, 0, 0, 10, 20, 30, 0, 0], b)
scans(r, 1, {'Start': True})
ev = r.diag_events()
ok('西门子 on_error=diag：MOVE_BLK 超出源数组范围 → 不执行、不停机、写诊断缓冲区',
   r.state == 'RUN' and r.value('x') == 2 and any('MOVE_BLK' in e['text'] for e in ev), (r.state, [e['text'] for e in ev][-2:]))
r = scans(rt(proj(SRC, VARS, dialect='iec')), 1, {'Start': True})
ok('IEC：同样的越界 → PLC 停机（6.0 行为）', r.state == 'ERROR', r.state)
r = scans(rt(proj(SRC, VARS, device=dict(DEV, on_error='stop'))), 1, {'Start': True})
ok('西门子 on_error=stop：越界停机', r.state == 'ERROR', r.state)

# ============================================================ 除零 / 下标越界
SRC = 'q := 10 / d;\nk := a[j];\nx := x + 1;'
VARS = [V('q', 'Int'), V('d', 'Int'), V('a', 'Array[0..3] of Int'), V('j', 'Int', 9), V('k', 'Int'), V('x', 'Int')]
r = scans(rt(proj(SRC, VARS, device=DEV)), 3)
texts = [e['text'] for e in r.diag_events()]
ok('除零、数组下标越界：不停机，后面的语句照常执行', r.state == 'RUN' and r.value('x') == 3, (r.state, r.value('x')))
ok('诊断缓冲区记了除零和越界（带块名和行号）', any('除数为零' in t for t in texts) and any('越界' in t for t in texts)
   and any(e.get('block') == 'Main' and e.get('line') == 1 for e in r.diag_events()), texts[-4:])
seq = r.diag_seq
ok('诊断缓冲区：since 取新增', r.diag_events(seq) == [] and len(r.diag_events(seq - 1)) == 1)
r = scans(rt(proj(SRC, VARS, dialect='iec')), 1)
ok('IEC：除零停机', r.state == 'ERROR' and '除数为零' in (r.error or {}).get('msg', ''), r.error)

# ============================================================ SWAP / CONVERT / 取整
SRC = ('w := SWAP(w0);\ndw := SWAP(dw0);\nr1 := INT_TO_REAL(Level);\ni1 := REAL_TO_DINT(2.7);\n'
       'ro := ROUND(2.4);\nro2 := ROUND(-2.6);\nce := CEIL(2.1);\nfl := FLOOR(-2.1);\ntr := TRUNC(-2.7);')
VARS = [V('w0', 'Word', '16#1234'), V('w', 'Word'), V('dw0', 'DWord', '16#11223344'), V('dw', 'DWord'), V('r1', 'Real'), V('i1', 'DInt'),
        V('ro', 'DInt'), V('ro2', 'DInt'), V('ce', 'DInt'), V('fl', 'DInt'), V('tr', 'DInt')]
r = scans(rt(proj(SRC, VARS)), 1, {'Level': 123})
ok('SWAP：WORD 16#1234 → 16#3412，DWORD 16#11223344 → 16#44332211', r.value('w') == 0x3412 and r.value('dw') == 0x44332211,
   (hex(r.value('w')), hex(r.value('dw'))))
ok('CONVERT：INT → REAL，REAL → DINT 四舍五入', r.value('r1') == 123.0 and r.value('i1') == 3)
ok('ROUND / CEIL / FLOOR / TRUNC', (r.value('ro'), r.value('ro2'), r.value('ce'), r.value('fl'), r.value('tr')) == (2, -3, 3, -3, -2),
   (r.value('ro'), r.value('ro2'), r.value('ce'), r.value('fl'), r.value('tr')))
LD_CONV = {'rungs': [{'elements': [{'t': 'CONV', 'in': 'Level', 'out': 'r1', 'from': 'Int', 'to': 'Real'}]},
                     {'elements': [{'t': 'CONV', 'in': 'r2', 'out': 'i1', 'from': 'Real', 'to': 'DInt'}]}]}
r = scans(rt(proj(LD_CONV, [V('r1', 'Real'), V('r2', 'Real', 41.6), V('i1', 'DInt')], lang='LAD')), 1, {'Level': 77})
ok('梯形图 CONV 盒子（Int → Real，Real → DInt）', r.value('r1') == 77.0 and r.value('i1') == 42, (r.value('r1'), r.value('i1')))

# ============================================================ 边界（PLCSIM Advanced 实测）
SRC = ('a := REAL_TO_INT(r25);\nb := REAL_TO_INT(rm15);\nc := REAL_TO_INT(big);\nd := ROUND(big2);\nz := zero;\nq := 10 / z;\nm := 10 MOD z;\n'
       'x := 1.0 / INT_TO_REAL(z);\nsq := SQRT(-1.0);\nlim := LIMIT(MN := 100, IN := 50, MX := 0);\nnx := NORM_X(MIN := 10, VALUE := 7, MAX := 10);\n'
       'sx := SCALE_X(MIN := 0, VALUE := 1.2, MAX := 27648);\nsn := SCALE_X(MIN := 0, VALUE := -1.5, MAX := 27648);\nn := n + 1;')
VARS = [V('a', 'Int'), V('b', 'Int'), V('c', 'Int'), V('d', 'DInt'), V('r25', 'Real', 2.5), V('rm15', 'Real', -1.5), V('big', 'Real', 40000.0),
        V('big2', 'Real', 3.0e9), V('z', 'Int'), V('zero', 'Int', 0), V('q', 'Int', 5), V('m', 'Int', 5), V('x', 'Real'), V('sq', 'Real'),
        V('lim', 'Int'), V('nx', 'Real'), V('sx', 'Int'), V('sn', 'Int'), V('n', 'Int')]
r = scans(rt(proj(SRC, VARS, device=dict(DEV, on_error='stop'))), 2)
ok('取整：REAL_TO_INT 正中间取偶数（2.5 → 2，-1.5 → -2）；超出范围是 REAL 的位模式（REAL_TO_INT(40000.0) = 16#4000，ROUND(3.0E9) = 16#4F32D05E）',
   (r.value('a'), r.value('b'), r.value('c'), r.value('d')) == (2, -2, 16384, 0x4F32D05E), (r.value('a'), r.value('b'), r.value('c'), r.value('d')))
ok('on_error=stop 也不因为算术停机：整数除零 / MOD 0 → 0，REAL 除零 → NaN，SQRT(-1) → NaN',
   r.state == 'RUN' and r.value('n') == 2 and r.value('q') == 0 and r.value('m') == 0 and math.isnan(r.value('x')) and math.isnan(r.value('sq')),
   (r.state, r.value('n'), r.value('q'), r.value('m'), r.value('x'), r.value('sq')))
ok('LIMIT 在 MN > MX 时输出 IN；NORM_X 在 MIN >= MAX 时输出 VALUE；整数 SCALE_X 超上限 → 32767，低于下限按 16 位回绕',
   (r.value('lim'), r.value('nx'), r.value('sx'), r.value('sn')) == (50, 7.0, 32767, 24064), (r.value('lim'), r.value('nx'), r.value('sx'), r.value('sn')))
r = scans(rt(proj('a := REAL_TO_INT(r25);\nz := zero;\nq := 10 / z;', [V('a', 'Int'), V('r25', 'Real', 2.5), V('z', 'Int'), V('zero', 'Int', 0), V('q', 'Int')],
                  dialect='iec')), 1)
ok('IEC 写法不变：REAL_TO_INT 四舍五入（2.5 → 3），除零停机', r.value('a') == 3 and r.state == 'ERROR', (r.value('a'), r.state))
LD_CONV2 = {'rungs': [{'elements': [{'t': 'CONV', 'in': 'r25', 'out': 'a', 'from': 'Real', 'to': 'Int'}]}]}
r = scans(rt(proj(LD_CONV2, [V('r25', 'Real', 2.5), V('a', 'Int')], lang='LAD')), 1)
ok('梯形图 CONV 盒子 Real → Int 也是正中间取偶数（2.5 → 2）', r.value('a') == 2, r.value('a'))

# ============================================================ NORM_X / SCALE_X
SRC = ('n1 := NORM_X(MIN := 0, VALUE := Level, MAX := 27648);\ns1 := SCALE_X(MIN := 0.0, VALUE := n1, MAX := 100.0);\n'
       'si := SCALE_X(MIN := 0, VALUE := 0.25, MAX := 27648);')
r = rt(proj(SRC, [V('n1', 'Real'), V('s1', 'Real'), V('si', 'Int')]))
scans(r, 1, {'Level': 13824})
ok('NORM_X 13824 / 27648 = 0.5；SCALE_X 0.5 → 50.0；整数 SCALE_X 0.25 → 6912',
   abs(r.value('n1') - 0.5) < 1e-6 and abs(r.value('s1') - 50.0) < 1e-4 and r.value('si') == 6912, (r.value('n1'), r.value('s1'), r.value('si')))
scans(r, 1, {'Level': 30000})
ok('NORM_X 不限幅（超过 MAX 时 > 1.0，和博途一样）', r.value('n1') > 1.0 and r.value('s1') > 100.0, r.value('n1'))
LD_NS = {'rungs': [{'elements': [{'t': 'NORM_X', 'min': '0', 'value': 'Level', 'max': '27648', 'out': 'n1'},
                                 {'t': 'SCALE_X', 'min': '0.0', 'value': 'n1', 'max': '10.0', 'out': 's1'}]}]}
r = scans(rt(proj(LD_NS, [V('n1', 'Real'), V('s1', 'Real')], lang='LAD')), 1, {'Level': 27648})
ok('梯形图 NORM_X → SCALE_X 串联', abs(r.value('s1') - 10.0) < 1e-4, r.value('s1'))

# ============================================================ JMP / LABEL / RET
LD_J = {'rungs': [{'elements': [{'t': 'NO', 'var': 'Start'}, {'t': 'JMP', 'label': 'L1'}]},
                  {'elements': [{'t': 'MATH', 'op': 'ADD', 'a': 'a', 'b': '1', 'out': 'a'}]},
                  {'label': 'L1', 'elements': [{'t': 'MATH', 'op': 'ADD', 'a': 'b', 'b': '1', 'out': 'b'}]},
                  {'elements': [{'t': 'NO', 'var': 'Stop'}, {'t': 'RET'}]},
                  {'elements': [{'t': 'MATH', 'op': 'ADD', 'a': 'c', 'b': '1', 'out': 'c'}]}]}
r = rt(proj(LD_J, [V('a', 'Int'), V('b', 'Int'), V('c', 'Int')], lang='LAD'))
scans(r, 2, {})
scans(r, 3, {'Start': True})
ok('JMP：有能流跳到标号 L1（中间的梯级不执行）', (r.value('a'), r.value('b'), r.value('c')) == (2, 5, 5), (r.value('a'), r.value('b'), r.value('c')))
scans(r, 2, {'Stop': True})
ok('RET：有能流时后面的梯级不执行', (r.value('a'), r.value('b'), r.value('c')) == (4, 7, 5), (r.value('a'), r.value('b'), r.value('c')))
LD_JN = {'rungs': [{'elements': [{'t': 'NO', 'var': 'Start'}, {'t': 'JMPN', 'label': 'END'}]},
                   {'elements': [{'t': 'MATH', 'op': 'ADD', 'a': 'a', 'b': '1', 'out': 'a'}]},
                   {'label': 'END', 'elements': [{'t': 'NO', 'var': 'Stop'}, {'t': 'COIL', 'var': 'Lamp'}]}]}
r = scans(rt(proj(LD_JN, [V('a', 'Int')], lang='LAD')), 3, lambda i: {'Start': i == 0})
ok('JMPN：没有能流时跳转', r.value('a') == 1, r.value('a'))
c = compile_program(proj({'rungs': [{'elements': [{'t': 'NO', 'var': 'Start'}, {'t': 'JMP', 'label': 'NOPE'}]}]}, lang='LAD'), IO)
ok('跳到不存在的标号：编译报错', not c.ok, c.errors[:1])
SRC = 'IF Start THEN GOTO L1; END_IF;\na := a + 1;\nL1: b := b + 1;\nIF Stop THEN RETURN; END_IF;\nc := c + 1;'
r = scans(rt(proj(SRC, [V('a', 'Int'), V('b', 'Int'), V('c', 'Int')])), 3, lambda i: {'Start': i == 1, 'Stop': i == 2})
ok('SCL GOTO / 标号 / RETURN', (r.value('a'), r.value('b'), r.value('c')) == (2, 3, 2), (r.value('a'), r.value('b'), r.value('c')))

# ============================================================ PID_Compact（子集）
SRC = 'IF first THEN pid.Mode := 3; pid.Gain := 2.0; pid.Ti := 0.0; first := FALSE; END_IF;\npid(Setpoint := 50.0, Input := pv, ManualEnable := man, ManualValue := 30.0);\nout := pid.Output;\nper := pid.Output_PER;'
r = rt(proj(SRC, [V('pid', 'PID_Compact'), V('pv', 'Real', 40.0), V('out', 'Real'), V('per', 'Int'), V('man', 'Bool'), V('first', 'Bool', 'TRUE')]))
scans(r, 2)
ok('PID_Compact 比例作用：Gain 2 × (50 − 40) = 20 %，Output_PER = 27648 × 20 %', abs(r.value('out') - 20.0) < 1e-6 and r.value('per') == 5530,
   (r.value('out'), r.value('per')))
r.write('pv', 0.0)
r.write('pid.Gain', 5.0)
scans(r, 60)                               # 算法采样时间 Cycle 默认 1.0 s：最多等 1 s 才重算
ok('PID_Compact 输出限幅 0..100', r.value('out') == 100.0, r.value('out'))
r.write('man', True)
scans(r, 1)
ok('PID_Compact ManualEnable：输出 = ManualValue，State = 4', r.value('out') == 30.0 and r.value('pid.State') == 4, (r.value('out'), r.value('pid.State')))
SRC = 'pid(Setpoint := 10.0, Input := 0.0);'
OB30 = {'name': 'Cyc', 'kind': 'OB', 'number': 30, 'lang': 'SCL', 'cycle_ms': 100, 'vars': [], 'source': SRC}
OB100 = {'name': 'Startup', 'kind': 'OB', 'number': 100, 'lang': 'SCL', 'vars': [], 'source': 'pid.Mode := 3; pid.Gain := 1.0; pid.Ti := 1.0;'}
r = rt(proj('out := pid.Output;', [V('pid', 'PID_Compact'), V('out', 'Real')], blocks=[OB30, OB100]))
scans(r, 50)                               # 1 s，OB30 每 100 ms
ok('PID_Compact 积分（放在 OB30 里）：1 s 后输出 ≈ P 10 + I 10', 18.0 <= r.value('out') <= 21.0, r.value('out'))
SRC = ('IF first THEN pid.Mode := 3; pid.Retain.CtrlParams.Gain := 2.0; pid.Retain.CtrlParams.Ti := 0.0; pid.Config.InputPerOn := FALSE;\n'
       '    pid.Config.OutputUpperLimit := 15.0; first := FALSE; END_IF;\n'
       'pid(Setpoint := 50.0, Input := pv);\nout := pid.Output;\ng := pid.Retain.CtrlParams.Gain;\ng2 := pid.Gain;')
r = rt(proj(SRC, [V('pid', 'PID_Compact'), V('pv', 'Real', 40.0), V('out', 'Real'), V('g', 'Real'), V('g2', 'Real'), V('first', 'Bool', 'TRUE')]))
scans(r, 2)
ok('PID_Compact 背景里的实际位置（.Retain.CtrlParams.Gain、.Config.OutputUpperLimit）和顶层写法是同一个参数（7.1）',
   r.value('out') == 15.0 and r.value('g') == 2.0 and r.value('g2') == 2.0, (r.value('out'), r.value('g'), r.value('g2')))
# 7.1：背景里 Mode 的起始值是 4（手动）：不写 Mode 时输出停在 ManualValue；OB100 写 Mode := 3 才自动；ModeActivate 能接
OB30M = {'name': 'Cyc', 'kind': 'OB', 'number': 30, 'lang': 'SCL', 'cycle_ms': 100, 'vars': [], 'source': 'pid(Setpoint := 10.0, Input := 0.0);'}
r = rt(proj('out := pid.Output;', [V('pid', 'PID_Compact'), V('out', 'Real')], blocks=[OB30M]))
scans(r, 50)
ok('PID_Compact 新背景是手动模式（Mode 起始值 4）：不写 Mode，偏差再大输出也停在 0，State = 4', r.value('out') == 0.0 and r.value('pid.State') == 4 and r.value('pid.Mode') == 4, (r.value('out'), r.value('pid.State'), r.value('pid.Mode')))
OB100M = {'name': 'Startup', 'kind': 'OB', 'number': 100, 'lang': 'SCL', 'vars': [], 'source': 'pid.Mode := 3;'}
r = rt(proj('out := pid.Output;', [V('pid', 'PID_Compact'), V('out', 'Real')], blocks=[OB30M, OB100M]))
scans(r, 50)
ok('OB100 里写 Mode := 3：自动模式，输出跟着偏差走', r.value('out') > 0.0 and r.value('pid.State') == 3, (r.value('out'), r.value('pid.State')))
c = compile_program(proj('pid(Setpoint := 1.0, Input := 0.0, ModeActivate := TRUE);', [V('pid', 'PID_Compact')]), IO)
ok('PID_Compact 调用可以接 ModeActivate', c.ok, c.errors[:1])
c = compile_program(proj('pid.Retain.CtrlParams.NoSuch := 1.0;\npid(Setpoint := 1.0, Input := 0.0);', [V('pid', 'PID_Compact')]), IO)
ok('PID_Compact 不支持的成员路径：报错并列出支持的路径', not c.ok and '.Retain.CtrlParams.Gain' in str(c.errors), c.errors[:1])

# 7.1：梯形图里的 PID_Compact 盒子（EN / ENO）：有能流才调用，ENO = EN；转 SCL 包在 IF 里，PLCopen 带 EN / ENO
PIDLD = {'rungs': [{'elements': [{'t': 'NO', 'var': 'Start'}, {'t': 'FB', 'fb': 'PID_Compact', 'inst': 'pid',
                                  'in': {'Setpoint': '50.0', 'Input': 'pv'}, 'out': {'Output': 'out'}}, {'t': 'COIL', 'var': 'Lamp'}]}]}
PIDV = [V('pid', 'PID_Compact'), V('pv', 'Real', 40.0), V('out', 'Real')]
r = rt(proj(PIDLD, PIDV, lang='LAD'))
r.write('pid.Mode', 3)
scans(r, 3)
ok('梯形图 PID_Compact 盒子：没有能流就不调用（输出、状态不变），ENO 后面的线圈断', r.value('out') == 0.0 and r.value('Lamp') is False
   and r.value('pid.State') == 0, (r.value('out'), r.value('Lamp'), r.value('pid.State')))
scans(r, 3, {'Start': True})
o1 = r.value('out')
ok('有能流才调用：自动模式算出输出，ENO = EN 接通线圈', o1 > 0 and r.value('Lamp') is True and r.value('pid.State') == 3, (o1, r.value('Lamp'), r.value('pid.State')))
scans(r, 3, {'Start': False})
ok('能流断开：输出保持上次的值（不调用），线圈断', r.value('out') == o1 and r.value('Lamp') is False, (r.value('out'), r.value('Lamp')))
from vfactory.plc import plcopen as PO  # noqa: E402
from vfactory.plc import sclio as SIO  # noqa: E402
fs = SIO.export_files(proj(PIDLD, PIDV, lang='LAD'), IO)
fs = fs[0] if isinstance(fs, tuple) else fs
scl = fs['Sources/4_OB/Main.scl'].decode('utf-8-sig')
ok('梯形图 → SCL：PID_Compact 的调用包在能流的 IF 里，ENO 后面的线圈接能流', re.search(r'IF #(\w+) THEN\s+"pid"\(Setpoint := 50\.0', scl)
   and re.search(r'"Lamp" := #\w+;', scl), scl[-400:])
pprog = {'id': 'main', 'name': 'm', 'lang': 'LD', 'vars': [{'name': 'pid', 'type': 'PID_COMPACT'}, {'name': 'pv', 'type': 'REAL'}, {'name': 'out', 'type': 'REAL'}],
         'source': PIDLD}
px = PO.export_xml(pprog, IO, vendor_data=False)
px = px.decode('utf-8') if isinstance(px, bytes) else px
ok('PLCopen：PID_Compact 盒子带 EN 输入、ENO 输出', 'formalParameter="EN"' in px and 'formalParameter="ENO"' in px, px.count('formalParameter'))
pp, _, _ = PO.import_xml(px)
ra, rb = PlcRuntime(pprog, io=IO), PlcRuntime(pp, io=IO)
ra.write('pid.Mode', 3)
rb.write('pid.Mode', 3)
seq = [False] * 3 + [True] * 5 + [False] * 3
ta, tb = [], []
for s_ in seq:
    ra.scan(inp({'Start': s_}), 0.02)
    rb.scan(inp({'Start': s_}), 0.02)
    ta.append((round(ra.value('out'), 6), ra.value('Lamp')))
    tb.append((round(rb.value('out'), 6), rb.value('Lamp')))
ok('PLCopen 只按图形导回来：能编译，行为和原程序一样（EN 接能流、ENO 接线圈）', rb.last_compile['ok'] and ta == tb, (rb.last_compile.get('errors'), ta[-4:], tb[-4:]))

# 7.1：PID_Compact 的算法细节（采样周期、设定值权重、微分滤波、抗积分饱和、手自动切换）
from vfactory.plc import fb as FBM  # noqa: E402


def pid_run(calls, dt=0.1, **par):
    """直接调 PID_Compact：calls = [(Setpoint, Input), ...]，每次间隔 dt 秒；先 Reset 一次。返回每次调用后的 (Output, IntegralSum)。"""
    fi = FBM.FBInst('PID_COMPACT')
    f = fi.f
    f['MODE'] = 3
    now = 0
    f['RESET'] = True
    FBM._pid_compact(f, now)
    f['RESET'] = False
    f.update({k.upper(): v for k, v in par.items()})
    out = []
    for sp, pv in calls:
        now += int(dt * 1e6)
        f['SETPOINT'], f['INPUT'] = sp, pv
        FBM._pid_compact(f, now)
        out.append((f['OUTPUT'], f['INTEGRALSUM']))
    return out


o = pid_run([(10.0, 0.0)] * 21, gain=1.0, ti=1.0)
ok('PID_Compact 算法采样时间 Cycle 默认 1.0 s：OB30 每 100 ms 调一次，输出每 10 次调用才变一次',
   [round(x[0], 6) for x in (o[0], o[9], o[10], o[19], o[20])] == [20.0, 20.0, 30.0, 30.0, 40.0], [round(x[0], 4) for x in o])
o = pid_run([(10.0, 0.0)] * 6, gain=1.0, ti=1.0, cycle=0.1)
ok('PID_Compact Cycle = 0.1：每次调用都算，积分每次加 e × 0.1 / Ti', abs(o[5][0] - 16.0) < 1e-9 and abs(o[5][1] - 6.0) < 1e-9, o[5])
o = pid_run([(100.0, float(n)) for n in range(1, 12)], gain=1.0, ti=0.0, cycle=0.5)
ok('PID_Compact 两次计算之间测量值取平均（含本次）：第 1 次用 1，第 2 次用 2..6 的平均 4，第 3 次用 7..11 的平均 9',
   [o[0][0], o[5][0], o[10][0]] == [99.0, 96.0, 91.0] and o[4][0] == 99.0, [x[0] for x in o])
o = pid_run([(100.0, float(n)) for n in range(0, 8)], gain=1.0, ti=0.0, cycle=0.39)
ok('PID_Compact 每 n 次调用算一次，n = Cycle ÷ 调用间隔向下取整（0.39 s / 100 ms → 3）：第 4 次调用用 1..3 的平均 2 重算',
   o[2][0] == 100.0 and o[3][0] == 98.0, [x[0] for x in o])
o = pid_run([(50.0, 0.0), (50.0, 1.5), (50.0, 2.5)], gain=1.0, ti=0.0, td=0.5, tdfiltratio=0.0, cycle=0.1)
ok('PID_Compact 微分 TdFiltRatio = 0：后向差分 Td × Δ(c·SP − PV) / h，不振铃', abs(o[1][0] - (48.5 - 7.5)) < 1e-9 and abs(o[2][0] - (47.5 - 5.0)) < 1e-9,
   [x[0] for x in o])
o = pid_run([(50.0, 0.0), (50.0, 1.5)], gain=1.0, ti=0.0, td=0.5, cycle=0.1)
ok('PID_Compact 微分默认 TdFiltRatio 0.2：双线性离散，滤波时间 0.1 s → D = 2·Td·Δ / (2·0.1 + h)',
   abs(o[1][0] - (48.5 + 2 * 0.5 * -1.5 / 0.3)) < 1e-9, [x[0] for x in o])
o = pid_run([(30.0, 47.15)], gain=5.0, ti=2.0, cycle=0.1, integralsum=18.0)
ok('PID_Compact 抗积分饱和按加这一步之前的积分判断：5 ×（−17.15 + 18）> 0 没顶在下限，照常积分，算完再限到 0',
   abs(o[0][1] - (18.0 - 17.15 * 0.1 / 2.0)) < 1e-9 and o[0][0] == 0.0, o)
o = pid_run([(30.0, 49.0)], gain=5.0, ti=2.0, cycle=0.1, integralsum=18.0)
ok('PID_Compact 输出顶在下限、偏差还往外推：积分不动', o[0][1] == 18.0 and o[0][0] == 0.0, o)

# ============================================================ 硬件组态：自动地址
lay = HW.layout({'cpu': 'c14', 'board': 'sb-ai1', 'modules': [{'slot': 2, 'type': 'di16'}, {'slot': 3, 'type': 'ai4'}, {'slot': 4, 'type': 'ai4aq2'},
                                                                {'slot': 5, 'type': 'DI16/DQ16'}]})
rows = {(r_['slot'], r_['kind']): (r_['start'], r_['end']) for r_ in lay['rows'] if not r_['type'].startswith('sb-')}
ok('1214C 本体：I0.0..I1.5、Q0.0..Q1.1、IW64..IW66', rows[(1, 'DI')] == ('%I0.0', '%I1.5') and rows[(1, 'DQ')] == ('%Q0.0', '%Q1.1')
   and rows[(1, 'AI')] == ('%IW64', '%IW66'), rows)
ok('信号板 AI：IW80', any(x['type'] == 'sb-ai1' and (x['start'], x['end']) == ('%IW80', '%IW80') for x in lay['rows']), lay['rows'])
ok('2 号槽 DI16：I8.0..I9.7', rows[(2, 'DI')] == ('%I8.0', '%I9.7'))
ok('3 号槽 AI4：IW112..IW118（2 号槽 IW96 起，每槽 +16 字节）', rows[(3, 'AI')] == ('%IW112', '%IW118'))
ok('4 号槽 AI4/AQ2：IW128..IW134、QW128..QW130', rows[(4, 'AI')] == ('%IW128', '%IW134') and rows[(4, 'AQ')] == ('%QW128', '%QW130'))
ok('5 号槽 DI16/DQ16：I20.0、Q20.0 起（每槽 +4 字节）', rows[(5, 'DI')] == ('%I20.0', '%I21.7') and rows[(5, 'DQ')] == ('%Q20.0', '%Q21.7'))
ok('组态没有错误', lay['errors'] == [], lay['errors'])
lay = HW.layout({'cpu': '1215C'})
ok('1215C 本体模拟量输出 QW64、QW66', any(x['kind'] == 'AQ' and (x['start'], x['end']) == ('%QW64', '%QW66') for x in lay['rows']), lay['rows'])
lay = HW.layout({'cpu': 'c12', 'modules': [{'slot': 4, 'type': 'di8'}, {'slot': 2, 'type': 'di8'}, {'slot': 2, 'type': 'dq8'}, {'slot': 3, 'type': 'xx'}]})
ok('1212C 只能扩 2 个模块；重复槽号、不认识的模块都报错', len(lay['errors']) == 3, lay['errors'])
ok('不认识的 CPU 报错', HW.layout({'cpu': 'c99'})['errors'])
cat = HW.catalog()
ok('硬件目录：4 种 CPU、8 种信号模块', len(cat['cpus']) == 4 and len(cat['modules']) == 8 and {m['id'] for m in cat['modules']} >= {'di8', 'di16', 'dq8', 'dq16', 'di16dq16', 'ai4', 'aq2', 'ai4aq2'})

# ============================================================ 下载前检查
c = compile_program(proj('Motor := %I20.0;\n%MB1 := 5;', device=DEV), IO)
chk = HW.check(c, dict(DEV, sysmem={'enable': True, 'byte': 1}), IO)
ok('下载前检查：程序用的 I20.0 没有硬件 → 警告', any(x['code'] == 'no_hw' and x['addr'] == '%I20.0' for x in chk), chk)
ok('下载前检查：程序写系统存储器字节 MB1 → 警告', any(x['code'] == 'sysmem' and x['level'] == 'warning' for x in chk), chk)
ok('下载前检查：I/O 表里的地址都有硬件（不报）', not any(x.get('addr') in ('%I0.0', '%Q0.0', '%IW64') for x in chk), chk)
chk = HW.check(c, dict(DEV, sysmem={'enable': True, 'byte': 0}, clockmem={'enable': True, 'byte': 0}), IO)
ok('系统存储器和时钟存储器同一个字节 → 错误（挡住下载）', any(x['level'] == 'error' for x in chk), chk)
chk = HW.check(c, dict(DEV, cpu='nope'), IO)
ok('CPU 型号不对 → 错误', any(x['level'] == 'error' and x['code'] == 'hw' for x in chk), chk)
ok('没有组态时不检查（6.0 行为）', HW.check(c, None, IO) == [])
c = compile_program(proj('x := 1.5;', [{'name': 'x', 'type': 'Real', 'addr': '%MW20'}]), IO)
ok('西门子写法：REAL 放在 %MW（2 字节）上 → 编译报错', not c.ok and any('%MW20' in e['msg'] for e in c.errors), c.errors[:1])

# ============================================================ 系统存储器 / 时钟存储器字节
DEV2 = dict(DEV, sysmem={'enable': True, 'byte': 1}, clockmem={'enable': True, 'byte': 0})
SRC = 'IF "FirstScan" THEN n := n + 1; END_IF;\nMotor := "Clock_1Hz";\nLamp := %M1.2;'
TAGS = [{'name': 'FirstScan', 'type': 'Bool', 'addr': '%M1.0'}, {'name': 'Clock_1Hz', 'type': 'Bool', 'addr': '%M0.5'}]
r = rt(proj(SRC, [V('n', 'Int')], device=DEV2, tags=TAGS))
seen = []
for i in range(12):
    r.scan(inp(), 0.1)
    seen.append(r.outputs['Motor'])
ok('M1.0 首次扫描只在第一个扫描为 1；M1.2 常 1', r.value('n') == 1 and r.outputs['Lamp'] is True, r.value('n'))
ok('M0.5 = 1 Hz 时钟（0.5 s 通、0.5 s 断）', seen[:4] == [False] * 4 and seen[5:9] == [True] * 4 and seen[10] is False, seen)
r.stop()
r.run()
r.scan(inp(), 0.1)
ok('STOP → RUN（暖启动，n 回到 0）后首次扫描位再来一次', r.value('n') == 1, r.value('n'))

# ============================================================ 暖启动 / MRES
SRC = 'a := a + 1;\nb := b + 1;\n%MW4 := %MW4 + 1;\n%MW20 := %MW20 + 1;'
VARS = [V('a', 'Int'), V('b', 'Int', retain=True)]
r = scans(rt(proj(SRC, VARS, device=dict(DEV, retain_mb=10))), 3)
r.stop()
r.run()
ok('西门子暖启动：非保持变量回到起始值、保持变量保留', r.value('a') == 0 and r.value('b') == 3, (r.value('a'), r.value('b')))
ok('暖启动：保持区内的 MW4 保留、保持区外的 MW20 清零', r.value('%MW4') == 3 and r.value('%MW20') == 0, (r.value('%MW4'), r.value('%MW20')))
scans(r, 1)
r = scans(rt(proj(SRC, VARS, dialect='iec')), 3)
r.stop()
r.run()
ok('IEC 写法 STOP → RUN 保持全部数据（6.0 行为）', r.value('a') == 3 and r.value('b') == 3)
r = scans(rt(proj(SRC, VARS, device=dict(DEV, retain_mb=10))), 3)
r.mres()
ok('MRES：停机，保持变量也回到起始值，诊断缓冲区有记录', r.state == 'STOP' and r.value('b') == 0 and r.value('%MW4') == 0
   and any('MRES' in e['text'] for e in r.diag_events()), (r.state, r.value('b')))
ok('诊断缓冲区记录模式切换（RUN → STOP）', any(e['kind'] == 'mode' for e in r.diag_events()))

# ============================================================ 强制：西门子只能强制外设 I/Q
SRC = 'Motor := FALSE;\nLamp := Start;\nm := TRUE;'
r = scans(rt(proj(SRC, [V('m', 'Bool')])), 1)
ok('强制 M 变量 → 拒绝（请用修改）', r.force('m', False) != '', r.force('m', False))
ok('强制 %M 地址 → 拒绝', r.force('%M0.0', True) != '')
ok('强制输入 Start（I0.0）→ 程序读到强制值', r.force('Start', True) == '' and (r.scan(inp({'Start': False})) or True) and r.outputs['Lamp'] is True)
ok('强制输出 Motor（Q0.0）→ 现场输出是强制值，程序照样写映像', r.force('%Q0.0', True) == '' and (r.scan(inp()) or True)
   and r.outputs['Motor'] is True, r.outputs)
ok('修改（写入）M 变量可以', r.write('m', False) == '')
r = scans(rt(proj(SRC, [V('m', 'Bool')], dialect='iec')), 1)
ok('IEC 写法可以强制任意变量（6.0 行为）', r.force('m', False) == '')

# ============================================================ 逐块在线 / 离线比较
FB = {'name': 'Motor_FB', 'kind': 'FB', 'number': 1, 'lang': 'SCL', 'vars': [{'name': 'Run', 'type': 'Bool', 'section': 'VAR_OUTPUT'}],
      'source': '#Run := TRUE;'}
PJ = proj('m1();\nMotor := m1.Run;', [V('m1', 'Motor_FB')], blocks=[FB])
r = scans(rt(PJ), 1)
ok('多块项目运行（FB 多重背景）', r.outputs['Motor'] is True)
off = copy.deepcopy(PJ)
off['blocks'][1]['source'] = '#Run := FALSE;'
off['blocks'].append({'name': 'Calc', 'kind': 'FC', 'number': 2, 'lang': 'SCL', 'vars': [], 'source': ''})
rows, hw_same = P.compare(off, r.project)
st_ = {x['name']: x['status'] for x in rows}
ok('逐块比较：OB1 相同、FB 不同、FC 只在离线', st_ == {'Main': 'same', 'Motor_FB': 'different', 'Calc': 'offline_only'} and hw_same, st_)
rows, hw_same = P.compare(dict(off, device=DEV), r.project)
ok('逐块比较：组态不同时 hw_same = False', hw_same is False)

# ============================================================ REAL 单精度、非规格化数（7.1）
F32 = struct.Struct('<f')


def f32_(x):
    return F32.unpack(F32.pack(x))[0]


SRC = ('#t := a + b;\nr1 := #t - a;\nr2 := (a + b) - a;\nr3 := a * b / c;\nr4 := SQRT(a * a);\n'
       'r5 := 0.1;\nq := r5 = 0.1;\nl1 := 0.1;\nql := l1 = 0.1;\nl2 := -0.1;\nr7 := DINT_TO_REAL(16777217);\n'
       'r8 := "In_D" * 1.0E30;\nr9 := 1.0 / "In_D";\n')
VARS = [V('a', 'Real'), V('b', 'Real'), V('c', 'Real'), {'name': 't', 'type': 'Real', 'section': 'VAR_TEMP'}] + \
       [V(n, 'Real') for n in ('r1', 'r2', 'r3', 'r4', 'r5', 'r7', 'r8', 'r9')] + [V('l1', 'LReal'), V('l2', 'LReal'), V('q', 'Bool'), V('ql', 'Bool')]
r = rt(proj(SRC, VARS, tags=[{'name': 'In_D', 'type': 'Real', 'addr': '%MD100'}]))


def real_run(a, b, c):
    for k, x in (('a', a), ('b', b), ('c', c)):
        r.write(k, x)
    scans(r, 1)
    return {k: r.value(k) for k in ('r1', 'r2', 'r3', 'r4')}


x = real_run(1e8, 1.0, 1.0)
ok('REAL 单精度：临时变量里 (1e8 + 1) - 1e8 = 0', x['r1'] == 0.0, x)
ok('REAL 单精度：同一个表达式里 (1e8 + 1) - 1e8 也是 0', x['r2'] == 0.0, x)
x = real_run(1e30, 1e30, 1e30)
ok('REAL 中间结果溢出：1e30 * 1e30 / 1e30 = +无穷大，SQRT(1e30 * 1e30) = +无穷大', x['r3'] == math.inf and x['r4'] == math.inf, x)
x = real_run(0.1, 0.2, 0.3)
ok('REAL：0.1 + 0.2 - 0.1 = 0.20000001788…（按单精度一步一步算）', x['r1'] == 0.20000001788139343 and x['r2'] == x['r1'], x)
ok('REAL 变量存单精度：r5 := 0.1 → 0.100000001…，和常量 0.1 比较相等', r.value('r5') == f32_(0.1) and r.value('q') is True,
   (r.value('r5'), r.value('q')))
ok('LREAL 不受影响：l1 := 0.1 是双精度 0.1，l2 := -0.1 也是', r.value('l1') == 0.1 and r.value('ql') is True and r.value('l2') == -0.1,
   (r.value('l1'), r.value('l2')))
ok('DINT_TO_REAL(16777217) = 16777216.0（单精度只有 24 位尾数）', r.value('r7') == 16777216.0, r.value('r7'))
r.mem.M[100:104] = struct.pack('>f', 1e-40)          # 从外面（S7 / HMI）写进来的非规格化数
scans(r, 1)
ok('非规格化的 REAL 读出来当 0：1e-40 * 1e30 = 0', r.value('r8') == 0.0, r.value('r8'))
ok('除以非规格化数 = 除以 0：结果 NaN，不停机', math.isnan(r.value('r9')) and r.state == 'RUN', (r.value('r9'), r.state))
x = real_run(1e-20, 1e-20, 1.0)
ok('REAL 结果是非规格化数时变成 0：1e-20 * 1e-20 / 1 = 0（不是 1e-40）', f32_(1e-40) != 0 and x['r3'] == 0.0, x)
r.write('a', 3.0e38)
r.write('b', 3.0e38)
scans(r, 1)
ok('REAL 加法溢出：3e38 + 3e38 = +无穷大（不是 6e38）', r.value('r2') == math.inf, r.value('r2'))

# ============================================================ 结果
n_ok = sum(1 for _, x in res if x)
print(f'{n_ok}/{len(res)} 通过')
for name, x in res:
    if not x:
        print('FAIL', name)
sys.exit(0 if n_ok == len(res) else 1)
