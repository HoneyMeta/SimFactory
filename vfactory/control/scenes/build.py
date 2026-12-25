"""生成场景库 vfactory/control/scenes/*.json（由易到难的 PLC 实训场景）。

    python -m vfactory.control.scenes.build      # 改了这里的定义后重新生成 JSON

每个场景：单元定义（含 I/O 表）、任务书（Markdown）、评分规则、自动测试序列、参考答案（ST；前 5 个另有梯形图）、可注入故障清单。
"""
import copy
import json
import os

from ..catalog import COMP_TYPES, FAULTS, auto_io, nc_inputs

HERE = os.path.dirname(os.path.abspath(__file__))
BELT = 0.25          # 输送机台面高度
BEAM = 0.35          # 侧装光电光束高度
EMIT = BELT + 0.02   # 发料口高度


# ---------------------------------------------------------------- 部件快捷写法
def C(cid, typ, pos, rot=0, size=None, label='', **params):
    d = {'id': cid, 'type': typ, 'pos': list(pos) + [0] * (3 - len(pos)), 'rot': rot}
    if size:
        d['size'] = list(size)
    if label:
        d['label'] = label
    if params:
        d['params'] = params
    return d


def belt(cid, x, y, L, rot=0, speed=0.3, W=0.6, label='', **kw):
    return C(cid, 'belt_conveyor', (x, y, 0), rot, (L, W), label, speed=speed, **kw)


def panel(x0=-3.6, y=1.6, extra=()):
    """标准操作台：启动（绿）、停止（红，常闭）、急停（常闭）、运行灯。"""
    z = 0.95
    out = [C('START', 'button', (x0, y, z), label='启动', color='green'),
           C('STOP', 'button', (x0 + 0.2, y, z), label='停止', color='red', nc=True),
           C('ESTOP', 'estop', (x0 + 0.45, y, z), label='急停'),
           C('LAMP_RUN', 'lamp', (x0 + 0.7, y, z), label='运行', color='green')]
    x = x0 + 0.9
    for e in extra:
        e = copy.deepcopy(e)
        e['pos'] = [x, y, z]
        out.append(e)
        x += 0.2 if e['type'] != 'display' else 0.3
    return out


RUN_ST = """    (* 启停：启动按钮自锁，停止按钮和急停按钮都是常闭触点（没按时为 TRUE） *)
    RUN := (START OR RUN) AND STOP AND ESTOP;
    LAMP_RUN := RUN;
"""


def prog(name, src, vars_=None, lang='ST'):
    return {'id': 'reference', 'name': name, 'lang': lang, 'vars': vars_ or [], 'source': src}


def ld(name, rungs, vars_):
    return {'id': 'reference_ld', 'name': name + '（梯形图）', 'lang': 'LD', 'vars': vars_, 'source': {'rungs': rungs}}


def V(name, typ='BOOL', init=None, comment=''):
    d = {'name': name, 'type': typ, 'comment': comment}
    if init is not None:
        d['init'] = init
    return d


NO = lambda v: {'t': 'NO', 'var': v}           # noqa: E731
NC = lambda v: {'t': 'NC', 'var': v}           # noqa: E731
PE = lambda v: {'t': 'P', 'var': v}            # noqa: E731
COIL = lambda v: {'t': 'COIL', 'var': v}       # noqa: E731
SET = lambda v: {'t': 'SET', 'var': v}         # noqa: E731
RST = lambda v: {'t': 'RESET', 'var': v}       # noqa: E731


def PAR(*branches):
    return {'par': [list(b) if isinstance(b, (list, tuple)) else [b] for b in branches]}


def R(comment, *els):
    return {'comment': comment, 'elements': list(els)}


# 7.0 梯形图参考答案用的盒子：比较、传送、运算、转换、定时器/计数器、用户块调用；西门子写法的沿触点要指定沿存储位
NE = lambda v: {'t': 'N', 'var': v}            # noqa: E731


def CMP(a, op, b):
    return {'t': 'CMP', 'op': op, 'a': str(a), 'b': str(b)}


def MOVE(src, dst):
    return {'t': 'MOVE', 'in': str(src), 'out': dst}


def MATH(op, a, b, out):
    return {'t': 'MATH', 'op': op, 'a': str(a), 'b': str(b), 'out': out}


def CONV(src, dst, frm, to):
    return {'t': 'CONV', 'in': str(src), 'out': dst, 'from': frm, 'to': to}


def SCALE(t, lo, value, hi, out):
    return {'t': t, 'min': str(lo), 'value': value, 'max': str(hi), 'out': out}


def TMR(fb, inst, out=None, **pins):
    d = {'t': 'FB', 'fb': fb, 'inst': inst, 'in': {k: str(v) for k, v in pins.items()}}
    if out:
        d['out'] = dict(out)
    return d


def CALL(block, inst, ins, outs):
    return {'t': 'CALL', 'block': block, 'inst': inst, 'in': dict(ins), 'out': dict(outs)}


def EDGE(var, mem, falling=False):
    return {'t': 'N' if falling else 'P', 'var': var, 'mem': mem}


def STEP_IS(n, var='STEP'):
    return CMP(var, '=', n)


RUN_LD = [R('启停自锁：启动并联自锁触点，串常闭停止和急停', PAR(NO('START'), NO('RUN')), NO('STOP'), NO('ESTOP'), COIL('RUN')),
          R('运行指示灯', NO('RUN'), COIL('LAMP_RUN'))]


def estop_steps(t, motion, main):
    """急停测试：按急停 → 运动输出 0.2 s 内全部断开；复位后不能自己启动；再按启动恢复。"""
    return [{'t': t, 'press': 'ESTOP'},
            {'t': t + 0.2, 'key': 'estop_ok', 'check': {'all_off': motion}, 'desc': '按下急停后运动输出没有立即断开'},
            {'t': t + 1.0, 'release': 'ESTOP'},
            {'t': t + 3.0, 'key': 'estop_ok', 'check': {'all_off': motion}, 'desc': '急停复位后设备自己重新启动了（必须再按启动）'},
            {'t': t + 4.0, 'press': 'START'},
            {'t': t + 5.0, 'key': 'restart_ok', 'check': {'out': main, 'eq': True}, 'desc': '急停复位后按启动不能恢复运行'}]


def start_steps(main):
    return [{'t': 1.0, 'press': 'START'}, {'t': 2.0, 'key': 'start_ok', 'check': {'out': main, 'eq': True}, 'desc': '按启动后没有运行'}]


STD_RULES = [{'key': 'start_ok', 'label': '启动正常', 'op': '==', 'value': 1, 'weight': 5},
             {'key': 'estop_ok', 'label': '急停：立即停止且复位后不自启', 'op': '==', 'value': 1, 'weight': 15},
             {'key': 'restart_ok', 'label': '急停复位后可以重新启动', 'op': '==', 'value': 1, 'weight': 5}]


def F(comp, kind, symptom):
    return {'comp': comp, 'kind': kind, 'label': f'{comp} {FAULTS[kind]}', 'symptom': symptom}


# ================================================================ 场景
SCENES = []


def scene(**kw):
    SCENES.append(kw)


# ---------------------------------------------------------------- 1 电机启停自锁
scene(id='s01_motor_latch', level=1, name='电机启停自锁', circuit_layer={'style': 'pnp'},
      desc='按钮控制一台三相电机：启动、自锁、停止、热过载保护。PLC 入门第一课。',
      cell={'size': [8, 4], 'components': [
          C('M1', 'motor', (-2.6, -1.0, 0), 0, label='输送电机', ramp=0.6, kw=1.5),
          belt('C1', 0.2, 0, 6.6, speed=0.3, label='输送带（由 M1 拖动）', motor='M1'),
          C('E1', 'emitter', (-3.0, 0, EMIT), interval='6', parts=[{'kind': 'box', 'color': 'blue', 'h': 0.2, 'w': 0.25}]),
          C('R1', 'remover', (3.7, 0, 0), size=(0.5, 0.9)),
          C('START', 'button', (-3.6, 1.6, 0.95), label='启动', color='green'),
          C('STOP', 'button', (-3.4, 1.6, 0.95), label='停止', color='red', nc=True),
          C('LAMP_RUN', 'lamp', (-3.15, 1.6, 0.95), label='运行', color='green')]},
      task="""## 任务：电机启停自锁控制

输送带由电机 **M1** 拖动。用操作台上的两个按钮控制电机：

1. 按一下 **启动**（绿色，常开触点）电机启动，松开按钮后电机**保持运行**（自锁）；
2. 按一下 **停止**（红色，**常闭触点**：没按时输入为 1，按下为 0）电机停止；
3. 启动和停止同时按下时，**停止优先**；
4. 电机过载时热继电器动作（`M1_OL_OK` 变为 0），电机必须立即停止；热继电器复位后**不能自己重新启动**，要重新按启动；
5. 电机运行时 **运行指示灯** 亮。
""",
      hints=['自锁就是"启动按钮 OR 电机自己的输出"作为启动条件。', '停止按钮是常闭触点：没按时为 TRUE，所以要串在条件里（AND STOP），而不是 AND NOT STOP。',
             '热继电器的常闭触点 M1_OL_OK 和停止按钮一样串在条件里。'],
      ref_st="""PROGRAM MotorLatch
(* 启动按钮并联自锁触点，再串常闭的停止按钮和热继电器 *)
M1_RUN := (START OR M1_RUN) AND STOP AND M1_OL_OK;
LAMP_RUN := M1_RUN;
END_PROGRAM
""", ref_vars=[],
      ref_ld=[R('启保停：启动并联自锁，串常闭停止和热继电器', PAR(NO('START'), NO('M1_RUN')), NO('STOP'), NO('M1_OL_OK'), COIL('M1_RUN')),
              R('运行指示灯', NO('M1_RUN'), COIL('LAMP_RUN'))], ld_vars=[],
      test={'duration': 22, 'steps': [
          {'t': 1.0, 'press': 'START'}, {'t': 2.0, 'key': 'start_ok', 'check': {'out': 'M1_RUN', 'eq': True}, 'desc': '按启动后电机没有运行'},
          {'t': 2.0, 'key': 'lamp_ok', 'check': {'out': 'LAMP_RUN', 'eq': True}, 'desc': '运行时指示灯没亮'},
          {'t': 2.0, 'key': 'latch_ok', 'check': {'out': 'M1_RUN', 'eq': True}, 'hold': 3.0, 'desc': '松开启动按钮后电机停了（没有自锁）'},
          {'t': 6.0, 'press': 'STOP'}, {'t': 7.0, 'key': 'stop_ok', 'check': {'out': 'M1_RUN', 'eq': False}, 'desc': '按停止后电机没停'},
          {'t': 7.0, 'key': 'lamp_ok', 'check': {'out': 'LAMP_RUN', 'eq': False}, 'desc': '停止后指示灯没灭'},
          {'t': 7.0, 'key': 'stop_ok', 'check': {'out': 'M1_RUN', 'eq': False}, 'hold': 1.0, 'desc': '松开停止按钮后电机自己又启动了'},
          {'t': 9.0, 'press': 'START'}, {'t': 10.0, 'key': 'start_ok', 'check': {'out': 'M1_RUN', 'eq': True}},
          {'t': 11.0, 'press': 'START', 'hold': 0.5}, {'t': 11.0, 'press': 'STOP', 'hold': 0.5},
          {'t': 11.3, 'key': 'stop_priority', 'check': {'out': 'M1_RUN', 'eq': False}, 'desc': '启动和停止同时按下时电机还在运行（应停止优先）'},
          {'t': 13.0, 'press': 'START'}, {'t': 14.0, 'fault': {'comp': 'M1', 'kind': 'motor_overload'}},
          {'t': 14.3, 'key': 'overload_ok', 'check': {'out': 'M1_RUN', 'eq': False}, 'desc': '热继电器动作后输出没有断开'},
          {'t': 16.0, 'clear_faults': True},
          {'t': 17.5, 'key': 'overload_ok', 'check': {'out': 'M1_RUN', 'eq': False}, 'desc': '热继电器复位后电机自己重新启动了'},
          {'t': 18.0, 'press': 'START'}, {'t': 19.0, 'key': 'start_ok', 'check': {'out': 'M1_RUN', 'eq': True}}]},
      rules=[{'key': 'start_ok', 'label': '按启动电机运行', 'op': '==', 'value': 1, 'weight': 20},
             {'key': 'latch_ok', 'label': '松开按钮后保持运行（自锁）', 'op': '==', 'value': 1, 'weight': 25},
             {'key': 'stop_ok', 'label': '按停止电机停止', 'op': '==', 'value': 1, 'weight': 20},
             {'key': 'stop_priority', 'label': '停止优先', 'op': '==', 'value': 1, 'weight': 10},
             {'key': 'overload_ok', 'label': '过载保护且不自启', 'op': '==', 'value': 1, 'weight': 15},
             {'key': 'lamp_ok', 'label': '运行指示灯', 'op': '==', 'value': 1, 'weight': 10}],
      faults=[F('M1', 'motor_overload', '电机运行中突然停止，M1_OL_OK 变为 0，复位前按启动无效'),
              F('START', 'wire_break', '按启动没有任何反应，输入 START 一直为 0'),
              F('STOP', 'wire_break', '停止按钮断线：STOP 一直为 0，电机无法启动（常闭接法断线时停机，是安全的）'),
              F('STOP', 'sensor_stuck_on', '停止按钮触点粘连：按停止没反应（危险！）'),
              F('LAMP_RUN', 'wire_break', '电机在转但运行灯不亮')])

# ---------------------------------------------------------------- 2 正反转互锁
scene(id='s02_fwd_rev', level=2, name='电机正反转互锁', circuit_layer={'style': 'npn'},
      desc='正转、反转两个接触器绝不能同时吸合（会相间短路）：用 PLC 实现接触器互锁。',
      cell={'size': [8, 4], 'components': [
          C('M1', 'motor', (-2.6, -1.0, 0), 0, label='输送电机', reversible=True, ramp=0.8, kw=1.5),
          belt('C1', 0.2, 0, 6.6, speed=0.3, label='输送带（由 M1 拖动）', motor='M1'),
          C('FWD', 'button', (-3.6, 1.6, 0.95), label='正转', color='green'),
          C('REV', 'button', (-3.4, 1.6, 0.95), label='反转', color='blue'),
          C('STOP', 'button', (-3.2, 1.6, 0.95), label='停止', color='red', nc=True),
          C('LAMP_FWD', 'lamp', (-2.95, 1.6, 0.95), label='正转', color='green'),
          C('LAMP_REV', 'lamp', (-2.75, 1.6, 0.95), label='反转', color='yellow')]},
      task="""## 任务：电机正反转控制（接触器互锁）

电机 **M1** 有正转接触器 `M1_FWD` 和反转接触器 `M1_REV`。两个接触器**同时吸合会造成相间短路**，必须互锁。

1. 按 **正转** 电机正转并自锁，正转灯亮；按 **反转** 电机反转并自锁，反转灯亮；
2. 按 **停止**（常闭）电机停止；
3. **互锁**：正转运行时按反转按钮无效（反之亦然），必须先按停止再换向；任何时刻两个输出不能同时为 1，包括两个按钮同时按下；
4. 热继电器动作（`M1_OL_OK` = 0）时立即停止。
""",
      hints=['正转的条件里串上 NOT M1_REV，反转的条件里串上 NOT M1_FWD，这就是"接触器互锁"。',
             '两个按钮同时按下时，ST 里先执行的那一行会先得电，后一行因为互锁不会再得电。'],
      ref_st="""PROGRAM FwdRev
(* 正转：启动并联自锁，串停止、热继电器和反转互锁 *)
M1_FWD := (FWD OR M1_FWD) AND STOP AND M1_OL_OK AND NOT M1_REV;
(* 反转：同样，串正转互锁 *)
M1_REV := (REV OR M1_REV) AND STOP AND M1_OL_OK AND NOT M1_FWD;
LAMP_FWD := M1_FWD;
LAMP_REV := M1_REV;
END_PROGRAM
""", ref_vars=[],
      ref_ld=[R('正转：自锁 + 停止 + 热继电器 + 反转互锁', PAR(NO('FWD'), NO('M1_FWD')), NO('STOP'), NO('M1_OL_OK'), NC('M1_REV'), COIL('M1_FWD')),
              R('反转：自锁 + 停止 + 热继电器 + 正转互锁', PAR(NO('REV'), NO('M1_REV')), NO('STOP'), NO('M1_OL_OK'), NC('M1_FWD'), COIL('M1_REV')),
              R('正转指示', NO('M1_FWD'), COIL('LAMP_FWD')), R('反转指示', NO('M1_REV'), COIL('LAMP_REV'))], ld_vars=[],
      test={'duration': 24, 'steps': [
          {'t': 0.0, 'until': 24, 'key': 'interlock_ok', 'watch': {'never_both': ['M1_FWD', 'M1_REV']}, 'desc': '正反转接触器同时得电（短路！）'},
          {'t': 1.0, 'press': 'FWD'}, {'t': 2.0, 'key': 'fwd_ok', 'check': {'out': 'M1_FWD', 'eq': True}, 'desc': '按正转后没有正转'},
          {'t': 2.0, 'key': 'fwd_ok', 'check': {'out': 'M1_FWD', 'eq': True}, 'hold': 1.5, 'desc': '正转没有自锁'},
          {'t': 2.0, 'key': 'lamp_ok', 'check': {'out': 'LAMP_FWD', 'eq': True}},
          {'t': 4.0, 'press': 'REV'}, {'t': 4.2, 'key': 'interlock_ok', 'check': {'out': 'M1_REV', 'eq': False}, 'desc': '正转运行中按反转，反转接触器得电了'},
          {'t': 5.0, 'key': 'interlock_ok', 'check': {'out': 'M1_FWD', 'eq': True}, 'desc': '正转运行中按反转，正转被打断了（要求先停止再换向）'},
          {'t': 6.0, 'press': 'STOP'}, {'t': 7.0, 'key': 'stop_ok', 'check': {'all_off': ['M1_FWD', 'M1_REV']}, 'desc': '按停止没有停'},
          {'t': 8.0, 'press': 'REV'}, {'t': 9.0, 'key': 'rev_ok', 'check': {'out': 'M1_REV', 'eq': True}, 'desc': '按反转后没有反转'},
          {'t': 9.0, 'key': 'rev_ok', 'check': {'out': 'M1_REV', 'eq': True}, 'hold': 1.5, 'desc': '反转没有自锁'},
          {'t': 9.0, 'key': 'lamp_ok', 'check': {'out': 'LAMP_REV', 'eq': True}},
          {'t': 11.0, 'press': 'FWD'}, {'t': 11.5, 'key': 'interlock_ok', 'check': {'out': 'M1_FWD', 'eq': False}},
          {'t': 12.0, 'press': 'STOP'}, {'t': 13.0, 'key': 'stop_ok', 'check': {'all_off': ['M1_FWD', 'M1_REV']}},
          {'t': 14.0, 'press': 'FWD', 'hold': 0.5}, {'t': 14.0, 'press': 'REV', 'hold': 0.5},
          {'t': 15.0, 'press': 'STOP'}, {'t': 16.5, 'press': 'FWD'}, {'t': 17.5, 'fault': {'comp': 'M1', 'kind': 'motor_overload'}},
          {'t': 17.8, 'key': 'overload_ok', 'check': {'all_off': ['M1_FWD', 'M1_REV']}, 'desc': '过载后没有停止'},
          {'t': 19.0, 'clear_faults': True}, {'t': 20.5, 'key': 'overload_ok', 'check': {'all_off': ['M1_FWD', 'M1_REV']}, 'desc': '热继电器复位后自己启动了'}]},
      rules=[{'key': 'fwd_ok', 'label': '正转启动并自锁', 'op': '==', 'value': 1, 'weight': 15},
             {'key': 'rev_ok', 'label': '反转启动并自锁', 'op': '==', 'value': 1, 'weight': 15},
             {'key': 'stop_ok', 'label': '停止', 'op': '==', 'value': 1, 'weight': 15},
             {'key': 'interlock_ok', 'label': '正反转互锁', 'op': '==', 'value': 1, 'weight': 30},
             {'key': 'hard_reversals', 'label': '没有高速直接反转', 'op': '==', 'value': 0, 'weight': 5},
             {'key': 'overload_ok', 'label': '过载保护且不自启', 'op': '==', 'value': 1, 'weight': 10},
             {'key': 'lamp_ok', 'label': '方向指示灯', 'op': '==', 'value': 1, 'weight': 10}],
      faults=[F('M1', 'motor_overload', '电机运行中停止，M1_OL_OK = 0'), F('REV', 'wire_break', '按反转没有反应'),
              F('FWD', 'sensor_stuck_on', '正转按钮卡住：一按停止就又正转'), F('LAMP_REV', 'wire_break', '反转时指示灯不亮')])

# ---------------------------------------------------------------- 3 传送带启停
scene(id='s03_conveyor', level=3, name='传送带启停与急停',
      desc='一条输送线：启动、停止、急停（急停复位后必须重新启动）、运行/停止指示灯。',
      cell={'size': [8, 4], 'components': [
          C('E1', 'emitter', (-3.5, 0, EMIT), interval='uniform(4,6)', parts=[{'kind': 'box', 'color': 'blue', 'h': 0.2, 'w': 0.25, 'weight': 2},
                                                                              {'kind': 'box', 'color': 'green', 'h': 0.2, 'w': 0.25, 'weight': 1}]),
          belt('C1', 0.0, 0, 7.6, speed=0.3, label='输送带'),
          C('S_END', 'diffuse_sensor', (3.4, 0.35, BEAM), label='末端光电'),
          C('R1', 'remover', (3.85, 0, 0), size=(0.4, 0.9)),
          *panel(extra=[C('LAMP_STOP', 'lamp', (0, 0, 0), label='停止', color='red')])]},
      task="""## 任务：输送线启停与急停

1. 按 **启动**，输送带 C1 运行，运行灯（绿）亮；按 **停止**，输送带停止，停止灯（红）亮；
2. **急停**按钮是常闭触点（正常为 1，按下为 0），按下后自锁：按下急停，输送带**立即**停止；
3. 急停旋转复位后，输送带**不能自己重新运行**，必须重新按启动；
4. 末端光电 `S_END` 检测零件到达线尾：运行期间零件要连续送到线尾，评分测试时段内至少送达 6 件（中途按过停止也算在内）。
""",
      hints=['把急停和停止一样串在自锁回路里，急停一按自锁就断了，复位后自然不会自己启动。'],
      ref_st="""PROGRAM Conveyor
VAR
    RUN : BOOL;     (* 运行标志 *)
END_VAR
""" + RUN_ST + """    C1_FWD := RUN;
    LAMP_STOP := NOT RUN;
END_PROGRAM
""", ref_vars=[],
      ref_ld=RUN_LD + [R('输送带', NO('RUN'), COIL('C1_FWD')), R('停止灯', NC('RUN'), COIL('LAMP_STOP'))], ld_vars=[V('RUN')],
      test={'duration': 75, 'steps': start_steps('C1_FWD') + [
          {'t': 2.0, 'key': 'lamp_ok', 'check': {'out': 'LAMP_RUN', 'eq': True}}, {'t': 2.0, 'key': 'lamp_ok', 'check': {'out': 'LAMP_STOP', 'eq': False}},
          {'t': 30.0, 'press': 'STOP'}, {'t': 31.0, 'key': 'stop_ok', 'check': {'out': 'C1_FWD', 'eq': False}, 'desc': '按停止后输送带没停'},
          {'t': 31.0, 'key': 'lamp_ok', 'check': {'out': 'LAMP_STOP', 'eq': True}, 'desc': '停止后停止灯没亮'},
          {'t': 31.0, 'key': 'stop_ok', 'check': {'out': 'C1_FWD', 'eq': False}, 'hold': 2.0},
          {'t': 34.0, 'press': 'START'}, {'t': 35.0, 'key': 'start_ok', 'check': {'out': 'C1_FWD', 'eq': True}},
          {'t': 64.0, 'snapshot': True}] + estop_steps(65.0, ['C1_FWD'], 'C1_FWD')},
      rules=[{'key': 'start_ok', 'label': '按启动输送带运行', 'op': '==', 'value': 1, 'weight': 20},
             {'key': 'stop_ok', 'label': '按停止输送带停止', 'op': '==', 'value': 1, 'weight': 20},
             {'key': 'estop_ok', 'label': '急停：立即停止且复位后不自启', 'op': '==', 'value': 1, 'weight': 25},
             {'key': 'restart_ok', 'label': '急停复位后可以重新启动', 'op': '==', 'value': 1, 'weight': 10},
             {'key': 'lamp_ok', 'label': '运行/停止指示灯', 'op': '==', 'value': 1, 'weight': 10},
             {'key': 'removed', 'label': '输送到末端的零件', 'op': '>=', 'value': 6, 'weight': 15}],
      faults=[F('C1', 'motor_overload', '输送带不动，但输出 C1_FWD 为 1'), F('C1', 'actuator_slow', '输送带明显变慢'),
              F('ESTOP', 'wire_break', '急停回路断线：设备无法启动（常闭接法的好处）'), F('START', 'sensor_flicker', '启动按钮接触不良')])

# ---------------------------------------------------------------- 4 按颜色分拣
SORT_RULES = [{'key': 'sort_accuracy', 'label': '分拣正确率', 'op': '>=', 'value': 0.98, 'weight': 35},
              {'key': 'collisions', 'label': '碰撞次数', 'op': '==', 'value': 0, 'weight': 15},
              {'key': 'jams', 'label': '卡件次数', 'op': '==', 'value': 0, 'weight': 10},
              {'key': 'throughput_per_min', 'label': '每分钟产出', 'op': '>=', 'value': 8, 'weight': 15}] + STD_RULES

scene(id='s04_sort_color', level=4, name='按颜色分拣',
      desc='视觉传感器识别颜色，推杆把绿色零件推进旁边的料箱，蓝色零件走到线尾。',
      cell={'size': [8, 4], 'components': [
          C('E1', 'emitter', (-3.6, 0, EMIT), interval='uniform(5,7)', parts=[{'kind': 'box', 'color': 'blue', 'h': 0.2, 'w': 0.25, 'weight': 1},
                                                                              {'kind': 'box', 'color': 'green', 'h': 0.2, 'w': 0.25, 'weight': 1}]),
          belt('C1', 0.0, 0, 7.6, speed=0.3, label='输送带'),
          C('V1', 'vision_sensor', (0.3, 0, 0.9), label='颜色识别', mode='color'),
          C('S1', 'diffuse_sensor', (1.5, 0.35, BEAM), label='推杆前光电'),
          C('P1', 'pusher', (1.5, 0.42, BEAM), label='推杆', stroke=0.8, speed=1.0),
          C('R_GREEN', 'remover', (1.5, -0.76, 0), size=(0.9, 0.9), label='绿色料箱', accept={'color': 'green'}),
          C('R_BLUE', 'remover', (3.85, 0, 0), size=(0.4, 0.9), label='蓝色出口', accept={'color': 'blue'}),
          *panel()]},
      task="""## 任务：按颜色分拣

蓝色、绿色两种零件随机来料。视觉传感器 `V1` 在零件经过时输出颜色码 `V1_CODE`（1 = 蓝，2 = 绿，没有零件时 0）。

1. 按启动输送带运行；按停止或急停时停止（急停复位后要重新按启动）；
2. **绿色**零件到达推杆前（光电 `S1` 检测到）时，推杆 `P1` 伸出把它推进绿色料箱，伸出到位（`P1_FRONT`）后立即缩回；
3. **蓝色**零件不推，随输送带走到线尾；
4. 分拣正确率 ≥ 98%，不能卡件、不能碰撞；每分钟至少分拣 8 件。
""",
      hints=['视觉传感器在推杆上游 1.2 m：零件经过视觉时先把颜色记下来（锁存），到推杆前再用。', '用 S1 的上升沿（R_TRIG）触发推杆，避免一个零件推两次。',
             '推杆是单电控气缸：P1_EXTEND 保持为 1 才伸出，到位后断开就缩回。'],
      ref_st="""PROGRAM SortColor
VAR
    RUN : BOOL;
    IS_GREEN : BOOL;      (* 最近一次视觉识别是绿色 *)
    PUSH : BOOL;          (* 推杆动作中 *)
    TRIG : R_TRIG;        (* S1 上升沿 *)
END_VAR
""" + RUN_ST + """    C1_FWD := RUN;
    (* 零件经过视觉时锁存颜色 *)
    IF V1_DETECT THEN
        IS_GREEN := (V1_CODE = 2);
    END_IF;
    (* 零件到推杆前：绿色就推 *)
    TRIG(CLK := S1);
    IF TRIG.Q AND IS_GREEN AND RUN THEN
        PUSH := TRUE;
        IS_GREEN := FALSE;
    END_IF;
    IF P1_FRONT OR NOT RUN THEN
        PUSH := FALSE;
    END_IF;
    P1_EXTEND := PUSH;
END_PROGRAM
""", ref_vars=[],
      ref_ld=RUN_LD + [R('输送带', NO('RUN'), COIL('C1_FWD')),
                       R('视觉识别到绿色：置位"绿色"标志', NO('V1_DETECT'), {'t': 'CMP', 'op': '=', 'a': 'V1_CODE', 'b': '2'}, SET('IS_GREEN')),
                       R('视觉识别到其他颜色：复位标志', NO('V1_DETECT'), {'t': 'CMP', 'op': '<>', 'a': 'V1_CODE', 'b': '2'}, RST('IS_GREEN')),
                       R('S1 上升沿 + 绿色：推杆动作', PE('S1'), NO('IS_GREEN'), NO('RUN'), SET('PUSH')),
                       R('推杆动作后清掉颜色标志', NO('PUSH'), RST('IS_GREEN')),
                       R('伸出到位或停机：推杆缩回', PAR(NO('P1_FRONT'), NC('RUN')), RST('PUSH')),
                       R('推杆电磁阀', NO('PUSH'), COIL('P1_EXTEND'))],
      ld_vars=[V('RUN'), V('IS_GREEN'), V('PUSH')],
      test={'duration': 192, 'steps': start_steps('C1_FWD') + [{'t': 180.0, 'snapshot': True}] + estop_steps(181.0, ['C1_FWD', 'P1_EXTEND'], 'C1_FWD')},
      rules=SORT_RULES,
      faults=[F('S1', 'sensor_stuck_off', '绿色零件不被推出，直接走到线尾'), F('S1', 'sensor_stuck_on', '推杆不再动作（没有上升沿）'),
              F('V1', 'wire_break', '所有零件都不推（颜色码一直为 0）'), F('P1', 'actuator_jam', '推杆不动，P1_FRONT 一直不到位'),
              F('P1', 'actuator_slow', '推杆变慢，零件被推歪或没推进料箱'), F('S1', 'sensor_flicker', '偶尔多推/漏推'),
              F('C1', 'motor_overload', '输送带停转')])

# ---------------------------------------------------------------- 5 按材质分拣
scene(id='s05_sort_material', level=5, name='按材质分拣（电感/电容）',
      desc='电感接近开关只认金属，电容接近开关什么都认：把金属件推出，塑料件放行。',
      cell={'size': [8, 4], 'components': [
          C('E1', 'emitter', (-3.6, 0, EMIT), interval='uniform(5,7)', parts=[
              {'kind': 'part', 'color': 'grey', 'material': 'metal', 'h': 0.15, 'w': 0.25, 'weight': 1},
              {'kind': 'part', 'color': 'blue', 'material': 'plastic', 'h': 0.15, 'w': 0.25, 'weight': 1},
              {'kind': 'part', 'color': 'white', 'material': 'plastic', 'h': 0.15, 'w': 0.25, 'weight': 1}]),
          belt('C1', 0.0, 0, 7.6, speed=0.3, label='输送带'),
          C('IND1', 'inductive', (0.6, 0.3, 0.32), label='电感接近开关', range=0.2),
          C('CAP1', 'capacitive', (0.6, -0.3, 0.32), 180, label='电容接近开关', range=0.2),
          C('S1', 'diffuse_sensor', (1.5, 0.35, 0.32), label='推杆前光电'),
          C('P1', 'pusher', (1.5, 0.42, 0.32), label='推杆', stroke=0.8, speed=1.0),
          C('R_METAL', 'remover', (1.5, -0.76, 0), size=(0.9, 0.9), label='金属料箱', accept={'material': 'metal'}),
          C('R_PLASTIC', 'remover', (3.85, 0, 0), size=(0.4, 0.9), label='塑料出口', accept={'material': 'plastic'}),
          *panel()]},
      task="""## 任务：按材质分拣

来料有金属件（灰）和塑料件（蓝、白）。电感接近开关 `IND1` 只在**金属件**经过时为 1；电容接近开关 `CAP1` 任何零件经过都为 1。

1. 启停、急停要求同前（急停复位后要重新按启动）；
2. 金属件到达推杆前（`S1`）时，推杆 `P1` 把它推进金属料箱；塑料件放行到线尾；
3. 正确率 ≥ 98%，不碰撞、不卡件，每分钟至少 8 件。
""",
      hints=['电感开关在推杆上游约 0.9 m，零件间距大于 1.5 m：经过电感时记下"是金属"，推完后清掉。',
             '也可以用电容开关的上升沿作为"一个零件经过"的时刻，在这一刻读电感开关的值。'],
      ref_st="""PROGRAM SortMaterial
VAR
    RUN : BOOL;
    IS_METAL : BOOL;
    PUSH : BOOL;
    TRIG : R_TRIG;
END_VAR
""" + RUN_ST + """    C1_FWD := RUN;
    IF IND1 THEN
        IS_METAL := TRUE;          (* 金属件经过电感开关 *)
    END_IF;
    TRIG(CLK := S1);
    IF TRIG.Q THEN
        IF IS_METAL AND RUN THEN
            PUSH := TRUE;
        END_IF;
        IS_METAL := FALSE;          (* 每个零件到推杆前都清一次 *)
    END_IF;
    IF P1_FRONT OR NOT RUN THEN
        PUSH := FALSE;
    END_IF;
    P1_EXTEND := PUSH;
END_PROGRAM
""", ref_vars=[],
      ref_ld=RUN_LD + [R('输送带', NO('RUN'), COIL('C1_FWD')),
                       R('S1 上升沿 + 金属标志：推杆动作', PE('S1'), NO('IS_METAL'), NO('RUN'), SET('PUSH')),
                       R('推杆动作后清掉金属标志', NO('PUSH'), RST('IS_METAL')),
                       R('零件经过电感开关：置位金属标志', NO('IND1'), SET('IS_METAL')),
                       R('伸出到位或停机：缩回', PAR(NO('P1_FRONT'), NC('RUN')), RST('PUSH')),
                       R('推杆电磁阀', NO('PUSH'), COIL('P1_EXTEND'))],
      ld_vars=[V('RUN'), V('IS_METAL'), V('PUSH')],
      test={'duration': 192, 'steps': start_steps('C1_FWD') + [{'t': 180.0, 'snapshot': True}] + estop_steps(181.0, ['C1_FWD', 'P1_EXTEND'], 'C1_FWD')},
      rules=SORT_RULES,
      faults=[F('IND1', 'sensor_stuck_off', '金属件不被推出'), F('IND1', 'sensor_stuck_on', '所有零件都被推出'),
              F('CAP1', 'wire_break', '电容开关没有信号（如果程序用了它）'), F('P1', 'actuator_jam', '推杆不动'), F('S1', 'sensor_flicker', '偶尔多推')])

# ---------------------------------------------------------------- 6 按高度分拣
scene(id='s06_sort_height', level=6, name='按高度分拣（摆臂）',
      desc='测高传感器输出零件高度（mm），摆臂把高件导到旁边的输送线。',
      cell={'size': [8, 4], 'components': [
          C('E1', 'emitter', (-3.6, 0, EMIT), interval='uniform(7,9)', parts=[
              {'kind': 'box', 'color': 'orange', 'h': 0.3, 'w': 0.25, 'weight': 1},
              {'kind': 'box', 'color': 'blue', 'h': 0.15, 'w': 0.25, 'weight': 1}]),
          belt('C1', 0.0, 0, 7.6, speed=0.3, label='主输送带'),
          C('H1', 'height_sensor', (0.3, 0, 0.9), label='测高'),
          C('PA1', 'pivot_arm', (1.0, 0.33, 0.33), label='摆臂', length=1.1, angle=45, speed=180),
          belt('C2', 2.45, -0.65, 2.7, speed=0.3, label='高件输送带', height=0.2, W=0.7),
          C('S2', 'diffuse_sensor', (1.65, -0.28, 0.28), label='高件线光电', range=0.75),
          C('R_TALL', 'remover', (3.85, -0.65, 0), size=(0.4, 0.7), label='高件出口', accept={'min_h': 0.25}),
          C('R_LOW', 'remover', (3.85, 0, 0), size=(0.4, 0.6), label='矮件出口', accept={'max_h': 0.2}),
          *panel()]},
      task="""## 任务：按高度分拣

来料有高件（300 mm）和矮件（150 mm）。测高传感器 `H1` 输出零件高度（mm），没有零件时为 0。

1. 启停、急停同前；主输送带 C1 和高件输送带 C2 一起运行；
2. 高件到达前摆臂 `PA1` 摆出（`PA1_TURN` = 1），把高件导到 C2；高件到了 C2（光电 `S2` 检测到）后摆臂收回（如果后面还有高件在途就继续保持）；
3. 矮件经过时摆臂必须是收回状态；
4. 正确率 ≥ 98%，不碰撞、不卡件，每分钟至少 6 件。
""",
      hints=['用比较指令：H1 > 220 就是高件。', '高件在摆臂上要滑 2 s 左右，下一个零件可能已经到了测高点：用计数（在途高件数）比用一个标志可靠。'],
      ref_st="""PROGRAM SortHeight
VAR
    RUN : BOOL;
    N : INT := 0;           (* 已测到、还没到旁边输送线的高件数 *)
    TALL : R_TRIG;
    ARRIVE : R_TRIG;
END_VAR
""" + RUN_ST + """    C1_FWD := RUN;
    C2_FWD := RUN;
    TALL(CLK := H1 > 220);          (* 测到一个高件 *)
    ARRIVE(CLK := S2);              (* 一个高件到了旁边的线 *)
    IF TALL.Q THEN N := N + 1; END_IF;
    IF ARRIVE.Q AND N > 0 THEN N := N - 1; END_IF;
    IF NOT RUN THEN N := 0; END_IF;
    PA1_TURN := RUN AND N > 0;      (* 有高件在途就摆出 *)
END_PROGRAM
""", ref_vars=[],
      test={'duration': 222, 'steps': start_steps('C1_FWD') + [{'t': 210.0, 'snapshot': True}] + estop_steps(211.0, ['C1_FWD', 'C2_FWD', 'PA1_TURN'], 'C1_FWD')},
      rules=[{**r, 'value': 6} if r['key'] == 'throughput_per_min' else r for r in SORT_RULES],
      faults=[F('H1', 'wire_break', '测高值一直为 0，所有零件走主线'), F('S2', 'sensor_stuck_off', '摆臂摆出后不收回，矮件也被导走'),
              F('PA1', 'actuator_slow', '摆臂动作慢，高件来不及导走'), F('PA1', 'actuator_jam', '摆臂不动')])

# ---------------------------------------------------------------- 7 计数装箱
scene(id='s07_count_box', level=7, name='计数装箱',
      desc='每 5 个零件装一箱：计数器计数，装满后换箱。',
      cell={'size': [8, 4.4], 'components': [
          C('E1', 'emitter', (-3.6, 0, 0.72), interval='uniform(3,4)', parts=[{'kind': 'box', 'color': 'yellow', 'h': 0.12, 'w': 0.15}]),
          belt('C1', -1.0, 0, 5.6, speed=0.3, label='零件输送带', height=0.7),
          C('S1', 'diffuse_sensor', (1.75, 0.35, 0.78), label='落料计数光电'),
          C('E_BOX', 'emitter', (1.95, -1.65, EMIT), trigger='signal', parts=[{'kind': 'tote', 'color': 'blue', 'h': 0.3, 'w': 0.5}], label='空箱料仓'),
          belt('C2', 1.95, 0, 4.0, rot=90, speed=0.3, label='装箱输送带', W=0.7),
          C('S_BOX', 'diffuse_sensor', (2.45, 0.25, 0.4), -90, label='箱子到位光电', range=0.9),
          C('R_BOX', 'remover', (1.95, 2.0, 0), size=(0.8, 0.4), label='满箱出口', accept={'count': 5}),
          *panel(x0=-3.6, y=1.8, extra=[C('LAMP_FULL', 'lamp', (0, 0, 0), label='满箱', color='yellow')])]},
      task="""## 任务：计数装箱

零件从高处的输送带 C1 落进下面输送带 C2 上的周转箱。每箱装 **5 个**。

1. 启停、急停同前；
2. 开始时用 `E_BOX_RELEASE`（上升沿放一个空箱）放出空箱，C2 把箱子送到装箱位（光电 `S_BOX` 检测到）后停下；
3. C1 运行，光电 `S1` 每检测到一个零件掉落计数一次；第 5 个零件**完全掉进箱子**（S1 信号消失）后 C1 立即停止，满箱灯亮；
4. 然后放出下一个空箱、C2 运行：满箱被送走（`S_BOX` 先变 0），新空箱到位（`S_BOX` 再变 1）后 C2 停止，计数清零，C1 继续；
5. 每箱正好 5 个，不掉件、不碰撞。
""",
      hints=['用 CTU 计数器：CU 接 S1，PV = 5；用状态机（CASE）分"等箱子 / 装箱 / 换箱"几个步骤。',
             '第 5 个零件挡住 S1 的那一刻它还在 C1 上，等 S1 的下降沿再停 C1。'],
      ref_st="""PROGRAM CountBox
VAR
    RUN : BOOL;
    STEP : INT := 0;        (* 0 放空箱  1 空箱到位中  2 装箱  3 等满箱离开  4 等新箱到位 *)
    CNT : CTU;
    S1_FALL : F_TRIG;
    BOX_RISE : R_TRIG;
    BOX_FALL : F_TRIG;
    REL : BOOL;
END_VAR
""" + RUN_ST + """    S1_FALL(CLK := S1);
    BOX_RISE(CLK := S_BOX);
    BOX_FALL(CLK := S_BOX);
    CNT(CU := S1 AND STEP = 2, R := STEP <> 2, PV := 5);
    REL := FALSE;
    CASE STEP OF
        0:  IF RUN THEN REL := TRUE; STEP := 1; END_IF;          (* 放第一个空箱 *)
        1:  IF S_BOX THEN STEP := 2; END_IF;                       (* 空箱到装箱位 *)
        2:  IF CNT.Q AND S1_FALL.Q THEN STEP := 3; REL := TRUE; END_IF;   (* 第 5 个零件落下：放下一个空箱 *)
        3:  IF BOX_FALL.Q THEN STEP := 4; END_IF;                  (* 满箱离开光电 *)
        4:  IF BOX_RISE.Q THEN STEP := 2; END_IF;                  (* 新空箱到位 *)
    END_CASE;
    E_BOX_RELEASE := REL;
    C1_FWD := RUN AND STEP = 2 AND NOT (CNT.Q AND NOT S1);
    C2_FWD := RUN AND (STEP = 1 OR STEP = 3 OR STEP = 4);
    LAMP_FULL := STEP = 3 OR STEP = 4;
END_PROGRAM
""", ref_vars=[],
      ref_ld=RUN_LD + [
          R('计数器复位信号：不在装箱步（2）时计数清零', CMP('STEP', '<>', 2), COIL('CNT_R')),
          R('计数：装箱步里 S1 每检测到一个零件加 1，计满 5 个 CNT.Q = 1', STEP_IS(2), NO('S1'),
            TMR('CTU', 'CNT', R='CNT_R', PV=5)),
          R('放空箱（一个扫描周期的脉冲）：启动时放第一个空箱，第 5 个零件落下时放下一个；条件和下面的步转换一样，所以写在步转换前面',
            PAR([STEP_IS(0), NO('RUN')], [STEP_IS(2), NO('CNT.Q'), NE('S1')]), COIL('E_BOX_RELEASE')),
          R('步 0 → 1：按启动后放出第一个空箱', STEP_IS(0), NO('RUN'), MOVE(1, 'STEP')),
          R('步 1 → 2：空箱到装箱位（S_BOX）', STEP_IS(1), NO('S_BOX'), MOVE(2, 'STEP')),
          R('步 2 → 3：装满 5 个，第 5 个零件完全掉进箱子（S1 下降沿）', STEP_IS(2), NO('CNT.Q'), NE('S1'), MOVE(3, 'STEP')),
          R('步 3 → 4：满箱离开光电（S_BOX 下降沿）', STEP_IS(3), NE('S_BOX'), MOVE(4, 'STEP')),
          R('步 4 → 2：新空箱到位（S_BOX 上升沿）', STEP_IS(4), PE('S_BOX'), MOVE(2, 'STEP')),
          R('零件输送带 C1：装箱步里运行；装满 5 个并且第 5 个零件已经掉下去（S1 = 0）就停', NO('RUN'), STEP_IS(2), PAR(NC('CNT.Q'), NO('S1')),
            COIL('C1_FWD')),
          R('装箱输送带 C2：送空箱（步 1）、送走满箱并等新箱（步 3、4）', NO('RUN'), PAR(STEP_IS(1), STEP_IS(3), STEP_IS(4)), COIL('C2_FWD')),
          R('满箱灯', PAR(STEP_IS(3), STEP_IS(4)), COIL('LAMP_FULL'))],
      ld_vars=[V('RUN'), V('STEP', 'INT', 0, '步号：0 放空箱  1 空箱到位中  2 装箱  3 等满箱离开  4 等新箱到位'),
               V('CNT_R', comment='计数器复位信号')],
      test={'duration': 186, 'steps': start_steps('LAMP_RUN') + [{'t': 175.0, 'snapshot': True}] + estop_steps(176.0, ['C1_FWD', 'C2_FWD'], 'LAMP_RUN')},
      rules=[{'key': 'bins.R_BOX.ok', 'label': '装满 5 个的箱数', 'op': '>=', 'value': 5, 'weight': 35},
             {'key': 'sorted_wrong', 'label': '数量不对的箱子', 'op': '==', 'value': 0, 'weight': 20},
             {'key': 'dropped', 'label': '掉件数', 'op': '==', 'value': 0, 'weight': 10},
             {'key': 'collisions', 'label': '碰撞次数', 'op': '==', 'value': 0, 'weight': 10}] + STD_RULES,
      faults=[F('S1', 'sensor_flicker', '计数偏多，箱子没满就换箱'), F('S1', 'sensor_stuck_off', '一直不换箱，零件越堆越高'),
              F('S_BOX', 'sensor_stuck_on', 'C2 不动或箱子不停'), F('C2', 'motor_overload', '满箱送不走')])

# ---------------------------------------------------------------- 8 定时放料
scene(id='s08_timed_feed', level=8, name='定时放料与工位停留',
      desc='料仓每 6 s 放一件；零件在加工工位被挡停挡住加工 3 s 后放行。',
      cell={'size': [8, 4], 'components': [
          C('E1', 'emitter', (-3.6, 0, EMIT), trigger='signal', label='料仓', parts=[{'kind': 'part', 'color': 'grey', 'material': 'metal', 'h': 0.15, 'w': 0.25}]),
          belt('C1', 0.0, 0, 7.6, speed=0.3, label='输送带'),
          C('ST1', 'stopper', (0.5, 0, 0), label='工位挡停', width=0.6),
          C('S1', 'diffuse_sensor', (0.46, 0.35, 0.32), label='工位到位光电'),
          C('R1', 'remover', (3.85, 0, 0), size=(0.4, 0.9), label='出口'),
          *panel(extra=[C('LAMP_WORK', 'lamp', (0, 0, 0), label='加工中', color='yellow')])]},
      task="""## 任务：定时放料与工位停留

1. 启停、急停同前；运行时每 **6 s** 让料仓放一件（`E1_RELEASE` 的上升沿放一件）；
2. 挡停 `ST1` 平时升起（`ST1_RAISE` = 1），零件到工位（`S1` = 1）后**停留至少 3 s**（模拟加工），加工中灯亮；
3. 加工完挡停落下放行，零件离开后再升起，等下一件；挡停升起时上面不能有零件（否则顶到零件记碰撞）；
4. 每分钟至少 8 件，放料间隔不小于 5.5 s；零件之间不能追尾、不能碰撞。
""",
      hints=['用一个 TON 自己复位做 6 s 脉冲：T1(IN := RUN AND NOT T1.Q, PT := T#6S)，T1.Q 就是每 6 s 一个扫描周期的脉冲。',
             '挡停落下 1 s 后再升起，零件已经走过挡板。'],
      ref_st="""PROGRAM TimedFeed
VAR
    RUN : BOOL;
    FEED : TON;                 (* 6 s 放料脉冲 *)
    WORK : TON;                 (* 加工计时 *)
    PASS : TON;                 (* 放行计时 *)
    HOLD : BOOL := TRUE;        (* 挡停升起 *)
END_VAR
""" + RUN_ST + """    C1_FWD := RUN;
    FEED(IN := RUN AND NOT FEED.Q, PT := T#6S);
    E1_RELEASE := FEED.Q;
    (* 零件到工位：加工 3.2 s *)
    WORK(IN := S1 AND HOLD, PT := T#3200MS);
    LAMP_WORK := S1 AND HOLD;
    IF WORK.Q THEN
        HOLD := FALSE;          (* 加工完：落下放行 *)
    END_IF;
    PASS(IN := NOT HOLD, PT := T#1S);
    IF PASS.Q THEN
        HOLD := TRUE;           (* 1 s 后零件已经走过挡板，重新升起 *)
    END_IF;
    ST1_RAISE := HOLD;
END_PROGRAM
""", ref_vars=[],
      test={'duration': 192, 'steps': start_steps('C1_FWD') + [{'t': 180.0, 'snapshot': True}] + estop_steps(181.0, ['C1_FWD', 'E1_RELEASE'], 'C1_FWD')},
      rules=[{'key': 'emit_min_gap.E1', 'label': '最小放料间隔 s', 'op': '>=', 'value': 5.5, 'weight': 15},
             {'key': 'dwell_min.ST1', 'label': '工位最短停留 s', 'op': '>=', 'value': 3.0, 'weight': 25},
             {'key': 'throughput_per_min', 'label': '每分钟产出', 'op': '>=', 'value': 8, 'weight': 15},
             {'key': 'collisions', 'label': '碰撞次数', 'op': '==', 'value': 0, 'weight': 10},
             {'key': 'part_contacts', 'label': '零件追尾次数', 'op': '==', 'value': 0, 'weight': 10}] + STD_RULES,
      faults=[F('S1', 'sensor_stuck_off', '零件一直被挡在工位不放行'), F('S1', 'sensor_flicker', '加工时间被打断，停留不足 3 s'),
              F('ST1', 'actuator_jam', '挡停不动作'), F('E1', 'wire_break', '料仓不放料')])

# ---------------------------------------------------------------- 9 码垛
scene(id='s09_palletize', level=9, name='码垛（伺服取放）',
      desc='两轴伺服取放机械手把箱子码到托盘上：一层 3 个，码 2 层。',
      cell={'size': [8, 4.4], 'components': [
          C('E1', 'emitter', (-3.6, 0, EMIT), interval='8', max=6, parts=[{'kind': 'box', 'color': 'orange', 'h': 0.2, 'w': 0.25}]),
          belt('C1', -1.3, 0, 5.0, speed=0.3, label='来料输送带'),
          C('ST1', 'stopper', (1.13, 0, 0), label='端头挡块', normally_up=True),
          C('S1', 'diffuse_sensor', (1.0, 0.35, BEAM), label='取料位光电'),
          C('PP1', 'pick_place', (1.0, 0, 0), -90, label='取放机械手', mode='servo', x_stroke=1.6, z_stroke=0.9, z_top=1.1, x_speed=0.8, z_speed=0.5),
          C('PL1', 'pallet', (1.0, -1.15, 0), size=(0.5, 1.0), label='托盘', height=0.3),
          *panel(x0=-3.6, y=1.8)]},
      task="""## 任务：码垛

机械手 `PP1` 有水平轴 X（朝托盘方向，0–1600 mm）和垂直轴 Z（向下，0–900 mm），吸盘 `PP1_GRIP`。
输出 `PP1_X_SET` / `PP1_Z_SET` 是目标位置（mm），到位后 `PP1_X_AT` / `PP1_Z_AT` 为 1（Z 向下碰到东西时也会停下并给出到位）。

1. 启停、急停同前；来料一共 6 箱；
2. 箱子到取料位（`S1`）后：Z 下降吸住箱子 → 升到顶 → X 移到放料位 → Z 下降放到托盘上 → 松开 → 升到顶 → X 回取料位；
3. 托盘上一层放 3 个（X = 850、1150、1450 mm），放满一层后放第二层，共 2 层 6 个；
4. **先升到顶再平移**（否则撞上别的箱子记碰撞）；不能在高处松开（摔箱）；6 个箱子都要放在托盘范围内，不能掉件。
""",
      hints=['用 CASE 状态机，每个动作一个步骤，等到位信号再进下一步。', 'Z 目标直接给 900，碰到箱子/托盘就会停下并给出到位，不用算每层的高度。',
             '第 N 个箱子的 X 位置：850 + (N MOD 3) * 300。'],
      ref_st="""PROGRAM Palletize
VAR
    RUN : BOOL;
    STEP : INT := 0;
    N : INT := 0;           (* 已码箱数 *)
    XP : INT := 0;          (* 本次放料 X *)
    TM : TON;
END_VAR
""" + RUN_ST + """    C1_FWD := RUN;
    TM(IN := STEP = 3 OR STEP = 8, PT := T#300MS);
    CASE STEP OF
        0:  PP1_X_SET := 0; PP1_Z_SET := 0;
            IF RUN AND S1 AND PP1_X_AT AND PP1_Z_AT AND N < 6 THEN STEP := 1; END_IF;
        1:  PP1_Z_SET := 900; STEP := 2;                               (* 下降到箱顶 *)
        2:  IF PP1_Z_AT THEN PP1_GRIP := TRUE; STEP := 3; END_IF;
        3:  IF PP1_GRIPPED AND TM.Q THEN PP1_Z_SET := 0; STEP := 4; END_IF;
        4:  IF PP1_Z_AT AND PP1_Z_POS < 5 THEN
                XP := 850 + (N MOD 3) * 300;
                PP1_X_SET := XP; STEP := 5;
            END_IF;
        5:  IF PP1_X_AT AND PP1_X_POS = XP THEN PP1_Z_SET := 900; STEP := 6; END_IF;
        6:  STEP := 7;
        7:  IF PP1_Z_AT THEN PP1_GRIP := FALSE; STEP := 8; END_IF;    (* 放下 *)
        8:  IF TM.Q THEN PP1_Z_SET := 0; STEP := 9; END_IF;
        9:  IF PP1_Z_AT AND PP1_Z_POS < 5 THEN PP1_X_SET := 0; STEP := 10; END_IF;
        10: IF PP1_X_AT AND PP1_X_POS = 0 THEN N := N + 1; STEP := 0; END_IF;
    END_CASE;
END_PROGRAM
""", ref_vars=[],
      ref_ld=RUN_LD + [
          R('本周期步号：先把步号存进 CUR，下面的步都按 CUR 判断，一个扫描周期最多走一步（和 CASE 一样）。'
            '步 1、6 要等一个周期，让机械手先收到新的目标位置，到位信号刷新了再判断', MOVE('STEP', 'CUR')),
          R('来料输送带', NO('RUN'), COIL('C1_FWD')),
          R('吸住 / 松开后等 0.3 s（步 3、8）', PAR(STEP_IS(3, 'CUR'), STEP_IS(8, 'CUR')), TMR('TON', 'TM', PT='T#300MS')),
          R('步 0 原位：X、Z 目标都给 0', STEP_IS(0, 'CUR'), MOVE(0, 'PP1_X_SET'), MOVE(0, 'PP1_Z_SET')),
          R('步 0 → 1：运行中、取料位有箱子、机械手在原位、还没码满 6 个', STEP_IS(0, 'CUR'), NO('RUN'), NO('S1'), NO('PP1_X_AT'), NO('PP1_Z_AT'),
            CMP('N', '<', 6), MOVE(1, 'STEP')),
          R('步 1 → 2：Z 下降到箱顶（目标给 900，碰到箱子就停）', STEP_IS(1, 'CUR'), MOVE(900, 'PP1_Z_SET'), MOVE(2, 'STEP')),
          R('步 2 → 3：Z 到位，吸盘吸住', STEP_IS(2, 'CUR'), NO('PP1_Z_AT'), MOVE(3, 'STEP'), SET('PP1_GRIP')),
          R('步 3 → 4：吸住 0.3 s 后 Z 升到顶', STEP_IS(3, 'CUR'), NO('PP1_GRIPPED'), NO('TM.Q'), MOVE(0, 'PP1_Z_SET'), MOVE(4, 'STEP')),
          R('步 4 → 5：Z 到顶（< 5 mm）后才平移：放料位 XP = 850 + (N MOD 3) × 300', STEP_IS(4, 'CUR'), NO('PP1_Z_AT'), CMP('PP1_Z_POS', '<', 5),
            MATH('MOD', 'N', 3, 'XP'), MATH('MUL', 'XP', 300, 'XP'), MATH('ADD', 'XP', 850, 'XP'), MOVE('XP', 'PP1_X_SET'), MOVE(5, 'STEP')),
          R('步 5 → 6：X 到放料位，Z 下降（碰到托盘或下层箱子就停）', STEP_IS(5, 'CUR'), NO('PP1_X_AT'), CMP('PP1_X_POS', '=', 'XP'),
            MOVE(900, 'PP1_Z_SET'), MOVE(6, 'STEP')),
          R('步 6 → 7：等一个周期', STEP_IS(6, 'CUR'), MOVE(7, 'STEP')),
          R('步 7 → 8：Z 到位，松开吸盘', STEP_IS(7, 'CUR'), NO('PP1_Z_AT'), MOVE(8, 'STEP'), RST('PP1_GRIP')),
          R('步 8 → 9：松开 0.3 s 后 Z 升到顶', STEP_IS(8, 'CUR'), NO('TM.Q'), MOVE(0, 'PP1_Z_SET'), MOVE(9, 'STEP')),
          R('步 9 → 10：Z 到顶后 X 回取料位', STEP_IS(9, 'CUR'), NO('PP1_Z_AT'), CMP('PP1_Z_POS', '<', 5), MOVE(0, 'PP1_X_SET'), MOVE(10, 'STEP')),
          R('步 10 → 0：X 回到 0，码好一个，箱数加 1', STEP_IS(10, 'CUR'), NO('PP1_X_AT'), CMP('PP1_X_POS', '=', 0), MATH('ADD', 'N', 1, 'N'),
            MOVE(0, 'STEP'))],
      ld_vars=[V('RUN'), V('STEP', 'INT', 0, '步号'), V('CUR', 'INT', 0, '本周期开始时的步号'), V('N', 'INT', 0, '已码箱数'),
               V('XP', 'INT', 0, '本次放料 X')],
      test={'duration': 112, 'steps': start_steps('C1_FWD') + [{'t': 100.0, 'snapshot': True}] + estop_steps(101.0, ['C1_FWD'], 'C1_FWD')},
      rules=[{'key': 'pallets.PL1.count', 'label': '托盘上的箱数', 'op': '==', 'value': 6, 'weight': 30},
             {'key': 'pallets.PL1.layers', 'label': '码垛层数', 'op': '==', 'value': 2, 'weight': 10},
             {'key': 'pallets.PL1.inside', 'label': '都码在托盘范围内', 'op': '==', 'value': True, 'weight': 5},
             {'key': 'collisions', 'label': '碰撞次数', 'op': '==', 'value': 0, 'weight': 15},
             {'key': 'hard_drops', 'label': '高处摔落次数', 'op': '==', 'value': 0, 'weight': 10},
             {'key': 'dropped', 'label': '掉件数', 'op': '==', 'value': 0, 'weight': 5}] + STD_RULES,
      faults=[F('S1', 'sensor_stuck_off', '机械手一直不去取料'), F('PP1', 'actuator_slow', '机械手动作明显变慢'),
              F('PP1', 'actuator_jam', '机械手不动，到位信号不来'), F('C1', 'motor_overload', '来料停止')])

# ---------------------------------------------------------------- 10 转台分流
scene(id='s10_turntable', level=10, name='转台分流',
      desc='零件进转台后：蓝色直行，绿色转 90° 送到侧线。练习单件分离和顺序控制。',
      cell={'size': [8, 4.4], 'components': [
          C('E1', 'emitter', (-3.6, 0, EMIT), interval='uniform(7,9)', parts=[{'kind': 'box', 'color': 'blue', 'h': 0.2, 'w': 0.25, 'weight': 1},
                                                                              {'kind': 'box', 'color': 'green', 'h': 0.2, 'w': 0.25, 'weight': 1}]),
          belt('C1', -1.575, 0, 4.45, speed=0.3, label='进料输送带'),
          C('ST1', 'stopper', (0.3, 0, 0), label='分离挡停'),
          C('V1', 'vision_sensor', (0.5, 0, 0.9), label='颜色识别', radius=0.12),
          C('S_ST', 'diffuse_sensor', (0.6, 0.35, BEAM), label='过挡停光电'),
          C('T1', 'turntable', (1.1, 0, 0), size=(0.9, 0.9), label='转台', angle=-90, speed=90, roll_speed=0.3),
          belt('C2', 2.6, 0, 2.1, speed=0.3, label='直行输送带'),
          belt('C3', 1.1, -1.25, 1.6, rot=-90, speed=0.3, label='侧线输送带'),
          C('R_BLUE', 'remover', (3.85, 0, 0), size=(0.4, 0.9), label='蓝色出口', accept={'color': 'blue'}),
          C('R_GREEN', 'remover', (1.1, -2.1, 0), size=(0.9, 0.3), label='绿色出口', accept={'color': 'green'}),
          *panel(x0=-3.6, y=1.8)]},
      task="""## 任务：转台分流

1. 启停、急停同前；
2. 分离挡停 `ST1` 平时升起挡住来料；转台空闲（在 0° 位且台上没有零件）时落下放行**一个**零件，零件刚过挡板（`S_ST` = 1）就升起挡住后面的零件；视觉 `V1` 装在挡停和转台之间，只看得到刚放行的那个零件；
3. 零件进转台（台面滚筒 `T1_ROLL_FWD` 正转），到台面中央（`T1_PART`）后停滚筒：
   - 蓝色：滚筒正转，送到直行输送带 C2；
   - 绿色：转台转到 -90°（`T1_TURN`，到位 `T1_TURNED`），滚筒正转送到侧线 C3，然后转回 0°；
4. 转台转动时台面上的零件必须完全在台面上；正确率 ≥ 98%，不碰撞、不卡件，每分钟至少 6 件。
""",
      hints=['零件放行后经过 V1 时记下是不是绿色，回到等料步骤时清掉。', '零件到台面中央后滚筒再转 0.4 s 让它对中；离开台面（T1_PART 变 0）后再等 1.5 s 才转回。'],
      ref_st="""PROGRAM Turntable
VAR
    RUN : BOOL;
    STEP : INT := 0;    (* 0 等料  1 放行  2 进台  3 对中  4 转向  5 出料  6 回位 *)
    GREEN : BOOL;       (* 台上零件是绿色 *)
    TC : TON;           (* 对中 *)
    TL : TON;           (* 离台 *)
END_VAR
""" + RUN_ST + """    C1_FWD := RUN;
    C2_FWD := RUN;
    C3_FWD := RUN;
    TC(IN := STEP = 3, PT := T#400MS);
    TL(IN := STEP = 5 AND NOT T1_PART, PT := T#1500MS);
    CASE STEP OF
        0:  GREEN := FALSE;
            IF RUN AND T1_HOME AND NOT T1_PART THEN STEP := 1; END_IF;
        1:  IF V1_DETECT AND V1_CODE = 2 THEN GREEN := TRUE; END_IF;
            IF S_ST THEN STEP := 2; END_IF;                             (* 零件刚过挡板 *)
        2:  IF V1_DETECT AND V1_CODE = 2 THEN GREEN := TRUE; END_IF;
            IF T1_PART THEN STEP := 3; END_IF;
        3:  IF TC.Q THEN
                IF GREEN THEN STEP := 4; ELSE STEP := 5; END_IF;
            END_IF;
        4:  IF T1_TURNED THEN STEP := 5; END_IF;
        5:  IF TL.Q THEN STEP := 6; END_IF;
        6:  IF T1_HOME THEN STEP := 0; END_IF;
    END_CASE;
    ST1_RAISE := NOT (STEP = 1);
    T1_TURN := RUN AND (STEP = 4 OR STEP = 5) AND GREEN;
    T1_ROLL_FWD := RUN AND (STEP = 1 OR STEP = 2 OR (STEP = 3 AND NOT TC.Q) OR STEP = 5);
END_PROGRAM
""", ref_vars=[],
      test={'duration': 222, 'steps': start_steps('C1_FWD') + [{'t': 210.0, 'snapshot': True}] + estop_steps(211.0, ['C1_FWD', 'C2_FWD', 'C3_FWD', 'T1_ROLL_FWD'], 'C1_FWD')},
      rules=[{**r, 'value': 6} if r['key'] == 'throughput_per_min' else r for r in SORT_RULES],
      faults=[F('S_ST', 'sensor_stuck_off', '挡停落下后不升起，零件一个接一个冲进转台'), F('T1', 'actuator_slow', '转台转得很慢'),
              F('T1', 'actuator_jam', '转台不转，T1_TURNED 不来'), F('V1', 'wire_break', '所有零件都直行')])

# ---------------------------------------------------------------- 11 升降机两层
scene(id='s11_lift', level=11, name='升降机两层输送',
      desc='下层输送带把零件送上升降台，升到上层后送到上层输送带。',
      cell={'size': [8, 4], 'components': [
          C('E1', 'emitter', (-3.6, 0, EMIT), interval='uniform(9,11)', parts=[{'kind': 'box', 'color': 'blue', 'h': 0.2, 'w': 0.25, 'weight': 2},
                                                                               {'kind': 'box', 'color': 'red', 'h': 0.2, 'w': 0.25, 'weight': 1}]),
          belt('C1', -1.6, 0, 4.4, speed=0.3, label='下层输送带'),
          C('L1', 'lift', (1.0, 0, 0), size=(0.8, 0.7), label='升降台', height=0.25, z_high=1.0, speed=0.4, roll_speed=0.3),
          belt('C2', 2.6, 0, 2.4, speed=0.3, label='上层输送带', height=1.0),
          C('S_TOP', 'diffuse_sensor', (1.9, 0.35, 1.1), label='上层入口光电'),
          C('R1', 'remover', (3.85, 0, 0.95), size=(0.4, 0.8), label='上层出口'),
          *panel()]},
      task="""## 任务：升降机两层输送

1. 启停、急停同前；上层输送带 C2 一直运行；
2. 升降台 `L1` 在下位（`L1_BOTTOM`）时，下层输送带 C1 和台面滚筒运行，把零件送上台面；
3. 零件到台面中央（`L1_PART`）后：C1 停止、滚筒停止、升降台上升（`L1_UP`）；
4. 到上位（`L1_TOP`）后滚筒正转把零件送到 C2；上层入口光电 `S_TOP` 检测到零件后，升降台下降回下位；
5. 升降台升降时零件必须完全在台面上（否则记碰撞），不能有零件卡在台边（卡件），不能掉件；评分测试时段内至少送到上层出口 15 件（每分钟约 5 件）。
""",
      hints=['升降台不在下位时 C1 一定要停，否则零件会顶在台子侧面（卡件）。'],
      ref_st="""PROGRAM Lift
VAR
    RUN : BOOL;
    STEP : INT := 0;    (* 0 接料  1 对中  2 上升  3 出料  4 下降 *)
    TM : TON;
END_VAR
""" + RUN_ST + """    C2_FWD := RUN;
    TM(IN := STEP = 1, PT := T#600MS);
    CASE STEP OF
        0:  IF L1_PART THEN STEP := 1; END_IF;
        1:  IF TM.Q THEN STEP := 2; END_IF;
        2:  IF L1_TOP THEN STEP := 3; END_IF;
        3:  IF S_TOP THEN STEP := 4; END_IF;
        4:  IF L1_BOTTOM THEN STEP := 0; END_IF;
    END_CASE;
    C1_FWD := RUN AND STEP = 0 AND L1_BOTTOM;
    L1_ROLL_FWD := RUN AND ((STEP = 0 AND L1_BOTTOM) OR STEP = 1 OR STEP = 3);
    L1_UP := STEP = 2 OR STEP = 3;
END_PROGRAM
""", ref_vars=[],
      test={'duration': 222, 'steps': start_steps('C2_FWD') + [{'t': 210.0, 'snapshot': True}] + estop_steps(211.0, ['C1_FWD', 'C2_FWD', 'L1_ROLL_FWD'], 'C2_FWD')},
      rules=[{'key': 'removed', 'label': '送到上层出口的件数', 'op': '>=', 'value': 15, 'weight': 30},
             {'key': 'collisions', 'label': '碰撞次数', 'op': '==', 'value': 0, 'weight': 20},
             {'key': 'jams', 'label': '卡件次数', 'op': '==', 'value': 0, 'weight': 15},
             {'key': 'dropped', 'label': '掉件数', 'op': '==', 'value': 0, 'weight': 10}] + STD_RULES,
      faults=[F('L1', 'actuator_slow', '升降台很慢，下层零件堆积'), F('S_TOP', 'sensor_stuck_off', '升降台停在上位不下来'),
              F('L1', 'wire_break', '升降台不动作')])

# ---------------------------------------------------------------- 12 取放机械手
scene(id='s12_pick_place', level=12, name='气动取放机械手',
      desc='两位气缸驱动的取放机械手把零件从一条线搬到另一条线：经典的顺序控制。',
      cell={'size': [8, 4], 'components': [
          C('E1', 'emitter', (-3.6, 0, EMIT), interval='uniform(9,11)', parts=[{'kind': 'part', 'color': 'grey', 'material': 'metal', 'h': 0.2, 'w': 0.25}]),
          belt('C1', -1.4, 0, 4.8, speed=0.3, label='来料输送带'),
          C('ST1', 'stopper', (0.93, 0, 0), label='端头挡块', normally_up=True),
          C('S1', 'diffuse_sensor', (0.8, 0.35, BEAM), label='取料位光电'),
          C('PP1', 'pick_place', (0.8, 0, 0), -90, label='取放机械手', mode='pneumatic', x_stroke=1.2, z_stroke=0.65, z_top=1.1, x_speed=0.8, z_speed=0.5),
          belt('C2', 1.95, -1.2, 3.9, speed=0.3, label='出料输送带'),
          C('R1', 'remover', (3.85, -1.2, 0), size=(0.3, 0.8), label='出口'),
          *panel()]},
      task="""## 任务：气动取放机械手

机械手 `PP1` 有两个两位气缸：水平 `PP1_X_EXT`（伸出到出料线上方），垂直 `PP1_Z_DOWN`（下降），吸盘 `PP1_GRIP`；
到位信号 `PP1_X_BACK` / `PP1_X_FRONT` / `PP1_Z_TOP` / `PP1_Z_BOTTOM`（下降碰到零件也算到底），吸住 `PP1_GRIPPED`。

1. 启停、急停同前；
2. 零件到取料位（`S1`）后：下降 → 吸取 → 上升 → 伸出 → 下降 → 松开 → 上升 → 缩回，回到原位等下一件；
3. **必须上升到位后才能平移**（否则撞到零件/输送带记碰撞）；必须下降到位后才能松开（否则摔件）；
4. 不能掉件；评分测试时段内至少搬运 15 件（每分钟约 5 件）。
""",
      hints=['典型的步进顺序控制：每一步等上一步的到位信号。', '松开吸盘后等 0.3 s 再上升。'],
      ref_st="""PROGRAM PickPlace
VAR
    RUN : BOOL;
    STEP : INT := 0;
    TM : TON;
END_VAR
""" + RUN_ST + """    C1_FWD := RUN;
    C2_FWD := RUN;
    TM(IN := STEP = 2 OR STEP = 6, PT := T#300MS);
    CASE STEP OF
        0: IF RUN AND S1 AND PP1_X_BACK AND PP1_Z_TOP THEN STEP := 1; END_IF;
        1: IF PP1_Z_BOTTOM THEN STEP := 2; END_IF;          (* 下降到零件 *)
        2: IF PP1_GRIPPED AND TM.Q THEN STEP := 3; END_IF;    (* 吸住 *)
        3: IF PP1_Z_TOP THEN STEP := 4; END_IF;             (* 上升 *)
        4: IF PP1_X_FRONT THEN STEP := 5; END_IF;           (* 伸出 *)
        5: IF PP1_Z_BOTTOM THEN STEP := 6; END_IF;          (* 下降到出料线 *)
        6: IF TM.Q THEN STEP := 7; END_IF;                   (* 松开 *)
        7: IF PP1_Z_TOP THEN STEP := 8; END_IF;             (* 上升 *)
        8: IF PP1_X_BACK THEN STEP := 0; END_IF;            (* 缩回 *)
    END_CASE;
    PP1_Z_DOWN := STEP = 1 OR STEP = 2 OR STEP = 5 OR STEP = 6;
    PP1_GRIP := STEP >= 2 AND STEP <= 5;
    PP1_X_EXT := STEP >= 4 AND STEP <= 7;
END_PROGRAM
""", ref_vars=[],
      ref_ld=RUN_LD + [
          R('来料、出料输送带', NO('RUN'), PAR(COIL('C1_FWD'), COIL('C2_FWD'))),
          R('吸取 / 松开后等 0.3 s（步 2、6）', PAR(STEP_IS(2), STEP_IS(6)), TMR('TON', 'TM', PT='T#300MS')),
          R('步 0 → 1：运行中、取料位有零件、机械手在原位（缩回、上升到位）', STEP_IS(0), NO('RUN'), NO('S1'), NO('PP1_X_BACK'), NO('PP1_Z_TOP'),
            MOVE(1, 'STEP')),
          R('步 1 → 2：下降到零件', STEP_IS(1), NO('PP1_Z_BOTTOM'), MOVE(2, 'STEP')),
          R('步 2 → 3：吸住 0.3 s', STEP_IS(2), NO('PP1_GRIPPED'), NO('TM.Q'), MOVE(3, 'STEP')),
          R('步 3 → 4：上升到位', STEP_IS(3), NO('PP1_Z_TOP'), MOVE(4, 'STEP')),
          R('步 4 → 5：伸出到位', STEP_IS(4), NO('PP1_X_FRONT'), MOVE(5, 'STEP')),
          R('步 5 → 6：下降到出料线', STEP_IS(5), NO('PP1_Z_BOTTOM'), MOVE(6, 'STEP')),
          R('步 6 → 7：松开 0.3 s', STEP_IS(6), NO('TM.Q'), MOVE(7, 'STEP')),
          R('步 7 → 8：上升到位', STEP_IS(7), NO('PP1_Z_TOP'), MOVE(8, 'STEP')),
          R('步 8 → 0：缩回到位，回到原位', STEP_IS(8), NO('PP1_X_BACK'), MOVE(0, 'STEP')),
          R('垂直气缸下降：步 1、2（取料）和步 5、6（放料）', PAR(STEP_IS(1), STEP_IS(2), STEP_IS(5), STEP_IS(6)), COIL('PP1_Z_DOWN')),
          R('吸盘：步 2–5 吸住', CMP('STEP', '>=', 2), CMP('STEP', '<=', 5), COIL('PP1_GRIP')),
          R('水平气缸伸出：步 4–7', CMP('STEP', '>=', 4), CMP('STEP', '<=', 7), COIL('PP1_X_EXT'))],
      ld_vars=[V('RUN'), V('STEP', 'INT', 0, '步号')],
      test={'duration': 192, 'steps': start_steps('C1_FWD') + [{'t': 180.0, 'snapshot': True}] + estop_steps(181.0, ['C1_FWD', 'C2_FWD'], 'C1_FWD')},
      rules=[{'key': 'removed', 'label': '搬运完成件数', 'op': '>=', 'value': 15, 'weight': 30},
             {'key': 'collisions', 'label': '碰撞次数', 'op': '==', 'value': 0, 'weight': 20},
             {'key': 'hard_drops', 'label': '高处摔落次数', 'op': '==', 'value': 0, 'weight': 15},
             {'key': 'dropped', 'label': '掉件数', 'op': '==', 'value': 0, 'weight': 10}] + STD_RULES,
      faults=[F('PP1', 'actuator_slow', '机械手动作慢'), F('S1', 'sensor_stuck_off', '机械手不去取料'),
              F('PP1', 'actuator_jam', '机械手停在半路，到位信号不来'), F('C2', 'motor_overload', '出料线不动，零件堆在放料位')])

# ---------------------------------------------------------------- 13 立库出入库
scene(id='s13_asrs', level=13, name='立体仓库出入库',
      desc='堆垛机把入库口的托盘存进货架，按出库按钮把最早入库的托盘送到出库口。',
      cell={'size': [8, 4.4], 'components': [
          C('RK1', 'rack', (0.0, -0.85, 0), size=(3.2, 0.6), label='货架', cols=4, rows=3, cell_h=0.5, base=0.3),
          C('SC1', 'stacker_crane', (-2.4, 0, 0), 0, size=(4.8, 0.5), label='堆垛机', travel=4.8, rack='RK1', fork_stroke=0.85, fork_speed=0.5,
            x_speed=1.0, z_speed=0.6, station_in=[0.3, 0.21], station_out=[4.5, 0.21]),
          C('E_IN', 'emitter', (-2.1, 1.75, EMIT), interval='uniform(24,28)', max=6, label='入库来料', start_delay=2,
            parts=[{'kind': 'pallet', 'color': 'blue', 'h': 0.25, 'w': 0.45, 'weight': 1}, {'kind': 'pallet', 'color': 'orange', 'h': 0.25, 'w': 0.45, 'weight': 1}]),
          belt('C_IN', -2.1, 1.25, 1.3, rot=-90, speed=0.3, label='入库输送带', W=0.6),
          C('ST_IN', 'stopper', (-2.1, 0.6, 0), -90, label='入库口挡块', normally_up=True),
          C('S_IN', 'diffuse_sensor', (-2.45, 0.85, BEAM), 90, label='入库口光电', range=0.8),
          belt('C_OUT', 2.1, 1.25, 1.3, rot=90, speed=0.3, label='出库输送带', W=0.6),
          C('R_OUT', 'remover', (2.1, 2.05, 0), size=(0.9, 0.3), label='出库口'),
          *panel(x0=-1.2, y=1.85, extra=[C('OUT_REQ', 'button', (0, 0, 0), label='出库', color='yellow'),
                                          C('D1', 'display', (0, 0, 0), label='库存')])]},
      task="""## 任务：立体仓库出入库

堆垛机 `SC1`：输出目标号 `SC1_TARGET`（0 = 入库口，1–12 = 货架库位，从下往上逐层、每层从左往右，13 = 出库口），到达后 `SC1_AT_TARGET` = 1；
货叉 `SC1_FORK_LEFT` 伸向输送带一侧、`SC1_FORK_RIGHT` 伸向货架一侧，`SC1_LIFT` 顶升托起货物。

1. 启停、急停同前；
2. **入库**：托盘到入库口（`S_IN`）后，堆垛机到入库口 → 货叉左伸 → 顶升 → 货叉收回 → 到第一个空库位 → 货叉右伸 → 落下 → 收回；
3. **出库**：按 **出库** 按钮登记一次出库请求；堆垛机空闲时把**最早入库**的托盘取出送到出库口（目标 13，货叉左伸放到出库输送带上）；
4. 数码管 `D1` 显示当前库存数；
5. 货叉没收回时堆垛机不能移动（否则碰撞）；同一库位不能放两个托盘；不能掉件。
""",
      hints=['用两个计数：入库序号 NIN（下一个空库位 = NIN + 1）、出库序号 NOUT（最早的托盘在 NOUT + 1），先进先出。',
             '入库和出库都写成同一个状态机里的两段步骤。'],
      ref_st="""PROGRAM Asrs
VAR
    RUN : BOOL;
    STEP : INT := 0;
    NIN : INT := 0;         (* 已入库个数 *)
    NOUT : INT := 0;        (* 已出库个数 *)
    REQ : INT := 0;         (* 待处理出库请求 *)
    OUTTRIG : R_TRIG;
    TM : TON;
END_VAR
""" + RUN_ST + """    C_IN_FWD := RUN;
    C_OUT_FWD := RUN;
    OUTTRIG(CLK := OUT_REQ);
    IF OUTTRIG.Q THEN REQ := REQ + 1; END_IF;
    TM(IN := STEP = 12 OR STEP = 16 OR STEP = 32 OR STEP = 36, PT := T#400MS);
    CASE STEP OF
        0:  SC1_FORK_LEFT := FALSE; SC1_FORK_RIGHT := FALSE; SC1_LIFT := FALSE;
            IF RUN AND SC1_FORK_HOME THEN
                IF S_IN AND NIN < 12 THEN STEP := 10;
                ELSIF REQ > 0 AND NIN > NOUT THEN STEP := 30;
                END_IF;
            END_IF;
        (* ---- 入库 ---- *)
        10: SC1_TARGET := 0; STEP := 11;
        11: IF SC1_AT_TARGET AND NOT SC1_FORK_RIGHT THEN SC1_FORK_LEFT := TRUE; STEP := 12; END_IF;
        12: IF SC1_FORK_LEFT_END AND TM.Q THEN SC1_LIFT := TRUE; STEP := 13; END_IF;
        13: IF SC1_LOADED THEN SC1_FORK_LEFT := FALSE; STEP := 14; END_IF;
        14: IF SC1_FORK_HOME THEN SC1_TARGET := NIN + 1; STEP := 15; END_IF;
        15: IF SC1_AT_TARGET AND NOT SC1_FORK_LEFT THEN SC1_FORK_RIGHT := TRUE; STEP := 16; END_IF;
        16: IF SC1_FORK_RIGHT_END AND TM.Q THEN SC1_LIFT := FALSE; STEP := 17; END_IF;
        17: IF NOT SC1_LOADED THEN SC1_FORK_RIGHT := FALSE; STEP := 18; END_IF;
        18: IF SC1_FORK_HOME THEN NIN := NIN + 1; STEP := 0; END_IF;
        (* ---- 出库：先进先出 ---- *)
        30: SC1_TARGET := NOUT + 1; STEP := 31;
        31: IF SC1_AT_TARGET AND NOT SC1_FORK_LEFT THEN SC1_FORK_RIGHT := TRUE; STEP := 32; END_IF;
        32: IF SC1_FORK_RIGHT_END AND TM.Q THEN SC1_LIFT := TRUE; STEP := 33; END_IF;
        33: IF SC1_LOADED THEN SC1_FORK_RIGHT := FALSE; STEP := 34; END_IF;
        34: IF SC1_FORK_HOME THEN SC1_TARGET := 13; STEP := 35; END_IF;
        35: IF SC1_AT_TARGET AND NOT SC1_FORK_RIGHT THEN SC1_FORK_LEFT := TRUE; STEP := 36; END_IF;
        36: IF SC1_FORK_LEFT_END AND TM.Q THEN SC1_LIFT := FALSE; STEP := 37; END_IF;
        37: IF NOT SC1_LOADED THEN SC1_FORK_LEFT := FALSE; STEP := 38; END_IF;
        38: IF SC1_FORK_HOME THEN NOUT := NOUT + 1; REQ := REQ - 1; STEP := 0; END_IF;
    END_CASE;
    D1 := NIN - NOUT;
END_PROGRAM
""", ref_vars=[],
      test={'duration': 300, 'steps': start_steps('C_IN_FWD') + [
          {'t': 95.0, 'press': 'OUT_REQ'}, {'t': 100.0, 'press': 'OUT_REQ'},
          {'t': 287.0, 'snapshot': True}, {'t': 287.0, 'key': 'display_ok', 'check': {'out': 'D1', 'eq_stat': 'racks.RK1.stored'}, 'desc': '数码管显示的库存不对'}]
          + estop_steps(288.0, ['C_IN_FWD', 'C_OUT_FWD', 'SC1_FORK_LEFT', 'SC1_FORK_RIGHT'], 'C_IN_FWD')},
      rules=[{'key': 'racks.RK1.stored', 'label': '库存托盘数', 'op': '==', 'value': 4, 'weight': 20},
             {'key': 'bins.R_OUT.n', 'label': '出库托盘数', 'op': '==', 'value': 2, 'weight': 20},
             {'key': 'racks.RK1.double', 'label': '重复放入的库位', 'op': '==', 'value': 0, 'weight': 5},
             {'key': 'collisions', 'label': '碰撞次数', 'op': '==', 'value': 0, 'weight': 15},
             {'key': 'dropped', 'label': '掉件数', 'op': '==', 'value': 0, 'weight': 5},
             {'key': 'display_ok', 'label': '库存显示正确', 'op': '==', 'value': 1, 'weight': 10}] + STD_RULES,
      faults=[F('S_IN', 'sensor_stuck_off', '托盘到了入库口也不入库'), F('SC1', 'actuator_slow', '堆垛机很慢'),
              F('OUT_REQ', 'wire_break', '按出库没有反应'), F('SC1', 'actuator_jam', '堆垛机不动，到达信号不来')])

# ---------------------------------------------------------------- 14 双工位联锁
scene(id='s14_dual_station', level=14, name='双工位联锁',
      desc='两个串联工位：一号工位加工 3 s，二号工位加工 6 s；二号工位有件时一号工位不能放行。',
      cell={'size': [8, 4], 'components': [
          C('E1', 'emitter', (-3.6, 0, EMIT), trigger='signal', label='料仓', parts=[{'kind': 'part', 'color': 'grey', 'material': 'metal', 'h': 0.15, 'w': 0.25}]),
          belt('C1', 0.0, 0, 7.6, speed=0.3, label='输送带'),
          C('ST1', 'stopper', (-2.6, 0, 0), label='一号工位挡停'),
          C('S1', 'diffuse_sensor', (-2.64, 0.35, 0.32), label='一号工位光电'),
          C('ST2', 'stopper', (-1.9, 0, 0), label='二号工位挡停'),
          C('S2', 'diffuse_sensor', (-1.94, 0.35, 0.32), label='二号工位光电'),
          C('R1', 'remover', (3.85, 0, 0), size=(0.4, 0.9), label='出口'),
          *panel(extra=[C('LAMP_W1', 'lamp', (0, 0, 0), label='一号加工', color='yellow'), C('LAMP_W2', 'lamp', (0, 0, 0), label='二号加工', color='yellow')])]},
      task="""## 任务：双工位联锁

一条输送带上有两个工位，各有一个挡停（输出 1 = 升起挡住）和到位光电。

1. 启停、急停同前；挡停平时升起；料仓 `E1` 按需放料（`E1_RELEASE` 上升沿放一件）：一号工位空了（上一件已经放行）才放下一件；
2. 零件到一号工位停留 **3 s**，到二号工位停留 **6 s**（加工中对应的灯亮），然后挡停落下 1 s 放行；
3. **联锁**：二号工位上有零件（或者有零件正从一号工位往二号工位走）时，一号工位加工完也不能放行，必须等二号工位的零件离开；
4. 两个工位可以同时加工；不能有零件追尾、不能碰撞，每分钟至少 5 件。
""",
      hints=['用一个"二号工位占用"标志：一号放行时置位，二号工位的零件离开（S2 下降沿）时复位。'],
      ref_st="""PROGRAM DualStation
VAR
    RUN : BOOL;
    W1T : TON;  W2T : TON;              (* 加工计时 *)
    P1T : TON;  P2T : TON;              (* 放行计时 *)
    H1 : BOOL := TRUE;  H2 : BOOL := TRUE;
    W2_BUSY : BOOL;                      (* 二号工位占用（含途中） *)
    S2F : F_TRIG;
    DONE1 : BOOL;
    W1_BUSY : BOOL;                      (* 一号工位占用（含料仓到工位途中） *)
    FEED : BOOL;
END_VAR
""" + RUN_ST + """    C1_FWD := RUN;
    (* 按需放料：一号工位空了才放下一件 *)
    FEED := RUN AND NOT W1_BUSY;
    IF FEED THEN W1_BUSY := TRUE; END_IF;
    E1_RELEASE := FEED;
    (* 一号工位 *)
    W1T(IN := S1 AND H1, PT := T#3200MS);
    IF W1T.Q THEN DONE1 := TRUE; END_IF;
    IF DONE1 AND NOT W2_BUSY THEN
        H1 := FALSE; DONE1 := FALSE; W2_BUSY := TRUE;
    END_IF;
    P1T(IN := NOT H1, PT := T#1S);
    IF P1T.Q THEN H1 := TRUE; W1_BUSY := FALSE; END_IF;
    (* 二号工位 *)
    W2T(IN := S2 AND H2, PT := T#6200MS);
    IF W2T.Q THEN H2 := FALSE; END_IF;
    P2T(IN := NOT H2, PT := T#1S);
    IF P2T.Q THEN H2 := TRUE; END_IF;
    S2F(CLK := S2);
    IF S2F.Q AND NOT H2 THEN W2_BUSY := FALSE; END_IF;
    ST1_RAISE := H1;
    ST2_RAISE := H2;
    LAMP_W1 := S1 AND H1;
    LAMP_W2 := S2 AND H2;
END_PROGRAM
""", ref_vars=[],
      test={'duration': 252, 'steps': start_steps('C1_FWD') + [{'t': 240.0, 'snapshot': True}] + estop_steps(241.0, ['C1_FWD'], 'C1_FWD')},
      rules=[{'key': 'dwell_min.ST1', 'label': '一号工位最短停留 s', 'op': '>=', 'value': 3.0, 'weight': 15},
             {'key': 'dwell_min.ST2', 'label': '二号工位最短停留 s', 'op': '>=', 'value': 6.0, 'weight': 15},
             {'key': 'part_contacts', 'label': '零件追尾次数（联锁）', 'op': '==', 'value': 0, 'weight': 25},
             {'key': 'collisions', 'label': '碰撞次数', 'op': '==', 'value': 0, 'weight': 10},
             {'key': 'throughput_per_min', 'label': '每分钟产出', 'op': '>=', 'value': 5, 'weight': 10}] + STD_RULES,
      faults=[F('S2', 'sensor_stuck_on', '一号工位一直不放行'), F('ST2', 'actuator_jam', '二号工位挡停不落，零件堆积'),
              F('S1', 'sensor_flicker', '一号工位加工时间不够')])

# ---------------------------------------------------------------- 15 整线联动
scene(id='s15_full_line', level=15, name='整线联动（接入整厂）',
      desc='整厂上游来料进入单元：工位加工、颜色检测剔除次品、转台按材质分流，合格件和次品分别交回整厂。',
      cell={'size': [9, 4.6], 'components': [
          C('IN1', 'cell_entry', (-4.1, 0, EMIT), label='单元入口', min_gap=6.0,
            assign={'random': [{'color': 'blue', 'material': 'plastic', 'weight': 4}, {'color': 'green', 'material': 'plastic', 'weight': 2},
                               {'color': 'grey', 'material': 'metal', 'weight': 3}], 'default': {'kind': 'box', 'h': 0.2, 'w': 0.25}}),
          belt('C1', -1.65, 0, 5.7, speed=0.3, label='主输送带'),
          C('ST1', 'stopper', (-2.8, 0, 0), label='加工工位挡停'),
          C('S1', 'diffuse_sensor', (-2.84, 0.35, BEAM), label='加工工位光电'),
          C('V1', 'vision_sensor', (-1.9, 0, 0.9), label='颜色检测'),
          C('S2', 'diffuse_sensor', (-1.0, 0.35, BEAM), label='剔除推杆光电'),
          C('P1', 'pusher', (-1.0, 0.42, BEAM), label='剔除推杆', stroke=0.8),
          C('OUT_NG', 'cell_exit', (-1.0, -0.76, 0), size=(0.9, 0.9), label='次品出口', port='ng', accept={'color': 'green'}),
          C('ST2', 'stopper', (0.85, 0, 0), label='分离挡停'),
          C('IND1', 'inductive', (1.0, -0.3, 0.32), 180, label='电感（金属）', range=0.2),
          C('S_ST', 'diffuse_sensor', (1.12, 0.35, BEAM), label='过挡停光电'),
          C('T1', 'turntable', (1.65, 0, 0), size=(0.9, 0.9), label='转台', angle=-90),
          belt('C2', 3.2, 0, 2.2, speed=0.3, label='塑料件输送带'),
          belt('C3', 1.65, -1.3, 1.7, rot=-90, speed=0.3, label='金属件输送带'),
          C('OUT_PL', 'cell_exit', (4.35, 0, 0), size=(0.3, 0.9), label='塑料件出口', accept={'material': 'plastic', 'color': 'blue'}),
          C('OUT_ME', 'cell_exit', (1.65, -2.2, 0), size=(0.9, 0.2), label='金属件出口', accept={'material': 'metal'}),
          *panel(x0=-4.1, y=1.9, extra=[C('LAMP_WORK', 'lamp', (0, 0, 0), label='加工中', color='yellow'), C('D1', 'display', (0, 0, 0), label='合格数')])]},
      task="""## 任务：整线联动（接入整厂）

本单元放在整厂流程里：上游零件从单元入口进入，合格件从"塑料件出口""金属件出口"交回整厂下游（out），次品从"次品出口"交给整厂的不合格品通道（ng）。

1. 启停、急停同前；
2. **加工**：零件到加工工位（`S1`）后挡停 `ST1` 挡住停留 **2 s**（加工中灯亮），然后放行；
3. **检测剔除**：视觉 `V1` 识别到**绿色**（次品）时，零件到推杆前（`S2`）由推杆 `P1` 推进次品出口；
4. **分流**：分离挡停 `ST2` 每次只放一个零件进转台，电感开关 `IND1`（装在挡停和转台之间）识别金属件：金属件转到 -90° 送到金属件输送带 C3，塑料件直行到 C2；
5. 数码管 `D1` 显示合格件（两个合格出口）累计数；
6. 正确率 ≥ 98%，不碰撞、不卡件，每分钟至少 5 件。
""",
      hints=['可以把前面几个场景的程序拼起来：工位停留（场景 8）、颜色剔除（场景 4）、转台分流（场景 10）。',
             '放行的零件经过 IND1 时记下"是金属"，回到等料步骤时清掉。'],
      ref_st="""PROGRAM FullLine
VAR
    RUN : BOOL;
    (* 加工工位 *)
    WT : TON;  PT1 : TON;  H1 : BOOL := TRUE;
    (* 剔除 *)
    IS_GREEN : BOOL;  PUSH : BOOL;  TRIG2 : R_TRIG;
    (* 转台 *)
    STEP : INT := 0;  METAL : BOOL;  TC : TON;  TL : TON;
    GOOD : INT := 0;
END_VAR
""" + RUN_ST + """    C1_FWD := RUN;  C2_FWD := RUN;  C3_FWD := RUN;
    (* ---- 加工工位：停留 2 s ---- *)
    WT(IN := S1 AND H1, PT := T#2200MS);
    LAMP_WORK := S1 AND H1;
    IF WT.Q THEN H1 := FALSE; END_IF;
    PT1(IN := NOT H1, PT := T#1S);
    IF PT1.Q THEN H1 := TRUE; END_IF;
    ST1_RAISE := H1;
    (* ---- 颜色剔除 ---- *)
    IF V1_DETECT THEN IS_GREEN := (V1_CODE = 2); END_IF;
    TRIG2(CLK := S2);
    IF TRIG2.Q AND IS_GREEN AND RUN THEN PUSH := TRUE; IS_GREEN := FALSE; END_IF;
    IF P1_FRONT OR NOT RUN THEN PUSH := FALSE; END_IF;
    P1_EXTEND := PUSH;
    (* ---- 转台分流 ---- *)
    TC(IN := STEP = 3, PT := T#400MS);
    TL(IN := STEP = 5 AND NOT T1_PART, PT := T#1500MS);
    CASE STEP OF
        0:  METAL := FALSE;
            IF RUN AND T1_HOME AND NOT T1_PART THEN STEP := 1; END_IF;
        1:  IF IND1 THEN METAL := TRUE; END_IF;
            IF S_ST THEN STEP := 2; END_IF;
        2:  IF IND1 THEN METAL := TRUE; END_IF;
            IF T1_PART THEN STEP := 3; END_IF;
        3:  IF TC.Q THEN
                IF METAL THEN STEP := 4; ELSE STEP := 5; END_IF;
            END_IF;
        4:  IF T1_TURNED THEN STEP := 5; END_IF;
        5:  IF TL.Q THEN STEP := 6; GOOD := GOOD + 1; END_IF;
        6:  IF T1_HOME THEN STEP := 0; END_IF;
    END_CASE;
    ST2_RAISE := NOT (STEP = 1);
    T1_TURN := RUN AND (STEP = 4 OR STEP = 5) AND METAL;
    T1_ROLL_FWD := RUN AND (STEP = 1 OR STEP = 2 OR (STEP = 3 AND NOT TC.Q) OR STEP = 5);
    D1 := GOOD;
END_PROGRAM
""", ref_vars=[],
      ref_ld=RUN_LD + [
          R('三条输送带', NO('RUN'), PAR(COIL('C1_FWD'), COIL('C2_FWD'), COIL('C3_FWD'))),
          # ---- 加工工位 ----
          R('加工工位：零件到位、挡停升起，计时 2.2 s', NO('S1'), NO('H1'), TMR('TON', 'WT', PT='T#2200MS')),
          R('加工中灯', NO('S1'), NO('H1'), COIL('LAMP_WORK')),
          R('加工时间到：挡停落下放行', NO('WT.Q'), RST('H1')),
          R('挡停落下 1 s（零件已经过去）', NC('H1'), TMR('TON', 'PT1', PT='T#1S')),
          R('挡停重新升起', NO('PT1.Q'), SET('H1')),
          R('加工工位挡停', NO('H1'), COIL('ST1_RAISE')),
          # ---- 颜色剔除 ----
          R('视觉识别到绿色（次品）：置位"次品"标志', NO('V1_DETECT'), CMP('V1_CODE', '=', 2), SET('IS_GREEN')),
          R('视觉识别到其他颜色：复位标志', NO('V1_DETECT'), CMP('V1_CODE', '<>', 2), RST('IS_GREEN')),
          R('次品到推杆前（S2 上升沿）：推杆动作，清掉标志', PE('S2'), NO('IS_GREEN'), NO('RUN'), PAR(SET('PUSH'), RST('IS_GREEN'))),
          R('伸出到位或停机：推杆缩回', PAR(NO('P1_FRONT'), NC('RUN')), RST('PUSH')),
          R('剔除推杆电磁阀', NO('PUSH'), COIL('P1_EXTEND')),
          # ---- 转台分流 ----
          R('零件到台面中央后停 0.4 s 再动（步 3）', STEP_IS(3), TMR('TON', 'TC', PT='T#400MS')),
          R('送出：台面上没有零件 1.5 s 算送走（步 5）', STEP_IS(5), NC('T1_PART'), TMR('TON', 'TL', PT='T#1500MS')),
          R('步 0 等料：清掉"金属"标志', STEP_IS(0), RST('METAL')),
          R('步 0 → 1：转台在 0° 位并且台上没有零件，放行一个', STEP_IS(0), NO('RUN'), NO('T1_HOME'), NC('T1_PART'), MOVE(1, 'STEP')),
          R('步 1、2：放行的零件经过电感开关时记下"是金属"', PAR(STEP_IS(1), STEP_IS(2)), NO('IND1'), SET('METAL')),
          R('步 1 → 2：零件刚过挡板（S_ST），挡停升起', STEP_IS(1), NO('S_ST'), MOVE(2, 'STEP')),
          R('步 2 → 3：零件到台面中央', STEP_IS(2), NO('T1_PART'), MOVE(3, 'STEP')),
          R('步 3 → 4：金属件，转到 -90°', STEP_IS(3), NO('TC.Q'), NO('METAL'), MOVE(4, 'STEP')),
          R('步 3 → 5：塑料件，直接送出', STEP_IS(3), NO('TC.Q'), NC('METAL'), MOVE(5, 'STEP')),
          R('步 4 → 5：转到位，送出', STEP_IS(4), NO('T1_TURNED'), MOVE(5, 'STEP')),
          R('步 6 → 0：转台回到 0°。写在步 5 → 6 前面：塑料件不转台，T1_HOME 一直是 1，写在后面会在同一个扫描周期里连走两步',
            STEP_IS(6), NO('T1_HOME'), MOVE(0, 'STEP')),
          R('步 5 → 6：送走了，合格数加 1', STEP_IS(5), NO('TL.Q'), MATH('ADD', 'GOOD', 1, 'GOOD'), MOVE(6, 'STEP')),
          R('分离挡停：只在步 1 落下放行', CMP('STEP', '<>', 1), COIL('ST2_RAISE')),
          R('转台转到 -90°：金属件在步 4、5', NO('RUN'), PAR(STEP_IS(4), STEP_IS(5)), NO('METAL'), COIL('T1_TURN')),
          R('台面滚筒正转：进料（步 1、2，步 3 停稳前）和送出（步 5）', NO('RUN'), PAR(STEP_IS(1), STEP_IS(2), [STEP_IS(3), NC('TC.Q')], STEP_IS(5)),
            COIL('T1_ROLL_FWD')),
          R('数码管显示合格数', MOVE('GOOD', 'D1'))],
      ld_vars=[V('RUN'), V('H1', init=True, comment='加工工位挡停升起'), V('IS_GREEN'), V('PUSH'), V('STEP', 'INT', 0, '转台步号'), V('METAL'),
               V('GOOD', 'INT', 0, '合格数')],
      test={'duration': 252, 'feed': {'interval': 'uniform(8,9)', 'start': 1.0},
            'steps': start_steps('C1_FWD') + [{'t': 240.0, 'snapshot': True},
                                              {'t': 240.0, 'key': 'display_ok', 'check': {'out': 'D1', 'op': '>=', 'value': 1}}]
            + estop_steps(241.0, ['C1_FWD', 'C2_FWD', 'C3_FWD', 'P1_EXTEND', 'T1_ROLL_FWD'], 'C1_FWD')},
      rules=[{'key': 'sort_accuracy', 'label': '分拣/剔除正确率', 'op': '>=', 'value': 0.98, 'weight': 25},
             {'key': 'dwell_min.ST1', 'label': '加工工位最短停留 s', 'op': '>=', 'value': 2.0, 'weight': 10},
             {'key': 'collisions', 'label': '碰撞次数', 'op': '==', 'value': 0, 'weight': 15},
             {'key': 'jams', 'label': '卡件次数', 'op': '==', 'value': 0, 'weight': 10},
             {'key': 'throughput_per_min', 'label': '每分钟产出', 'op': '>=', 'value': 5, 'weight': 10},
             {'key': 'display_ok', 'label': '合格数显示', 'op': '==', 'value': 1, 'weight': 5}] + STD_RULES,
      faults=[F('V1', 'wire_break', '次品不被剔除'), F('IND1', 'sensor_stuck_on', '所有零件都转向金属线'), F('T1', 'actuator_slow', '转台慢，来料堆积'),
              F('S_ST', 'sensor_stuck_off', '分离挡停一直落下'), F('P1', 'actuator_jam', '推杆不动，次品混进合格品')])


# ================================================================ 4.5 新手走查修正（docs/audit/4.5-novice-walkthrough.md）

# ---------------------------------------------------------------- 16 食品包装线（7.0）
BOTTLE = {'kind': 'bottle', 'color': 'white', 'material': 'plastic', 'h': 0.22, 'w': 0.08}
scene(id='s16_food_line', level=16, name='饮料灌装包装线', circuit_layer={'style': 'pnp'},
      desc='灌装 → 旋盖 → 贴标 → 视觉检测剔除。三台工艺设备各有各的接口：灌装阀直接控制，旋盖机握手，贴标机靠标签电眼定位。',
      cell={'size': [10, 4], 'components': [
          C('E1', 'emitter', (-4.6, 0, EMIT), interval='uniform(7.5,8.5)', label='理瓶机出瓶', parts=[BOTTLE]),
          belt('C1', -0.3, 0, 9.0, speed=0.3, W=0.3, label='主输送线'),
          C('ST1', 'stopper', (-2.6, 0, 0), label='灌装挡瓶', width=0.3),
          C('S_FILL', 'diffuse_sensor', (-2.658, 0.2, BEAM), label='灌装位光电', range=0.4),
          C('F1', 'filler', (-2.658, 0, 0.5), label='灌装阀'),
          C('ST2', 'stopper', (-1.2, 0, 0), label='旋盖挡瓶', width=0.3),
          C('S_CAP', 'diffuse_sensor', (-1.258, 0.2, BEAM), label='旋盖位光电', range=0.4),
          C('CP1', 'capper', (-1.258, 0, 0.55), label='旋盖机'),
          C('S_LB', 'diffuse_sensor', (0.14, 0.2, BEAM), label='贴标物料电眼', range=0.4),
          C('LB1', 'labeler', (0.4, 0.16, BEAM), label='贴标机'),
          C('VC1', 'check_sensor', (1.6, 0, 0.6), label='视觉检测', check='all'),
          C('S_NG', 'diffuse_sensor', (2.2, 0.2, BEAM), label='剔除位光电', range=0.4),
          C('P_NG', 'pusher', (2.2, 0.22, BEAM), label='剔除气缸', stroke=0.45, speed=1.0, head=0.3),
          C('R_NG', 'remover', (2.2, -0.45, 0), size=(0.5, 0.5), label='剔除筐'),
          C('R_OK', 'remover', (4.4, 0, 0), size=(0.4, 0.5), label='装箱位（合格品）', accept={'fill': 'ok', 'cap': 'ok', 'label': 'ok'}),
          *panel(x0=-4.6, y=1.6, extra=[C('LAMP_ALM', 'lamp', (0, 0, 0), label='报警', color='red'),
                                         C('RESET', 'button', (0, 0, 0), label='复位', color='blue')])]},
      task="""## 任务：饮料灌装包装线

空瓶从理瓶机出来，在主输送线 C1 上依次经过 **灌装 → 旋盖 → 贴标 → 视觉检测**，合格品送到线尾装箱，不合格品在剔除位推进剔除筐。

1. 启停、急停同前；运行时 C1 一直转，瓶子靠挡瓶器 `ST1`、`ST2` 停在工位上；
2. **灌装**：瓶子到灌装位（`S_FILL` = 1）停稳后打开灌装阀 `F1_VALVE`，液位开关 `F1_LEVEL` 接通立即关阀，然后挡瓶器落下放行；
   阀开着时喷嘴下面必须有停稳的瓶子（空灌、洒料都算错）；灌装超过 8 s 液位还没到，报警（`LAMP_ALM` 灯亮）并放行；
3. **旋盖**：瓶子到旋盖位（`S_CAP` = 1）停稳、旋盖机就绪（`CP1_READY`）后，`CP1_START` 置 1 并保持，等 `CP1_DONE` = 1 后断开并放行；
   旋盖机报警（`CP1_ALARM`）时报警灯亮、放行这个瓶子；按 **复位** 按钮时 `CP1_RESET` 复位旋盖机报警；
4. **贴标**（不停瓶）：物料电眼 `S_LB` 看到瓶子后延时，让瓶子中心到达剥标板尖时标签正好出来；送标 `LB1_FEED` 一直到
   标签电眼 `LB1_GAP` 看到下一个标签间隙（先看到标签、再看到间隙）就停，每个瓶子只出一张标；送标超过 1 s 还没停到间隙，报警并停止送标；
   标签将尽（`LB1_LOW`）时报警灯亮；
5. **检测剔除**：瓶子经过视觉 `VC1` 时记下合格与否（`VC1_OK`），到剔除位（`S_NG`）时把不合格的推出（`P_NG_EXTEND`，伸出到位后缩回）；
6. 正常生产时每个瓶子都要灌满、盖好、标签贴正，线尾装箱位每分钟至少 6 瓶，不能有不合格品混进合格品；不掉标、不空灌、不碰撞、不追尾。
""",
      hints=['三个工位各写一个小状态机（CASE）：等瓶 → 加工 → 放行。挡瓶器平时升起，放行时落下约 0.8 s。',
             '瓶子刚挡停时还在晃动：S_FILL 接通后再等 0.3 s（TON）再开阀/启动旋盖。',
             '贴标延时：物料电眼看到瓶子前沿时，瓶子中心离板尖还有 0.30 m，输送线 0.3 m/s，标签从停标位走到板尖还要约 0.05 s，所以延时约 T#950MS。',
             '标签电眼：送标后先等 LB1_GAP 变 0（标签过来了），再等它的上升沿（下一个间隙）停送标；只看上升沿会被起步时的间隙骗到。'],
      ref_st="""PROGRAM FoodLine
VAR
    RUN : BOOL;
    ALM : BOOL;                 (* 报警（灯） *)
    F_STEP : INT := 0;          (* 灌装：0 等瓶  1 灌装  2 放行 *)
    F_SET : TON;
    F_TMO : TON;
    F_PASS : TON;
    C_STEP : INT := 0;          (* 旋盖：0 等瓶  1 旋盖  2 放行 *)
    C_SET : TON;
    C_TMO : TON;
    C_PASS : TON;
    LB_TRIG : R_TRIG;
    LB_DLY : TON;
    LB_ARM : BOOL;
    LB_FEED : BOOL;
    LB_SEEN : BOOL;             (* 送标后已经看到标签（GAP = 0） *)
    LB_TMO : TON;
    GAP_RISE : R_TRIG;
    VC_RISE : R_TRIG;
    NG_MEM : BOOL;
    NG_TRIG : R_TRIG;
    PUSH : BOOL;
END_VAR
""" + RUN_ST + """    C1_FWD := RUN;
    IF RESET THEN
        ALM := FALSE;
    END_IF;
    CP1_RESET := RESET;

    (* ---------- 灌装 ---------- *)
    F_SET(IN := S_FILL AND F_STEP = 0, PT := T#300MS);
    F_TMO(IN := F_STEP = 1, PT := T#8S);
    F_PASS(IN := F_STEP = 2, PT := T#800MS);
    CASE F_STEP OF
        0: IF RUN AND F_SET.Q THEN F_STEP := 1; END_IF;
        1: IF F1_LEVEL THEN F_STEP := 2;
           ELSIF F_TMO.Q THEN ALM := TRUE; F_STEP := 2;
           END_IF;
        2: IF F_PASS.Q THEN F_STEP := 0; END_IF;
    END_CASE;
    F1_VALVE := RUN AND F_STEP = 1 AND NOT F1_LEVEL AND S_FILL;
    ST1_RAISE := F_STEP <> 2;

    (* ---------- 旋盖（和旋盖机握手） ---------- *)
    C_SET(IN := S_CAP AND C_STEP = 0, PT := T#300MS);
    C_TMO(IN := C_STEP = 1, PT := T#6S);
    C_PASS(IN := C_STEP = 2, PT := T#800MS);
    CASE C_STEP OF
        0: IF RUN AND C_SET.Q AND CP1_READY THEN C_STEP := 1; END_IF;
        1: IF CP1_DONE THEN C_STEP := 2;
           ELSIF CP1_ALARM OR C_TMO.Q THEN ALM := TRUE; C_STEP := 2;
           END_IF;
        2: IF C_PASS.Q THEN C_STEP := 0; END_IF;
    END_CASE;
    CP1_START := C_STEP = 1;
    ST2_RAISE := C_STEP <> 2;

    (* ---------- 贴标：物料电眼 → 延时 → 送标到下一个间隙 ---------- *)
    LB_TRIG(CLK := S_LB);
    IF LB_TRIG.Q AND RUN THEN
        LB_ARM := TRUE;
    END_IF;
    LB_DLY(IN := LB_ARM, PT := T#950MS);
    IF LB_DLY.Q THEN
        LB_ARM := FALSE;
        LB_FEED := TRUE;
        LB_SEEN := FALSE;
    END_IF;
    IF LB_FEED AND NOT LB1_GAP THEN
        LB_SEEN := TRUE;
    END_IF;
    GAP_RISE(CLK := LB1_GAP);
    IF LB_FEED AND LB_SEEN AND GAP_RISE.Q THEN
        LB_FEED := FALSE;
    END_IF;
    LB_TMO(IN := LB_FEED, PT := T#1S);
    IF LB_TMO.Q THEN
        LB_FEED := FALSE;
        ALM := TRUE;
    END_IF;
    IF NOT RUN THEN
        LB_FEED := FALSE;
        LB_ARM := FALSE;
    END_IF;
    LB1_FEED := LB_FEED;

    (* ---------- 视觉检测 + 剔除 ---------- *)
    VC_RISE(CLK := VC1_DETECT);
    IF VC_RISE.Q THEN
        NG_MEM := NOT VC1_OK;
    END_IF;
    NG_TRIG(CLK := S_NG);
    IF NG_TRIG.Q AND NG_MEM AND RUN THEN
        PUSH := TRUE;
        NG_MEM := FALSE;
    END_IF;
    IF P_NG_FRONT OR NOT RUN THEN
        PUSH := FALSE;
    END_IF;
    P_NG_EXTEND := PUSH;

    LAMP_ALM := ALM OR LB1_LOW OR NOT F1_TANK_OK;
END_PROGRAM
""", ref_vars=[],
      ref_ld=RUN_LD + [
          R('主输送线', NO('RUN'), COIL('C1_FWD')),
          R('按复位：清除报警记忆', NO('RESET'), RST('ALM')),
          R('复位按钮同时复位旋盖机报警', NO('RESET'), COIL('CP1_RESET')),
          # ---- 灌装 ----
          R('灌装：瓶子到灌装位后等 0.3 s 停稳（步 0）', NO('S_FILL'), STEP_IS(0, 'F_STEP'), TMR('TON', 'F_SET', PT='T#300MS')),
          R('灌装超时 8 s（步 1）', STEP_IS(1, 'F_STEP'), TMR('TON', 'F_TMO', PT='T#8S')),
          R('放行 0.8 s（步 2）', STEP_IS(2, 'F_STEP'), TMR('TON', 'F_PASS', PT='T#800MS')),
          R('灌装步 0 → 1：瓶子停稳，开始灌装', STEP_IS(0, 'F_STEP'), NO('RUN'), NO('F_SET.Q'), MOVE(1, 'F_STEP')),
          R('灌装步 1 → 2：液位到，放行', STEP_IS(1, 'F_STEP'), NO('F1_LEVEL'), MOVE(2, 'F_STEP')),
          R('灌装步 1 → 2：8 s 液位还没到，报警并放行', STEP_IS(1, 'F_STEP'), NC('F1_LEVEL'), NO('F_TMO.Q'), MOVE(2, 'F_STEP'), SET('ALM')),
          R('灌装步 2 → 0：放行时间到', STEP_IS(2, 'F_STEP'), NO('F_PASS.Q'), MOVE(0, 'F_STEP')),
          R('灌装阀：灌装步里有瓶、液位没到才开', NO('RUN'), STEP_IS(1, 'F_STEP'), NC('F1_LEVEL'), NO('S_FILL'), COIL('F1_VALVE')),
          R('灌装挡瓶：放行步落下', CMP('F_STEP', '<>', 2), COIL('ST1_RAISE')),
          # ---- 旋盖 ----
          R('旋盖：瓶子到旋盖位后等 0.3 s 停稳（步 0）', NO('S_CAP'), STEP_IS(0, 'C_STEP'), TMR('TON', 'C_SET', PT='T#300MS')),
          R('旋盖超时 6 s（步 1）', STEP_IS(1, 'C_STEP'), TMR('TON', 'C_TMO', PT='T#6S')),
          R('放行 0.8 s（步 2）', STEP_IS(2, 'C_STEP'), TMR('TON', 'C_PASS', PT='T#800MS')),
          R('旋盖步 0 → 1：瓶子停稳、旋盖机就绪，启动旋盖', STEP_IS(0, 'C_STEP'), NO('RUN'), NO('C_SET.Q'), NO('CP1_READY'), MOVE(1, 'C_STEP')),
          R('旋盖步 1 → 2：旋盖完成，放行', STEP_IS(1, 'C_STEP'), NO('CP1_DONE'), MOVE(2, 'C_STEP')),
          R('旋盖步 1 → 2：旋盖机报警或 6 s 没完成，报警并放行这个瓶子', STEP_IS(1, 'C_STEP'), NC('CP1_DONE'), PAR(NO('CP1_ALARM'), NO('C_TMO.Q')),
            MOVE(2, 'C_STEP'), SET('ALM')),
          R('旋盖步 2 → 0：放行时间到', STEP_IS(2, 'C_STEP'), NO('C_PASS.Q'), MOVE(0, 'C_STEP')),
          R('启动旋盖：旋盖步里一直保持，等旋盖机完成', STEP_IS(1, 'C_STEP'), COIL('CP1_START')),
          R('旋盖挡瓶：放行步落下', CMP('C_STEP', '<>', 2), COIL('ST2_RAISE')),
          # ---- 贴标 ----
          R('贴标：物料电眼看到瓶子（上升沿），开始延时', PE('S_LB'), NO('RUN'), SET('LB_ARM')),
          R('延时 0.95 s：瓶子中心到剥标板尖时标签正好出来', NO('LB_ARM'), TMR('TON', 'LB_DLY', PT='T#950MS')),
          R('延时到：开始送标', NO('LB_DLY.Q'), PAR(RST('LB_ARM'), SET('LB_FEED'), RST('LB_SEEN'))),
          R('送标后先看到标签（标签电眼 = 0）', NO('LB_FEED'), NC('LB1_GAP'), SET('LB_SEEN')),
          R('再看到下一个间隙（标签电眼上升沿）：停送标', NO('LB_FEED'), NO('LB_SEEN'), PE('LB1_GAP'), RST('LB_FEED')),
          R('送标超过 1 s 还没停到间隙：停送标并报警', NO('LB_FEED'), TMR('TON', 'LB_TMO', PT='T#1S'), PAR(RST('LB_FEED'), SET('ALM'))),
          R('停机：停止送标，取消延时', NC('RUN'), PAR(RST('LB_FEED'), RST('LB_ARM'))),
          R('送标电机', NO('LB_FEED'), COIL('LB1_FEED')),
          # ---- 视觉检测 + 剔除 ----
          R('瓶子经过视觉（上升沿）：记下合格与否', PE('VC1_DETECT'), PAR([NC('VC1_OK'), SET('NG_MEM')], [NO('VC1_OK'), RST('NG_MEM')])),
          R('不合格的瓶子到剔除位（上升沿）：推出，清掉记忆', PE('S_NG'), NO('NG_MEM'), NO('RUN'), PAR(SET('PUSH'), RST('NG_MEM'))),
          R('伸出到位或停机：剔除气缸缩回', PAR(NO('P_NG_FRONT'), NC('RUN')), RST('PUSH')),
          R('剔除气缸', NO('PUSH'), COIL('P_NG_EXTEND')),
          R('报警灯：工位报警、标签将尽、储液罐空', PAR(NO('ALM'), NO('LB1_LOW'), NC('F1_TANK_OK')), COIL('LAMP_ALM'))],
      ld_vars=[V('RUN'), V('ALM', comment='报警（灯）'), V('F_STEP', 'INT', 0, '灌装：0 等瓶  1 灌装  2 放行'),
               V('C_STEP', 'INT', 0, '旋盖：0 等瓶  1 旋盖  2 放行'), V('LB_ARM', comment='看到瓶子，正在延时'), V('LB_FEED', comment='送标'),
               V('LB_SEEN', comment='送标后已经看到标签（GAP = 0）'), V('NG_MEM', comment='这个瓶子不合格，到剔除位要推出'), V('PUSH')],
      test={'duration': 212, 'steps': start_steps('C1_FWD') + [{'t': 200.0, 'snapshot': True}] + estop_steps(201.0, ['C1_FWD', 'F1_VALVE', 'LB1_FEED'], 'C1_FWD')},
      rules=[{'key': 'bins.R_OK.ok', 'label': '合格品装箱数', 'op': '>=', 'value': 18, 'weight': 30, 'mention': ['每分钟至少 6 瓶']},
             {'key': 'sorted_wrong', 'label': '混进合格品的不合格品', 'op': '==', 'value': 0, 'weight': 15, 'mention': ['混进合格品']},
             {'key': 'spilled', 'label': '空灌 / 洒料量', 'op': '==', 'value': 0, 'weight': 10, 'mention': ['空灌']},
             {'key': 'labels_wasted', 'label': '掉标张数', 'op': '==', 'value': 0, 'weight': 10, 'mention': ['掉标']},
             {'key': 'collisions', 'label': '碰撞次数', 'op': '==', 'value': 0, 'weight': 5},
             {'key': 'part_contacts', 'label': '追尾次数', 'op': '==', 'value': 0, 'weight': 5}] + STD_RULES,
      faults=[F('F1', 'actuator_slow', '灌装变慢（喷嘴堵）：每瓶灌装都超时报警，液位不够被剔除'), F('F1', 'consumable_out', '储液罐空：不出料，报警灯亮，空瓶全部被剔除'),
              F('F1_LEVEL', 'sensor_stuck_off', '液位开关不动作：每瓶都灌到超时，瓶口溢出，输送线上有料液'), F('CP1', 'torque_low', '旋盖机扭矩不足报警，盖子是松的，后面的瓶子堵在旋盖位'),
              F('CP1', 'consumable_out', '旋盖机缺盖报警，瓶子堵在旋盖位'), F('S_LB', 'sensor_flicker', '物料电眼松动：没瓶也出标，地上很多标签，有的瓶子贴两张'),
              F('LB1_GAP', 'sensor_stuck_off', '贴标机出标不停，地上很多标签，报警'), F('LB1', 'actuator_slow', '送标电机打滑：标签出得慢，追不上瓶子，掉标'),
              F('LB1', 'consumable_out', '标签用完，所有瓶子都没标签'), F('LB1_FEED', 'wire_break', '贴标机不出标'),
              F('VC1', 'sensor_stuck_on', '视觉检测失效：不合格品混进装箱位'), F('P_NG', 'actuator_jam', '剔除气缸不动，不合格品流到线尾')])

# ---------------------------------------------------------------- 17 恒压供水（7.0：变频器 + 模拟量 + PID_Compact，多块项目）
WATER_PINS = {('PT1', 'value'): '%IW96', ('VF1', 'ao'): '%IW98', ('VF1', 'ai'): '%QW96'}     # AI4/AQ2 模块在 2 号槽：IW96 起、QW96 起
WATER_DEVICE = {'cpu': 'c14', 'board': None, 'modules': [{'slot': 2, 'type': 'ai4aq2'}],
                'sysmem': {'enable': True, 'byte': 1}, 'clockmem': {'enable': True, 'byte': 0}}
WATER_TAGS = [{'name': 'RUN', 'type': 'Bool', 'addr': '%M10.0', 'comment': '运行（启停自锁）'},
              {'name': 'SP', 'type': 'Real', 'addr': '%MD20', 'comment': '压力设定值 bar'},
              {'name': 'PV', 'type': 'Real', 'addr': '%MD24', 'comment': '管网压力 bar（换算后）'},
              {'name': 'OUT', 'type': 'Real', 'addr': '%MD28', 'comment': 'PID 输出 %'},
              {'name': 'FREQ', 'type': 'Real', 'addr': '%MD32', 'comment': '变频器输出频率 Hz（AO 换算）'},
              {'name': 'AlarmWord', 'type': 'Word', 'addr': '%MW100', 'comment': '报警字：位 0 低压、位 1 高压、位 2 变频器故障（M101.0…）'}]
WATER_OB1 = """// 启停：启动自锁，停止、急停是常闭按钮；变频器故障时停
"RUN" := ("START" OR "RUN") AND "STOP" AND "ESTOP" AND NOT "VF1_FAULT";
"VF1_DI1" := "RUN";                       // 变频器端子启动（DI1 = 正转运行）
"VF1_DI6" := "RESET";                     // 复位按钮同时复位变频器故障（DI6 = 故障复位）
"LAMP_RUN" := "VF1_RUN";

// 压力变送器 4–20 mA、量程 0–10 bar：模块读数 0–27648
"PV" := SCALE_X(MIN := 0.0, VALUE := NORM_X(MIN := 0, VALUE := "PT1_VALUE", MAX := 27648), MAX := 10.0);
"FREQ" := SCALE_X(MIN := 0.0, VALUE := NORM_X(MIN := 0, VALUE := "VF1_AO", MAX := 27648), MAX := 50.0);

// 报警字 MW100：位 0 低压持续 10 s、位 1 高压 > 5.5 bar、位 2 变频器故障（西门子字节顺序：字的第 0 位是 M101.0）
"T_LOW"(IN := "RUN" AND "PV" < 3.0, PT := T#10S);
"AlarmWord" := 16#0000;
IF "T_LOW".Q THEN "AlarmWord" := "AlarmWord" OR 16#0001; END_IF;
IF "PV" > 5.5 THEN "AlarmWord" := "AlarmWord" OR 16#0002; END_IF;
IF "VF1_FAULT" THEN "AlarmWord" := "AlarmWord" OR 16#0004; END_IF;
"LAMP_ALM" := "T_LOW".Q OR "VF1_FAULT";
"""
WATER_OB30 = """// 循环中断 100 ms：PID 的采样周期
"PID_Pressure"(Setpoint := "SP", Input := "PV", Reset := NOT "RUN");
"OUT" := "PID_Pressure".Output;
IF "RUN" THEN
    "VF1_AI" := "PID_Pressure".Output_PER;   // 0–27648 → 0–10 V → 0–50 Hz
ELSE
    "VF1_AI" := 0;
END_IF;
"""
WATER_OB100 = """// 启动时：设定值和 PID 参数（写到 PID_Compact 背景里参数的实际位置）
"SP" := 4.0;
"PID_Pressure".Mode := 3;                          // 自动模式（背景里 Mode 的起始值是 4 = 手动，输出停在 0）
"PID_Pressure".Config.InputPerOn := FALSE;         // 反馈接 Input（换算好的 bar），不读 Input_PER
"PID_Pressure".Retain.CtrlParams.Gain := 10.0;     // % 输出 / bar 偏差
"PID_Pressure".Retain.CtrlParams.Ti := 1.0;        // 积分时间 s
"PID_Pressure".Retain.CtrlParams.Cycle := 0.1;     // 算法采样时间 = OB30 周期 100 ms（背景默认 1.0 s）
"""


def water_project(ob1, ob30, ob100, with_dbs=True):
    return {'format': 'vf-plc-project', 'version': 1, 'dialect': 'siemens', 'device': copy.deepcopy(WATER_DEVICE),
            'tags': copy.deepcopy(WATER_TAGS), 'udts': [],
            'blocks': [{'name': 'Main', 'kind': 'OB', 'number': 1, 'lang': 'SCL', 'vars': [], 'source': ob1},
                       {'name': 'Cyclic_interrupt', 'kind': 'OB', 'number': 30, 'lang': 'SCL', 'cycle_ms': 100, 'vars': [], 'source': ob30},
                       {'name': 'Startup', 'kind': 'OB', 'number': 100, 'lang': 'SCL', 'vars': [], 'source': ob100}],
            'dbs': [{'name': 'PID_Pressure', 'number': 1, 'kind': 'instance', 'of': 'PID_Compact'}] + ([
                     {'name': 'T_LOW', 'number': 2, 'kind': 'instance', 'of': 'TON'}] if with_dbs else []),
            'watch': [], 'force': []}


# 梯形图参考答案：OB1、OB30、OB100 都用梯形图；PID_Compact 是带 EN / ENO 的盒子
WATER_OB1_LD = [
    R('启停自锁：启动并联自锁触点，串常闭的停止、急停；变频器故障时停', PAR(NO('"START"'), NO('"RUN"')), NO('"STOP"'), NO('"ESTOP"'),
      NC('"VF1_FAULT"'), COIL('"RUN"')),
    R('变频器端子启动（DI1 = 正转运行）', NO('"RUN"'), COIL('"VF1_DI1"')),
    R('复位按钮同时复位变频器故障（DI6 = 故障复位）', NO('"RESET"'), COIL('"VF1_DI6"')),
    R('运行灯：变频器运行反馈', NO('"VF1_RUN"'), COIL('"LAMP_RUN"')),
    R('压力换算：模块读数 0–27648 → 0.0–1.0 → 0–10 bar', SCALE('NORM_X', 0, '"PT1_VALUE"', 27648, '#Norm_PV'),
      SCALE('SCALE_X', '0.0', '#Norm_PV', '10.0', '"PV"')),
    R('频率换算：变频器模拟量输出 0–27648 → 0–50 Hz', SCALE('NORM_X', 0, '"VF1_AO"', 27648, '#Norm_FREQ'),
      SCALE('SCALE_X', '0.0', '#Norm_FREQ', '50.0', '"FREQ"')),
    R('低压计时：运行中压力低于 3.0 bar 持续 10 s', NO('"RUN"'), CMP('"PV"', '<', '3.0'), TMR('TON', '"T_LOW"', PT='T#10S')),
    R('报警字：先清零，再按位加上（位 0 = 1、位 1 = 2、位 2 = 4）', MOVE(0, '#Alarm')),
    R('位 0：低压持续 10 s', NO('"T_LOW".Q'), MATH('ADD', '#Alarm', 1, '#Alarm')),
    R('位 1：高压 > 5.5 bar', CMP('"PV"', '>', '5.5'), MATH('ADD', '#Alarm', 2, '#Alarm')),
    R('位 2：变频器故障', NO('"VF1_FAULT"'), MATH('ADD', '#Alarm', 4, '#Alarm')),
    R('送报警字 MW100 给触摸屏（西门子字节顺序：字的第 0 位是 M101.0）', CONV('#Alarm', '"AlarmWord"', 'Int', 'Word')),
    R('报警灯：低压报警或变频器故障', PAR(NO('"T_LOW".Q'), NO('"VF1_FAULT"')), COIL('"LAMP_ALM"'))]
WATER_OB1_LD_VARS = [{'name': 'Norm_PV', 'type': 'Real', 'section': 'VAR_TEMP', 'comment': '压力读数归一化（0.0–1.0）'},
                     {'name': 'Norm_FREQ', 'type': 'Real', 'section': 'VAR_TEMP', 'comment': '频率读数归一化（0.0–1.0）'},
                     {'name': 'Alarm', 'type': 'Int', 'section': 'VAR_TEMP', 'comment': '报警字（按位相加）'}]
WATER_OB30_LD = [
    R('停机时复位 PID：输出回 0，积分清零', NC('"RUN"'), COIL('#PidReset')),
    R('PID_Compact：设定值 SP、反馈 PV（bar），输出 % 送 OUT；EN 直接接左母线，每个 100 ms 周期都调用',
      TMR('PID_Compact', '"PID_Pressure"', out={'Output': '"OUT"'}, Setpoint='"SP"', Input='"PV"', Reset='#PidReset')),
    R('运行时：PID 外设输出 0–27648 → 变频器模拟量 0–10 V → 0–50 Hz', NO('"RUN"'), MOVE('"PID_Pressure".Output_PER', '"VF1_AI"')),
    R('停机时：变频器设定值 0', NC('"RUN"'), MOVE(0, '"VF1_AI"'))]
WATER_OB30_LD_VARS = [{'name': 'PidReset', 'type': 'Bool', 'section': 'VAR_TEMP', 'comment': 'PID 复位（停机时）'}]
WATER_OB100_LD = [
    R('启动时：压力设定值 4.0 bar', MOVE('4.0', '"SP"')),
    R('PID 切到自动：背景里 Mode 的起始值是 4（手动，输出停在 0）', MOVE('3', '"PID_Pressure".Mode')),
    R('反馈接 Input（换算好的 bar），不读 Input_PER', RST('"PID_Pressure".Config.InputPerOn')),     # 西门子 MOVE 不收 Bool：用复位线圈
    R('PID 参数：Gain 10（% 输出 / bar 偏差）、积分时间 Ti 1 s', MOVE('10.0', '"PID_Pressure".Retain.CtrlParams.Gain'),
      MOVE('1.0', '"PID_Pressure".Retain.CtrlParams.Ti')),
    R('算法采样时间 0.1 s，和 OB30 周期一致（背景默认 1.0 s）', MOVE('0.1', '"PID_Pressure".Retain.CtrlParams.Cycle'))]


def water_project_ld():
    p = water_project({'rungs': WATER_OB1_LD}, {'rungs': WATER_OB30_LD}, {'rungs': WATER_OB100_LD})
    for b, vs in zip(p['blocks'], (WATER_OB1_LD_VARS, WATER_OB30_LD_VARS, [])):
        b['lang'] = 'LAD'
        b['vars'] = copy.deepcopy(vs)
    return p


from ...plc.hmi_tasks import water_hmi  # noqa: E402  s17 自带的触摸屏画面（总览 / 趋势 / 报警，报警表在报警字 MW100 上）

scene(id='s17_water_supply', level=17, name='恒压供水（变频器 + PID）',
      desc='变频器拖动水泵，压力变送器 4–20 mA 进模拟量模块，PID_Compact 在循环中断里调节转速，用水量变化时管网压力稳定在 4 bar。',
      cell={'size': [8, 4], 'components': [
          C('VF1', 'vfd', (-2.3, -1.0, 0), label='水泵变频器', dialect='siemens', kw=4.0, rpm=2880, amps=8.8, inertia=0.05, load=0.05, quad=0.9,
            pv={'P1120': 3.0, 'P1121': 3.0, 'P0706': 9},
            starts={'generic': {'F00': 1, 'F01': 1, 'F05': 3.0, 'F06': 3.0}, 'siemens': {'P1120': 3.0, 'P1121': 3.0, 'P0706': 9},
                    'mitsubishi': {'Pr.79': 2, 'Pr.73': 0, 'Pr.1': 50.0, 'Pr.7': 3.0, 'Pr.8': 3.0}}),
          C('PU1', 'pump', (-0.7, -1.0, 0), label='供水泵', motor='VF1'),
          C('PT1', 'pressure_tx', (1.2, -1.0, 0.6), label='出口压力变送器', src='PU1', range=10.0),
          *panel(x0=-3.6, y=1.6, extra=[C('LAMP_ALM', 'lamp', (0, 0, 0), label='报警', color='red'),
                                         C('RESET', 'button', (0, 0, 0), label='复位', color='blue')])],
            'hmi': [water_hmi(console=True)]},
      io_pins=WATER_PINS,
      task="""## 任务：恒压供水（变频器 + PID）

小区供水泵 PU1 由变频器 VF1 拖动。出口管网上装着压力变送器 PT1（4–20 mA，量程 0–10 bar），接在 PLC 的模拟量模块
（AI4/AQ2，2 号槽）第一路输入 `PT1_VALUE`（%IW96，读数 0–27648）。模块第一路输出 `VF1_AI`（%QW96，0–10 V）接变频器的
模拟量频率给定（0–10 V 对应 0–50 Hz）；变频器的模拟量输出（输出频率）接模块第二路输入 `VF1_AO`（%IW98）。
用水量随时间变化（用水高峰、夜间低谷），要求管网压力稳定在 **4.0 bar**。

1. 启停、急停同前；运行时 `VF1_DI1` = 1（变频器端子启动），停止、急停或变频器故障时为 0；
2. 把 `PT1_VALUE`（0–27648）换算成压力（bar），用 NORM_X / SCALE_X；
3. 在循环中断 OB30（100 ms）里调用 PID_Compact（背景数据块 `PID_Pressure` 已经建好）：设定值 4.0 bar，反馈是换算后的压力，
   输出 `Output_PER` 送 `VF1_AI`；停机时 PID 复位、`VF1_AI` = 0；
4. 启动 20 s 以后，管网压力在 **3.7–4.3 bar 合格带** 里的时间不少于 85 %；压力不能来回振荡（穿越设定值不超过 12 次）；
   最高压力不超过 5.0 bar；
5. 报警：运行中压力低于 3.0 bar 持续 10 s（水泵堵转、管网爆管），或变频器故障（`VF1_FAULT`）时，报警灯 `LAMP_ALM` 亮；
   报警字 `AlarmWord`（%MW100）：位 0（%M101.0）低压、位 1（%M101.1）高压 > 5.5 bar、位 2（%M101.2）变频器故障，给触摸屏报警用；
   按 **复位** 按钮时同时复位变频器（`VF1_DI6` = 故障复位端子）；
6. 整个过程变频器不能跳故障（加减速时间 3 s 已经在变频器里设好）。
""",
      hints=['PID_Compact 放在 OB30 里调用（100 ms 调一次）。背景里 Mode 的起始值是 4（手动，输出停在 0），OB100 里写 "PID_Pressure".Mode := 3 切到自动。参数也在 OB100 里写到背景的实际位置："PID_Pressure".Retain.CtrlParams.Gain、.Ti，从 Gain 10、Ti 1 s 起步（Gain 的意思是压力差 1 bar 时输出变化百分之几）；算法采样时间 .Retain.CtrlParams.Cycle 背景默认 1.0 s，写成 0.1 和 OB30 一致；反馈接 Input 时把 .Config.InputPerOn 写成 FALSE（背景默认读 Input_PER）。',
             'NORM_X(MIN := 0, VALUE := "PT1_VALUE", MAX := 27648) 得到 0.0–1.0，再 SCALE_X(MIN := 0.0, VALUE := …, MAX := 10.0) 得到 bar。',
             'PID 的 Reset 接"没在运行"：停机时输出回 0，下次启动从 0 开始升，不会一启动就满速冲高压。',
             'Gain 太大或 Ti 太小，压力会围着 4 bar 来回振荡；Ti 太大，用水量变化以后压力很久才回来。'],
      ref_project=water_project(WATER_OB1, WATER_OB30, WATER_OB100), ref_ld_project=water_project_ld(),
      start_project=water_project('', '', '', with_dbs=False),
      ref_st='', ref_vars=[],
      test={'duration': 212, 'steps': start_steps('VF1_DI1') + [
          {'t': 160.0, 'snapshot': True},
          {'t': 161.0, 'fault': {'comp': 'PU1', 'kind': 'actuator_jam'}},
          {'t': 175.0, 'key': 'alarm_ok', 'check': {'out': 'LAMP_ALM', 'eq': True}, 'desc': '水泵堵转、压力掉到 0 以后 14 s，报警灯 LAMP_ALM 还没亮'},
          {'t': 176.0, 'clear_faults': True}] + estop_steps(200.0, ['VF1_DI1'], 'VF1_DI1')},
      rules=[{'key': 'water.PU1.in_band', 'label': '压力在 3.7–4.3 bar 合格带内的时间比例', 'op': '>=', 'value': 0.85, 'weight': 35, 'mention': ['合格带']},
             {'key': 'water.PU1.crossings', 'label': '压力穿越设定值的次数（振荡）', 'op': '<=', 'value': 12, 'weight': 10, 'mention': ['振荡']},
             {'key': 'water.PU1.p_max', 'label': '最高压力 bar', 'op': '<=', 'value': 5.0, 'weight': 10, 'mention': ['最高压力']},
             {'key': 'drives.VF1.trips', 'label': '变频器跳故障次数', 'op': '==', 'value': 0, 'weight': 10, 'mention': ['跳故障']},
             {'key': 'alarm_ok', 'label': '低压报警：报警灯亮', 'op': '==', 'value': 1, 'weight': 10, 'mention': ['报警灯']}] + [dict(r) for r in STD_RULES],      # copies: _fix_45 writes 'how' into the rule dicts
      faults=[F('PT1', 'tx_offset', '压力变送器零点漂移：读数比实际高约 1.2 bar，PID 把实际压力调到 2.8 bar 左右，用户水压不足'),
              F('PT1', 'tx_damping', '取压管堵塞：压力读数反应慢，原来调好的 PID 开始来回振荡'),
              F('PT1', 'wire_break', '变送器断线：读数为 0，PID 输出满，变频器 50 Hz，管网压力冲高'),
              F('PU1', 'actuator_jam', '水泵叶轮卡住：压力掉到 0，低压报警'),
              F('VF1', 'vfd_phase_loss', '变频器进线缺相：直流母线电压低，带载时跳欠压 / 缺相故障')])

RB_BOX = {'kind': 'box', 'color': 'orange', 'h': 0.2, 'w': 0.25}
scene(id='s18_robot_handshake', level=18, name='码垛机器人与输送线握手',
      desc='输送线把箱子逐个送到取件位，码垛机器人（自带控制器）按 PLC 的启动信号取件、码到托盘上。PLC 和机器人用就绪 / 启动 / 完成 / 安全区信号握手，托盘满了等人换托盘。',
      cell={'size': [8, 4.4], 'components': [
          C('E1', 'emitter', (-3.6, 0, EMIT), interval='uniform(5,6)', label='来料', parts=[RB_BOX]),
          belt('C1', -1.3, 0, 5.0, speed=0.3, label='来料输送带'),
          C('ST2', 'stopper', (0.4, 0, 0), label='放行挡块', normally_up=True),
          C('S2', 'diffuse_sensor', (0.27, 0.35, BEAM), label='等待位光电'),
          C('S3', 'diffuse_sensor', (0.62, 0.35, BEAM), label='过挡块光电'),
          C('ST1', 'stopper', (1.13, 0, 0), label='端头挡块', normally_up=True),
          C('S1', 'diffuse_sensor', (1.0, 0.35, BEAM), label='取件位光电'),
          C('RB1', 'robot', (1.0, -1.1, 0), label='码垛机器人', pick_x=0.0, pick_y=1.1, pallet='PL1', cols=3, rows=1, layers=2),
          C('PL1', 'pallet', (2.2, -1.5, 0), size=(0.9, 0.5), label='托盘', height=0.3),
          *panel(x0=-3.6, y=1.8, extra=[C('LAMP_ALM', 'lamp', (0, 0, 0), label='报警', color='red'),
                                         C('LAMP_FULL', 'lamp', (0, 0, 0), label='托盘满', color='yellow'),
                                         C('RESET', 'button', (0, 0, 0), label='复位', color='blue'),
                                         C('PAL_OK', 'button', (0, 0, 0), label='托盘已换', color='green')])]},
      task="""## 任务：码垛机器人与输送线握手

箱子从来料输送带 C1 过来，先停在**等待位**（放行挡块 `ST2`、光电 `S2`），放行后经过过挡块光电 `S3`，走到线尾的**取件位**（端头挡块 `ST1`、光电 `S1`），
码垛机器人 `RB1` 把它取走、码到托盘 `PL1` 上（一层 3 个、码 2 层，码法由机器人自己的程序决定）。

机器人有自己的控制器，PLC 只和它**握手**：

| 方向 | 信号 | 含义 |
|---|---|---|
| PLC → 机器人 | `RB1_START` | 启动一个取放循环：置 1 并保持，等到 `RB1_DONE` = 1 再断开 |
| PLC → 机器人 | `RB1_SWAP` | 换托盘（上升沿，托盘满时才有效） |
| PLC → 机器人 | `RB1_RESET` | 报警复位（上升沿） |
| 机器人 → PLC | `RB1_READY` | 就绪：空闲、没有报警、托盘没满 |
| 机器人 → PLC | `RB1_BUSY` / `RB1_DONE` | 取放中 / 循环完成（保持到 `RB1_START` 断开） |
| 机器人 → PLC | `RB1_CLEAR` | 手臂在输送线**危险区**外 |
| 机器人 → PLC | `RB1_FULL` / `RB1_ALARM` | 托盘满 / 报警（取件位没有箱子、急停打断） |

1. 启停、急停同前；运行时 C1 一直转，箱子靠两个挡块停住（挡块平时升起，`ST2_LOWER` = 1 时 `ST2` 落下放行）；
2. **放行**：取件位空（`S1` = 0）、机器人在危险区外（`RB1_CLEAR` = 1）、等待位有箱子时，落下 `ST2` 放行**一个**箱子，箱子刚过挡块（`S3` = 1）就升起，挡住后面的箱子；
   机器人不在危险区外时，**任何时候**都不能落下 `ST2`；
3. **取件**：箱子到取件位停稳（`S1` 接通后约 0.3 s）、机器人就绪（`RB1_READY`）时置 `RB1_START`，等到 `RB1_DONE` 再断开；
   机器人没就绪时不能给启动；15 s 还没等到完成就算**握手超时**：报警灯 `LAMP_ALM` 亮，断开启动；
4. **托盘满**（`RB1_FULL`）时托盘满灯 `LAMP_FULL` 亮；操作员换好托盘后按 **托盘已换**（`PAL_OK`），PLC 给 `RB1_SWAP` 一个脉冲；
5. 机器人报警（`RB1_ALARM`）时报警灯亮；按 **复位**（`RESET`）时给 `RB1_RESET`，复位机器人报警、熄灭报警灯；
6. 连续运行 3 分钟：机器人至少码 15 个箱子、换 2 次托盘，没有碰撞。
""",
      hints=['放行和取件各管各的：放行用一个"箱子在路上"的标志（放行时置位、S1 上升沿复位），S3 看到箱子就升起挡块；取件写成 CASE：0 等料 → 1 等完成 → 2 等完成信号消失。',
             '握手的要点：RB1_START 置 1 以后一直保持，直到看到 RB1_DONE；断开 RB1_START 以后 RB1_DONE 才会回 0，这时才能开始下一个循环。',
             '放行条件里一定要有 RB1_CLEAR：机器人手臂还在取件位附近时，下一个箱子不能往里送。',
             '"托盘已换"按钮用上升沿（R_TRIG），只在 RB1_FULL = 1 时给 RB1_SWAP。'],
      ref_st="""PROGRAM RobotCell
VAR
    RUN : BOOL;
    ALM : BOOL;                 (* 报警（灯） *)
    REL : BOOL;                 (* 正在放行一个箱子（ST2 落下） *)
    TRANSIT : BOOL;             (* 放行的箱子还在去取件位的路上 *)
    S1_RISE : R_TRIG;
    R_STEP : INT := 0;          (* 取件：0 等料  1 等完成  2 等完成信号消失 *)
    R_SET : TON;
    R_TMO : TON;
    PAL_TRIG : R_TRIG;
    SWAP : BOOL;
    SWAP_T : TON;
END_VAR
""" + RUN_ST + """    C1_FWD := RUN;
    IF RESET THEN
        ALM := FALSE;
    END_IF;
    RB1_RESET := RESET;

    (* ---------- 放行：取件位空、机器人在危险区外、等待位有箱子 → ST2 落下，箱子过了 S3 就升起 ---------- *)
    S1_RISE(CLK := S1);
    IF S1_RISE.Q THEN
        TRANSIT := FALSE;
    END_IF;
    IF RUN AND NOT REL AND NOT TRANSIT AND S2 AND NOT S1 AND RB1_CLEAR THEN
        REL := TRUE;
        TRANSIT := TRUE;
    END_IF;
    IF S3 OR NOT RB1_CLEAR OR NOT RUN THEN
        REL := FALSE;
    END_IF;
    ST2_LOWER := REL AND RB1_CLEAR;

    (* ---------- 取件：停稳、就绪 → 置 START 并保持，等 DONE ---------- *)
    R_SET(IN := S1 AND R_STEP = 0, PT := T#300MS);
    R_TMO(IN := R_STEP = 1, PT := T#15S);
    CASE R_STEP OF
        0: IF RUN AND R_SET.Q AND RB1_READY THEN R_STEP := 1; END_IF;
        1: IF RB1_DONE THEN R_STEP := 2;
           ELSIF R_TMO.Q THEN ALM := TRUE; R_STEP := 2;      (* 握手超时 *)
           END_IF;
        2: IF NOT RB1_DONE THEN R_STEP := 0; END_IF;
    END_CASE;
    RB1_START := R_STEP = 1;

    (* ---------- 托盘满：灯亮；按"托盘已换"给换托盘脉冲 ---------- *)
    PAL_TRIG(CLK := PAL_OK);
    IF PAL_TRIG.Q AND RB1_FULL THEN
        SWAP := TRUE;
    END_IF;
    SWAP_T(IN := SWAP, PT := T#500MS);
    IF SWAP_T.Q THEN
        SWAP := FALSE;
    END_IF;
    RB1_SWAP := SWAP;
    LAMP_FULL := RB1_FULL;

    IF RB1_ALARM THEN
        ALM := TRUE;
    END_IF;
    LAMP_ALM := ALM;
END_PROGRAM
""", ref_vars=[],
      test={'duration': 212, 'steps': [{'t': 0.0, 'until': 200.0, 'key': 'clear_ok', 'watch': {'only_when': ['ST2_LOWER', 'RB1_CLEAR']},
                                        'desc': '机器人不在危险区外（RB1_CLEAR = 0）时放行挡块 ST2 落下了'}] + start_steps('C1_FWD') +
            [{'t': 75.0, 'press': 'PAL_OK'}, {'t': 130.0, 'press': 'PAL_OK'}, {'t': 185.0, 'press': 'PAL_OK'}, {'t': 200.0, 'snapshot': True}] +
            estop_steps(201.0, ['C1_FWD', 'ST2_LOWER'], 'C1_FWD')},
      rules=[{'key': 'robots.RB1.placed', 'label': '码到托盘上的箱子数', 'op': '>=', 'value': 15, 'weight': 30, 'mention': ['至少码 15 个']},
             {'key': 'robots.RB1.pallets', 'label': '换托盘次数', 'op': '>=', 'value': 2, 'weight': 10, 'mention': ['换 2 次托盘']},
             {'key': 'robots.RB1.bad_start', 'label': '机器人没就绪时给启动的次数', 'op': '==', 'value': 0, 'weight': 15, 'mention': ['没就绪时不能给启动']},
             {'key': 'clear_ok', 'label': '机器人不在危险区外时不放行', 'op': '==', 'value': 1, 'weight': 15, 'mention': ['任何时候']},
             {'key': 'collisions', 'label': '碰撞次数', 'op': '==', 'value': 0, 'weight': 5}] + [dict(r) for r in STD_RULES],
      faults=[F('RB1_DONE', 'wire_break', '机器人完成信号断线：机器人放完箱子回原位了，PLC 还在等完成，握手超时报警，线停住'),
              F('RB1_CLEAR', 'wire_break', '安全区信号断线：PLC 认为机器人一直在危险区里，不再放行，取件位一直空着'),
              F('RB1', 'actuator_slow', '机器人速度倍率被调低：码垛变慢，来料在等待位排队'),
              F('RB1', 'actuator_jam', '机器人卡住不动：一直在取放中，握手超时报警'),
              F('S1', 'sensor_stuck_off', '取件位光电坏：箱子到了也不启动机器人，后面的箱子不再放行'),
              F('S3', 'sensor_stuck_off', '过挡块光电坏：挡块落下后不升起，箱子一个接一个冲向取件位'),
              F('ST2', 'actuator_jam', '放行挡块卡住不落：箱子过不去，机器人一直空等')])

# ---------------------------------------------------------------- 19 伺服单轴（MC_ 指令子集）
AX_TAGS = [{'name': 'RUN', 'type': 'Bool', 'addr': '%M10.0', 'comment': '运行（启停自锁）'},
           {'name': 'Step', 'type': 'Int', 'addr': '%MW20', 'comment': '自动顺序的步：0 等待、1 回原点、2 定位、3 打标、4 回零后等待'},
           {'name': 'Idx', 'type': 'Int', 'addr': '%MW22', 'comment': '第几个点（0–2 打标点，3 = 回到 0 mm）'},
           {'name': 'Pos', 'type': 'Real', 'addr': '%MD24', 'comment': '这一次定位的目标位置 mm'}]
AX_UDT = {'name': 'Axis_Ref', 'members': [
    {'name': 'Ready', 'type': 'Bool'}, {'name': 'Homed', 'type': 'Bool'}, {'name': 'Busy', 'type': 'Bool'}, {'name': 'InPos', 'type': 'Bool'},
    {'name': 'Fault', 'type': 'Bool'}, {'name': 'FaultCode', 'type': 'Int'}, {'name': 'Pos', 'type': 'DInt'},
    {'name': 'On', 'type': 'Bool'}, {'name': 'Ack', 'type': 'Bool'}, {'name': 'Home', 'type': 'Bool'}, {'name': 'Go', 'type': 'Bool'},
    {'name': 'PosSet', 'type': 'DInt'}, {'name': 'VelSet', 'type': 'Int'}, {'name': 'JogP', 'type': 'Bool'}, {'name': 'JogN', 'type': 'Bool'},
    {'name': 'Halt', 'type': 'Bool'}]}
_AX = [{'name': 'Axis', 'type': '"Axis_Ref"', 'section': 'VAR_IN_OUT'}]
_AX_EDGE = [{'name': 'Edge', 'type': 'R_TRIG', 'section': 'VAR'}, {'name': 'Active', 'type': 'Bool', 'section': 'VAR'},
            {'name': 'Moved', 'type': 'Bool', 'section': 'VAR'}]
AX_FBS = [
    {'name': 'Ax_Power', 'kind': 'FB', 'number': 1, 'lang': 'SCL',
     'vars': _AX + [{'name': 'Enable', 'type': 'Bool', 'section': 'VAR_INPUT'}, {'name': 'Status', 'type': 'Bool', 'section': 'VAR_OUTPUT'},
                    {'name': 'Error', 'type': 'Bool', 'section': 'VAR_OUTPUT'}, {'name': 'ErrorID', 'type': 'Int', 'section': 'VAR_OUTPUT'}],
     'source': """// 用法同 MC_Power：Enable = 1 伺服使能，Status = 1 伺服就绪
#Axis.On := #Enable;
#Status := #Axis.Ready;
#Error := #Axis.Fault;
#ErrorID := #Axis.FaultCode;
"""},
    {'name': 'Ax_Reset', 'kind': 'FB', 'number': 2, 'lang': 'SCL',
     'vars': _AX + [{'name': 'Execute', 'type': 'Bool', 'section': 'VAR_INPUT'}, {'name': 'Done', 'type': 'Bool', 'section': 'VAR_OUTPUT'},
                    {'name': 'Busy', 'type': 'Bool', 'section': 'VAR_OUTPUT'}],
     'source': """// 用法同 MC_Reset：Execute 上升沿复位伺服故障
#Axis.Ack := #Execute;
#Done := #Execute AND NOT #Axis.Fault;
#Busy := #Execute AND #Axis.Fault;
"""},
    {'name': 'Ax_Home', 'kind': 'FB', 'number': 3, 'lang': 'SCL',
     'vars': _AX + [{'name': 'Execute', 'type': 'Bool', 'section': 'VAR_INPUT'}, {'name': 'Done', 'type': 'Bool', 'section': 'VAR_OUTPUT'},
                    {'name': 'Busy', 'type': 'Bool', 'section': 'VAR_OUTPUT'}, {'name': 'Error', 'type': 'Bool', 'section': 'VAR_OUTPUT'}] + _AX_EDGE,
     'source': """// 用法同 MC_Home：Execute 上升沿开始回原点；找到原点开关后实际位置 = 0，Done = 1（Execute 保持为 1 期间一直为 1）
#Edge(CLK := #Execute);
IF #Edge.Q THEN
    #Active := TRUE;
    #Moved := FALSE;
    #Done := FALSE;
    #Error := FALSE;
END_IF;
IF #Active THEN
    IF #Axis.Busy THEN
        #Moved := TRUE;
    END_IF;
    IF #Axis.Fault OR NOT #Axis.Ready THEN
        #Error := TRUE;
        #Active := FALSE;
    ELSIF #Moved AND NOT #Axis.Busy THEN
        #Done := #Axis.Homed;
        #Error := NOT #Axis.Homed;
        #Active := FALSE;
    END_IF;
END_IF;
IF NOT #Execute AND NOT #Active THEN
    #Done := FALSE;
    #Error := FALSE;
END_IF;
#Axis.Home := #Active;
#Busy := #Active;
"""},
    {'name': 'Ax_MoveAbsolute', 'kind': 'FB', 'number': 4, 'lang': 'SCL',
     'vars': _AX + [{'name': 'Execute', 'type': 'Bool', 'section': 'VAR_INPUT'}, {'name': 'Position', 'type': 'Real', 'section': 'VAR_INPUT'},
                    {'name': 'Velocity', 'type': 'Real', 'section': 'VAR_INPUT'}, {'name': 'Done', 'type': 'Bool', 'section': 'VAR_OUTPUT'},
                    {'name': 'Busy', 'type': 'Bool', 'section': 'VAR_OUTPUT'}, {'name': 'CommandAborted', 'type': 'Bool', 'section': 'VAR_OUTPUT'},
                    {'name': 'Error', 'type': 'Bool', 'section': 'VAR_OUTPUT'}] + _AX_EDGE,
     'source': """// 用法同 MC_MoveAbsolute：Execute 上升沿按 Velocity（mm/s）走到 Position（mm），到位停稳后 Done = 1
// 被点动、停止打断时 CommandAborted = 1；驱动器报故障时 Error = 1
#Edge(CLK := #Execute);
IF #Edge.Q THEN
    #Axis.PosSet := REAL_TO_DINT(#Position * 1000.0);    // 驱动器的位置单位是 µm
    #Axis.VelSet := REAL_TO_INT(#Velocity);
    #Active := TRUE;
    #Moved := FALSE;
    #Done := FALSE;
    #CommandAborted := FALSE;
    #Error := FALSE;
END_IF;
IF #Active THEN
    IF #Axis.Busy THEN
        #Moved := TRUE;
    END_IF;
    IF #Axis.Fault THEN
        #Error := TRUE;
        #Active := FALSE;
    ELSIF NOT #Axis.Ready THEN
        #CommandAborted := TRUE;
        #Active := FALSE;
    ELSIF #Moved AND NOT #Axis.Busy THEN
        #Done := #Axis.InPos;
        #CommandAborted := NOT #Axis.InPos;
        #Active := FALSE;
    END_IF;
END_IF;
IF NOT #Execute AND NOT #Active THEN
    #Done := FALSE;
    #CommandAborted := FALSE;
    #Error := FALSE;
END_IF;
#Axis.Go := #Active;
#Busy := #Active;
"""},
    {'name': 'Ax_MoveJog', 'kind': 'FB', 'number': 5, 'lang': 'SCL',
     'vars': _AX + [{'name': 'JogForward', 'type': 'Bool', 'section': 'VAR_INPUT'}, {'name': 'JogBackward', 'type': 'Bool', 'section': 'VAR_INPUT'},
                    {'name': 'Busy', 'type': 'Bool', 'section': 'VAR_OUTPUT'}, {'name': 'Error', 'type': 'Bool', 'section': 'VAR_OUTPUT'}],
     'source': """// 用法同 MC_MoveJog：按住 JogForward / JogBackward 点动（点动速度在驱动器参数里，100 mm/s），松开减速停
#Axis.JogP := #JogForward AND NOT #JogBackward;
#Axis.JogN := #JogBackward AND NOT #JogForward;
#Busy := (#JogForward XOR #JogBackward) AND #Axis.Busy;
#Error := #Axis.Fault;
"""},
    {'name': 'Ax_Halt', 'kind': 'FB', 'number': 6, 'lang': 'SCL',
     'vars': _AX + [{'name': 'Execute', 'type': 'Bool', 'section': 'VAR_INPUT'}, {'name': 'Done', 'type': 'Bool', 'section': 'VAR_OUTPUT'},
                    {'name': 'Busy', 'type': 'Bool', 'section': 'VAR_OUTPUT'}, {'name': 'Edge', 'type': 'R_TRIG', 'section': 'VAR'},
                    {'name': 'Active', 'type': 'Bool', 'section': 'VAR'}],
     'source': """// 用法同 MC_Halt：Execute 上升沿减速停止，停住后 Done = 1
#Edge(CLK := #Execute);
IF #Edge.Q THEN
    #Active := TRUE;
    #Done := FALSE;
END_IF;
#Axis.Halt := #Active;
IF #Active AND NOT #Axis.Busy THEN
    #Active := FALSE;
    #Done := TRUE;
END_IF;
IF NOT #Execute THEN
    #Done := FALSE;
END_IF;
#Busy := #Active;
"""}]
AX_DBS = [{'name': 'Power_DB', 'number': 1, 'kind': 'instance', 'of': 'Ax_Power'},
          {'name': 'Reset_DB', 'number': 2, 'kind': 'instance', 'of': 'Ax_Reset'},
          {'name': 'Home_DB', 'number': 3, 'kind': 'instance', 'of': 'Ax_Home'},
          {'name': 'Move_DB', 'number': 4, 'kind': 'instance', 'of': 'Ax_MoveAbsolute'},
          {'name': 'Jog_DB', 'number': 5, 'kind': 'instance', 'of': 'Ax_MoveJog'},
          {'name': 'Halt_DB', 'number': 6, 'kind': 'instance', 'of': 'Ax_Halt'},
          {'name': 'Mark_T', 'number': 7, 'kind': 'instance', 'of': 'TON'},
          {'name': 'Wait_T', 'number': 8, 'kind': 'instance', 'of': 'TON'},
          {'name': 'Axes', 'number': 9, 'kind': 'global', 'vars': [{'name': 'AX1', 'type': '"Axis_Ref"', 'comment': '伺服滑台 AX1 的轴数据'}]}]
AX_IO_IN = """// ---- 驱动器 → 轴数据 "Axes".AX1（已经写好；真实设备一般用 PROFINET 报文交换这些数据）
"Axes".AX1.Ready := "AX1_READY";
"Axes".AX1.Homed := "AX1_HOMED";
"Axes".AX1.Busy := "AX1_BUSY";
"Axes".AX1.InPos := "AX1_IN_POS";
"Axes".AX1.Fault := "AX1_FAULT";
"Axes".AX1.FaultCode := "AX1_FAULT_CODE";
"Axes".AX1.Pos := "AX1_POS";

"""
AX_IO_OUT = """
// ---- 轴数据 → 驱动器（已经写好）
"AX1_ON" := "Axes".AX1.On;
"AX1_ACK" := "Axes".AX1.Ack;
"AX1_HOME" := "Axes".AX1.Home;
"AX1_GO" := "Axes".AX1.Go;
"AX1_POS_SET" := "Axes".AX1.PosSet;
"AX1_VEL_SET" := "Axes".AX1.VelSet;
"AX1_JOG_P" := "Axes".AX1.JogP;
"AX1_JOG_N" := "Axes".AX1.JogN;
"AX1_HALT" := "Axes".AX1.Halt;
"""
AX_OB1 = """// 启停：启动自锁，停止、急停是常闭按钮
"RUN" := ("START" OR "RUN") AND "STOP" AND "ESTOP";
"LAMP_RUN" := "RUN";

// 伺服使能、故障复位、故障报警
"Power_DB"(Axis := "Axes".AX1, Enable := "RUN");
"Reset_DB"(Axis := "Axes".AX1, Execute := "RESET");
"LAMP_ALM" := "Power_DB".Error;

// 手动：旋钮打到手动时，按住点动按钮点动
"Jog_DB"(Axis := "Axes".AX1, JogForward := "RUN" AND "MAN" AND "JOG_P", JogBackward := "RUN" AND "MAN" AND "JOG_N");

// 自动：回原点 → 200 / 500 / 800 mm 各打一个点 → 回到 0 mm 等 1 s → 下一轮
IF NOT "RUN" OR "MAN" OR "Power_DB".Error THEN
    "Step" := 0;
END_IF;
"Mark_T"(IN := "Step" = 3, PT := T#500MS);
"Wait_T"(IN := "Step" = 4, PT := T#1S);
CASE "Step" OF
    0:  IF "RUN" AND NOT "MAN" AND "Power_DB".Status THEN
            "Idx" := 0;
            IF "Axes".AX1.Homed THEN
                "Step" := 2;
            ELSE
                "Step" := 1;
            END_IF;
        END_IF;
    1:  IF "Home_DB".Done THEN
            "Step" := 2;
        END_IF;
    2:  IF "Move_DB".Done THEN
            IF "Idx" < 3 THEN
                "Step" := 3;
            ELSE
                "Step" := 4;
            END_IF;
        END_IF;
    3:  IF "Mark_T".Q THEN                   // 打标 0.5 s
            "Idx" := "Idx" + 1;
            "Step" := 2;
        END_IF;
    4:  IF "Wait_T".Q THEN                   // 回到 0 mm 等 1 s
            "Idx" := 0;
            "Step" := 2;
        END_IF;
END_CASE;

// 目标位置在调用 Move_DB 之前算好（这一步刚换了点也能用上新的位置）
CASE "Idx" OF
    0: "Pos" := 200.0;
    1: "Pos" := 500.0;
    2: "Pos" := 800.0;
    ELSE
        "Pos" := 0.0;
END_CASE;
"Home_DB"(Axis := "Axes".AX1, Execute := "Step" = 1);
"Move_DB"(Axis := "Axes".AX1, Execute := "Step" = 2, Position := "Pos", Velocity := 300.0);
"AX1_TOOL" := "Step" = 3;
"""


def ax_project(ob1):
    return {'format': 'vf-plc-project', 'version': 1, 'dialect': 'siemens', 'device': None, 'tags': copy.deepcopy(AX_TAGS),
            'udts': [copy.deepcopy(AX_UDT)],
            'blocks': [{'name': 'Main', 'kind': 'OB', 'number': 1, 'lang': 'SCL', 'vars': [], 'source': AX_IO_IN + ob1 + AX_IO_OUT}]
            + copy.deepcopy(AX_FBS),
            'dbs': copy.deepcopy(AX_DBS), 'watch': [], 'force': []}


scene(id='s19_servo_axis', level=19, name='伺服单轴定位（回原点 + 绝对定位）',
      desc='伺服滑台带打标头，在工件上 200、500、800 mm 三个位置打点：先回原点，再绝对定位；项目里的功能块用法同 MC_Power、MC_Home、MC_MoveAbsolute 等运动控制指令。',
      cell={'size': [6, 3.6], 'components': [
          C('AX1', 'servo_axis', (0.2, -0.3, 0.8), size=(1.2, 0.3), label='伺服滑台', targets='200,500,800'),
          *panel(x0=-2.6, y=1.3, extra=[C('LAMP_ALM', 'lamp', (0, 0, 0), label='报警', color='red'),
                                         C('RESET', 'button', (0, 0, 0), label='复位', color='blue'),
                                         C('MAN', 'switch', (0, 0, 0), label='手动'),
                                         C('JOG_N', 'button', (0, 0, 0), label='点动 −', color='white'),
                                         C('JOG_P', 'button', (0, 0, 0), label='点动 +', color='white')])]},
      task="""## 任务：伺服单轴定位（回原点 + 绝对定位）

伺服滑台 `AX1`（行程 1.2 m）由伺服驱动器带动，驱动器自带基本定位器：PLC 给使能、回原点、目标位置和速度，位置曲线由驱动器自己走。
滑台上装着打标头（`AX1_TOOL`），要在下面的工件上 **200 mm、500 mm、800 mm** 三个位置打点。

项目里已经有 6 个功能块，**引脚和用法同西门子的 MC_ 运动控制指令**：Execute 上升沿启动，完成后 Done = 1（Execute 保持为 1 期间一直为 1），Busy 正在执行，Error 出错：

| 功能块 | 对应指令 | 作用 |
|---|---|---|
| `Ax_Power` | MC_Power | Enable = 1 伺服使能；Status = 1 就绪；Error / ErrorID 故障和故障码 |
| `Ax_Reset` | MC_Reset | Execute 上升沿复位伺服故障 |
| `Ax_Home` | MC_Home | 回原点：滑台找原点开关，找到后实际位置 = 0 mm |
| `Ax_MoveAbsolute` | MC_MoveAbsolute | 按 Velocity（mm/s）走到 Position（mm） |
| `Ax_MoveJog` | MC_MoveJog | 按住 JogForward / JogBackward 点动，松开停 |
| `Ax_Halt` | MC_Halt | 减速停止 |

轴的数据放在全局数据块 `Axes` 的 `AX1` 里（PLC 数据类型 `Axis_Ref`），调用功能块时写 `Axis := "Axes".AX1`（相当于 MC_ 指令的工艺对象）；
Main（OB1）的开头和结尾已经写好了驱动器 I/O 和 `"Axes".AX1` 之间的传送。背景数据块 `Power_DB`、`Reset_DB`、`Home_DB`、`Move_DB`、`Jog_DB`、`Halt_DB`，
定时器 `Mark_T`、`Wait_T` 和变量 `RUN`、`Step`、`Idx`、`Pos` 也都建好了，程序写在 Main 中间。

1. 启停、急停同前；运行时伺服使能（`Ax_Power`），停止、急停时断开使能；
2. 自动运行时，伺服没回过原点（`AX1_HOMED` = 0）就先回原点；**没回原点不能定位**（驱动器会报故障 3）；
3. 自动（旋钮 `MAN` = 0）：依次定位到 200、500、800 mm（速度 300 mm/s），每到一个位置、定位完成后打标（`AX1_TOOL` = 1 保持 0.5 s）；
   三个点打完回到 0 mm 等 1 s，再开始下一轮；
4. 打的点必须在目标位置 **±0.5 mm** 以内，滑台停稳才能打标，运动中打标头不能放下；1 分 40 秒内**至少打 24 个点**；
5. 手动（`MAN` = 1）：自动停下，按住 `JOG_P` / `JOG_N` **点动**（100 mm/s），松开就停；
6. 伺服故障（`AX1_FAULT`）时报警灯 `LAMP_ALM` 亮，按 **复位**（`RESET`）复位故障；滑台不能撞两端的**硬限位**。

驱动器故障码 `AX1_FAULT_CODE`：1 正向硬限位、2 负向硬限位、3 没回原点就启动定位、4 目标位置超出软限位（0–1100 mm）或速度为 0、5 跟随误差过大（机械卡住）。
""",
      hints=['先把顺序画出来：0 等待 → 1 回原点 → 2 定位 → 3 打标 → 4 回零后等待；用 Step 写 CASE，Idx 记第几个点。',
             '功能块要看到 Execute 的上升沿才启动：同一个 Move_DB 连续走几个点时，每走完一个先让 Execute 变 0（打标那一步），下一步再置 1。',
             '目标位置在调用 Move_DB 之前算好（CASE Idx …），不然刚换点的那一拍用的还是上一个点。',
             '调用写法："Move_DB"(Axis := "Axes".AX1, Execute := "Step" = 2, Position := "Pos", Velocity := 300.0);',
             '回原点以后实际位置 AX1_POS 是 µm：200 mm 读作 200000。'],
      ref_project=ax_project(AX_OB1), start_project=ax_project('// ---- 在这里写你的程序 ----\n'),
      ref_st='', ref_vars=[],
      test={'duration': 112, 'steps': start_steps('AX1_ON') + [
          {'t': 100.0, 'snapshot': True},
          {'t': 100.2, 'set': ['MAN', 1]},
          {'t': 101.5, 'press': 'JOG_P', 'hold': 1.5},
          {'t': 102.5, 'key': 'jog_ok', 'check': {'in': 'AX1_BUSY', 'eq': True}, 'desc': '手动时按住正向点动，滑台没有动（AX1_BUSY = 0）'}]
          + estop_steps(105.0, ['AX1_ON', 'AX1_GO', 'AX1_JOG_P', 'AX1_JOG_N', 'AX1_TOOL'], 'AX1_ON')},
      rules=[{'key': 'axes.AX1.marks_ok', 'label': '打在目标位置上的点数', 'op': '>=', 'value': 24, 'weight': 35, 'mention': ['至少打 24 个点']},
             {'key': 'axes.AX1.marks_bad', 'label': '打偏或运动中打标的次数', 'op': '==', 'value': 0, 'weight': 15, 'mention': ['±0.5 mm']},
             {'key': 'axes.AX1.unhomed', 'label': '没回原点就启动定位的次数', 'op': '==', 'value': 0, 'weight': 10, 'mention': ['先回原点']},
             {'key': 'axes.AX1.limit_hits', 'label': '撞硬限位次数', 'op': '==', 'value': 0, 'weight': 5, 'mention': ['硬限位']},
             {'key': 'jog_ok', 'label': '手动点动', 'op': '==', 'value': 1, 'weight': 10, 'mention': ['点动']}] + [dict(r) for r in STD_RULES],
      faults=[F('AX1', 'actuator_jam', '丝杠卡死：伺服报跟随误差过大（故障码 5），报警灯亮'),
              F('AX1', 'actuator_slow', '伺服速度被限：定位明显变慢，打的点数不够'),
              F('AX1_IN_POS', 'wire_break', '定位完成信号断线：滑台到位停下了，PLC 一直等定位完成，不打标'),
              F('AX1_HOMED', 'wire_break', '回原点完成信号断线：滑台回到原点停下了，程序一直等回原点完成'),
              F('JOG_P', 'sensor_stuck_off', '正向点动按钮坏：手动时按住没反应')])

# ---------------------------------------------------------------- 20 饮料包装线（多个 FB + 装箱机）
def _pv(name, typ, sec, comment=''):
    v = {'name': name, 'type': typ, 'section': sec}
    if comment:
        v['comment'] = comment
    return v


FP_FBS = [
    {'name': 'Fill', 'kind': 'FB', 'number': 1, 'lang': 'SCL',
     'vars': [_pv('Run', 'Bool', 'VAR_INPUT', '线体运行'), _pv('Present', 'Bool', 'VAR_INPUT', '灌装位有瓶（光电）'),
              _pv('Level', 'Bool', 'VAR_INPUT', '液位开关'), _pv('Ack', 'Bool', 'VAR_INPUT', '复位报警'),
              _pv('Valve', 'Bool', 'VAR_OUTPUT', '灌装阀'), _pv('Hold', 'Bool', 'VAR_OUTPUT', '挡瓶器升起'),
              _pv('Fault', 'Bool', 'VAR_OUTPUT', '报警：灌装超时'),
              _pv('Step', 'Int', 'VAR', '0 等瓶  1 灌装  2 放行'), _pv('TSet', 'TON', 'VAR'), _pv('TTmo', 'TON', 'VAR'), _pv('TPass', 'TON', 'VAR')],
     'source': """// 灌装工位：0 等瓶 → 1 灌装 → 2 放行。FB 里只用自己的引脚（#…），不直接读写 I/O，换一条线也能直接用
#TSet(IN := #Present AND #Step = 0, PT := T#300MS);       // 瓶子挡停后等 0.3 s 停稳
#TTmo(IN := #Step = 1, PT := T#8S);
#TPass(IN := #Step = 2, PT := T#800MS);
CASE #Step OF
    0:  IF #Run AND #TSet.Q THEN
            #Step := 1;
        END_IF;
    1:  IF #Level THEN
            #Step := 2;
        ELSIF #TTmo.Q THEN                                 // 8 s 液位还没到：报警并放行
            #Fault := TRUE;
            #Step := 2;
        END_IF;
    2:  IF #TPass.Q THEN
            #Step := 0;
        END_IF;
END_CASE;
IF #Ack THEN
    #Fault := FALSE;
END_IF;
#Valve := #Run AND #Step = 1 AND NOT #Level AND #Present;
#Hold := #Step <> 2;
"""},
    {'name': 'Cap', 'kind': 'FB', 'number': 2, 'lang': 'SCL',
     'vars': [_pv('Run', 'Bool', 'VAR_INPUT', '线体运行'), _pv('Present', 'Bool', 'VAR_INPUT', '旋盖位有瓶（光电）'),
              _pv('Ready', 'Bool', 'VAR_INPUT', '旋盖机就绪'), _pv('Done', 'Bool', 'VAR_INPUT', '旋盖机完成'),
              _pv('McAlarm', 'Bool', 'VAR_INPUT', '旋盖机报警'), _pv('Ack', 'Bool', 'VAR_INPUT', '复位报警'),
              _pv('Start', 'Bool', 'VAR_OUTPUT', '启动旋盖（保持到完成）'), _pv('Hold', 'Bool', 'VAR_OUTPUT', '挡瓶器升起'),
              _pv('Fault', 'Bool', 'VAR_OUTPUT', '报警：旋盖机报警或超时'),
              _pv('Step', 'Int', 'VAR', '0 等瓶  1 旋盖  2 放行'), _pv('TSet', 'TON', 'VAR'), _pv('TTmo', 'TON', 'VAR'), _pv('TPass', 'TON', 'VAR')],
     'source': """// 旋盖工位：0 等瓶 → 1 和旋盖机握手 → 2 放行
#TSet(IN := #Present AND #Step = 0, PT := T#300MS);
#TTmo(IN := #Step = 1, PT := T#6S);
#TPass(IN := #Step = 2, PT := T#800MS);
CASE #Step OF
    0:  IF #Run AND #TSet.Q AND #Ready THEN
            #Step := 1;
        END_IF;
    1:  IF #Done THEN
            #Step := 2;
        ELSIF #McAlarm OR #TTmo.Q THEN                     // 旋盖机报警或 6 s 没完成：报警，放行这个瓶子
            #Fault := TRUE;
            #Step := 2;
        END_IF;
    2:  IF #TPass.Q THEN
            #Step := 0;
        END_IF;
END_CASE;
IF #Ack THEN
    #Fault := FALSE;
END_IF;
#Start := #Step = 1;
#Hold := #Step <> 2;
"""},
    {'name': 'Label', 'kind': 'FB', 'number': 3, 'lang': 'SCL',
     'vars': [_pv('Run', 'Bool', 'VAR_INPUT', '线体运行'), _pv('Product', 'Bool', 'VAR_INPUT', '物料电眼（看到瓶子）'),
              _pv('Gap', 'Bool', 'VAR_INPUT', '标签电眼（对准间隙 = 1）'), _pv('Delay', 'Time', 'VAR_INPUT', '看到瓶子到开始送标的延时'),
              _pv('Ack', 'Bool', 'VAR_INPUT', '复位报警'),
              _pv('Feed', 'Bool', 'VAR_OUTPUT', '送标'), _pv('Fault', 'Bool', 'VAR_OUTPUT', '报警：送标 1 s 没停到间隙'),
              _pv('Trig', 'R_TRIG', 'VAR'), _pv('Dly', 'TON', 'VAR'), _pv('Arm', 'Bool', 'VAR', '看到瓶子，正在延时'),
              _pv('Seen', 'Bool', 'VAR', '送标后已经看到标签'), _pv('GapRise', 'R_TRIG', 'VAR'), _pv('Tmo', 'TON', 'VAR')],
     'source': """// 贴标（不停瓶）：物料电眼看到瓶子 → 延时 → 送标，直到标签电眼看到下一个间隙
#Trig(CLK := #Product);
IF #Trig.Q AND #Run THEN
    #Arm := TRUE;
END_IF;
#Dly(IN := #Arm, PT := #Delay);
IF #Dly.Q THEN
    #Arm := FALSE;
    #Feed := TRUE;
    #Seen := FALSE;
END_IF;
IF #Feed AND NOT #Gap THEN
    #Seen := TRUE;                                         // 先看到标签（间隙电眼 = 0）
END_IF;
#GapRise(CLK := #Gap);
IF #Feed AND #Seen AND #GapRise.Q THEN
    #Feed := FALSE;                                        // 再看到下一个间隙就停
END_IF;
#Tmo(IN := #Feed, PT := T#1S);
IF #Tmo.Q THEN
    #Feed := FALSE;
    #Fault := TRUE;
END_IF;
IF NOT #Run THEN
    #Feed := FALSE;
    #Arm := FALSE;
END_IF;
IF #Ack THEN
    #Fault := FALSE;
END_IF;
"""},
    {'name': 'Reject', 'kind': 'FB', 'number': 4, 'lang': 'SCL',
     'vars': [_pv('Run', 'Bool', 'VAR_INPUT', '线体运行'), _pv('Detect', 'Bool', 'VAR_INPUT', '视觉：有瓶'),
              _pv('Ok', 'Bool', 'VAR_INPUT', '视觉：合格'), _pv('AtPusher', 'Bool', 'VAR_INPUT', '剔除位光电'),
              _pv('Front', 'Bool', 'VAR_INPUT', '剔除气缸伸出到位'),
              _pv('Push', 'Bool', 'VAR_OUTPUT', '剔除气缸伸出'),
              _pv('VcRise', 'R_TRIG', 'VAR'), _pv('Ng', 'Bool', 'VAR', '这个瓶子不合格，到剔除位要推出'), _pv('NgTrig', 'R_TRIG', 'VAR')],
     'source': """// 检测剔除：经过视觉时记下合格与否，到剔除位把不合格的推出
#VcRise(CLK := #Detect);
IF #VcRise.Q THEN
    #Ng := NOT #Ok;
END_IF;
#NgTrig(CLK := #AtPusher);
IF #NgTrig.Q AND #Ng AND #Run THEN
    #Push := TRUE;
    #Ng := FALSE;
END_IF;
IF #Front OR NOT #Run THEN
    #Push := FALSE;
END_IF;
"""},
    {'name': 'Pack', 'kind': 'FB', 'number': 5, 'lang': 'SCL',
     'vars': [_pv('Run', 'Bool', 'VAR_INPUT', '线体运行'),
              _pv('Arrived', 'Bool', 'VAR_INPUT', '进箱光电（下降沿 = 瓶子上了分组台）'), _pv('Ready', 'Bool', 'VAR_INPUT', '装箱机就绪'),
              _pv('Done', 'Bool', 'VAR_INPUT', '装箱机完成'), _pv('McAlarm', 'Bool', 'VAR_INPUT', '装箱机报警'),
              _pv('Ack', 'Bool', 'VAR_INPUT', '复位报警'), _pv('PerCase', 'Int', 'VAR_INPUT', '每箱瓶数'),
              _pv('Hold', 'Bool', 'VAR_OUTPUT', '挡瓶器升起'), _pv('Pack', 'Bool', 'VAR_OUTPUT', '启动装箱（保持到完成）'),
              _pv('Fault', 'Bool', 'VAR_OUTPUT', '报警：装箱机报警或超时'),
              _pv('Count', 'Int', 'VAR', '这一箱已经上了分组台的瓶数'), _pv('ArrTrig', 'F_TRIG', 'VAR'), _pv('Tmo', 'TON', 'VAR')],
     'source': """// 装箱：数进了装箱机的瓶子，够一箱启动装箱机
#ArrTrig(CLK := #Arrived);                                 // 下降沿：瓶子已经整个进了装箱机、上了分组台
IF #ArrTrig.Q THEN
    #Count := #Count + 1;
END_IF;
#Tmo(IN := #Pack, PT := T#15S);
IF #Pack THEN
    IF #Done THEN                                          // 装完：撤掉装箱信号，这一箱的计数减掉
        #Pack := FALSE;
        #Count := #Count - #PerCase;
    ELSIF #McAlarm OR #Tmo.Q THEN                          // 装箱机报警或 15 s 没装完：报警，计数清零，复位后重新数
        #Pack := FALSE;
        #Fault := TRUE;
        #Count := 0;
    END_IF;
ELSIF #Run AND #Ready AND NOT #Fault AND #Count >= #PerCase THEN
    #Pack := TRUE;
END_IF;
IF #Ack THEN
    #Fault := FALSE;
END_IF;
// 装箱机没就绪（装箱中、换箱、报警），或者已经进够一箱：挡住后面的瓶子
#Hold := NOT #Ready OR #Count >= #PerCase;
"""}]
FP_TODO = {'Cap': '// 旋盖工位：照着 Fill 写（0 等瓶 → 1 和旋盖机握手 → 2 放行）\n',
           'Label': '// 贴标：物料电眼看到瓶子 → 延时 #Delay → 送标，直到标签电眼看到下一个间隙\n',
           'Reject': '// 检测剔除：经过视觉时记下合格与否，到剔除位把不合格的推出\n',
           'Pack': '// 装箱：数进了装箱机的瓶子（#Arrived 下降沿），够一箱启动装箱机；装箱机没就绪或已经进够一箱时挡住后面的瓶子（#Hold）\n'}
FP_DBS = [{'name': 'Fill_DB', 'number': 1, 'kind': 'instance', 'of': 'Fill'},
          {'name': 'Cap_DB', 'number': 2, 'kind': 'instance', 'of': 'Cap'},
          {'name': 'Label_DB', 'number': 3, 'kind': 'instance', 'of': 'Label'},
          {'name': 'Reject_DB', 'number': 4, 'kind': 'instance', 'of': 'Reject'},
          {'name': 'Pack_DB', 'number': 5, 'kind': 'instance', 'of': 'Pack'}]
FP_TAGS = [{'name': 'RUN', 'type': 'Bool', 'addr': '%M10.0', 'comment': '运行（启停自锁）'}]
FP_HEAD = """// 启停：启动自锁，停止、急停是常闭按钮
"RUN" := ("START" OR "RUN") AND "STOP" AND "ESTOP";
"LAMP_RUN" := "RUN";
"C1_FWD" := "RUN";

// 每个工位一个 FB、一个背景数据块；I/O 在这里接到 FB 的引脚上（输入 :=，输出 =>）
"Fill_DB"(Run := "RUN", Present := "S_FILL", Level := "F1_LEVEL", Ack := "RESET",
          Valve => "F1_VALVE", Hold => "ST1_RAISE");
"""
FP_OB1 = FP_HEAD + """"Cap_DB"(Run := "RUN", Present := "S_CAP", Ready := "CP1_READY", Done := "CP1_DONE", McAlarm := "CP1_ALARM", Ack := "RESET",
         Start => "CP1_START", Hold => "ST2_RAISE");
"CP1_RESET" := "RESET";
"Label_DB"(Run := "RUN", Product := "S_LB", Gap := "LB1_GAP", Delay := T#950MS, Ack := "RESET",
           Feed => "LB1_FEED");
"Reject_DB"(Run := "RUN", Detect := "VC1_DETECT", Ok := "VC1_OK", AtPusher := "S_NG", Front := "P_NG_FRONT",
            Push => "P_NG_EXTEND");
"Pack_DB"(Run := "RUN", Arrived := "S_PK", Ready := "PK1_READY", Done := "PK1_DONE", McAlarm := "PK1_ALARM",
          Ack := "RESET", PerCase := 6, Hold => "ST3_RAISE", Pack => "PK1_PACK");
"PK1_RESET" := "RESET";

// 报警灯：任何一个工位报警，或者标签将尽、储液罐空
"LAMP_ALM" := "Fill_DB".Fault OR "Cap_DB".Fault OR "Label_DB".Fault OR "Pack_DB".Fault OR "LB1_LOW" OR NOT "F1_TANK_OK";
"""
FP_START_OB1 = FP_HEAD + """
// ---- 在这里调用其它工位的 FB（Cap_DB、Label_DB、Reject_DB、Pack_DB），再写报警灯 ----
"""


# 梯形图参考答案：同样的 5 个 FB 和背景数据块，Main 和 FB 都用梯形图。沿检测用沿触点（-|P|- / -|N|-），
# 沿存储位放在 FB 的静态变量里，代替 SCL 版本里的 R_TRIG / F_TRIG 实例
FP_EDGE_MEM = {'Trig': ('ProductMem', '沿存储位：物料电眼'), 'GapRise': ('GapMem', '沿存储位：标签电眼'),
               'VcRise': ('DetectMem', '沿存储位：视觉有瓶'), 'NgTrig': ('AtPusherMem', '沿存储位：剔除位光电'),
               'ArrTrig': ('ArrivedMem', '沿存储位：进箱光电')}
FP_FBS_LD = {
    'Fill': [
        R('瓶子挡停后等 0.3 s 停稳（步 0）', NO('#Present'), STEP_IS(0, '#Step'), TMR('TON', '#TSet', PT='T#300MS')),
        R('灌装超时 8 s（步 1）', STEP_IS(1, '#Step'), TMR('TON', '#TTmo', PT='T#8S')),
        R('放行 0.8 s（步 2）', STEP_IS(2, '#Step'), TMR('TON', '#TPass', PT='T#800MS')),
        R('步 0 → 1：瓶子停稳，开始灌装', STEP_IS(0, '#Step'), NO('#Run'), NO('#TSet.Q'), MOVE(1, '#Step')),
        R('步 1 → 2：液位到，放行', STEP_IS(1, '#Step'), NO('#Level'), MOVE(2, '#Step')),
        R('步 1 → 2：8 s 液位还没到，报警并放行', STEP_IS(1, '#Step'), NC('#Level'), NO('#TTmo.Q'), MOVE(2, '#Step'), SET('#Fault')),
        R('步 2 → 0：放行时间到', STEP_IS(2, '#Step'), NO('#TPass.Q'), MOVE(0, '#Step')),
        R('复位报警', NO('#Ack'), RST('#Fault')),
        R('灌装阀：灌装步里有瓶、液位没到才开', NO('#Run'), STEP_IS(1, '#Step'), NC('#Level'), NO('#Present'), COIL('#Valve')),
        R('挡瓶器：放行步落下', CMP('#Step', '<>', 2), COIL('#Hold'))],
    'Cap': [
        R('瓶子挡停后等 0.3 s 停稳（步 0）', NO('#Present'), STEP_IS(0, '#Step'), TMR('TON', '#TSet', PT='T#300MS')),
        R('旋盖超时 6 s（步 1）', STEP_IS(1, '#Step'), TMR('TON', '#TTmo', PT='T#6S')),
        R('放行 0.8 s（步 2）', STEP_IS(2, '#Step'), TMR('TON', '#TPass', PT='T#800MS')),
        R('步 0 → 1：瓶子停稳、旋盖机就绪，启动旋盖', STEP_IS(0, '#Step'), NO('#Run'), NO('#TSet.Q'), NO('#Ready'), MOVE(1, '#Step')),
        R('步 1 → 2：旋盖完成，放行', STEP_IS(1, '#Step'), NO('#Done'), MOVE(2, '#Step')),
        R('步 1 → 2：旋盖机报警或 6 s 没完成，报警并放行这个瓶子', STEP_IS(1, '#Step'), NC('#Done'), PAR(NO('#McAlarm'), NO('#TTmo.Q')),
          MOVE(2, '#Step'), SET('#Fault')),
        R('步 2 → 0：放行时间到', STEP_IS(2, '#Step'), NO('#TPass.Q'), MOVE(0, '#Step')),
        R('复位报警', NO('#Ack'), RST('#Fault')),
        R('启动旋盖：旋盖步里一直保持，等旋盖机完成', STEP_IS(1, '#Step'), COIL('#Start')),
        R('挡瓶器：放行步落下', CMP('#Step', '<>', 2), COIL('#Hold'))],
    'Label': [
        R('物料电眼看到瓶子（上升沿），开始延时', EDGE('#Product', '#ProductMem'), NO('#Run'), SET('#Arm')),
        R('延时 #Delay：瓶子中心到剥标板尖时标签正好出来', NO('#Arm'), TMR('TON', '#Dly', PT='#Delay')),
        R('延时到：开始送标', NO('#Dly.Q'), PAR(RST('#Arm'), SET('#Feed'), RST('#Seen'))),
        R('送标后先看到标签（标签电眼 = 0）', NO('#Feed'), NC('#Gap'), SET('#Seen')),
        R('再看到下一个间隙（标签电眼上升沿）：停送标', NO('#Feed'), NO('#Seen'), EDGE('#Gap', '#GapMem'), RST('#Feed')),
        R('送标超过 1 s 还没停到间隙：停送标并报警', NO('#Feed'), TMR('TON', '#Tmo', PT='T#1S'), PAR(RST('#Feed'), SET('#Fault'))),
        R('停机：停止送标，取消延时', NC('#Run'), PAR(RST('#Feed'), RST('#Arm'))),
        R('复位报警', NO('#Ack'), RST('#Fault'))],
    'Reject': [
        R('瓶子经过视觉（上升沿）：记下合格与否', EDGE('#Detect', '#DetectMem'), PAR([NC('#Ok'), SET('#Ng')], [NO('#Ok'), RST('#Ng')])),
        R('不合格的瓶子到剔除位（上升沿）：推出，清掉记忆', EDGE('#AtPusher', '#AtPusherMem'), NO('#Ng'), NO('#Run'), PAR(SET('#Push'), RST('#Ng'))),
        R('伸出到位或停机：剔除气缸缩回', PAR(NO('#Front'), NC('#Run')), RST('#Push'))],
    'Pack': [
        R('进箱光电下降沿：瓶子已经整个进了装箱机、上了分组台，计数加 1', EDGE('#Arrived', '#ArrivedMem', falling=True),
          MATH('ADD', '#Count', 1, '#Count')),
        R('装箱超时 15 s', NO('#Pack'), TMR('TON', '#Tmo', PT='T#15S')),
        R('装完：撤掉装箱信号，这一箱的计数减掉', NO('#Pack'), NO('#Done'), MATH('SUB', '#Count', '#PerCase', '#Count'), RST('#Pack')),
        R('装箱机报警或 15 s 没装完：报警，计数清零，复位后重新数', NO('#Pack'), NC('#Done'), PAR(NO('#McAlarm'), NO('#Tmo.Q')), MOVE(0, '#Count'),
          PAR(RST('#Pack'), SET('#Fault'))),
        R('够一箱、装箱机就绪、没有报警：启动装箱（保持到完成）', NC('#Pack'), NO('#Run'), NO('#Ready'), NC('#Fault'), CMP('#Count', '>=', '#PerCase'),
          SET('#Pack')),
        R('复位报警', NO('#Ack'), RST('#Fault')),
        R('挡瓶器：装箱机没就绪（装箱中、换箱、报警），或者已经进够一箱', PAR(NC('#Ready'), CMP('#Count', '>=', '#PerCase')), COIL('#Hold'))]}
FP_OB1_LD = [
    R('启停自锁：启动并联自锁触点，串常闭的停止和急停', PAR(NO('"START"'), NO('"RUN"')), NO('"STOP"'), NO('"ESTOP"'), COIL('"RUN"')),
    R('运行灯、主输送线', NO('"RUN"'), PAR(COIL('"LAMP_RUN"'), COIL('"C1_FWD"'))),
    R('灌装：调用 FB "Fill"，背景数据块 Fill_DB（I/O 接到 FB 的引脚上）',
      CALL('Fill', 'Fill_DB', {'Run': '"RUN"', 'Present': '"S_FILL"', 'Level': '"F1_LEVEL"', 'Ack': '"RESET"'},
           {'Valve': '"F1_VALVE"', 'Hold': '"ST1_RAISE"'})),
    R('旋盖：调用 FB "Cap"，背景数据块 Cap_DB',
      CALL('Cap', 'Cap_DB', {'Run': '"RUN"', 'Present': '"S_CAP"', 'Ready': '"CP1_READY"', 'Done': '"CP1_DONE"', 'McAlarm': '"CP1_ALARM"',
                             'Ack': '"RESET"'}, {'Start': '"CP1_START"', 'Hold': '"ST2_RAISE"'})),
    R('复位按钮同时复位旋盖机报警', NO('"RESET"'), COIL('"CP1_RESET"')),
    R('贴标：调用 FB "Label"，背景数据块 Label_DB，延时 0.95 s',
      CALL('Label', 'Label_DB', {'Run': '"RUN"', 'Product': '"S_LB"', 'Gap': '"LB1_GAP"', 'Delay': 'T#950MS', 'Ack': '"RESET"'},
           {'Feed': '"LB1_FEED"'})),
    R('检测剔除：调用 FB "Reject"，背景数据块 Reject_DB',
      CALL('Reject', 'Reject_DB', {'Run': '"RUN"', 'Detect': '"VC1_DETECT"', 'Ok': '"VC1_OK"', 'AtPusher': '"S_NG"', 'Front': '"P_NG_FRONT"'},
           {'Push': '"P_NG_EXTEND"'})),
    R('装箱：调用 FB "Pack"，背景数据块 Pack_DB，每箱 6 瓶',
      CALL('Pack', 'Pack_DB', {'Run': '"RUN"', 'Arrived': '"S_PK"', 'Ready': '"PK1_READY"', 'Done': '"PK1_DONE"', 'McAlarm': '"PK1_ALARM"',
                               'Ack': '"RESET"', 'PerCase': '6'}, {'Hold': '"ST3_RAISE"', 'Pack': '"PK1_PACK"'})),
    R('复位按钮同时复位装箱机报警', NO('"RESET"'), COIL('"PK1_RESET"')),
    R('报警灯：任何一个工位报警，或者标签将尽、储液罐空', PAR(NO('"Fill_DB".Fault'), NO('"Cap_DB".Fault'), NO('"Label_DB".Fault'),
                                                         NO('"Pack_DB".Fault'), NO('"LB1_LOW"'), NC('"F1_TANK_OK"')), COIL('"LAMP_ALM"'))]


def _fp_ld_vars(vs):
    out = []
    for v in vs:
        if v['name'] in FP_EDGE_MEM:
            n, c = FP_EDGE_MEM[v['name']]
            out.append(_pv(n, 'Bool', 'VAR', c))
        else:
            out.append(copy.deepcopy(v))
    return out


def fp_project(start=False, lad=False):
    fbs = copy.deepcopy(FP_FBS)
    if start:
        for b in fbs:
            if b['name'] in FP_TODO:
                b['source'] = FP_TODO[b['name']]
    if lad:
        for b in fbs:
            b.update(lang='LAD', vars=_fp_ld_vars(b['vars']), source={'rungs': copy.deepcopy(FP_FBS_LD[b['name']])})
    ob1 = {'rungs': copy.deepcopy(FP_OB1_LD)} if lad else FP_START_OB1 if start else FP_OB1
    return {'format': 'vf-plc-project', 'version': 1, 'dialect': 'siemens', 'device': None, 'tags': copy.deepcopy(FP_TAGS), 'udts': [],
            'blocks': [{'name': 'Main', 'kind': 'OB', 'number': 1, 'lang': 'LAD' if lad else 'SCL', 'vars': [], 'source': ob1}] + fbs,
            'dbs': copy.deepcopy(FP_DBS), 'watch': [], 'force': []}


scene(id='s20_food_pack', level=20, name='饮料包装线（多个 FB + 装箱机）',
      desc='饮料灌装包装线的线尾加了装箱机；程序按工位拆成 5 个功能块（FB），Main 只管启停和接线：学会用 FB 搭一条线的程序。',
      cell={'size': [11, 4], 'components': [
          C('E1', 'emitter', (-4.6, 0, EMIT), interval='uniform(7.5,8.5)', label='理瓶机出瓶', parts=[BOTTLE]),
          belt('C1', -0.3, 0, 9.0, speed=0.3, W=0.3, label='主输送线'),
          C('ST1', 'stopper', (-2.6, 0, 0), label='灌装挡瓶', width=0.3),
          C('S_FILL', 'diffuse_sensor', (-2.658, 0.2, BEAM), label='灌装位光电', range=0.4),
          C('F1', 'filler', (-2.658, 0, 0.5), label='灌装阀'),
          C('ST2', 'stopper', (-1.2, 0, 0), label='旋盖挡瓶', width=0.3),
          C('S_CAP', 'diffuse_sensor', (-1.258, 0.2, BEAM), label='旋盖位光电', range=0.4),
          C('CP1', 'capper', (-1.258, 0, 0.55), label='旋盖机'),
          C('S_LB', 'diffuse_sensor', (0.14, 0.2, BEAM), label='贴标物料电眼', range=0.4),
          C('LB1', 'labeler', (0.4, 0.16, BEAM), label='贴标机'),
          C('VC1', 'check_sensor', (1.6, 0, 0.6), label='视觉检测', check='all'),
          C('S_NG', 'diffuse_sensor', (2.2, 0.2, BEAM), label='剔除位光电', range=0.4),
          C('P_NG', 'pusher', (2.2, 0.22, BEAM), label='剔除气缸', stroke=0.45, speed=1.0, head=0.3),
          C('R_NG', 'remover', (2.2, -0.45, 0), size=(0.5, 0.5), label='剔除筐'),
          C('ST3', 'stopper', (3.3, 0, 0), label='装箱挡瓶', width=0.3),
          C('S_PK', 'diffuse_sensor', (3.97, 0.2, BEAM), label='进箱光电', range=0.4),
          C('PK1', 'case_packer', (4.6, 0, BELT), size=(1.2, 0.8), label='装箱机', accept={'fill': 'ok', 'cap': 'ok', 'label': 'ok'}),
          *panel(x0=-4.6, y=1.6, extra=[C('LAMP_ALM', 'lamp', (0, 0, 0), label='报警', color='red'),
                                         C('RESET', 'button', (0, 0, 0), label='复位', color='blue')])]},
      task="""## 任务：饮料包装线（多个 FB + 装箱机）

「饮料灌装包装线」的线尾加了一台 **装箱机** `PK1`，每 6 瓶装一箱。这一次程序要按工位拆成 **功能块（FB）**：
每个工位一个 FB、一个背景数据块，FB 里只用自己的引脚（输入、输出参数），**不直接读写 I/O**；Main（OB1）只管启停，并把 I/O 接到各个 FB 的引脚上。

项目里已经建好 5 个 FB 和它们的背景数据块，引脚也定义好了：

| FB | 背景数据块 | 工位 |
|---|---|---|
| `Fill` | `Fill_DB` | 灌装（**已经写好，做示范**；Main 里也已经调用了） |
| `Cap` | `Cap_DB` | 旋盖 |
| `Label` | `Label_DB` | 贴标 |
| `Reject` | `Reject_DB` | 视觉检测剔除 |
| `Pack` | `Pack_DB` | 装箱 |

1. 启停、急停同前；运行时 C1 一直转；任何一个工位报警、标签将尽（`LB1_LOW`）或储液罐空（`F1_TANK_OK` = 0）时报警灯 `LAMP_ALM` 亮，按 **复位** 清除报警；
2. 灌装、旋盖、贴标、检测剔除的要求和「饮料灌装包装线」一样：不空灌、不掉标、不碰撞、不追尾，旋盖机报警时按复位用 `CP1_RESET` 复位；
3. **装箱**：进箱光电 `S_PK` 的下降沿表示一个瓶子已经整个进了装箱机、上了分组台，PLC 要数着；6 瓶都上了分组台、装箱机就绪（`PK1_READY`）时，
   `PK1_PACK` 置 1 并保持，等 `PK1_DONE` = 1 后断开；装箱机没就绪（装箱中、换箱、报警）或者已经进够 6 瓶时，挡瓶器 `ST3` 升起挡住后面的瓶子，
   装箱机换好空纸箱、重新就绪后再落下放行；
4. 装箱机没就绪时进到进口的瓶子会被**挡倒**，分组台上已经有 6 瓶时再进来的瓶子也会被挡倒；分组台上**不够一箱**就给 `PK1_PACK`，装箱机报警；
5. 装箱机报警（`PK1_ALARM`）或 15 s 还没装完时报警灯亮；按复位时 `PK1_RESET` 复位装箱机报警；
6. 正常生产时**不合格品不能装箱**，4 分 20 秒内**至少装 4 箱**（每箱 6 瓶）。
""",
      hints=['先看 Fill 怎么写：引脚是 Run、Present、Level、Ack 和 Valve、Hold、Fault，FB 里的变量都带 #；'
             'Main 里这样调用："Fill_DB"(Run := "RUN", Present := "S_FILL", Level := "F1_LEVEL", Ack := "RESET", Valve => "F1_VALVE", Hold => "ST1_RAISE");',
             'Cap、Label、Reject 可以照「饮料灌装包装线」的参考程序改：全局变量换成引脚（#Present、#Ready …），定时器、边沿放在 FB 的静态变量里。',
             'Pack 里数 S_PK 的下降沿（F_TRIG），数到 6 就让挡瓶器升起、启动装箱；装完一箱计数减 6。',
             '看到 S_PK 的上升沿就启动装箱太早了：那时第 6 个瓶子还在进口，分组台上只有 5 瓶，装箱机会报"不够一箱"。',
             'FB 里直接写 "S_PK" 这种全局 I/O 也能运行，但程序检查会提示"FB 里直接用全局 I/O"：这个 FB 就不能拿到别的线上重用了。'],
      ref_project=fp_project(), ref_ld_project=fp_project(lad=True), start_project=fp_project(start=True),
      ref_st='', ref_vars=[],
      test={'duration': 272, 'steps': start_steps('C1_FWD') + [{'t': 260.0, 'snapshot': True}]
            + estop_steps(261.0, ['C1_FWD', 'F1_VALVE', 'LB1_FEED'], 'C1_FWD')},
      rules=[{'key': 'packers.PK1.cases_ok', 'label': '装好的合格箱数', 'op': '>=', 'value': 4, 'weight': 30, 'mention': ['至少装 4 箱']},
             {'key': 'packers.PK1.cases_bad', 'label': '装进了不合格品的箱数', 'op': '==', 'value': 0, 'weight': 10, 'mention': ['不合格品不能装箱']},
             {'key': 'packers.PK1.tipped', 'label': '在装箱机进口被挡倒的瓶数', 'op': '==', 'value': 0, 'weight': 10, 'mention': ['挡倒']},
             {'key': 'packers.PK1.short', 'label': '不够一箱就启动装箱的次数', 'op': '==', 'value': 0, 'weight': 5, 'mention': ['不够一箱']},
             {'key': 'spilled', 'label': '空灌 / 洒料量', 'op': '==', 'value': 0, 'weight': 5, 'mention': ['空灌']},
             {'key': 'labels_wasted', 'label': '掉标张数', 'op': '==', 'value': 0, 'weight': 5, 'mention': ['掉标']},
             {'key': 'collisions', 'label': '碰撞次数', 'op': '==', 'value': 0, 'weight': 5},
             {'key': 'part_contacts', 'label': '追尾次数', 'op': '==', 'value': 0, 'weight': 5}] + [dict(r) for r in STD_RULES],
      faults=[F('PK1', 'actuator_jam', '装箱机卡住：一直在装箱中，15 s 后报警，瓶子停在挡瓶器 ST3 前'),
              F('PK1', 'consumable_out', '空纸箱用完：装箱机报警、不就绪，瓶子停在挡瓶器 ST3 前'),
              F('S_PK', 'sensor_stuck_off', '进箱光电坏：瓶子上了分组台也不计数，装箱机一直不启动，后面的瓶子停在 ST3 前'),
              F('S_PK', 'sensor_flicker', '进箱光电抖动：一个瓶子数成两个，分组台上不够 6 瓶就启动装箱，装箱机报警'),
              F('ST3', 'actuator_jam', '装箱挡瓶器卡住升不起来：装箱时后面的瓶子冲进装箱机进口被挡倒'),
              F('CP1', 'torque_low', '旋盖机扭矩不足报警，盖子是松的，这个瓶子在剔除位被推出'),
              F('LB1_GAP', 'sensor_stuck_off', '贴标机出标不停，地上很多标签，报警'),
              F('VC1', 'sensor_stuck_on', '视觉检测失效：不合格品被装进纸箱')])

# 只改给学生看的文字（任务书、提示、检查项说明、评分项的"怎么试"），测试序列的动作和判断不变（评分结果不变）。
FIX_TASK = {
    's01_motor_latch': [
        ('2. 按一下 **停止**（红色，**常闭触点**：没按时输入为 1，按下为 0）电机停止；',
         '2. 按一下 **停止**（红色）电机停止。注意停止按钮是**常闭按钮**：没按时 `STOP` = 1，按下时 = 0。所以梯形图里 STOP 要画成'
         '**常开触点 -| |-**（ST 里写 `AND STOP`）；画成常闭触点 -|/|- 的话，没按也是断开，按启动电机不会转；'),
        ('5. 电机运行时 **运行指示灯** 亮。\n',
         '5. 电机运行时 **运行指示灯** 亮。\n\n**做对了是这样**：按一下启动马上松手，输送带一直转、运行灯亮；按一下停止，输送带停、灯灭。'
         '热继电器过载你在操作台上做不出来：在「评分标准（检查表）」里点这一项的「演示」，系统会模拟一次过载。\n'),
    ],
    's02_fwd_rev': [],
    's03_conveyor': [
        ('3. 急停旋转复位后，', '3. 急停拍下后会一直保持（操作台上的按钮变成"复位"），**再点一下**才复位；复位后，'),
        ('4. 末端光电 `S_END` 检测零件到达线尾：运行期间零件要连续送到线尾，评分测试时段内至少送达 6 件（中途按过停止也算在内）。',
         '4. 运行期间零件要连续送到线尾：评分时输送带大约运行 1 分钟（中间停一次），线尾出口要收到至少 6 件。末端光电 `S_END` 只用来观察（程序里可以不用）。'),
    ],
    's05_sort_material': [
        ('启停、急停要求同前（急停复位后要重新按启动）', '启停、急停同前'),
        ('电容接近开关 `CAP1` 任何零件经过都为 1。', '电容接近开关 `CAP1` 任何零件经过都为 1（可以用来判断"有零件经过"，选用）。'),
    ],
    's07_count_box': [
        ('1. 启停、急停同前；\n2. 开始时用 `E_BOX_RELEASE`（上升沿放一个空箱）',
         '1. 启停、急停同前；运行时运行灯 `LAMP_RUN` 亮（开始时要等空箱到位 C1 才转，所以评分用运行灯判断"已启动"）；\n'
         '2. 开始时用 `E_BOX_RELEASE` 放出空箱（它从 0 变 1 一次放一个空箱；一直保持 1 也只放一个，要再放就先回 0）'),
        ('5. 每箱正好 5 个，不掉件、不碰撞。', '5. 每箱正好 5 个，不掉件、不碰撞（箱子不在装箱位、`S_BOX` = 0 时 C1 必须停，否则零件掉到地上）。'),
    ],
    's10_turntable': [
        ('零件进转台（台面滚筒 `T1_ROLL_FWD` 正转），', '视觉颜色码 `V1_CODE`：1 = 蓝，2 = 绿，没有零件时为 0。零件进转台（台面滚筒 `T1_ROLL_FWD` 正转），'),
    ],
    's11_lift': [
        ('3. 零件到台面中央（`L1_PART`）后：C1 停止、滚筒停止、升降台上升（`L1_UP`）；',
         '3. 零件到台面中央（`L1_PART` = 1）后，台面滚筒 `L1_ROLL_FWD` 再转约 0.6 s 让零件完全上台，然后 C1、滚筒停止，升降台上升（`L1_UP`）；'),
    ],
    's13_asrs': [
        ('4. 数码管 `D1` 显示当前库存数；', '4. 数码管 `D1` 显示当前库存数（评分时会来 6 个托盘，测试在第 95 s、100 s 各按一次出库，所以最后货架上 4 个、出库口 2 个）；'),
    ],
    's15_full_line': [
        ('3. **检测剔除**：视觉 `V1` 识别到**绿色**（次品）时，', '3. **检测剔除**：视觉 `V1` 识别到**绿色**（`V1_CODE` = 2，次品）时，'),
    ],
}
FIX_HINT = {
    's06_sort_height': [('用比较指令：H1 > 220 就是高件。', '梯形图里用比较触点（CMP，`H1 > 220`），ST 写 `IF H1 > 220`：高件约 300、矮件约 150，阈值取中间。')],
    's08_timed_feed': [(None, '停留计时比 3 s 多留一点（例如 T#3200MS）：仿真里检测有一个扫描周期的延迟，正好 3 s 可能测出 2.98 s。')],
    's09_palletize': [('第 N 个箱子的 X 位置：850 + (N MOD 3) * 300。', '已经码了 N 个（N 从 0 开始数）时，下一个放在 X = 850 + (N MOD 3) * 300；吸住后等 PP1_GRIPPED = 1 再上升。')],
    's11_lift': [(None, '零件到台面中央（L1_PART）后滚筒再转约 0.6 s，零件完全上台以后再停滚筒、上升。')],
    's12_pick_place': [('松开吸盘后等 0.3 s 再上升。', '吸住（PP1_GRIPPED = 1）后等 0.3 s 再上升；松开吸盘后也等 0.3 s 再上升。')],
    's14_dual_station': [(None, '停留计时比要求多留一点（例如 3.2 s、6.2 s）：检测有一个扫描周期的延迟。')],
    's15_full_line': [('可以把前面几个场景的程序拼起来：工位停留（场景 8）、颜色剔除（场景 4）、转台分流（场景 10）。',
                       '可以把前面几课的程序拼起来：「定时放料与工位停留」（工位停留）、「按颜色分拣」（剔除）、「转台分流」（分流）。')],
}
# 测试步骤里没写 desc 的检查：(场景, key, 时刻) → 没通过时给学生看的原因
FIX_DESC = {
    ('s01_motor_latch', 'start_ok', 10.0): '停止以后再按启动，电机没有重新运行',
    ('s01_motor_latch', 'start_ok', 19.0): '热继电器复位后再按启动，电机没有重新运行',
    ('s02_fwd_rev', 'lamp_ok', 2.0): '正转时正转灯没亮',
    ('s02_fwd_rev', 'lamp_ok', 9.0): '反转时反转灯没亮',
    ('s02_fwd_rev', 'interlock_ok', 11.5): '反转运行中按正转，正转接触器得电了（没有互锁）',
    ('s02_fwd_rev', 'interlock_ok', 4.2): '正转运行中按反转，反转接触器得电了（没有互锁）',
    ('s02_fwd_rev', 'interlock_ok', 5.0): '正转运行中按了反转以后正转停了（按反转应该无效）',
    ('s02_fwd_rev', 'stop_ok', 13.0): '反转时按停止没有停',
    ('s03_conveyor', 'lamp_ok', 2.0): '运行时运行灯没亮 / 停止灯还亮着',
    ('s03_conveyor', 'stop_ok', 31.0): '按停止后输送带没停，或者松开停止后自己又转了',
    ('s03_conveyor', 'start_ok', 35.0): '停止以后再按启动，输送带没有重新运行',
    ('s15_full_line', 'display_ok', 240.0): '数码管 D1 没有显示合格件数',
}
FIX_LABEL = {('s02_fwd_rev', 'hard_reversals'): '高速直接反转次数'}
# 实时检查表里每一项"怎么试"（学生在操作台上怎么触发它）
HOW = {
    's01_motor_latch': {
        'start_ok': '按一下启动（按下就松手），电机 M1_RUN 应该马上变 1',
        'latch_ok': '按一下启动后松开，电机要继续运行至少 3 秒（自锁）',
        'stop_ok': '电机转着的时候按一下停止：1 秒内停，松开停止后也不能自己再转',
        'stop_priority': '电机转着时 Shift+点击把启动锁住按下，再按停止：电机应该停（或点"演示全部"）',
        'overload_ok': '点这一项的"演示"：系统模拟热继电器过载（M1_OL_OK 变 0），电机要立刻停；复位后不能自己转',
        'lamp_ok': '电机转的时候运行灯亮，按停止以后运行灯灭'},
    's02_fwd_rev': {
        'fwd_ok': '停着时按一下正转：M1_FWD 变 1，松手后保持',
        'rev_ok': '停着时按一下反转：M1_REV 变 1，松手后保持',
        'stop_ok': '正转或反转运行时按停止：1 秒内两个接触器都断开',
        'interlock_ok': '正转时按反转应该没反应（正转继续），反转时按正转也一样；任何时候 M1_FWD 和 M1_REV 都不能同时为 1',
        'hard_reversals': '电机转着时按另一个方向的按钮，程序不能直接换向（先按停止）',
        'overload_ok': '点这一项的"演示"：系统模拟过载，两个方向都要立刻停，复位后不能自己转',
        'lamp_ok': '正转时正转灯亮，反转时反转灯亮'},
    's03_conveyor': {
        'start_ok': '按一下启动：C1 运行（松手保持）；停止以后再按启动也要能运行',
        'stop_ok': '运行时按一下停止：1 秒内 C1 停，并且一直停着',
        'estop_ok': '运行时点一下急停：马上停；再点一下复位，C1 不能自己转',
        'restart_ok': '急停复位后按启动，C1 重新运行',
        'lamp_ok': '运行时运行灯亮、停止灯灭；按停止后停止灯亮',
        'removed': '让输送带运行约 1 分钟，线尾出口收到至少 6 件（这里显示当前件数）'},
    's07_count_box': {'bins.R_BOX.ok': '连续运行约 3 分钟，至少送走 5 个正好装了 5 件的满箱（这里显示当前数）'},
    's08_timed_feed': {'emit_min_gap.E1': '运行时两次放料（E1_RELEASE 每次 0→1）之间至少隔 5.5 秒（这里显示目前最小间隔）',
                       'dwell_min.ST1': '每个零件都在工位挡停前停够 3 秒再放行（这里显示目前最短的一次）'},
    's09_palletize': {'pallets.PL1.count': '运行约 100 秒，6 个箱子全部码到托盘上', 'pallets.PL1.layers': '一层 3 个、码成 2 层',
                      'pallets.PL1.inside': '每个箱子都放在托盘范围内（X = 850 / 1150 / 1450）'},
    's13_asrs': {'racks.RK1.stored': '来 6 个托盘，按两次"出库"以后货架上剩 4 个', 'bins.R_OUT.n': '两次出库都执行，出库口收到 2 个（先进先出）',
                 'racks.RK1.double': '同一个库位不能放两个托盘', 'display_ok': '数码管 D1 一直等于货架上实际的托盘数'},
    's14_dual_station': {'dwell_min.ST1': '每个零件在一号工位停够 3 秒（这里显示目前最短的一次）', 'dwell_min.ST2': '每个零件在二号工位停够 6 秒（这里显示目前最短的一次）'},
    's15_full_line': {'dwell_min.ST1': '每个零件在加工工位停够 2 秒（这里显示目前最短的一次）', 'display_ok': '运行一段时间后数码管 D1 显示合格件累计数'},
    's16_food_line': {'bins.R_OK.ok': '按启动连续运行，这里显示装箱位收到的合格品数',
                      'sorted_wrong': '不合格品必须在剔除位推出，不能流到装箱位（这里显示混进去的件数）',
                      'spilled': '阀开着时喷嘴下面必须有停稳的瓶子，液位到了就关阀（这里显示洒出的量）',
                      'labels_wasted': '每个瓶子只出一张标，瓶子不在板尖时不能出标（这里显示掉了几张）'},
    's17_water_supply': {'start_ok': '按一下启动，水泵变频器开始运行（评分看 VF1_DI1）'},
}
HOW['s18_robot_handshake'] = {
    'robots.RB1.placed': '按启动连续运行，这里显示机器人已经码到托盘上的箱子数',
    'robots.RB1.pallets': '托盘满（托盘满灯亮）后按"托盘已换"，这里显示换过几次托盘',
    'robots.RB1.bad_start': '只在 RB1_READY = 1 时置 RB1_START（这里显示没就绪时给启动的次数）',
    'clear_ok': '机器人手臂在取件位附近（RB1_CLEAR = 0）时，放行挡块 ST2 不能落下'}
HOW['s19_servo_axis'] = {
    'axes.AX1.marks_ok': '按启动自动运行，这里显示打在目标位置上的点数',
    'axes.AX1.marks_bad': '只在定位完成、滑台停稳后打标（这里显示打偏或运动中打标的次数）',
    'axes.AX1.unhomed': '没回原点时先回原点再定位（这里显示没回原点就启动定位的次数）',
    'axes.AX1.limit_hits': '滑台不能撞到两端的硬限位（这里显示撞限位的次数）',
    'jog_ok': '旋钮打到手动，按住"点动 +"，滑台往右走',
    'start_ok': '按一下启动，伺服使能（评分看 AX1_ON）',
    'restart_ok': '急停复位后按启动，AX1_ON 重新为 1'}
HOW['s20_food_pack'] = {
    'packers.PK1.cases_ok': '按启动连续运行，这里显示装好的合格箱数（每箱 6 瓶）',
    'packers.PK1.cases_bad': '不合格品要在剔除位推出，不能装进纸箱（这里显示装进了不合格品的箱数）',
    'packers.PK1.tipped': '装箱机没就绪、或者已经进够 6 瓶时，挡瓶器 ST3 要挡住后面的瓶子（这里显示在进口被挡倒的瓶数）',
    'packers.PK1.short': '6 瓶都上了分组台（S_PK 下降沿）再给 PK1_PACK（这里显示不够一箱就启动的次数）',
    'spilled': '阀开着时喷嘴下面必须有停稳的瓶子，液位到了就关阀（这里显示洒出的量）',
    'labels_wasted': '每个瓶子只出一张标，瓶子不在板尖时不能出标（这里显示掉了几张）'}
STD_HOW = {'start_ok': '按一下启动，主输送带（评分看 {main}）开始运行',
           'estop_ok': '运行时点一下急停：0.2 秒内运动输出全部断开；再点一下复位，设备不能自己动',
           'restart_ok': '急停复位后按启动，{main} 重新运行'}
STAT_HOW = {'sort_accuracy': '按启动让它连续跑几分钟，看分拣对不对（这里显示当前正确率）',
            'collisions': '连续运行时不能出现碰撞（这里显示当前次数）', 'jams': '连续运行时零件不能被挡住走不动（这里显示当前次数）',
            'throughput_per_min': '连续运行不停线，这里显示当前每分钟产出（刚启动时偏低）', 'removed': '连续运行，这里显示已经送到出口的件数',
            'dropped': '零件不能掉到地上（这里显示当前掉件数）', 'hard_drops': '下降到位后才松开（这里显示高处摔落次数）',
            'part_contacts': '零件之间不能追尾（这里显示当前次数）', 'sorted_wrong': '每箱正好 5 个（这里显示装错的件数）'}


def _fix_45(sc):
    sid = sc['id']
    for old, new in FIX_TASK.get(sid, []):
        assert old in sc['task'], (sid, old[:30])
        sc['task'] = sc['task'].replace(old, new)
    hs = list(sc.get('hints') or [])
    for old, new in FIX_HINT.get(sid, []):
        if old is None:
            hs.append(new)
        else:
            assert old in hs, (sid, old[:30])
            hs[hs.index(old)] = new
    sc['hints'] = hs
    for st in sc['test']['steps']:
        k = (sid, st.get('key'), float(st.get('t', 0)))
        if st.get('check') is not None and not st.get('desc') and k in FIX_DESC:
            st['desc'] = FIX_DESC[k]
    main = next((st['check'].get('out') for st in sc['test']['steps'] if st.get('key') == 'start_ok' and isinstance(st.get('check'), dict)), 'C1_FWD')
    for st in sc['test']['steps']:                 # 标准启动检查：说清楚测的是哪个输出（有的课测运行灯、有的测上层输送带）
        if st.get('key') == 'start_ok' and st.get('desc') == '按启动后没有运行':
            st['desc'] = f'按启动 1 秒后 {main} 还是 0（没有运行）'
    for r in sc['rules']:
        lab = FIX_LABEL.get((sid, r['key']))
        if lab:
            r['label'] = lab
        how = HOW.get(sid, {}).get(r['key']) or STD_HOW.get(r['key'], '').format(main=main) or STAT_HOW.get(r['key'])
        if how:
            r['how'] = how


for _s in SCENES:
    _fix_45(_s)


STD_TEXT = ('启停与急停：按 **启动** 运行，按 **停止** 停止；按下 **急停** 所有运动立即停止，急停复位后设备不能自己恢复，'
            '必须重新按启动；急停拍下后会一直保持（操作台上的按钮变成"复位"），再点一下才复位')
for _s in SCENES:                      # "启停、急停同前"展开成完整要求（任务书单独发给学生，不能指望"同前"）
    _s['task'] = _s['task'].replace('启停、急停同前', STD_TEXT)
    assert '同前' not in _s['task'], _s['id']


# ================================================================ 生成
def io_table_md(io):
    rows = ['| 名称 | 方向 | 类型 | 地址 | 触点 | 未操作时 | 说明 |', '|---|---|---|---|---|---|---|']
    for e in io:
        ct = {'NO': '常开', 'NC': '**常闭**'}.get(e.get('contact'), '—')
        idle = e.get('idle', 0)
        idle = ('1' if idle else '0') if (e.get('type') or 'BOOL') == 'BOOL' else str(idle)
        rows.append(f"| `{e['name']}` | {'输入' if e['dir'] == 'in' else '输出'} | {e['type']} | {e['addr']} | {ct} | {idle} | {e.get('comment', '')} |")
    return '\n'.join(rows)


def contact_note(io):
    """任务书里的触点说明（自动生成，和 I/O 表一致）。"""
    nc = nc_inputs(io)
    if not nc:
        return '> 触点说明：本单元的按钮和传感器都是**常开触点**，未按下 / 没检测到时为 0，按下 / 检测到时为 1。'
    names = '、'.join(f'`{n}`' for n in nc)
    home = [e['name'] for e in io if e.get('dir') == 'in' and e.get('contact') == 'NO' and e.get('idle')]
    tail = f'例外：{"、".join(f"`{n}`" for n in home)} 是"在原位/到位"信号，设备停在初始位置时就是 1。' if home else ''
    return (f'> 触点说明：{names} 是**常闭触点**，未按下（未动作）时为 **1**，按下（动作）时为 0——梯形图里用**常开触点**串联它们'
            f'（ST 里直接 AND），不要取反；其余按钮和传感器是常开触点，未动作时为 0。{tail}')


# 评分项 → 任务书正文里必须出现的说法（任选其一）；removed / throughput_per_min 还要写出具体数值
MENTION = {'start_ok': ['启动'], 'stop_ok': ['停止'], 'estop_ok': ['急停'], 'restart_ok': ['重新按启动'], 'latch_ok': ['自锁'],
           'stop_priority': ['停止优先'], 'overload_ok': ['热继电器'], 'lamp_ok': ['灯'], 'fwd_ok': ['正转'], 'rev_ok': ['反转'],
           'interlock_ok': ['互锁'], 'hard_reversals': ['先按停止'], 'sort_accuracy': ['正确率'], 'collisions': ['碰撞'], 'jams': ['卡件'],
           'throughput_per_min': ['每分钟'], 'removed': ['件'], 'dropped': ['掉件'], 'hard_drops': ['摔'], 'part_contacts': ['追尾'],
           'sorted_wrong': ['正好'], 'display_ok': ['数码管'], 'bins.R_BOX.ok': ['每箱'], 'dwell_min.ST1': ['停留'], 'dwell_min.ST2': ['停留'],
           'emit_min_gap.E1': ['间隔'], 'pallets.PL1.count': ['共 2 层 6 个'], 'pallets.PL1.layers': ['2 层'], 'pallets.PL1.inside': ['托盘范围'],
           'racks.RK1.stored': ['库存'], 'bins.R_OUT.n': ['出库'], 'racks.RK1.double': ['同一库位']}
CONTRADICT = ['不要求', '可以不做', '不评分']


def check_task(s):
    """任务书和评分规则对齐：每个评分项在任务书正文里都有对应要求；正文里不能出现"不要求"之类和评分矛盾的话。返回问题列表。"""
    text = s['task']
    out = []
    for r in s['rules']:
        kws = r.get('mention') or MENTION.get(r['key'])
        if not kws:
            out.append(f"{s['id']}: 评分项 {r['key']} 没有配置任务书关键词（MENTION 或 rule.mention）")
            continue
        if not any(k in text for k in kws):
            out.append(f"{s['id']}: 评分项「{r.get('label')}」在任务书正文里找不到对应要求（应出现：{' / '.join(kws)}）")
        if r['key'] in ('removed', 'throughput_per_min') and f"{r['value']:g}" not in text:
            out.append(f"{s['id']}: 评分项「{r.get('label')}」的指标 {r['value']:g} 没写进任务书正文")
    for w in CONTRADICT:
        if w in text:
            out.append(f"{s['id']}: 任务书正文里有「{w}」，和评分规则矛盾")
    return out


def rules_md(rules):
    """评分标准写成人话：做到 = 1 的写"（做到）"，= 0 的写"（不能出现）"，比例写成百分数。"""
    from ..scoring import OP_CN

    def cond(r):
        op, v = r['op'], r['value']
        if op == '==' and (v is True or v == 1) and not isinstance(v, float):
            return '（做到）'
        if op == '==' and v == 0 and not isinstance(v, bool):
            return '：必须为 0（不能出现）'
        if isinstance(v, float) and 0 < v < 1:
            return f' {OP_CN.get(op, op)} {v * 100:g}%'
        return f' {OP_CN.get(op, op)} {v}'
    lines = [f"- {r['label']}{cond(r)}：**{r['weight']:g} 分**" + (f"\n  - 怎么试：{r['how']}" if r.get('how') else '') for r in rules]
    return '\n'.join(lines) + '\n\n> 进沙箱以后，「评分标准（检查表）」页签会边操作边打勾，判断方法和提交评分完全一样。'


def build(s):
    cell = copy.deepcopy(s['cell'])
    for c in cell['components']:
        c.setdefault('rot', 0)
        assert c['type'] in COMP_TYPES, c['type']
    cell['io'] = auto_io(cell, keep=[])
    io = cell['io']
    for e in io:                                   # 固定地址（模拟量模块的通道，比如 %IW96）
        a = (s.get('io_pins') or {}).get((e['comp'], e['signal']))
        if a:
            e['addr'] = a
    names = {e['name'] for e in io}
    ref = {'st': copy.deepcopy(s['ref_project'])} if s.get('ref_project') else {'st': prog('参考答案', s['ref_st'], s.get('ref_vars'))}
    if s.get('ref_ld'):
        ref['ld'] = ld('参考答案', s['ref_ld'], s.get('ld_vars') or [])
    if s.get('ref_ld_project'):                    # 多块项目的梯形图答案：同样的块结构，块都用梯形图
        ref['ld'] = copy.deepcopy(s['ref_ld_project'])
    md = (s['task'].rstrip() + '\n\n' + contact_note(io) + '\n\n### I/O 分配表\n\n' + io_table_md(io) + '\n\n### 评分标准（满分 '
          + f"{sum(r['weight'] for r in s['rules']):g}" + ' 分）\n\n' + rules_md(s['rules']) + '\n')
    checks = {st['key'] for st in s['test']['steps'] if st.get('key')}
    cell['metrics'] = [r['key'] for r in s['rules'] if r['key'] not in checks]     # 统计页按评分指标显示（测试序列的检查项不算统计量）
    if not cell['metrics']:
        types = {c['type'] for c in cell['components']}
        cell['metrics'] = ['interlock_violations', 'hard_reversals'] if 'motor' in types else ['removed', 'throughput_per_min']
    out = {'id': s['id'], 'name': s['name'], 'level': s['level'], 'order': s['level'], 'desc': s['desc'],
           'cell': cell, 'plc': {'mode': 'internal', 'scan_ms': 20}, 'io': io, 'task_md': md, 'hints': s.get('hints', []),
           'scoring': {'rules': s['rules']}, 'test': s['test'], 'reference': ref, 'faults': s.get('faults', []),
           'version': 1}
    if s.get('start_project'):                     # 多块项目的课：学生从带硬件组态、变量表和空块的项目开始
        out['plc']['program'] = copy.deepcopy(s['start_project'])
    for f in out['faults']:
        assert f['comp'] in {c['id'] for c in cell['components']} | names, (s['id'], f)
    if s.get('circuit_layer'):           # 7.0 E2：打开电路层（单元里加一张按 I/O 表生成的 PLC 接线图，见 circuit/iodiagram.py）
        out['circuit_layer'] = s['circuit_layer']
    return out


# 7.0 S9 传感器台：选型、接线、调距离、调试排故（s21–s24，定义在 build_sensors.py；它给 build() 包一层，装上学生的起始状态）
from . import build_sensors as _sensors  # noqa: E402
_sensors.define(globals())


def main():
    problems = [m for s in SCENES for m in check_task(s)]
    if problems:
        print('任务书与评分不一致：\n  ' + '\n  '.join(problems))
        raise SystemExit(1)
    for s in SCENES:
        d = build(s)
        with open(os.path.join(HERE, d['id'] + '.json'), 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
    print(f'已生成 {len(SCENES)} 个场景')


if __name__ == '__main__':
    main()
