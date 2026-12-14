"""Six auto-graded drive tasks as control scenes 'drive_<task>' (control.scenes.get_scene falls back to this module, like circuit_*).

Each task: a cell with the drive VF1 driving the conveyor C1, an operator panel and a given PLC program (it is not the student's
work here); a start state of the drive parameters per dialect (the wrong parameters the task is about); a test sequence; rules.
The student's work is the drive parameters (and keypad operation): they reach the scoring with the submitted program under
'vf_cell' (see parts.py). REF[task][dialect] is the reference path: parameter writes, in keypad order, that score full marks
(tests/drive_check.py replays them with key presses in every dialect).

  drive_keypad     面板启停与设定频率
  drive_terminal   端子控制：命令源（面板能启、端子不能启）
  drive_multispeed 三段速（多段速只有一段）
  drive_ramp       加减速时间整定（一启动就过电流、一停车就过电压）
  drive_analog     模拟量给定：量程换算、上下限
  drive_fault      故障诊断与复位（过载保护设错、复位端子没有功能）
"""
from __future__ import annotations

import copy

from ..i18n import _tr
from . import dialects as DL

PREFIX = 'drive_'
Z = 0.95
L_BELT = '输送线'
L_VFD = '变频器'
GIVEN = '给定程序'


def C(cid, typ, pos, size=None, label='', **params):
    d = {'id': cid, 'type': typ, 'pos': list(pos) + [0] * (3 - len(pos)), 'rot': 0}
    if size:
        d['size'] = list(size)
    if label:
        d['label'] = label
    if params:
        d['params'] = params
    return d


def _cell(buttons, extra=(), vfd=None):
    comps = [C('C1', 'belt_conveyor', (0.3, 0, 0), (3.0, 0.5), L_BELT, motor='VF1', speed=0.4),
             C('VF1', 'vfd', (-1.9, 0.9, 0), None, L_VFD, **(vfd or {}))]
    x = -1.2
    for cid, label, color in buttons:
        comps.append(C(cid, 'button', (x, 1.3, Z), None, label, color=color))
        x += 0.2
    for e in extra:
        e = copy.deepcopy(e)
        e['pos'] = [x, 1.3, Z]
        comps.append(e)
        x += 0.25
    return {'size': [5, 3], 'components': comps}


def V(name, typ='BOOL', comment=''):
    return {'name': name, 'type': typ, 'comment': comment}


def prog(src, vars_=None):
    return {'id': 'given', 'name': GIVEN, 'lang': 'ST', 'vars': vars_ or [], 'source': src}


def hz(t, key, lo, hi, desc, within=None):
    """Two checks on the output frequency (both must hold)."""
    out = []
    for op, v in (('>=', lo), ('<=', hi)):
        s = {'t': t, 'key': key, 'check': {'stat': 'drives.VF1.hz', 'op': op, 'value': v}, 'desc': desc}
        if within:
            s['within'] = within
        out.append(s)
    return out


def stopped(t, key, desc, within=None):
    s = {'t': t, 'key': key, 'check': {'stat': 'drives.VF1.run', 'op': '==', 'value': 0}, 'desc': desc}
    if within:
        s['within'] = within
    return [s]


def R(key, label, weight, desc=''):
    return {'key': key, 'label': label, 'op': '==', 'value': 1, 'weight': weight, 'desc': desc}


LATCH = 'RUN := (SB1 OR RUN) AND NOT SB2 AND NOT VF1_FAULT;\nVF1_DI1 := RUN;\nLAMP_RUN := VF1_RUN;\n'
LAMP = C('LAMP_RUN', 'lamp', (0, 0, 0), None, '运行', color='green')

# ======================================================================= tasks
TASKS = {}

TASKS['keypad'] = {
    'name': '变频器 1：面板启停与设定频率', 'level': 1,
    'desc': '只用变频器面板：设定频率、加减速时间，面板启动、停止',
    'task': ('输送线由变频器 VF1 拖动。只用**变频器面板**操作（PLC 程序已给好，只把运行信号接到指示灯）：\n\n'
             '1. 让变频器由**面板启动**、频率由**面板设定**，设定频率 **30 Hz**；\n'
             '2. 加速时间、减速时间都设为 **3 s**（以 50 Hz 为基准：从 0 加到 50 Hz 用 3 s）；\n'
             '3. 按面板运行键启动，频率升到 30 Hz；按面板停止键，电机按减速时间停下来；\n'
             '4. 整个过程不能跳故障。\n\n'
             '评分时会从头重放：按运行键、等频率稳定、按停止键，检查频率和加减速快慢。'),
    'buttons': [], 'extra': [LAMP],
    'program': prog('LAMP_RUN := VF1_RUN;\n'),
    'start': {'generic': {}, 'siemens': {}, 'mitsubishi': {}},
    'steps': ([{'t': 1.0, 'vfd': {'comp': 'VF1', 'key': 'run'}}]
              + hz(2.0, 'ramp_ok', 14.5, 19.0, '启动 1 s 后频率应在 16.7 Hz 左右（加速时间 3 s）')
              + hz(1.0, 'start_ok', 29.8, 30.2, '面板启动后频率没有升到 30 Hz', within=6.0)
              + [{'t': 9.0, 'vfd': {'comp': 'VF1', 'key': 'stop'}}]
              + hz(10.0, 'stop_ramp', 11.0, 15.5, '停车 1 s 后频率应在 13.3 Hz 左右（减速时间 3 s）')
              + stopped(9.0, 'stop_ok', '按面板停止键后没有停下来', within=4.0)
              + [{'t': 0.0, 'until': 15.0, 'key': 'no_trip', 'watch': {'stat': 'drives.VF1.faulted', 'op': '==', 'value': 0}, 'desc': '变频器跳了故障'}]),
    'duration': 15,
    'rules': [R('start_ok', '面板启动，频率 30 Hz', 40), R('ramp_ok', '加速时间 3 s', 20), R('stop_ok', '面板停止', 15),
              R('stop_ramp', '减速时间 3 s', 15), R('no_trip', '不跳故障', 10)],
    'ref': {'generic': [('F02', 30.0), ('F05', 3.0), ('F06', 3.0)],
            'siemens': [('P0700', 1), ('P1000', 1), ('P1120', 3.0), ('P1121', 3.0), ('P1040', 30.0)],
            'mitsubishi': [('Pr.79', 1), ('Pr.7', 3.0), ('Pr.8', 3.0), ('PU.F', 30.0)]},
}

TASKS['terminal'] = {
    'name': '变频器 2：端子控制（命令源）', 'level': 2,
    'desc': '面板能启动、外部按钮启动不了：找出命令源参数并改对',
    'task': ('现场反映：**变频器面板能启动，操作台上的启动按钮 SB1 却启动不了**。PLC 程序已给好：SB1 启动、SB2 停止（自锁），'
             '运行信号接到变频器数字输入 DI1。\n\n'
             '要求：\n\n'
             '1. 改变频器参数，让 **SB1 启动、SB2 停止**（命令源改为端子）；\n'
             '2. 频率仍由面板设定的 **25 Hz** 决定，不要改；\n'
             '3. 改好以后，面板运行键不再起作用（命令源只有端子）。\n\n'
             '提示：西门子习惯看 P0700，三菱习惯看 Pr.79（运行模式），通用习惯看 F00。'),
    'buttons': [('SB1', '启动', 'green'), ('SB2', '停止', 'red')], 'extra': [LAMP],
    'program': prog(LATCH, [V('RUN')]),
    'start': {'generic': {'F00': 0, 'F02': 25.0}, 'siemens': {'P0700': 1, 'P1000': 1, 'P1040': 25.0},
              'mitsubishi': {'Pr.79': 1, 'PU.F': 25.0}},
    'steps': ([{'t': 1.0, 'press': 'SB1'}]
              + hz(1.0, 'term_start', 24.8, 25.2, '按 SB1 后变频器没有启动到 25 Hz', within=5.5)
              + hz(7.0, 'freq_kept', 24.8, 25.2, '频率不是面板设定的 25 Hz')
              + [{'t': 8.0, 'press': 'SB2'}] + stopped(8.0, 'term_stop', '按 SB2 后没有停下来', within=6.5)
              + [{'t': 16.0, 'vfd': {'comp': 'VF1', 'key': 'run'}}] + stopped(18.0, 'panel_ignored', '面板运行键还能启动（命令源应只有端子）')
              + [{'t': 19.0, 'vfd': {'comp': 'VF1', 'key': 'stop'}}, {'t': 20.0, 'press': 'SB1'}]
              + hz(20.0, 'restart', 24.8, 25.2, '再按 SB1 没有重新启动', within=5.5)),
    'duration': 26,
    'rules': [R('term_start', 'SB1 启动（端子命令）', 35), R('freq_kept', '频率仍是面板设定的 25 Hz', 15), R('term_stop', 'SB2 停止', 25),
              R('panel_ignored', '面板运行键不起作用', 15), R('restart', '可以再次启动', 10)],
    'ref': {'generic': [('F00', 1)], 'siemens': [('P0700', 2)], 'mitsubishi': [('Pr.79', 3)]},
}

TASKS['multispeed'] = {
    'name': '变频器 3：三段速', 'level': 2,
    'desc': 'PLC 用三个数字输入选低、中、高速，现在只有低速有用：把端子功能和速度改对',
    'task': ('PLC 程序已给好：按 SB_L / SB_M / SB_H 分别选**低速 15 Hz / 中速 30 Hz / 高速 45 Hz**，按 SB_S 停止。'
             'PLC 输出：DI1 运行，**DI3 低速、DI4 中速、DI5 高速**（同一时刻只接通一个）。\n\n'
             '现象：**多段速只有一段**——只有低速能转，选中速、高速时电机不按要求的频率转。\n\n'
             '要求：改变频器参数，让三段速都对：低速 **15 Hz**、中速 **30 Hz**、高速 **45 Hz**，SB_S 停止。\n\n'
             '提示：先查 DI4、DI5 端子的功能参数；有的参数在默认显示范围里看不到（西门子习惯 P0003，三菱习惯 Pr.160）。'
             '通用习惯的多段速端子按二进制组合选速度（DI3 = 1、DI4 = 2、DI5 = 4）。'),
    'buttons': [('SB_L', '低速', 'green'), ('SB_M', '中速', 'green'), ('SB_H', '高速', 'green'), ('SB_S', '停止', 'red')],
    'extra': [],
    'program': prog('IF SB_L THEN SPD := 1; END_IF;\nIF SB_M THEN SPD := 2; END_IF;\nIF SB_H THEN SPD := 3; END_IF;\n'
                    'IF SB_S OR VF1_FAULT THEN SPD := 0; END_IF;\n'
                    'VF1_DI1 := SPD > 0;\nVF1_DI3 := SPD = 1;\nVF1_DI4 := SPD = 2;\nVF1_DI5 := SPD = 3;\n', [V('SPD', 'INT')]),
    'start': {'generic': {'F00': 1, 'F01': 2, 'F12': 3, 'F13': 0, 'F14': 0, 'F21': 15.0, 'F22': 30.0, 'F24': 45.0},
              'siemens': {'P0700': 2, 'P1000': 3, 'P0703': 15, 'P0704': 0, 'P0705': 0, 'P1003': 15.0, 'P1004': 30.0, 'P1005': 45.0},
              'mitsubishi': {'Pr.180': 0, 'Pr.181': 9999, 'Pr.182': 9999, 'Pr.6': 15.0, 'Pr.5': 30.0, 'Pr.4': 45.0}},
    'steps': ([{'t': 1.0, 'press': 'SB_L'}] + hz(7.0, 'low_ok', 14.8, 15.2, '低速不是 15 Hz')
              + [{'t': 8.0, 'press': 'SB_M'}] + hz(14.0, 'mid_ok', 29.8, 30.2, '中速不是 30 Hz')
              + [{'t': 15.0, 'press': 'SB_H'}] + hz(21.0, 'high_ok', 44.8, 45.2, '高速不是 45 Hz')
              + [{'t': 22.0, 'press': 'SB_S'}] + stopped(33.0, 'stop_ok', '按 SB_S 后没有停下来')),
    'duration': 34,
    'rules': [R('low_ok', '低速 15 Hz', 25), R('mid_ok', '中速 30 Hz', 25), R('high_ok', '高速 45 Hz', 25), R('stop_ok', 'SB_S 停止', 25)],
    'ref': {'generic': [('F13', 4), ('F14', 5)], 'siemens': [('P0003', 2), ('P0704', 15), ('P0705', 15)],
            'mitsubishi': [('Pr.160', 0), ('Pr.181', 1), ('Pr.182', 2)]},
}

TASKS['ramp'] = {
    'name': '变频器 4：加减速时间整定', 'level': 3,
    'desc': '一启动就跳过电流、一停车就跳过电压：找出原因并整定加减速时间',
    'task': ('输送线负载惯量很大。PLC 程序已给好：SB1 启动、SB2 停止，频率由面板设定 **50 Hz**。\n\n'
             '现象：**一按启动变频器就跳过电流故障**；（加速好了以后）一按停止又**跳过电压故障**。\n\n'
             '要求：\n\n'
             '1. 看变频器显示的故障代码，判断是哪一段（加速 / 减速）出的问题；\n'
             '2. 整定加速时间、减速时间：启动和停车都**不跳故障**；\n'
             '3. 也不能太慢：按 SB1 后 **6 s 内**升到 50 Hz，按 SB2 后 **6 s 内**停下来。'),
    'buttons': [('SB1', '启动', 'green'), ('SB2', '停止', 'red')], 'extra': [LAMP],
    'program': prog(LATCH, [V('RUN')]),
    'start': {'generic': {'F00': 1, 'F01': 0, 'F02': 50.0, 'F05': 0.3, 'F06': 0.5},
              'siemens': {'P0700': 2, 'P1000': 1, 'P1040': 50.0, 'P1120': 0.3, 'P1121': 0.5},
              'mitsubishi': {'Pr.79': 3, 'PU.F': 50.0, 'Pr.7': 0.3, 'Pr.8': 0.5}},
    'steps': ([{'t': 1.0, 'press': 'SB1'}] + hz(1.0, 'start_ok', 49.8, 50.2, '按 SB1 后 6 s 内没有升到 50 Hz', within=6.0)
              + [{'t': 12.0, 'press': 'SB2'}] + stopped(12.0, 'stop_ok', '按 SB2 后 6 s 内没有停下来', within=6.0)
              + [{'t': 0.0, 'until': 22.0, 'key': 'no_oc', 'watch': {'stat': 'drives.VF1.trip_oc', 'op': '==', 'value': 0}, 'desc': '跳了过电流故障'},
                 {'t': 0.0, 'until': 22.0, 'key': 'no_ov', 'watch': {'stat': 'drives.VF1.trip_ov', 'op': '==', 'value': 0}, 'desc': '跳了过电压故障'}]),
    'duration': 22,
    'vfd': {'inertia': 0.25, 'load': 0.3},
    'rules': [R('no_oc', '启动不跳过电流', 25), R('start_ok', '6 s 内升到 50 Hz', 25), R('no_ov', '停车不跳过电压', 25), R('stop_ok', '6 s 内停下来', 25)],
    'ref': {'generic': [('F05', 3.0), ('F06', 3.0)], 'siemens': [('P1120', 3.0), ('P1121', 3.0)], 'mitsubishi': [('Pr.7', 3.0), ('Pr.8', 3.0)]},
}

TASKS['analog'] = {
    'name': '变频器 5：模拟量给定', 'level': 3,
    'desc': 'PLC 模拟量输出 0–10 V 给定频率：量程换算、最低和最高频率',
    'task': ('PLC 程序已给好：电位器 POT1（0–1000）换算成模拟量输出 VF1_AI（0–27648 = **0–10 V**）给变频器，SB1 启动、SB2 停止。\n\n'
             '现象：**模拟量读数偏差**——电位器在中间（5 V）时频率不是 25 Hz。\n\n'
             '要求：改变频器参数：\n\n'
             '1. 频率由模拟量给定，**0 V 对应 0 Hz、10 V 对应 50 Hz**（量程换算）；\n'
             '2. **最低频率 10 Hz**：给定低于 10 Hz 时按 10 Hz 运行；\n'
             '3. **最高频率 45 Hz**：给定高于 45 Hz 时按 45 Hz 运行。\n\n'
             '评分时把电位器放到 500、100、300、1000，检查频率是 25、10、15、45 Hz。'),
    'buttons': [('SB1', '启动', 'green'), ('SB2', '停止', 'red')],
    'extra': [C('POT1', 'potentiometer', (0, 0, 0), None, '频率给定', max=1000), LAMP],
    'program': prog(LATCH + 'VF1_AI := REAL_TO_INT(INT_TO_REAL(POT1) * 27.648);\n', [V('RUN')]),
    'start': {'generic': {'F00': 1, 'F01': 1, 'F20': 40.0},
              'siemens': {'P0700': 2, 'P1000': 2, 'P0760': 80.0},
              'mitsubishi': {'Pr.73': 1}},
    'steps': ([{'t': 0.5, 'set': ['POT1', 500]}, {'t': 1.0, 'press': 'SB1'}] + hz(7.5, 'mid_ok', 24.8, 25.2, '5 V 时频率不是 25 Hz')
              + [{'t': 8.0, 'set': ['POT1', 100]}] + hz(13.5, 'min_ok', 9.8, 10.2, '给定 5 Hz 时没有按最低频率 10 Hz 运行')
              + [{'t': 14.0, 'set': ['POT1', 300]}] + hz(17.5, 'scale_ok', 14.8, 15.2, '3 V 时频率不是 15 Hz')
              + [{'t': 18.0, 'set': ['POT1', 1000]}] + hz(26.5, 'max_ok', 44.8, 45.2, '10 V 时没有限在最高频率 45 Hz')
              + [{'t': 27.0, 'press': 'SB2'}]),
    'duration': 28,
    'rules': [R('mid_ok', '量程换算：5 V = 25 Hz', 25), R('scale_ok', '量程换算：3 V = 15 Hz', 25), R('min_ok', '最低频率 10 Hz', 25),
              R('max_ok', '最高频率 45 Hz', 25)],
    'ref': {'generic': [('F20', 50.0), ('F03', 45.0), ('F04', 10.0)],
            'siemens': [('P0003', 2), ('P0760', 100.0), ('P1082', 45.0), ('P1080', 10.0)],
            'mitsubishi': [('Pr.160', 0), ('Pr.73', 0), ('Pr.1', 45.0), ('Pr.2', 10.0)]},
}

TASKS['fault'] = {
    'name': '变频器 6：故障诊断与复位', 'level': 3,
    'desc': '运行一阵就跳过载、来电后复位按钮不起作用：读故障代码，改对保护参数和复位端子',
    'task': ('PLC 程序已给好：SB1 启动、SB2 停止，**SB3 复位**（接变频器 DI6），变频器故障时 PLC 自动断开运行信号；频率由面板设定 40 Hz。'
             '电机铭牌：4 kW、**8.8 A**、1440 r/min。\n\n'
             '现象：\n\n'
             '1. 电机运行二十多秒就跳故障（看变频器显示的代码，查是什么故障）；\n'
             '2. 电网瞬间停电再来电后变频器显示欠电压故障，**按 SB3 复位不了**。\n\n'
             '要求：\n\n'
             '1. 找出过载保护设错的参数，按电机铭牌改对（**过载保护电流**按额定电流 8.8 A 设，不能把保护关掉或设得过大）：'
             '连续运行 **40 s 不跳过载**；\n'
             '2. 让 **SB3 能复位**故障；复位后按 SB1 能**重新启动**。\n\n'
             '提示：西门子习惯的电机参数要先进入快速调试（P0010 = 1）才能改，改完记得改回 0，否则变频器不运行。'),
    'buttons': [('SB1', '启动', 'green'), ('SB2', '停止', 'red'), ('SB3', '复位', 'yellow')],
    'extra': [C('LAMP_FLT', 'lamp', (0, 0, 0), None, '故障', color='red'), LAMP],
    'program': prog(LATCH + 'VF1_DI6 := SB3;\nLAMP_FLT := VF1_FAULT;\n', [V('RUN')]),
    'start': {'generic': {'F00': 1, 'F01': 0, 'F02': 40.0, 'F42': 3.0, 'F15': 0},
              'siemens': {'P0700': 2, 'P1000': 1, 'P1040': 40.0, 'P0305': 3.0},
              'mitsubishi': {'Pr.79': 3, 'PU.F': 40.0, 'Pr.9': 3.0, 'Pr.184': 9999}},
    'steps': ([{'t': 1.0, 'press': 'SB1'}] + hz(1.0, 'run_ok', 39.8, 40.2, '按 SB1 后没有升到 40 Hz', within=9.5)
              + [{'t': 0.0, 'until': 40.0, 'key': 'ol_ok', 'watch': {'stat': 'drives.VF1.trip_ol', 'op': '==', 'value': 0}, 'desc': '运行中跳了过载'},
                 {'t': 40.0, 'key': 'ol_set', 'check': {'stat': 'drives.VF1.ol_a', 'op': '>=', 'value': 7.9}, 'desc': '过载保护电流没有按 8.8 A 设'},
                 {'t': 40.0, 'key': 'ol_set', 'check': {'stat': 'drives.VF1.ol_a', 'op': '<=', 'value': 10.6}, 'desc': '过载保护电流设得过大'},
                 {'t': 41.0, 'fault': {'comp': 'VF1', 'kind': 'vfd_mains_loss'}}, {'t': 41.3, 'clear_faults': True},
                 {'t': 43.0, 'press': 'SB3'},
                 {'t': 43.0, 'key': 'reset_ok', 'check': {'stat': 'drives.VF1.faulted', 'op': '==', 'value': 0}, 'within': 2.0, 'desc': '按 SB3 没有复位'},
                 {'t': 46.0, 'press': 'SB1'}]
              + hz(46.0, 'restart_ok', 39.8, 40.2, '复位后按 SB1 没有重新启动', within=9.5)),
    'duration': 57,
    'vfd': {'load': 0.6},
    'rules': [R('run_ok', '启动到 40 Hz', 15), R('ol_ok', '连续运行不跳过载', 25), R('ol_set', '过载保护电流按铭牌设', 20),
              R('reset_ok', 'SB3 复位', 25), R('restart_ok', '复位后重新启动', 15)],
    'ref': {'generic': [('F42', 8.8), ('F15', 6)],
            'siemens': [('P0010', 1), ('P0305', 8.8), ('P0010', 0), ('P0003', 2), ('P0706', 9)],
            'mitsubishi': [('Pr.9', 8.8), ('Pr.160', 0), ('Pr.184', 62)]},
}
ORDER = ['keypad', 'terminal', 'multispeed', 'ramp', 'analog', 'fault']


def scene_ids():
    return [PREFIX + k for k in ORDER]


def start_pv(task, dialect):
    return dict(TASKS[task]['start'].get(dialect) or {})


def reference_pv(task, dialect):
    """Start state + the reference writes (what the drive holds after the reference path)."""
    pv = start_pv(task, dialect)
    for pid, v in TASKS[task]['ref'][dialect]:
        pv[pid] = v
    return pv


def reference_program(task, dialect='generic'):
    t = TASKS[task]
    p = copy.deepcopy(t['program'])
    p['vf_cell'] = {'VF1': {'dialect': dialect, 'pv': reference_pv(task, dialect), 'pu': False}}
    return p


def _io_md(io):
    rows = ['| ' + _tr('名称') + ' | ' + _tr('方向') + ' | ' + _tr('类型') + ' | ' + _tr('地址') + ' | ' + _tr('说明') + ' |', '|---|---|---|---|---|']
    for e in io:
        rows.append(f"| `{e['name']}` | {_tr('输入') if e['dir'] == 'in' else _tr('输出')} | {e['type']} | {e['addr']} | {e.get('comment', '')} |")
    return '\n'.join(rows)


def get_scene(sid, dialect=None):
    sid = str(sid or '')
    if not sid.startswith(PREFIX) or sid[len(PREFIX):] not in TASKS:
        return None
    key = sid[len(PREFIX):]
    t = TASKS[key]
    from ..control import catalog
    dl = dialect if dialect in DL.DIALECTS else 'generic'
    vfd = dict(t.get('vfd') or {})
    vfd.update(dialect=dl, pv=start_pv(key, dl), starts={d: start_pv(key, d) for d in DL.DIALECTS})
    cell = _cell(t['buttons'], t.get('extra') or (), vfd)
    for c in cell['components']:
        if c.get('label'):
            c['label'] = _tr(c['label'])
    cell['io'] = catalog.auto_io(cell, keep=[])
    cell['metrics'] = ['drives.VF1.hz', 'drives.VF1.trips']
    rules = [dict(r, label=_tr(r['label'])) for r in t['rules']]
    steps = [dict(s, desc=_tr(s['desc'])) if s.get('desc') else dict(s) for s in t['steps']]
    total = sum(r['weight'] for r in rules)
    md = (_tr(t['task']) + '\n\n### ' + _tr('I/O 分配表') + '\n\n' + _io_md(cell['io']) + '\n\n### ' + _tr('评分标准（满分 {n} 分）', n=f'{total:g}')
          + '\n\n' + '\n'.join(_tr('- {label}：**{w} 分**', label=r['label'], w=f"{r['weight']:g}") for r in rules)
          + '\n\n> ' + _tr('变频器参数在"变频器"面板上改（参数习惯可以切换：通用 / 西门子习惯 / 三菱习惯）；提交时变频器参数随程序一起交。') + '\n')
    program = copy.deepcopy(t['program'])
    program['name'] = _tr(program['name'])
    return {'id': sid, 'name': _tr(t['name']), 'level': t['level'], 'order': 70 + ORDER.index(key), 'desc': _tr(t['desc']), 'kind': 'drive',
            'cell': cell, 'io': cell['io'], 'plc': {'mode': 'internal', 'scan_ms': 20, 'program': program},
            'task_md': md, 'hints': [], 'scoring': {'rules': rules}, 'test': {'duration': t['duration'], 'steps': steps},
            'reference': {'st': reference_program(key, dl)}, 'faults': [], 'version': 1}


def list_scenes():
    out = []
    for sid in scene_ids():
        s = get_scene(sid)
        out.append({'id': s['id'], 'name': s['name'], 'level': s['level'], 'desc': s['desc'], 'kind': 'drive',
                    'rules': len(s['scoring']['rules'])})
    return out
