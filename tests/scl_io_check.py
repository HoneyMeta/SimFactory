"""7.0 SCL 导出 / 导入（离线，不需要服务）：python tests/scl_io_check.py [-v]

  - 导出包的格式：TIA 外部源文件（块头、属性、VERSION、声明段、BEGIN / END）、数据块、UDT、变量表 xlsx、I/O 对照表、README、清单
  - 梯形图翻译成 SCL：能流、并联、置位复位、沿触点、定时器盒子、CALL、跳转、SR / RS（两种写法）
  - 原样往返：所有参考程序和测试项目 导出 → 导入，project_hash 相同（项目也完全一样）
  - 不带清单（按 SCL 解析）：能编译，随机输入跑几百个扫描周期，输出和原程序一模一样
  - 改过一个文件：只有它按 SCL 解析，别的原样还原；手写的 SCL 源文件（子集）；出错的文件；并入已有项目
  - 计数器实例的输出：西门子的 CTU 实例里 Q 读成 .QU、CTD 读成 .QD（PLCSIM 实测：写 .Q 编译不过），导出时改写，西门子写法里 .Q 有提示
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import i18n_pin  # noqa: E402,F401
import copy
import io
import json
import os
import random
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding='utf-8')
from vfactory.plc import PlcRuntime, compile_program  # noqa: E402
from vfactory.plc import project as P  # noqa: E402
from vfactory.plc import sclio  # noqa: E402
from vfactory.plc import sfc  # noqa: E402

VERBOSE = '-v' in sys.argv
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
res = []


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    if VERBOSE or not cond:
        print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:600])


IO = [{'name': 'Start', 'dir': 'in', 'addr': '%I0.0', 'comment': '启动'}, {'name': 'Stop', 'dir': 'in', 'addr': '%I0.1', 'contact': 'NC'},
      {'name': 'Level', 'dir': 'in', 'type': 'INT', 'addr': '%IW64'},
      {'name': 'Motor', 'dir': 'out', 'addr': '%Q0.0', 'comp': 'M1', 'signal': 'run'}, {'name': 'Lamp', 'dir': 'out', 'addr': '%Q0.1'},
      {'name': 'Speed', 'dir': 'out', 'type': 'INT', 'addr': '%QW64'}]


def proj(blocks, dbs=None, udts=None, tags=None, dialect='iec', device=None):
    return {'format': 'vf-plc-project', 'version': 1, 'dialect': dialect, 'device': device, 'tags': tags or [], 'udts': udts or [],
            'blocks': blocks, 'dbs': dbs or [], 'watch': [], 'force': []}


def ob1(src, lang='SCL', vars_=None):
    return {'name': 'Main', 'kind': 'OB', 'number': 1, 'lang': lang, 'vars': vars_ or [], 'source': src}


def norm(x):
    return P.normalize(x if P.is_project(x) else P.from_program(x))


def target(pj):
    return P.to_program(pj) if P.is_legacy(pj) else pj


def strip(files):
    return {p: d for p, d in files.items() if not p.endswith(sclio.MANIFEST)}


def text(files, suffix):
    return next(d.decode('utf-8-sig') for p, d in files.items() if p.endswith(suffix))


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
    """两个项目随机输入跑 scans 个周期，每个周期输出一样 → (True, None)；否则 (False, 第一处不同)。"""
    a = PlcRuntime(target(a_proj), io=io)
    b = PlcRuntime(target(b_proj), io=io)
    if not a.last_compile['ok'] or not b.last_compile['ok']:
        return False, ('compile', a.last_compile['errors'][:2], b.last_compile['errors'][:2])
    rnd = random.Random(seed)
    for i in range(scans):
        ins = inputs_for(io, rnd) if rnd.random() < 0.6 or i == 0 else None
        if ins is not None:
            last = ins
        a.scan(last, 0.02)
        b.scan(last, 0.02)
        if a.outputs != b.outputs:
            return False, (i, last, a.outputs, b.outputs)
    return True, None


# ============================================================ 测试项目
MOTOR = {'name': 'Motor', 'kind': 'FB', 'number': 1, 'lang': 'SCL', 'title': '电机', 'comment': '启停 + 计时\n第二行', 'vars': [
    {'name': 'Start', 'type': 'Bool', 'section': 'VAR_INPUT'}, {'name': 'Stop', 'type': 'Bool', 'section': 'VAR_INPUT'},
    {'name': 'Run', 'type': 'Bool', 'section': 'VAR_OUTPUT', 'comment': '运行'}, {'name': 'Starts', 'type': 'Int', 'section': 'VAR', 'retain': True},
    {'name': 'T1', 'type': 'TON', 'section': 'VAR'}, {'name': 'Late', 'type': 'Bool', 'section': 'VAR_OUTPUT'},
    {'name': 'edge', 'type': 'R_TRIG', 'section': 'VAR'}, {'name': 'K', 'type': 'Int', 'section': 'VAR_CONSTANT', 'init': 3}],
    'source': '// 上升沿启动\n#edge(CLK := #Start);\nIF #edge.Q AND NOT #Stop THEN\n  #Run := TRUE;\n  #Starts := #Starts + 1;\nEND_IF;\n'
              'IF #Stop THEN\n  #Run := FALSE;\nEND_IF;\n#T1(IN := #Run, PT := T#100ms);\n#Late := #T1.Q;'}
SCALE = {'name': 'Scale', 'kind': 'FC', 'number': 1, 'lang': 'SCL', 'ret': 'Real', 'vars': [
    {'name': 'x', 'type': 'Int', 'section': 'VAR_INPUT'}, {'name': 'hi', 'type': 'Real', 'section': 'VAR_INPUT'},
    {'name': 'calls', 'type': 'Int', 'section': 'VAR_TEMP'}, {'name': 'sat', 'type': 'Bool', 'section': 'VAR_OUTPUT'}],
    'source': '#calls := #calls + 1;\n"tempSeen" := #calls;\n#Scale := INT_TO_REAL(#x) / 27648.0 * #hi;\n#sat := #x >= 27648;'}
MAIN = ob1('"Motor1_DB"(Start := Start, Stop := Stop, Run => Motor);\n"Data".level := "Scale"(x := Level, hi := 100.0, sat => "Data".full);\n'
           '"Data".count := "Data".count + 1;\nLamp := "Motor1_DB".Late;\nSpeed := REAL_TO_INT("Data".level);')
PJ = proj([MAIN, MOTOR, SCALE], dbs=[{'name': 'Motor1_DB', 'number': 1, 'kind': 'instance', 'of': 'Motor'},
                                     {'name': 'Data', 'number': 2, 'kind': 'global', 'vars': [
                                         {'name': 'count', 'type': 'Int', 'init': 5}, {'name': 'level', 'type': 'Real', 'retain': True},
                                         {'name': 'full', 'type': 'Bool', 'comment': '满'}]}],
          tags=[{'name': 'tempSeen', 'type': 'Int'}, {'name': 'flag', 'type': 'Bool', 'addr': '%M10.0', 'table': 'Mine', 'comment': '标志'}])
LINE = {'name': 'Line', 'kind': 'FB', 'number': 2, 'lang': 'SCL', 'vars': [
    {'name': 'go', 'type': 'Bool', 'section': 'VAR_INPUT'},
    {'name': 'M1', 'type': 'Motor', 'section': 'VAR'}, {'name': 'Motors', 'type': 'ARRAY[1..3] OF Motor', 'section': 'VAR'},
    {'name': 'i', 'type': 'Int', 'section': 'VAR_TEMP'}, {'name': 'running', 'type': 'Int', 'section': 'VAR_OUTPUT'},
    {'name': 'grid', 'type': 'ARRAY[0..1, 0..2] OF Int', 'section': 'VAR'}, {'name': 'st', 'type': '"Motor_t"', 'section': 'VAR'}],
    'source': 'REGION 电机\n  #M1(Start := #go);\n  FOR #i := 1 TO 3 DO\n    #Motors[#i](Start := #go AND #i <> 2);\n  END_FOR;\nEND_REGION\n'
              '#running := 0;\nFOR #i := 1 TO 3 DO\n  IF #Motors[#i].Run THEN #running := #running + 1; END_IF;\nEND_FOR;\n'
              '#grid[1, 2] := #running * 10;\n#st.Run := #M1.Run;\n#st.Count := #st.Count + 1;'}
PL = proj([ob1('"Line_DB"(go := Start);\nSpeed := "Line_DB".running;'), MOTOR, LINE],
          dbs=[{'name': 'Line_DB', 'number': 3, 'kind': 'instance', 'of': 'Line'}],
          udts=[{'name': 'Motor_t', 'comment': '电机数据', 'members': [{'name': 'Run', 'type': 'Bool'}, {'name': 'Count', 'type': 'DInt', 'init': 100}]}])
LDFB = {'name': 'Latch', 'kind': 'FB', 'number': 3, 'lang': 'LAD', 'vars': [
    {'name': 'S', 'type': 'Bool', 'section': 'VAR_INPUT'}, {'name': 'R', 'type': 'Bool', 'section': 'VAR_INPUT'},
    {'name': 'Q', 'type': 'Bool', 'section': 'VAR_OUTPUT'}],
    'source': {'rungs': [{'title': '自锁', 'comment': '起保停', 'elements': [{'par': [[{'t': 'NO', 'var': '#S'}], [{'t': 'NO', 'var': '#Q'}]]},
                                                                           {'t': 'NC', 'var': '#R'}, {'t': 'COIL', 'var': '#Q'}]}]}}
LDMAIN = ob1({'rungs': [
    {'elements': [{'t': 'NO', 'var': 'Start'}, {'t': 'CALL', 'block': 'Latch', 'inst': 'L1', 'in': {'R': 'Stop'}, 'out': {'Q': 'Motor'}}]},
    {'elements': [{'t': 'CALL', 'block': 'Latch', 'inst': 'L2', 'in': {'S': 'Start', 'R': 'Stop'}, 'out': {'Q': 'Lamp'}}]},
    {'elements': [{'t': 'NC', 'var': 'Motor'}, {'t': 'JMP', 'label': 'SKIP'}]},
    {'elements': [{'t': 'NO', 'var': 'TRUE'}, {'t': 'MOVE', 'in': '"cnt" + 1', 'out': '"cnt"'}]},
    {'label': 'SKIP', 'elements': [{'t': 'NO', 'var': 'Motor'}, {'t': 'COIL', 'var': '"seen"'}]},
    {'elements': [{'t': 'NO', 'var': '"seen"'}, {'t': 'CALL', 'block': 'Twice', 'in': {'x': 'Level'}, 'out': {'RET_VAL': 'Speed'}}]}]}, lang='LAD',
    vars_=[{'name': 'L1', 'type': 'Latch'}, {'name': 'L2', 'type': 'Latch'}])
TWICE = {'name': 'Twice', 'kind': 'FC', 'number': 2, 'lang': 'LAD', 'ret': 'Int', 'vars': [{'name': 'x', 'type': 'Int', 'section': 'VAR_INPUT'}],
         'source': {'rungs': [{'elements': [{'t': 'MATH', 'op': 'MUL', 'a': '#x', 'b': '2', 'out': '#Twice'}]},
                              {'elements': [{'t': 'P', 'var': '"Start"'}, {'t': 'MATH', 'op': 'ADD', 'a': '"pulses"', 'b': '1', 'out': '"pulses"'}]}]}}
PLD = proj([LDMAIN, LDFB, TWICE], tags=[{'name': 'cnt', 'type': 'Int'}, {'name': 'seen', 'type': 'Bool'}, {'name': 'pulses', 'type': 'Int'}])
LD60 = {'id': 'main', 'name': '主程序', 'lang': 'LD', 'vars': [{'name': 'n', 'type': 'INT'}, {'name': 'x1', 'type': 'BOOL'}, {'name': 'x2', 'type': 'BOOL'},
                                                             {'name': 'C1', 'type': 'CTU'}, {'name': 'mark', 'type': 'BOOL', 'addr': '%MX20.1'}],
        'source': {'rungs': [
            {'elements': [{'par': [[{'t': 'NO', 'var': 'Start'}], [{'t': 'NO', 'var': 'Motor'}]]}, {'t': 'NC', 'var': 'Stop'}, {'t': 'COIL', 'var': 'Motor'}]},
            {'elements': [{'t': 'NO', 'var': 'Motor'}, {'t': 'FB', 'fb': 'TON', 'inst': 'T1', 'in': {'PT': 'T#100ms'}}, {'t': 'COIL', 'var': 'Lamp'}]},
            {'elements': [{'t': 'P', 'var': 'Start'}, {'t': 'MATH', 'op': 'ADD', 'a': 'n', 'b': '1', 'out': 'n'}]},
            {'elements': [{'t': 'N', 'var': 'Start'}, {'t': 'FB', 'fb': 'CTU', 'inst': 'C1', 'in': {'R': 'Stop', 'PV': '3'}}, {'t': 'SET', 'var': 'mark'}]},
            {'elements': [{'t': 'NO', 'var': 'Motor'}, {'t': 'COIL', 'var': 'x1'}, {'t': 'NC', 'var': 'x1'}, {'t': 'COIL', 'var': 'x2'}]},
            {'elements': [{'par': [[{'t': 'NO', 'var': 'Stop'}, {'t': 'RESET', 'var': 'mark'}], [{'t': 'CMP', 'op': '>', 'a': 'Level', 'b': '20000'}]]},
                          {'t': 'MOVE', 'in': 'Level / 2', 'out': 'Speed'}]},
            {'elements': [{'t': 'NO', 'var': 'x2'}, {'t': 'SR', 'var': 'x1', 'in': {'R': 'Stop'}}, {'t': 'NCOIL', 'var': 'x2'}]},
        ]}}
DEV = {'cpu': 'c14', 'ip': '192.168.0.1', 'board': None, 'modules': [], 'sysmem': {'enable': True, 'byte': 1}, 'clockmem': {'enable': False, 'byte': 0},
       'retain_mb': 0, 'on_error': 'diag'}
SIE = proj([ob1({'rungs': [
    {'elements': [{'t': 'NO', 'var': '"Start"'}, {'t': 'SR', 'var': '%M2.0', 'in': {'R1': '"Stop"'}}, {'t': 'COIL', 'var': '"Motor"'}]},
    {'elements': [{'t': 'NO', 'var': '"Stop"'}, {'t': 'RS', 'var': '%M2.1', 'in': {'S1': '"Start"'}}, {'t': 'COIL', 'var': '"Lamp"'}]},
    {'elements': [{'t': 'P', 'var': '"Start"', 'mem': '%M10.0'}, {'t': 'MATH', 'op': 'ADD', 'a': '"n"', 'b': '1', 'out': '"n"'}]},
    {'elements': [{'t': 'NORM_X', 'min': '0', 'value': '"Level"', 'max': '27648', 'out': '#r'},
                  {'t': 'SCALE_X', 'min': '0', 'value': '#r', 'max': '1000', 'out': '"Data".s'}]},
    {'elements': [{'t': 'CONV', 'in': '"Data".s', 'out': '"Speed"', 'from': 'Real', 'to': 'Int'}]},
    {'elements': [{'t': 'NO', 'var': '%M1.0'}, {'t': 'MOVE', 'in': '7', 'out': '"boot"'}]},
    {'elements': [{'t': 'FUNC', 'fn': 'LIMIT', 'in': {'MN': '0', 'IN': '"n"', 'MX': '5'}, 'out': '"lim"'}]},
    {'elements': [{'t': 'NC', 'var': '"Start"'}, {'t': 'RET'}]},
    {'elements': [{'t': 'MOVE', 'in': '"n" * 10', 'out': '"after"'}]}]}, lang='LAD', vars_=[{'name': 'r', 'type': 'Real', 'section': 'VAR_TEMP'}]),
            {'name': 'Startup', 'kind': 'OB', 'number': 100, 'lang': 'SCL', 'source': '"n" := 100;'},
            {'name': 'Cyc', 'kind': 'OB', 'number': 31, 'cycle_ms': 200, 'lang': 'SCL', 'vars': [{'name': 'k', 'type': 'Int'}],
             'source': '#k := #k + 1;\n"cyc" := #k;'}],
           dbs=[{'name': 'Data', 'number': 5, 'kind': 'global', 'optimized': False, 'vars': [{'name': 's', 'type': 'Real'}, {'name': 'w', 'type': 'Word'}]}],
           tags=[{'name': 'n', 'type': 'Int', 'addr': '%MW20'}, {'name': 'boot', 'type': 'Int'}, {'name': 'lim', 'type': 'Int'},
                 {'name': 'after', 'type': 'Int'}, {'name': 'cyc', 'type': 'Int'}], dialect='siemens', device=DEV)
ST60 = {'lang': 'ST', 'vars': [], 'source': 'PROGRAM Demo\nVAR\n  cnt : INT := 2; (* 计数 *)\n  t : TON;\nEND_VAR\n'
                                         '(* 主循环 *)\nt(IN := Start, PT := T#50ms);\nIF t.Q THEN cnt := cnt + 1; END_IF;\nSpeed := cnt;\nMotor := %IX0.0;\nEND_PROGRAM'}
SFCP = sfc.convert({'name': 'Seq', 'steps': [{'id': 'S0', 'initial': True}, {'id': 'S1', 'actions': [{'q': 'N', 'var': 'Motor'}], 'time': 'T#100ms'},
                                             {'id': 'S2', 'actions': [{'q': 'S', 'var': 'Lamp'}]}],
                    'transitions': [{'id': 'T1', 'from': 'S0', 'to': 'S1', 'cond': 'Start'}, {'id': 'T2', 'from': 'S1', 'to': 'S2', 'cond': 'S1.T >= T#60ms'},
                                    {'id': 'T3', 'from': 'S2', 'to': 'S0', 'cond': 'Stop'}]}, None, IO)['project']
CASES = [('多块 SCL（FB / FC / 全局 DB / 背景 DB / 变量表）', PJ), ('多重背景、FB 数组、UDT', PL), ('梯形图 FB / FC、CALL、跳转、FC 返回值', PLD),
         ('6.0 梯形图（OB1 的变量、定时器、计数器、沿、SR）', LD60), ('西门子写法梯形图 + OB100 + OB31 + 非优化 DB', SIE), ('6.0 ST（PROGRAM、VAR 段）', ST60),
         ('顺控生成的 FB', SFCP)]
for nm, pj in CASES:
    c = compile_program(target(norm(pj)), IO)
    ok(f'测试项目能编译：{nm}', c.ok, c.errors[:3])

# ============================================================ 导出包的格式
files = sclio.export_files(PJ, IO)
paths = sorted(files)
ok('导出包的文件：Sources 下按 UDT / FB_FC / DB / OB 分目录，加变量表、I/O 对照表、README、清单', paths == [
    'IO_map.csv', 'PLC_Tags.xlsx', 'README.txt', 'Sources/2_FB_FC/01_Motor.scl', 'Sources/2_FB_FC/02_Scale.scl', 'Sources/3_DB/Data.db',
    'Sources/3_DB/Motor1_DB.db', 'Sources/4_OB/Main.scl', 'vfproject.json'], paths)
fb = text(files, 'Motor.scl')
ok('FB：TIA 外部源文件的块头（名字加引号、TITLE、优化访问属性、VERSION、块注释）', fb.startswith('FUNCTION_BLOCK "Motor"\nTITLE = \'电机\'\n'
   "{ S7_Optimized_Access := 'TRUE' }\nVERSION : 0.1\n// 启停 + 计时\n// 第二行\n"), fb[:200])
ok('FB：声明段按 VAR_INPUT / VAR_OUTPUT / VAR / VAR RETAIN / VAR CONSTANT，类型写成 TIA 的（TON_TIME、Bool），注释跟在后面',
   '   VAR_INPUT \n      Start : Bool;\n      Stop : Bool;\n   END_VAR' in fb and '      Run : Bool;   // 运行' in fb and 'T1 : TON_TIME;' in fb
   and '   VAR RETAIN \n      Starts : Int;' in fb and '   VAR CONSTANT \n      K : Int := 3;' in fb
   and fb.index('VAR_INPUT') < fb.index('VAR_OUTPUT') < fb.index('   VAR \n') < fb.index('VAR RETAIN') < fb.index('VAR CONSTANT'), fb)
ok('FB：BEGIN … END_FUNCTION_BLOCK，程序原文保留（注释、缩进）', '\nBEGIN\n    // 上升沿启动\n    #edge(CLK := #Start);\n' in fb
   and fb.rstrip().endswith('    #Late := #T1.Q;\nEND_FUNCTION_BLOCK'), fb[-300:])
fc = text(files, 'Scale.scl')
ok('FC：FUNCTION "Scale" : Real，临时变量 VAR_TEMP，返回值写 #Scale', fc.startswith('FUNCTION "Scale" : Real\n') and 'VAR_TEMP \n      calls : Int;' in fc
   and '#Scale := INT_TO_REAL(#x)' in fc and '"tempSeen" := #calls;' in fc, fc)
ob = text(files, 'Main.scl')
ok('OB：ORGANIZATION_BLOCK + // OB1；裸名字按 TIA 写法加引号（I/O、变量表、数据块），命名参数不加', ob.startswith('ORGANIZATION_BLOCK "Main"\n')
   and '// OB1\n' in ob and '"Motor1_DB"(Start := "Start", Stop := "Stop", Run => "Motor");' in ob
   and '"Data".level := "Scale"(x := "Level", hi := 100.0, sat => "Data".full);' in ob and ob.rstrip().endswith('END_ORGANIZATION_BLOCK'), ob)
gdb, idb = text(files, 'Data.db'), text(files, 'Motor1_DB.db')
ok('数据块：全局 DB 的 VAR / VAR RETAIN 段和初值；背景 DB 写所属 FB', gdb.startswith('DATA_BLOCK "Data"\n{ S7_Optimized_Access := \'TRUE\' }\nVERSION : 0.1\n')
   and 'count : Int := 5;' in gdb and 'VAR RETAIN \n      level : Real;' in gdb and gdb.rstrip().endswith('BEGIN\n\nEND_DATA_BLOCK')
   and idb.startswith('DATA_BLOCK "Motor1_DB"') and '\n"Motor"\n' in idb, (gdb, idb))
fl = sclio.export_files(PL, IO)
udt = text(fl, 'Motor_t.udt')
ok('UDT：TYPE "…" VERSION STRUCT … END_STRUCT; END_TYPE；FB 类型、UDT 类型加引号，多维数组', udt.startswith('TYPE "Motor_t"\nVERSION : 0.1\n// 电机数据\n   STRUCT\n')
   and 'Count : DInt := 100;' in udt and udt.rstrip().endswith('END_STRUCT;\n\nEND_TYPE')
   and 'M1 : "Motor";' in text(fl, 'Line.scl') and 'Motors : Array[1..3] of "Motor";' in text(fl, 'Line.scl')
   and 'st : "Motor_t";' in text(fl, 'Line.scl') and 'grid : Array[0..1, 0..2] of Int;' in text(fl, 'Line.scl'), udt)
ok('FB 的生成顺序：被调用的 FB 在前（Motor 在 Line 前面）', [p for p in sorted(fl) if '2_FB_FC' in p] == ['Sources/2_FB_FC/01_Motor.scl', 'Sources/2_FB_FC/02_Line.scl'],
   sorted(fl))
from openpyxl import load_workbook  # noqa: E402
wb = load_workbook(io.BytesIO(files['PLC_Tags.xlsx']))
rows = [list(r) for r in wb['PLC Tags'].iter_rows(values_only=True)]
ok('变量表 xlsx：PLC Tags 页，TIA 的列，I/O 表在 VF_IO 表里（地址 %I0.0 / %IW64），变量表的行带表名、地址、注释', rows[0][:5] == ['Name', 'Path', 'Data Type', 'Logical Address', 'Comment']
   and ['Start', 'VF_IO', 'Bool', '%I0.0', '启动'] == rows[1][:5] and ['Level', 'VF_IO', 'Int', '%IW64', None] == rows[3][:5]
   and ['flag', 'Mine', 'Bool', '%M10.0', '标志'] in [r[:5] for r in rows] and 'User Constants' in wb.sheetnames, rows[:4])
csvt = files['IO_map.csv'].decode('utf-8-sig').splitlines()
ok('I/O 对照表：名字、方向、地址、S7 地址、类型、设备、信号、触点形式', csvt[0].startswith('Name,Direction,Address,S7 address,Data type,Component,Signal,Contact')
   and 'Stop,in,%I0.1,%I0.1,Bool,,,NC,' in csvt and 'Motor,out,%Q0.0,%Q0.0,Bool,M1,run,,' in csvt, csvt)
# 项目变量表里又写了一遍 I/O（改造题的参考答案就是这样）、同名变量写了两次：变量表里每个名字只出现一次（编程软件导入同名变量报"对象已存在"），原样往返不变
import copy as _copy  # noqa: E402
DUPT = _copy.deepcopy(PJ)
DUPT['tags'] = list(DUPT.get('tags') or []) + [{'name': 'START', 'type': 'Bool', 'addr': '%I0.0', 'comment': 'I/O 又写一遍'},
                                              {'name': 'FLAG', 'type': 'Bool', 'addr': '%M10.0'}]
fdup = sclio.export_files(DUPT, IO)
names = [str(r[0]).upper() for r in load_workbook(io.BytesIO(fdup['PLC_Tags.xlsx']))['PLC Tags'].iter_rows(min_row=2, values_only=True) if r[0]]
rdup = sclio.import_files(fdup, IO)
ok('变量表不重名：和 I/O 同名的、重复的变量只写一次；原样往返项目不变', len(names) == len(set(names)) and 'START' in names and 'FLAG' in names
   and rdup['exact'] and rdup['project'] == norm(DUPT), (sorted(n for n in names if names.count(n) > 1), rdup['errors'][:2]))
rd = files['README.txt'].decode('utf-8-sig')
man = json.loads(files['vfproject.json'])
ok('README：导入西门子编程软件的步骤、提醒检查编译结果、不出现 TIA 字样；清单 verified_s7 = false、每个文件有哈希', 'PLC_Tags.xlsx' in rd and '从源生成块' in rd and '导入后请先检查编译结果' in rd and 'TIA' not in rd
   and man['format'] == 'vf-scl-export' and man['verified_s7'] is False and all(e.get('sha') for e in man['files'])
   and man['project_hash'] == P.project_hash(norm(PJ)), rd[:300])
BOM = b'\xef\xbb\xbf'
ok('源文件和 README 带 BOM（西门子编程软件见到 BOM 才按 UTF-8 读，没有时中文 Windows 按 GBK 读成乱码），清单和变量表不带',
   all(d.startswith(BOM) for p, d in files.items() if p.endswith(('.scl', '.db', '.udt', '.txt'))) and not files['vfproject.json'].startswith(BOM)
   and sum(1 for p in files if p.endswith(('.scl', '.db', '.udt'))) >= 3, sorted((p, d[:3]) for p, d in files.items())[:6])

# ============================================================ 梯形图 → SCL
f60 = sclio.export_files(LD60, IO)
m60 = text(f60, 'Main.scl')
ok('6.0 OB1 的变量：放到全局数据块 Main_Data，定时器 / 计数器实例放到同名背景数据块（IEC_TIMER / IEC_COUNTER），带地址的放到变量表', 'Sources/3_DB/Main_Data.db' in f60 and 'Sources/3_DB/T1.db' in f60
   and 'Sources/3_DB/C1.db' in f60 and 'n : Int;' in text(f60, 'Main_Data.db') and '\nIEC_TIMER\n' in text(f60, 'T1.db') and '\nIEC_COUNTER\n' in text(f60, 'C1.db')
   and ['mark', 'Main_Vars', 'Bool', '%M20.1', None] in [list(r)[:5] for r in load_workbook(io.BytesIO(f60['PLC_Tags.xlsx']))['PLC Tags'].iter_rows(values_only=True)],
   sorted(f60))
ok('梯形图：并联 → OR，常闭 → NOT，线圈 → 赋值；梯级标题写成注释', '// 程序段 1\n    "Motor" := ("Start" OR "Motor") AND NOT "Stop";' in m60, m60)
ok('梯形图：功能块盒子 → 调用 "T1".TON(…)（能流接 IN），后面的线圈接 Q', '"T1".TON(IN := "Motor", PT := T#100ms);\n    "Lamp" := "T1".Q;' in m60, m60)
ok('梯形图：沿触点（没写存储位）→ 临时变量 + 静态位 vfEdge', '#vfP1 := "Start" AND NOT "Main_Data".vfEdge1;\n    "Main_Data".vfEdge1 := "Start";\n'
   '    IF #vfP1 THEN\n        "Main_Data".n := "Main_Data".n + 1;\n    END_IF;' in m60, m60)
ok('梯形图：能流后面还要用、中间有写操作 → 先存临时变量（x1 改了不影响 x2）', '#vfP3 := "Motor";\n    "Main_Data".x1 := #vfP3;\n    "Main_Data".x2 := #vfP3 AND NOT "Main_Data".x1;' in m60,
   m60)
ok('梯形图：并联分支里有复位（能流先存起来）、比较盒子、传送', '#vfP4 := "Stop";\n    IF #vfP4 THEN\n        "mark" := FALSE;\n    END_IF;\n'
   '    IF #vfP4 OR "Level" > 20000 THEN\n        "Speed" := "Level" / 2;\n    END_IF;' in m60, m60)
ok('梯形图：IEC 写法的 SR（置位优先），取反线圈', 'IF "Main_Data".x2 THEN\n        "Main_Data".x1 := TRUE;\n    ELSIF "Stop" THEN\n        "Main_Data".x1 := FALSE;\n    END_IF;' in m60
   and '"Main_Data".x2 := NOT "Main_Data".x1;' in m60, m60)
ok('梯形图：计数器盒子后面接线圈 → 读 "C1".QU（西门子的 CTU 实例里输出 Q 存在 QU，写 .Q 编译不过）',
   '"mark" := TRUE;' in m60 and '"C1".QU' in m60 and not re.search(r'"C1"\s*\.\s*Q\b', m60), m60)
fs = sclio.export_files(SIE, IO)
rds = fs['README.txt'].decode('utf-8-sig')
rd0 = sclio.export_files({'lang': 'ST', 'vars': [], 'source': 'x := 1;'}, [])['README.txt'].decode('utf-8-sig')
ok('README：有循环中断 OB 时先在编程软件里手动建同名 OB（编号、循环时间），再从源生成（不先建会生成程序循环 OB123）；没有时不写这一步',
   'Cyc：OB31，循环时间 200 ms' in rds and rds.index('先建好再从源生成') < rds.index('右键 → 从源生成块') and '先建好再从源生成' not in rd0
   and '从源生成块' in rd0, rds[rds.find('3.'):rds.find('3.') + 400])
ms = text(fs, 'Main.scl')
ok('西门子写法：SR 复位优先、RS 置位优先，存储位写 %M2.0', 'IF "Stop" THEN\n        %M2.0 := FALSE;\n    ELSIF "Start" THEN\n        %M2.0 := TRUE;\n    END_IF;' in ms
   and 'IF "Start" THEN\n        %M2.1 := TRUE;\n    ELSIF "Stop" THEN\n        %M2.1 := FALSE;\n    END_IF;' in ms, ms)
ok('西门子写法：沿触点用 mem、NORM_X / SCALE_X 写命名参数、CONV → REAL_TO_INT、FUNC、RET', '#vfP1 := "Start" AND NOT %M10.0;\n    %M10.0 := "Start";' in ms
   and '#r := NORM_X(MIN := 0, VALUE := "Level", MAX := 27648);' in ms and '"Data".s := SCALE_X(MIN := 0, VALUE := #r, MAX := 1000);' in ms
   and '"Speed" := REAL_TO_INT("Data".s);' in ms and '"lim" := LIMIT(MN := 0, IN := "n", MX := 5);' in ms and 'IF NOT "Start" THEN\n        RETURN;\n    END_IF;' in ms, ms)
ok('OB31：头部注释写周期；非优化 DB 的属性是 FALSE', '// OB31 (cycle 200 ms)' in text(fs, 'Cyc.scl') and "S7_Optimized_Access := 'FALSE'" in text(fs, 'Data.db')
   and 'Cyc_Data' in text(fs, 'Cyc.scl'), text(fs, 'Cyc.scl'))
fd = sclio.export_files(PLD, IO)
md, tw = text(fd, 'Main.scl'), text(fd, 'Twice.scl')
ok('梯形图：CALL 盒子 → IF 能流 THEN 调用；FB 类型的 OB 变量 → 同名背景数据块；跳转 → GOTO 和标号；FC 返回值', 'IF "Start" THEN\n        "L1"(R := "Stop", Q => "Motor");' in md
   and 'IF NOT "Motor" THEN\n        GOTO SKIP;' in md and '    SKIP:\n    "seen" := "Motor";' in md and '"Speed" := "Twice"(x := "Level");' in md
   and '#Twice := #x * 2;' in tw and 'Sources/3_DB/L1.db' in fd, md)
ok('FC 里的沿触点（没写存储位）→ 全局数据块 VF_Edges', '"VF_Edges".Twice_vfEdge1' in tw and 'Sources/3_DB/VF_Edges.db' in fd, tw)

# ============================================================ 计数器实例的输出（西门子：CTU 的 Q 读成 .QU，CTD 的读成 .QD）
CNTFB = {'name': 'Cnt', 'kind': 'FB', 'number': 4, 'lang': 'SCL', 'vars': [
    {'name': 'c', 'type': 'CTU', 'section': 'VAR'}, {'name': 'd', 'type': 'CTD', 'section': 'VAR'}, {'name': 'ud', 'type': 'CTUD', 'section': 'VAR'},
    {'name': 'q', 'type': 'Bool', 'section': 'VAR_OUTPUT'}, {'name': 'qd', 'type': 'Bool', 'section': 'VAR_OUTPUT'}, {'name': 'qq', 'type': 'Bool', 'section': 'VAR_OUTPUT'}],
    'source': '#c(CU := "Start", R := "Stop", PV := 2, Q => #qq);\n#d(CD := "Start", LD := "Stop", PV := 2);\n'
              '#ud(CU := "Start", CD := FALSE, R := "Stop", LD := FALSE, PV := 3);\n#q := #c.Q AND NOT #ud.QD;\n#qd := #d.Q OR #ud.QU;\n"Lamp" := #qq;'}
CNTOB = ob1('"Cnt_DB"();\n"Motor" := "Cnt_DB".q;\n"Speed" := BOOL_TO_INT("Cnt_DB".qd);')
CNTDB = [{'name': 'Cnt_DB', 'number': 4, 'kind': 'instance', 'of': 'Cnt'}]


def ctr_warns(c):
    return [w for w in c.warnings if re.search(r'\.Q[UD]\b', str(w.get('msg') if isinstance(w, dict) else w))]


ci = compile_program(target(norm(proj([CNTOB, CNTFB], dbs=CNTDB))), IO)
cs = compile_program(target(norm(proj([CNTOB, CNTFB], dbs=CNTDB, dialect='siemens'))), IO)
bad_fb = dict(CNTFB, source='#c(CU := "Start", PV := 2);\n#q := #c.QU;')
cb = compile_program(target(norm(proj([CNTOB, bad_fb], dbs=CNTDB))), IO)
ok('本软件的写法（IEC）：计数器读 .Q 没有提示；.QU 也认（改过的导出文件导回 IEC 项目要能编译）', ci.ok and not ctr_warns(ci) and cb.ok, (ci.warnings, cb.errors))
ok('西门子写法：读 CTU / CTD 实例的 .Q 能运行，但各提示一次要写 .QU / .QD（调用里的 Q => 和 CTUD 的 QU / QD 不提示）',
   cs.ok and len(ctr_warns(cs)) == 2 and 'CTU' in str(ctr_warns(cs)) and 'CTD' in str(ctr_warns(cs)), cs.warnings)
fc = sclio.export_files(proj([CNTOB, CNTFB], dbs=CNTDB), IO)
mc = text(fc, 'Cnt.scl')
ok('导出：CTU 实例的 .Q → .QU，CTD 的 → .QD；调用里的 Q => 不动，CTUD 的 QU / QD 不动',
   '#q := #c.QU AND NOT #ud.QD;' in mc and '#qd := #d.QD OR #ud.QU;' in mc and 'Q => #qq' in mc and not re.search(r'#[cd]\.Q\b', mc), mc)
r = sclio.import_files(strip(fc), IO)
c2 = compile_program(target(r['project']), IO) if r['ok'] else None
same, why = same_behaviour(norm(proj([CNTOB, CNTFB], dbs=CNTDB)), r['project'], IO) if r['ok'] else (False, r['errors'][:3])
ok('导出的 SCL 按西门子写法导回来：.QU / .QD 能编译、没有提示，随机输入输出和原程序一样', r['ok'] and r['project']['dialect'] == 'siemens' and c2.ok
   and not ctr_warns(c2) and same, (r['errors'][:2], c2 and c2.warnings, why))

# ============================================================ 单独的定时器、计数器背景数据块（2026-12 在真软件里实测）
# 西门子：数据块类型是 IEC_TIMER / IEC_COUNTER，调用写 "TM".TON(…)、"C1".CTU(…)；写 "TM"(…) 报"无效的函数名"
SYSOB = ob1('TM(IN := Start, PT := T#100ms);\nLamp := TM.Q;\nTF(IN := Stop, PT := T#60ms);\nC1(CU := Start, R := NOT Stop, PV := 3);\n'
            '"Off_DB"(IN := Start, PT := T#40ms);\nMotor := C1.Q OR TF.Q OR "Off_DB".Q;',
            vars_=[{'name': 'TM', 'type': 'TON', 'section': 'VAR'}, {'name': 'TF', 'type': 'TOF', 'section': 'VAR'},
                   {'name': 'C1', 'type': 'CTU', 'section': 'VAR'}])
SYSPJ = proj([SYSOB], dbs=[{'name': 'Off_DB', 'number': 5, 'kind': 'instance', 'of': 'TOF'}])
fs = sclio.export_files(SYSPJ, IO)
ms = text(fs, '4_OB/Main.scl')
types = {n: text(fs, f'3_DB/{n}.db').splitlines()[4 if n != 'Off_DB' else 3].strip() for n in ('TM', 'TF', 'C1', 'Off_DB')}
ok('导出：单独的定时器、计数器背景数据块类型写 IEC_TIMER / IEC_COUNTER，调用写 "TM".TON(…)、"TF".TOF(…)、"C1".CTU(…)、"Off_DB".TOF(…)',
   types == {'TM': 'IEC_TIMER', 'TF': 'IEC_TIMER', 'C1': 'IEC_COUNTER', 'Off_DB': 'IEC_TIMER'}
   and all(x in ms for x in ('"TM".TON(IN', '"TF".TOF(IN', '"C1".CTU(CU', '"Off_DB".TOF(IN', '"C1".QU'))
   and not re.search(r'"(TM|TF|C1|Off_DB)"\s*\(', ms), (types, ms))
r = sclio.import_files(strip(fs), IO)
ofs = {d['name']: d.get('of') for d in r['project'].get('dbs') or []} if r['ok'] else {}
same, why = same_behaviour(norm(SYSPJ), r['project'], IO) if r['ok'] else (False, r['errors'][:3])
ok('导回来（按 SCL 解析）：IEC_TIMER 按调用认出 TON / TOF，IEC_COUNTER 认出 CTU；能编译，随机输入输出和原程序一样',
   r['ok'] and ofs.get('TM') == 'TON' and ofs.get('TF') == 'TOF' and ofs.get('C1') == 'CTU' and ofs.get('Off_DB') == 'TOF' and same,
   (r.get('errors'), ofs, why))
TIA_T9 = ('DATA_BLOCK "T9"\r\n{InstructionName := \'IEC_TIMER\';\r\n LibVersion := \'1.0\';\r\n S7_Optimized_Access := \'TRUE\' }\r\n'
          'AUTHOR : Simatic\r\nFAMILY : IEC\r\nNAME : IEC_TMR\r\nVERSION : 1.0\r\nNON_RETAIN\r\nIEC_TIMER\r\n\r\nBEGIN\r\n\r\nEND_DATA_BLOCK\r\n')
TIA_MAIN = ('ORGANIZATION_BLOCK "Main"\r\n{ S7_Optimized_Access := \'TRUE\' }\r\nVERSION : 0.1\r\n\r\nBEGIN\r\n'
            '\t"T9".TP(IN := "Start", PT := T#200MS);\r\n\t"Lamp" := "T9".Q;\r\n\t"Motor" := "T9".Q AND "C7".QD;\r\n'
            '\t"C7".CTD(CD := "Start", LD := NOT "Stop", PV := 2);\r\nEND_ORGANIZATION_BLOCK\r\n')
TIA_C7 = TIA_T9.replace('"T9"', '"C7"').replace('IEC_TIMER', 'IEC_COUNTER').replace('IEC_TMR', 'CNTR')
r = sclio.import_files({'tia/T9.db': TIA_T9.encode('utf-8-sig'), 'tia/C7.db': TIA_C7.encode('utf-8-sig'), 'tia/Main.scl': TIA_MAIN.encode('utf-8-sig')}, IO)
ofs = {d['name']: d.get('of') for d in r['project'].get('dbs') or []} if r['ok'] else {}
seq = []
if r['ok']:
    rt = PlcRuntime(target(r['project']), io=IO)
    rt.scan({'Start': False, 'Stop': True}, 0.02)
    for i in range(20):                                  # Start 一直按着：TP 脉冲 200 ms
        rt.scan({'Start': True, 'Stop': True}, 0.02)
        seq.append(rt.outputs['Lamp'])
ok('西门子编程软件导出的数据块（InstructionName、AUTHOR、NON_RETAIN、IEC_TIMER）和 "T9".TP(…) 调用：认成 TP，脉冲 200 ms；"C7".CTD(…) 认成 CTD',
   r['ok'] and ofs.get('T9') == 'TP' and ofs.get('C7') == 'CTD' and seq[:9] == [True] * 9 and seq[-5:] == [False] * 5, (r.get('errors'), ofs, seq))
twice = TIA_MAIN.replace('"C7".CTD(CD', '"T9".TON(IN := "Stop", PT := T#1S);\r\n\t"C7".CTD(CD')
r = sclio.import_files({'tia/T9.db': TIA_T9.encode('utf-8-sig'), 'tia/C7.db': TIA_C7.encode('utf-8-sig'), 'tia/Main.scl': twice.encode('utf-8-sig')}, IO)
ok('同一个 IEC_TIMER 数据块被当成 TP 和 TON 调用：提示一次，按其中一种导入', any('T9' in w.get('msg', '') for w in r['warnings']), r['warnings'])

# ============================================================ 标准访问 DB 的保持性（没写 NON_RETAIN 的标准 DB 是保持型）
SDB = ('DATA_BLOCK "{n}"\r\n{{ S7_Optimized_Access := \'FALSE\' }}\r\nVERSION : 0.1\r\n{kw}   VAR \r\n      x : Int;\r\n   END_VAR\r\n\r\n'
       'BEGIN\r\n\r\nEND_DATA_BLOCK\r\n')
SMAIN = ('ORGANIZATION_BLOCK "Main"\r\n{ S7_Optimized_Access := \'TRUE\' }\r\nVERSION : 0.1\r\n\r\nBEGIN\r\n'
         '\t"Motor" := "Keep".x > 0 OR "Drop".x > 0;\r\nEND_ORGANIZATION_BLOCK\r\n')
r = sclio.import_files({'tia/Keep.db': SDB.format(n='Keep', kw='').encode('utf-8-sig'),
                        'tia/Drop.db': SDB.format(n='Drop', kw='NON_RETAIN\r\n').encode('utf-8-sig'), 'tia/Main.scl': SMAIN.encode('utf-8-sig')}, IO)
rets = {d['name']: bool(d.get('retain')) for d in r['project'].get('dbs') or []} if r['ok'] else {}
ok('导入：标准访问的 DB 没写 NON_RETAIN → 保持型，写了 NON_RETAIN → 非保持（和西门子编程软件一样）',
   r['ok'] and rets == {'Keep': True, 'Drop': False}, (r.get('errors'), rets))
kept = None
if r['ok']:
    rt = PlcRuntime(target(r['project']), io=IO)
    rt.scan({'Start': False, 'Stop': True}, 0.02)
    e1, e2 = rt.write('Keep.x', 5), rt.write('Drop.x', 6)
    rt.stop()
    rt.run()
    rt.scan({'Start': False, 'Stop': True}, 0.02)
    kept = (e1, e2, rt.value('Keep.x'), rt.value('Drop.x'))
ok('导入后 STOP → RUN：Keep.x 保留，Drop.x 回到 0', kept == ('', '', 5, 0), kept)
PJR = proj([ob1('"Motor" := "Keep".x > 0 OR "Drop".x > 0 OR "Opt".x > 0;')], dialect='siemens', device=DEV,
           dbs=[{'name': 'Keep', 'number': 1, 'kind': 'global', 'optimized': False, 'retain': True, 'vars': [{'name': 'x', 'type': 'Int'}]},
                {'name': 'Drop', 'number': 2, 'kind': 'global', 'optimized': False, 'vars': [{'name': 'x', 'type': 'Int'}]},
                {'name': 'Opt', 'number': 3, 'kind': 'global', 'vars': [{'name': 'x', 'type': 'Int'}]}])
fs = sclio.export_files(PJR, IO)
ok('导出：非保持的标准访问 DB 写 NON_RETAIN；保持型的、优化的不写',
   'NON_RETAIN' in text(fs, 'Drop.db') and 'NON_RETAIN' not in text(fs, 'Keep.db') and 'NON_RETAIN' not in text(fs, 'Opt.db'),
   [text(fs, n)[:120] for n in ('Drop.db', 'Keep.db')])
r = sclio.import_files(strip(fs), IO)
rets = {d['name']: bool(d.get('retain')) for d in r['project'].get('dbs') or []} if r['ok'] else {}
ok('导出再导入（不用清单，按源文件解析）：保持性不变', r['ok'] and rets == {'Keep': True, 'Drop': False, 'Opt': False}, (r.get('errors'), rets))

# END_IF 等后面补分号（西门子编程软件重新打开项目再编译时，没有分号的报“缺少分号”；它自己导出的都带分号）
SEMI = ('IF "Start" THEN\n    #x := 1;\nEND_IF\n'
        'CASE #x OF\n    1: #y := 2;\nEND_CASE // 注释留着\n'
        'FOR #i := 1 TO 3 DO #y := #y + 1; END_FOR\n'
        'WHILE FALSE DO ; END_WHILE;\n'
        'REPEAT #y := #y; UNTIL TRUE END_REPEAT (* END_IF 在注释里 *)\n'
        'IF #x > 5 THEN #y := 0; END_IF;\n'
        '"Motor" := #y > 3;')
PJS = proj([ob1(SEMI, vars_=[{'name': n, 'type': 'Int', 'section': 'VAR_TEMP'} for n in ('x', 'y', 'i')])], dialect='siemens', device=DEV)
fs = sclio.export_files(PJS, IO)
ms = text(fs, '4_OB/Main.scl')
ok('导出：END_IF / END_CASE / END_FOR / END_WHILE / END_REPEAT 后面都有分号，已有的不重复，注释原样',
   ms.count('END_IF;') == 2 and 'END_CASE; // 注释留着' in ms and 'END_FOR;' in ms and 'END_WHILE;' in ms and 'END_REPEAT; (* END_IF 在注释里 *)' in ms
   and not re.search(r'END_(IF|CASE|FOR|WHILE|REPEAT)\s*;\s*;', ms)
   and not re.search(r'END_(IF|CASE|FOR|WHILE|REPEAT)\b(?! *;)', re.sub(r'\(\*.*?\*\)|//[^\n]*', '', ms)), ms)
r = sclio.import_files(strip(fs), IO)
same, why = same_behaviour(PJS, r['project'], IO) if r['ok'] else (False, r.get('errors'))
ok('补了分号的源文件导回来（按 SCL 解析）：能编译，输出一样', same, why)
r = sclio.import_files(fs, IO)
ok('补了分号的导出包带清单导回来：原样还原', r['ok'] and r['exact'] and r['project_hash'] == P.project_hash(norm(PJS)), (r.get('errors'), r.get('files')))

# ============================================================ 原样往返（有清单）：project_hash 相同
for nm, pj in CASES:
    files = sclio.export_files(pj, IO)
    r = sclio.import_files(files, IO)
    o = norm(pj)
    ok(f'原样往返：{nm}', r['ok'] and r['exact'] and r['project_hash'] == P.project_hash(o) and r['project'] == o and r['mode'] == 'replace',
       (r['errors'][:2], r['files'], r['project_hash'], P.project_hash(o)))
r = sclio.import_zip(sclio.export_zip(PLD, IO), IO)
ok('zip 往返：梯形图还是梯形图', r['exact'] and P.project_hash(r['project']) == P.project_hash(norm(PLD))
   and [b['lang'] for b in r['project']['blocks']] == ['LAD', 'LAD', 'LAD'], [b['lang'] for b in r['project']['blocks']])

# ============================================================ 不带清单：按 SCL 解析，行为一样
for nm, pj in CASES:
    files = sclio.export_files(pj, IO)
    r = sclio.import_files(strip(files), IO)
    same, why = same_behaviour(norm(pj), r['project'], IO) if r['ok'] else (False, r['errors'][:3])
    ok(f'按 SCL 解析（梯形图翻译成的 SCL）能编译、随机输入 300 个周期输出一样：{nm}', r['ok'] and not r['exact'] and same, why)

# ============================================================ 所有参考程序
from ref_programs import shipped  # noqa: E402  所有参考程序（和 tia_roundtrip_check 共用）


progs = shipped()
bad_exact, bad_parse, n_run = [], [], 0
for where, prog, pio in progs:
    files = sclio.export_files(prog, pio)
    r = sclio.import_files(files, pio)
    o = norm(prog)
    if not (r['exact'] and r['project_hash'] == P.project_hash(o) and r['project'] == o):
        bad_exact.append((where, r['files'], r['errors'][:1]))
    if compile_program(target(o), pio).ok:
        n_run += 1
        r2 = sclio.import_files(strip(files), pio)
        same, why = same_behaviour(o, r2['project'], pio, scans=200) if r2['ok'] else (False, r2['errors'][:2])
        if not same:
            bad_parse.append((where, why))
ok(f'所有参考程序（{len(progs)} 个）导出 → 导入原样还原，project_hash 相同', len(progs) > 40 and not bad_exact, bad_exact[:3])
ok(f'能编译的参考程序（{n_run} 个）去掉清单按 SCL 解析：能编译、随机输入输出一样', n_run > 30 and not bad_parse, bad_parse[:3])
if VERBOSE:
    for x in bad_parse:
        print('  ', x)

# ============================================================ 改过一个文件
files = sclio.export_files(PJ, IO)
ed = dict(files)
ed['Sources/2_FB_FC/02_Scale.scl'] = files['Sources/2_FB_FC/02_Scale.scl'].decode('utf-8').replace('* #hi;', '* #hi * 2.0;').encode('utf-8')
r = sclio.import_files(ed, IO)
how = {x['file']: x['how'] for x in r['files']}
sc = next(b for b in r['project']['blocks'] if b['name'] == 'Scale')
ok('改了 Scale.scl：只有它按 SCL 解析（编号、返回类型、变量表都对），别的原样还原', r['ok'] and how['Sources/2_FB_FC/02_Scale.scl'] == 'parsed'
   and how['Sources/2_FB_FC/01_Motor.scl'] == 'exact' and sc['number'] == 1 and sc['ret'] == 'REAL' and sc['source'].endswith('#sat := #x >= 27648;')
   and {(v['name'], v['section']) for v in sc['vars']} == {('x', 'VAR_INPUT'), ('hi', 'VAR_INPUT'), ('sat', 'VAR_OUTPUT'), ('calls', 'VAR_TEMP')}, (how, sc))
rt = PlcRuntime(r['project'], io=IO)
rt.scan({'Level': 13824}, 0.02)
ok('改过的 FC 生效（50 → 100）', abs(rt.value('"Data".level') - 100.0) < 1e-6, rt.value('"Data".level'))
f60 = sclio.export_files(LD60, IO)
ed = dict(f60)
ed['Sources/4_OB/Main.scl'] = f60['Sources/4_OB/Main.scl'].decode('utf-8').replace('"Level" / 2', '"Level" / 4').encode('utf-8')
r = sclio.import_files(ed, IO)
how = {x['file']: x['how'] for x in r['files']}
ok('改了 OB1：OB1 和它的 Main_Data、T1、C1 一起按 SCL 解析（OB 变成 SCL，静态变量在数据块里）', r['ok'] and how['Sources/4_OB/Main.scl'] == 'parsed'
   and how['Sources/3_DB/Main_Data.db'] == 'parsed' and how['Sources/3_DB/T1.db'] == 'parsed' and P.ob1(r['project'])['lang'] == 'SCL'
   and {d['name'] for d in r['project']['dbs']} == {'Main_Data', 'T1', 'C1'} and not P.is_legacy(r['project']), (how, r['errors'][:2]))
rt = PlcRuntime(r['project'], io=IO)
rt.scan({'Level': 24000}, 0.02)
ok('改过的 OB1 生效', rt.outputs['Speed'] == 6000, rt.outputs)
ed = dict(f60)
ed['Sources/3_DB/Main_Data.db'] = f60['Sources/3_DB/Main_Data.db'].decode('utf-8').replace('n : Int;', 'n : Int := 40;').encode('utf-8')
r = sclio.import_files(ed, IO)
how = {x['file']: x['how'] for x in r['files']}
ok('只改了 Main_Data.db：OB1 也一起按 SCL 解析（初值生效）', r['ok'] and how['Sources/4_OB/Main.scl'] == 'parsed'
   and next(v for d in r['project']['dbs'] if d['name'] == 'Main_Data' for v in d['vars'] if v['name'] == 'n').get('init') == '40', how)
ed = dict(files)
wb = load_workbook(io.BytesIO(files['PLC_Tags.xlsx']))
wb['PLC Tags'].append(['extra', 'Mine', 'Real', '%MD40', 'new'])
buf = io.BytesIO()
wb.save(buf)
ed['PLC_Tags.xlsx'] = buf.getvalue()
r = sclio.import_files(ed, IO)
ok('变量表 xlsx 加了一行：变量表按 xlsx 读（I/O 表的行跳过），块还是原样', r['ok'] and r['exact']
   and [t['name'] for t in r['project']['tags']] == ['tempSeen', 'flag', 'extra'] and r['project']['tags'][2] == {'name': 'extra', 'type': 'Real', 'table': 'Mine',
                                                                                                       'addr': '%MD40', 'comment': 'new'}, r['project']['tags'])
ed = {p: d for p, d in files.items() if not p.endswith('Scale.scl')}
r = sclio.import_files(ed, IO)
ok('导出包里少了一个块：提示，项目里没有这个块（编译报错）', any('Scale.scl' in w.get('file', '') for w in r['warnings']) and not r['ok']
   and 'Scale' not in [b['name'] for b in r['project']['blocks']], r['warnings'][:2])

# ============================================================ 手写的 SCL 源文件（子集）
SRC = '''TYPE "Pt"
VERSION : 0.1
   STRUCT
      x : Real := 1.5;   // 横坐标
      ok : Bool;
   END_STRUCT;
END_TYPE

FUNCTION_BLOCK "Blink"
TITLE = 'Blinker'
{ S7_Optimized_Access := 'TRUE' }
VERSION : 0.1
// 闪烁
   VAR_INPUT
      en : Bool;
   END_VAR
   VAR_OUTPUT
      q : Bool;
   END_VAR
   VAR
      t {InstructionName := 'TON_TIME'; LibVersion := '1.0'} : TON_TIME;
      p : "Pt";
   END_VAR
BEGIN
	#t(IN := #en AND NOT #t.Q, PT := T#40ms);
	IF #t.Q THEN
	    #q := NOT #q;
	END_IF;
	#p.ok := #q;
END_FUNCTION_BLOCK

FUNCTION "Add3" : Int
   VAR_INPUT a : Int; END_VAR
BEGIN
   #Add3 := #a + 3;
END_FUNCTION

DATA_BLOCK "Blink_DB"
"Blink"
BEGIN
END_DATA_BLOCK

DATA_BLOCK "Vals"
{ S7_Optimized_Access := 'FALSE' }
   STRUCT
      v : Int;
      w : Int;
   END_STRUCT;
BEGIN
   w := 7;
END_DATA_BLOCK

ORGANIZATION_BLOCK "Main"
// OB1
BEGIN
   "Blink_DB"(en := "Start", q => "Lamp");
   "Vals".v := "Add3"(a := "Vals".w);
   "Speed" := "Vals".v;
END_ORGANIZATION_BLOCK

ORGANIZATION_BLOCK "Startup"
BEGIN
   "Vals".w := 10;
END_ORGANIZATION_BLOCK
'''
r = sclio.import_files({'all.scl': SRC}, IO)
pj = r['project']
kinds = {b['name']: (b['kind'], b['number'], b['lang']) for b in pj['blocks']}
ok('手写的 SCL 源文件：一个文件里 TYPE / FB / FC / DB / OB 都认，编号自动分（Main → OB1，Startup → OB100）', r['ok'] and r['mode'] == 'new'
   and kinds == {'Blink': ('FB', 1, 'SCL'), 'Add3': ('FC', 1, 'SCL'), 'Main': ('OB', 1, 'SCL'), 'Startup': ('OB', 100, 'SCL')}
   and pj['dialect'] == 'siemens' and {d['name']: d['kind'] for d in pj['dbs']} == {'Blink_DB': 'instance', 'Vals': 'global'}, (kinds, r['errors'][:3]))
bl = next(b for b in pj['blocks'] if b['name'] == 'Blink')
ok('手写源文件：TITLE、块注释、变量表（TON_TIME → TON、UDT 加引号）、BEGIN 后面的原文；UDT 成员初值和注释；DB 初值、非优化',
   bl['title'] == 'Blinker' and bl['comment'] == '闪烁' and {v['name']: v['type'] for v in bl['vars']} == {'en': 'BOOL', 'q': 'BOOL', 't': 'TON', 'p': '"Pt"'}
   and bl['source'].startswith('#t(IN := #en AND NOT #t.Q, PT := T#40ms);') and pj['udts'][0]['members'][0] == {'name': 'x', 'type': 'REAL', 'init': '1.5', 'comment': '横坐标'}
   and next(d for d in pj['dbs'] if d['name'] == 'Vals')['optimized'] is False
   and next(d for d in pj['dbs'] if d['name'] == 'Vals')['vars'][1].get('init') == '7', (bl, pj['udts']))
rt = PlcRuntime(pj, io=IO)
seq = []
for i in range(8):
    rt.scan({'Start': True}, 0.02)
    seq.append(rt.outputs['Lamp'])
ok('手写源文件：能运行（OB100 先执行，闪烁）', rt.outputs['Speed'] == 13 and True in seq and False in seq, (rt.outputs, seq))
r = sclio.import_files({'bad.scl': 'FUNCTION_BLOCK "X"\nBEGIN\n  #a := ;\nEND_FUNCTION_BLOCK\n', 'ok.scl': SRC}, IO)
ok('有语法错误的文件：报文件名和行号，别的文件照样导入', not r['ok'] and r['errors'][0]['file'] == 'bad.scl' and r['errors'][0]['line'] == 3
   and {x['file']: x['how'] for x in r['files']} == {'bad.scl': 'error', 'ok.scl': 'parsed'}, r['errors'][:2])
r = sclio.import_files({'nothing.scl': '// 只有注释\n'}, IO)
ok('文件里没有单元：报错', not r['ok'] and r['errors'] and r['errors'][0]['file'] == 'nothing.scl', r['errors'])
base = norm(PJ)
r = sclio.import_files({'add.scl': 'FUNCTION "Scale" : Real\nVAR_INPUT x : Int; hi : Real; END_VAR\nVAR_OUTPUT sat : Bool; END_VAR\n'
                                   'BEGIN\n#Scale := 1.0;\n#sat := FALSE;\nEND_FUNCTION\n'}, IO, base=base)
ok('没有清单的源文件并进已有项目：同名的块替换（编号沿用），别的不动', r['ok'] and r['mode'] == 'merge' and len(r['project']['blocks']) == 3
   and next(b for b in r['project']['blocks'] if b['name'] == 'Scale')['number'] == 1
   and next(b for b in r['project']['blocks'] if b['name'] == 'Motor') == next(b for b in base['blocks'] if b['name'] == 'Motor'), r['errors'][:2])
try:
    sclio.read_zip(b'not a zip')
    bad = None
except ValueError as e:
    bad = str(e)
ok('不是 zip：ValueError（接口给 400）', bad, bad)
pj2 = copy.deepcopy(PJ)
pj2['blocks'][1]['source'] = '#Run := ;'
fx = sclio.export_files(pj2, IO)
ok('程序有语法错误也能导出（原文照抄，README 里有提示），清单还原得回来', 'Motor' in fx['README.txt'].decode('utf-8') and '#Run := ;' in text(fx, 'Motor.scl')
   and sclio.import_files(fx, IO)['project_hash'] == P.project_hash(norm(pj2)))

# ============================================================ 结果
n_ok = sum(1 for _, x in res if x)
print(f'{n_ok}/{len(res)} 通过')
for name, x in res:
    if not x:
        print('FAIL', name)
sys.exit(0 if n_ok == len(res) else 1)
