"""7.0 多块 PLC 项目（离线，不需要服务）：python tests/project_check.py [-v]

覆盖：项目格式与 6.0 程序互转、哈希；字节映像（I / Q / M / 非优化 DB，大端、Real 单精度、MW10 = MB10 + MB11）；
OB1 / OB100 / OB30；FB（背景 DB、多重背景、FB 数组 + 变量下标）、FC（返回值、临时变量每次清零、输出参数）、
全局 DB（优化 / 非优化，绝对地址访问优化 DB 报错）、UDT、多维数组、REGION、GOTO；
递归 / 嵌套深度 / FB 套自己报错；断点按 (块, 行)、暂停时的调用栈、在线监视某个块某个实例、暂停时 pickle；
梯形图 CALL 盒子（EN / ENO）、FB 里的梯形图（按实例记状态）、跳转；在线下载保留 FB 实例里的值；explain 跨块。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import i18n_pin  # noqa: E402,F401
import copy
import os
import pickle
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding='utf-8')
from vfactory.plc import PlcRuntime, compile_program, program_hash  # noqa: E402
from vfactory.plc import project as P  # noqa: E402
from vfactory.plc import explain  # noqa: E402

VERBOSE = '-v' in sys.argv
res = []


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    if VERBOSE or not cond:
        print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:400])


IO = [{'name': 'Start', 'dir': 'in', 'addr': '%I0.0'}, {'name': 'Stop', 'dir': 'in', 'addr': '%I0.1'},
      {'name': 'Level', 'dir': 'in', 'type': 'INT', 'addr': '%IW64'},
      {'name': 'Motor', 'dir': 'out', 'addr': '%Q0.0'}, {'name': 'Lamp', 'dir': 'out', 'addr': '%Q0.1'},
      {'name': 'Speed', 'dir': 'out', 'type': 'INT', 'addr': '%QW64'}]


def proj(blocks, dbs=None, udts=None, tags=None, dialect='iec', device=None):
    return {'format': 'vf-plc-project', 'version': 1, 'dialect': dialect, 'device': device, 'tags': tags or [], 'udts': udts or [],
            'blocks': blocks, 'dbs': dbs or [], 'watch': [], 'force': []}


def ob1(src, lang='SCL', vars_=None):
    return {'name': 'Main', 'kind': 'OB', 'number': 1, 'lang': lang, 'vars': vars_ or [], 'source': src}


def errs_of(p, io=IO):
    c = compile_program(p, io)
    return c.errors


def run(p, steps=1, inputs=None, io=IO, dt=0.02):
    r = PlcRuntime(p, io=io)
    if not r.last_compile['ok']:
        raise AssertionError(f'编译失败：{r.last_compile["errors"]}')
    for i in range(steps):
        r.scan(inputs(i) if callable(inputs) else (inputs or {}), dt)
    return r


# ============================================================ 项目格式 / 6.0 互转 / 哈希
prog60 = {'id': 'main', 'name': '主程序', 'lang': 'ST', 'vars': [{'name': 'n', 'type': 'INT'}], 'source': 'n := n + 1;\nMotor := Start;'}
pj = P.from_program(prog60)
ok('6.0 程序 → 只有 OB1 的项目', P.is_project(pj) and P.ob1(pj)['lang'] == 'SCL' and P.is_legacy(pj))
ok('项目 → 6.0 程序（往返不丢东西）', P.to_program(pj) == prog60, P.to_program(pj))
ok('只有 OB1 的项目哈希 = 6.0 程序哈希', P.project_hash(pj) == program_hash(prog60))
c60, cpj = compile_program(prog60, IO), compile_program(pj, IO)
ok('6.0 程序和等价项目编译出同样的哈希', c60.hash == cpj.hash == program_hash(prog60), (c60.hash, cpj.hash))
ok('6.0 编译结果不带块信息、项目带', 'blocks' not in c60.result() and 'Main' in cpj.result()['blocks'])
rec = {'program': prog60, 'downloaded': prog60}
P.migrate_record(rec)
ok('6.0 的单元记录迁移：加 project / downloaded_project，保留 6.0 的键', rec['format'] == 2 and P.is_project(rec['project'])
   and rec['program'] == prog60 and P.project_hash(rec['downloaded_project']) == program_hash(prog60))
two = copy.deepcopy(pj)
two['blocks'].append({'name': 'Helper', 'kind': 'FC', 'number': 1, 'lang': 'SCL', 'vars': [], 'source': ''})
ok('多块项目的哈希和 6.0 哈希不同、改 FC 会变', P.project_hash(two) != P.project_hash(pj))
rows, same_hw = P.compare(two, pj)
ok('在线 / 离线逐块比较', {r['name']: r['status'] for r in rows} == {'Main': 'same', 'Helper': 'offline_only'}, rows)

# ============================================================ 字节映像
p = run(proj([ob1('%MW10 := 16#1234;\n"r" := 1.1;\n#t := %MB10;\n%Q0.1 := %M10.4;', vars_=[{'name': 't', 'type': 'INT', 'section': 'VAR_TEMP'}])],
             tags=[{'name': 'r', 'type': 'REAL', 'addr': '%MD20'}]))
m = p.mem
ok('MW10 = MB10（高字节）+ MB11（低字节），大端', m.M[10] == 0x12 and m.M[11] == 0x34, (m.M[10], m.M[11]))
ok('MX10.4 是 MB10 的第 4 位', p.value('%MX10.4') is True and p.outputs['Lamp'] is True)
ok('Real 放在 MD20 是单精度', abs(p.value('r') - 1.1) > 1e-9 and abs(p.value('r') - struct.unpack('>f', struct.pack('>f', 1.1))[0]) < 1e-12, p.value('r'))
ok('MD20 的字节就是 IEEE 单精度', bytes(m.M[20:24]) == struct.pack('>f', 1.1))
p.write('%MB11', 0xFF)
ok('写 MB11 改变 MW10 的低字节', p.value('%MW10') == 0x12FF, p.value('%MW10'))
p.write('MW10', -2)
ok('S7 写法 MW10 也认，INT 负数按补码', p.value('%MW10') == -2 and m.M[10] == 0xFF and m.M[11] == 0xFE)
ok('IEC 地址 %IW64 和 I/O 表', compile_program(proj([ob1('Speed := Level * 2;')]), IO).ok)
q = run(proj([ob1('Speed := Level * 2;')]), inputs={'Level': 300})
ok('输入字 IW64 读进来、输出字 QW64 写出去', q.outputs['Speed'] == 600 and q.mem.I[64] == 1 and q.mem.I[65] == 44, q.outputs)
ok('超出 M 区范围报错', any('超出范围' in e['msg'] for e in errs_of(proj([ob1('%MW8191 := 1;')]))))

# ============================================================ OB1 / OB100 / OB30
p = run(proj([ob1('"n1" := "n1" + 1;'),
              {'name': 'Startup', 'kind': 'OB', 'number': 100, 'lang': 'SCL', 'source': '"boot" := "boot" + 1;\n"n1" := 100;'},
              {'name': 'Cyc', 'kind': 'OB', 'number': 30, 'cycle_ms': 100, 'lang': 'SCL', 'vars': [{'name': 'k', 'type': 'INT'}],
               'source': '#k := #k + 1;\n"n30" := #k;'}],
             tags=[{'name': 'n1', 'type': 'DINT'}, {'name': 'boot', 'type': 'INT'}, {'name': 'n30', 'type': 'INT'}]), steps=50)
ok('OB100 只在启动时执行一次、先于 OB1', p.value('boot') == 1 and p.value('n1') == 150, (p.value('boot'), p.value('n1')))
ok('OB30（100 ms）按仿真时钟执行：50 个 20 ms 扫描 = 10 次', p.value('n30') == 10, p.value('n30'))
p.stop()
p.run()
p.scan({})
ok('STOP → RUN 再执行一次 OB100', p.value('boot') == 2)
ok('诊断缓冲区记了模式切换', any(e['kind'] == 'mode' for e in p.diag_events()), p.diag_events())

# ============================================================ FB / FC / DB / UDT
MOTOR = {'name': 'Motor', 'kind': 'FB', 'number': 1, 'lang': 'SCL', 'vars': [
    {'name': 'Start', 'type': 'Bool', 'section': 'VAR_INPUT'}, {'name': 'Stop', 'type': 'Bool', 'section': 'VAR_INPUT'},
    {'name': 'Run', 'type': 'Bool', 'section': 'VAR_OUTPUT'}, {'name': 'Starts', 'type': 'Int', 'section': 'VAR'},
    {'name': 'T1', 'type': 'TON', 'section': 'VAR'}, {'name': 'Late', 'type': 'Bool', 'section': 'VAR_OUTPUT'},
    {'name': 'edge', 'type': 'R_TRIG', 'section': 'VAR'}],
    'source': '#edge(CLK := #Start);\nIF #edge.Q AND NOT #Stop THEN\n  #Run := TRUE;\n  #Starts := #Starts + 1;\nEND_IF;\n'
              'IF #Stop THEN\n  #Run := FALSE;\nEND_IF;\n#T1(IN := #Run, PT := T#100ms);\n#Late := #T1.Q;'}
SCALE = {'name': 'Scale', 'kind': 'FC', 'number': 1, 'lang': 'SCL', 'ret': 'Real', 'vars': [
    {'name': 'x', 'type': 'Int', 'section': 'VAR_INPUT'}, {'name': 'hi', 'type': 'Real', 'section': 'VAR_INPUT'},
    {'name': 'calls', 'type': 'Int', 'section': 'VAR_TEMP'}, {'name': 'sat', 'type': 'Bool', 'section': 'VAR_OUTPUT'}],
    'source': '#calls := #calls + 1;\n"tempSeen" := #calls;\n#Scale := INT_TO_REAL(#x) / 27648.0 * #hi;\n#sat := #x >= 27648;'}
MAIN = ob1('"Motor1_DB"(Start := Start, Stop := Stop, Run => Motor);\n"Data".level := "Scale"(x := Level, hi := 100.0, sat => "Data".full);\n'
           '"Data".count := "Data".count + 1;\nLamp := "Motor1_DB".Late;')
PJ = proj([MAIN, MOTOR, SCALE], dbs=[{'name': 'Motor1_DB', 'number': 1, 'kind': 'instance', 'of': 'Motor'},
                                     {'name': 'Data', 'number': 2, 'kind': 'global', 'vars': [
                                         {'name': 'count', 'type': 'Int', 'init': 5}, {'name': 'level', 'type': 'Real'},
                                         {'name': 'full', 'type': 'Bool'}]}],
          tags=[{'name': 'tempSeen', 'type': 'Int'}])
c = compile_program(PJ, IO)
ok('多块项目编译通过', c.ok, c.errors)
p = run(PJ, steps=3, inputs=lambda i: {'Start': i == 1, 'Level': 13824})
ok('FB：上升沿启动，输出参数接到 Motor', p.outputs['Motor'] is True and p.value('Motor1_DB.Starts') == 1, (p.outputs, p.value('Motor1_DB.Starts')))
ok('FC 返回值：13824 / 27648 * 100 = 50', abs(p.value('"Data".level') - 50.0) < 1e-6, p.value('"Data".level'))
ok('FC 的临时变量每次调用都从 0 开始', p.value('tempSeen') == 1)
ok('全局 DB 的起始值和累加', p.value('"Data".count') == 8)
ok('FC 输出参数', p.value('"Data".full') is False)
for _ in range(10):
    p.scan({'Level': 27648})
ok('FB 里的定时器（多重背景）按实例计时', p.outputs['Lamp'] is True and p.value('Motor1_DB.T1.ET') == 100, p.value('Motor1_DB.T1.ET'))
ok('FC 输出参数（饱和）', p.value('"Data".full') is True)
on = p.online(ld=False)
ok('在线监视：背景 DB 是嵌套字典', on['vars']['Motor1_DB']['Run'] is True and on['vars']['Motor1_DB']['T1']['Q'] is True, on['vars'].get('Motor1_DB'))
ok('在线监视：全局 DB', on['vars']['Data']['count'] == 18, on['vars'].get('Data'))
p.scan({'Stop': True})
ok('FB 停止', p.outputs['Motor'] is False)
ok('程序里的 Data.count 写法也认（不带引号）', p.value('Data.count') == p.value('"Data".count'))

# 多重背景、FB 数组 + 变量下标、多维数组、UDT、REGION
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
          udts=[{'name': 'Motor_t', 'members': [{'name': 'Run', 'type': 'Bool'}, {'name': 'Count', 'type': 'DInt', 'init': 100}]}])
c = compile_program(PL, IO)
ok('多重背景 / FB 数组 / 多维数组 / UDT 编译通过', c.ok, c.errors)
p = run(PL, steps=2, inputs=lambda i: {'Start': i == 1})
ok('FB 数组按变量下标调用（2 号不启动）', p.outputs['Speed'] == 2 and p.value('Line_DB.Motors[2].Run') is False and p.value('Line_DB.Motors[3].Run') is True,
   (p.outputs, p.value('Line_DB.Motors[2].Run')))
ok('多维数组 grid[1, 2]', p.value('Line_DB.grid[1][2]') == 20, p.value('Line_DB.grid'))
ok('UDT 成员初值和赋值', p.value('Line_DB.st.Count') == 102 and p.value('Line_DB.st.Run') is True, p.value('Line_DB.st'))
ok('实例路径（在线监视选调用环境）', c.instance_paths().get('Motor') == ['Line_DB.M1', 'Line_DB.Motors[1]', 'Line_DB.Motors[2]', 'Line_DB.Motors[3]'],
   c.instance_paths())
v = p.online(ld=False, block='Motor', instance='Line_DB.Motors[3]')
ok('在线监视某个 FB 实例的接口', v['locals']['Run'] is True and v['locals']['Starts'] == 1 and v['instance'] == 'Line_DB.Motors[3]', v.get('locals'))
ok('在线监视：实例列表', len(v['instances']) == 4)

# 非优化 DB：绝对地址；优化 DB 绝对地址报错
NOPT = proj([ob1('"Raw".w := 16#0102;\n"Raw".b2 := TRUE;\n%DB4.DBW4 := 7;\n"Raw".arr[#i] := 5;', vars_=[{'name': 'i', 'type': 'Int', 'section': 'VAR_TEMP', 'init': 1}])],
            dbs=[{'name': 'Raw', 'number': 4, 'kind': 'global', 'optimized': False, 'vars': [
                {'name': 'b1', 'type': 'Bool'}, {'name': 'b2', 'type': 'Bool'}, {'name': 'w', 'type': 'Word'}, {'name': 'k', 'type': 'Int'},
                {'name': 'arr', 'type': 'Array[0..3] of Byte'}]}])
p = run(NOPT)
buf = p.mem.A[(0x84, 4)]
ok('非优化 DB 的布局：Bool 紧排在 0.0、0.1，Word 在 2，Int 在 4，Byte 数组从 6 起', buf[0] == 2 and buf[2:4] == b'\x01\x02' and p.value('"Raw".k') == 7
   and buf[7] == 5, bytes(buf[:10]))
ok('绝对地址 %DB4.DBW2 = "Raw".w', p.value('%DB4.DBW2') == 0x0102)
ok('绝对访问优化 DB 是编译错误', any('优化' in e['msg'] for e in errs_of(proj([ob1('%DB2.DBW0 := 1;')], dbs=[{'name': 'Data', 'number': 2, 'kind': 'global',
                                                                                                         'vars': [{'name': 'a', 'type': 'Int'}]}]))))
ok('不存在的 DB 报错', any('DB9' in e['msg'] for e in errs_of(proj([ob1('%DB9.DBX0.0 := TRUE;')]))))

# ============================================================ 编译错误：递归、深度、FB 套自己、FC 里放 FB
REC = proj([ob1('"A"();'), {'name': 'A', 'kind': 'FC', 'number': 1, 'lang': 'SCL', 'source': '"B"();'},
            {'name': 'B', 'kind': 'FC', 'number': 2, 'lang': 'SCL', 'source': '"A"();'}])
ok('递归调用是编译错误', any('递归' in e['msg'] for e in errs_of(REC)), errs_of(REC))
deep = [ob1('"F0"();')] + [{'name': f'F{i}', 'kind': 'FC', 'number': i + 1, 'lang': 'SCL', 'source': f'"F{i + 1}"();' if i < 17 else ''} for i in range(18)]
ok('嵌套超过 16 层是编译错误', any('16' in e['msg'] for e in errs_of(proj(deep))), errs_of(proj(deep))[:2])
SELF = proj([ob1(''), {'name': 'X', 'kind': 'FB', 'number': 1, 'lang': 'SCL', 'vars': [{'name': 'me', 'type': 'X', 'section': 'VAR'}], 'source': ''}])
ok('FB 的静态变量是自己的实例：编译错误', any('无限' in e['msg'] for e in errs_of(SELF)), errs_of(SELF))
FCFB = proj([ob1(''), {'name': 'F', 'kind': 'FC', 'number': 1, 'lang': 'SCL', 'vars': [{'name': 't', 'type': 'TON', 'section': 'VAR_TEMP'}], 'source': ''}])
ok('FC 里不能声明功能块实例', any('FC' in e['msg'] for e in errs_of(FCFB)))
ok('错误带块名', all(e.get('block') for e in errs_of(REC)))
ok('#局部变量 写错名字的提示', any('#Strt' in e['msg'] or 'Strt' in e['msg'] for e in errs_of(proj([ob1(''), {**MOTOR, 'source': '#Run := #Strt;'}]))))
ok('全局名带引号："Nope" 没有声明', any('Nope' in e['msg'] for e in errs_of(proj([ob1('"Nope" := 1;')]))))

# ============================================================ 断点 (块, 行) / 调用栈 / 暂停时 pickle
p = run(PJ, steps=1)
ok('块的可停行', p.prog.block('Motor').lines[:2] == [1, 2], p.prog.block('Motor').lines)
p.set_breakpoint(4, block='Motor')
p.scan({'Start': True})
on = p.online(ld=False, block='Motor')
h = on.get('halt') or {}
ok('断点停在 FB 的第 4 行', p.state == 'HALT' and h.get('block') == 'Motor' and h.get('line') == 4, h)
ok('调用栈：Main 第 1 行 → Motor 第 4 行（实例 Motor1_DB）', h.get('stack') == [{'block': 'Main', 'line': 1}, {'block': 'Motor', 'line': 4, 'instance': 'Motor1_DB'}],
   h.get('stack'))
ok('暂停时看 FB 的接口（暂停现场）', on['locals']['Start'] is True and on['locals']['Starts'] == 0 and on['instance'] == 'Motor1_DB', on.get('locals'))
ok('bps_all', {'block': 'Motor', 'line': 4} in on['bps_all'])
b = pickle.loads(pickle.dumps(p))
ok('暂停在 FB 里时 pickle：位置还在', b.state == 'HALT' and b.halt_info() == p.halt_info(), (b.halt_info(), p.halt_info()))
b.set_breakpoint(4, False, block='Motor')
b.run()
ok('pickle 后从 FB 里继续执行到扫描结束', b.state == 'RUN' and b.outputs['Motor'] is True and b.value('Motor1_DB.Starts') == 1, (b.state, b.outputs))
d = copy.deepcopy(p)
d.step('stmt')
ok('单步：执行 FB 第 4 行停在下一条语句（第 6 行）', d.online()['halt'].get('line') == 6 and d.value('Motor1_DB.Starts') == 1, d.online().get('halt'))
ok('deepcopy 共享编译结果', d.prog is p.prog)
p.set_breakpoint(1, block='Scale')
p.run()
h = p.online()['halt']
ok('从 FB 继续，停在 FC 的断点上', h.get('block') == 'Scale' and h.get('line') == 1, h)
v = p.online(block='Scale')
ok('暂停在 FC 里看临时变量和参数', v['locals']['x'] == 0 and v['locals']['calls'] == 0, v.get('locals'))
p.clear_breakpoints()
p.run()
ok('清掉断点后继续运行', p.state == 'RUN')

# ============================================================ 梯形图：CALL 盒子、FB 里的梯形图（按实例）、跳转
LDFB = {'name': 'Latch', 'kind': 'FB', 'number': 3, 'lang': 'LAD', 'vars': [
    {'name': 'S', 'type': 'Bool', 'section': 'VAR_INPUT'}, {'name': 'R', 'type': 'Bool', 'section': 'VAR_INPUT'},
    {'name': 'Q', 'type': 'Bool', 'section': 'VAR_OUTPUT'}],
    'source': {'rungs': [{'elements': [{'par': [[{'t': 'NO', 'var': '#S'}], [{'t': 'NO', 'var': '#Q'}]]}, {'t': 'NC', 'var': '#R'},
                                       {'t': 'COIL', 'var': '#Q'}]}]}}
LDMAIN = ob1({'rungs': [
    {'elements': [{'t': 'NO', 'var': 'Start'}, {'t': 'CALL', 'block': 'Latch', 'inst': 'L1', 'in': {'R': 'Stop'}, 'out': {'Q': 'Motor'}}]},
    {'elements': [{'t': 'CALL', 'block': 'Latch', 'inst': 'L2', 'in': {'S': 'Start', 'R': 'Stop'}, 'out': {'Q': 'Lamp'}}]},
    {'elements': [{'t': 'NC', 'var': 'Motor'}, {'t': 'JMP', 'label': 'SKIP'}]},
    {'elements': [{'t': 'NO', 'var': 'TRUE'}, {'t': 'MOVE', 'in': '"cnt" + 1', 'out': '"cnt"'}]},
    {'label': 'SKIP', 'elements': [{'t': 'NO', 'var': 'Motor'}, {'t': 'COIL', 'var': '"seen"'}]}]}, lang='LAD',
    vars_=[{'name': 'L1', 'type': 'Latch'}, {'name': 'L2', 'type': 'Latch'}])
PLD = proj([LDMAIN, LDFB], tags=[{'name': 'cnt', 'type': 'Int'}, {'name': 'seen', 'type': 'Bool'}])
c = compile_program(PLD, IO)
ok('梯形图 CALL 盒子 / JMP 编译通过', c.ok, c.errors)
p = run(PLD, steps=1)
ok('EN = 0 时不调用：L1 不动，Motor 保持 0；跳转跳过梯级 4', p.outputs['Motor'] is False and p.value('cnt') == 0, (p.outputs, p.value('cnt')))
p.scan({'Start': True})
ok('EN 接 Start：S 没接时 = 0，靠能流调用；L2 的 S 接 Start → Lamp', p.outputs['Lamp'] is True, p.outputs)
on = p.online()
ok('CALL 盒子的元件状态（EN、ENO）', on['ld'].get('r1e0') == [True, True, True], on['ld'])
p.write('L1.S', True)
p.scan({'Start': True})
ok('FB 内部梯形图按实例记状态（L1、L2 各一份）', p.value('L1.Q') is True and p.outputs['Motor'] is True, p.outputs)
v1, v2 = p.online(block='Latch', instance='L1'), p.online(block='Latch', instance='L2')
ok('在线看 FB 梯形图（实例 L1 / L2）', v1['rungs'] == [True] and v2['rungs'] == [True] and v1['ld'], (v1.get('rungs'), v2.get('rungs')))
p.scan({'Start': False})
ok('Motor = 1 时不跳转，梯级 4 执行（cnt 加 1）', p.value('cnt') >= 1 and p.value('seen') is True, (p.value('cnt'), p.value('seen')))
p.scan({'Stop': True})
ok('Stop 复位 L2；L1 的 EN = 0 不执行，输出参数保持（和博途一样）', p.outputs['Motor'] is True and p.outputs['Lamp'] is False, p.outputs)
p.set_breakpoint(1, block='Latch')
p.scan({'Start': True})
ok('梯形图 FB 里的断点（梯级 1）', p.state == 'HALT' and p.online()['halt'].get('rung') == 0 and p.online()['halt'].get('block') == 'Latch', p.online().get('halt'))
p.clear_breakpoints()
p.run()

# ============================================================ 在线下载：FB 实例的值保留
p = run(PJ, steps=2, inputs=lambda i: {'Start': i == 1})
n0 = p.value('Motor1_DB.Starts')
P2 = copy.deepcopy(PJ)
P2['blocks'][1]['vars'].append({'name': 'extra', 'type': 'Int', 'section': 'VAR', 'init': 3})
r = p.load(P2)
ok('在线下载：背景 DB 里的值保留、新静态变量用初值', r['ok'] and p.value('Motor1_DB.Starts') == n0 == 1 and p.value('Motor1_DB.extra') == 3
   and p.value('Motor1_DB.Run') is True, (r.get('kept'), p.value('Motor1_DB.Starts')))
ok('在线下载：全局 DB 保留', p.value('"Data".count') == 7, p.value('"Data".count'))
r = p.load(P2, cold=True)
ok('冷启动回到起始值', p.value('Motor1_DB.Starts') == 0 and p.value('"Data".count') == 5)

# ============================================================ 监视表 / 修改
p = run(PJ, steps=1)
on = p.online(ld=False, watch=['"Data".count', 'Motor1_DB.T1.PT', '%MW0'])
ok('监视表：任意路径', on['watch'] == {'"Data".count': 6, 'Motor1_DB.T1.PT': 100, '%MW0': 0}, on.get('watch'))
ok('修改 DB 成员', p.write('"Data".count', 40) == '' and p.value('"Data".count') == 40)
ok('IEC 写法可以强制 DB 成员', p.force('"Data".count', 1) == '' and (p.scan({}) or True) and p.value('"Data".count') == 1)

# ============================================================ explain 跨块
p = run(PLD, steps=2)
snap = explain.snapshot(p)
r = explain.why_not(P.to_program(PLD), snap, IO, 'Motor', True)
ok('why_not：Motor 是 Latch 的输出 Q 送出来的，再往 FB 里找', r and r.get('block') == 'Latch' and 'Latch' in r['msg'], r)

# ============================================================ 保存记录的迁移（store.py 读写 cells 记录时）
rec = P.migrate_record({'program': copy.deepcopy(prog60), 'downloaded': copy.deepcopy(prog60), 'run': True})
ok('6.0 记录迁移：补 project / downloaded_project，format 2，哈希不变',
   rec['format'] == 2 and P.is_legacy(rec['project']) and P.project_hash(rec['project']) == program_hash(prog60)
   and P.project_hash(rec['downloaded_project']) == program_hash(prog60) and rec['program'] == prog60, rec.keys())
rec2 = P.migrate_record(copy.deepcopy(rec))
ok('迁移可以重复做（结果不变）', rec2 == rec)
rec = P.migrate_record(dict(P.record_fields(PJ), **P.record_fields(PJ, downloaded=True)))
ok('7.0 写法（record_fields）：多块项目原样保留，program 是 OB1 视图', rec['project'] == PJ and rec['program'] == P.to_program(PJ)
   and P.record_program(rec) == PJ)
rec['program'] = copy.deepcopy(prog60)            # 6.0 的写法（课程包、场景装载）只改 program
rec = P.migrate_record(rec)
ok('只有 6.0 键变了：6.0 程序替换整个项目', P.is_legacy(rec['project']) and P.to_program(rec['project'])['source'] == prog60['source']
   and rec['downloaded_project'] == PJ)
ok('record_program：6.0 形状给 6.0 程序，否则给项目', P.record_program(rec, downloaded=False) == rec['program']
   and P.record_program(rec) == PJ)
rec = P.migrate_record({'program': copy.deepcopy(PJ)})
ok('项目存在 6.0 键里：挪到 project，program 换成 OB1 视图', rec['project'] == PJ and rec['program'] == P.to_program(PJ))
rec.pop('program')
rec = P.migrate_record(rec)
ok('删了 program（恢复初始程序）：project 跟着删', 'project' not in rec, rec.keys())

rec = P.migrate_record(dict(P.record_fields(prog60), **P.record_fields(PJ, downloaded=True)))
ok('record_get：已下载的多块项目给项目，保存的 6.0 形状给 6.0 程序', P.record_get(rec, 'downloaded') == PJ and P.record_get(rec, 'program') == prog60)
ok('has_code：6.0 程序看 source，项目看每个块', P.has_code(prog60) and P.has_code(PJ) and not P.has_code(P.blank_project(lang='SCL'))
   and not P.has_code({'lang': 'ST', 'source': ''}) and not P.has_code(None))
ok('ob1_view：项目给 OB1 的 6.0 视图，6.0 程序原样', P.ob1_view(PJ) == P.to_program(PJ) and P.ob1_view(prog60) is prog60)
from vfactory.tutor import program_text  # noqa: E402
txt = program_text(PJ)
ok('助教 / AI 评分看到项目的每个块', all(b['name'] in txt for b in PJ['blocks']) and 'Motor1_DB' in txt, txt[:200])
ok('助教：6.0 程序照旧', program_text(prog60).startswith('语言：ST'), program_text(prog60)[:40])

import tempfile  # noqa: E402
from vfactory.plc import store as _ps  # noqa: E402
_old_root = _ps.ROOT
_ps.ROOT = tempfile.mkdtemp(prefix='vf7k_store_')
try:
    _ps.save('t1', 'cells', 'P1', dict(P.record_fields(PJ), run=True))
    _ps.update('t1', 'cells', 'P1', program=copy.deepcopy(prog60))
    d = _ps.load('t1', 'cells', 'P1')
    ok('store：6.0 写法 update(program=…) 后读回来项目已同步', P.is_legacy(d['project']) and d['run'] is True
       and P.project_hash(d['project']) == program_hash(prog60), d.get('project'))
    _ps.update('t1', 'cells', 'P1', **P.record_fields(PJ))
    d = _ps.load('t1', 'cells', 'P1')
    ok('store：7.0 写法读回来是多块项目', d['project'] == PJ and d['format'] == 2)
    import json as _json
    with open(os.path.join(_ps.ROOT, 't1', 'cells', 'P1.json'), encoding='utf-8') as fh:
        raw = _json.load(fh)
    ok('store：落盘的记录也是同步好的', raw['project'] == PJ and raw['program'] == P.to_program(PJ))
    _ps.save('t1', 'hmi', 'h1', {'program': 1})
    ok('store：别的种类不迁移', _ps.load('t1', 'hmi', 'h1') == {'program': 1})
finally:
    import shutil
    shutil.rmtree(_ps.ROOT, ignore_errors=True)
    _ps.ROOT = _old_root

# ============================================================ 结果
n_ok = sum(1 for _, x in res if x)
print(f'{n_ok}/{len(res)} 通过')
for name, x in res:
    if not x:
        print('FAIL', name)
sys.exit(0 if n_ok == len(res) else 1)
