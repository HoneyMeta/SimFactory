"""Catalog entries of the drive package (registered into control/catalog.py at import time; the sim classes are in parts.py).

  vfd          frequency converter with its motor: drives a conveyor ('由电机驱动' = VF1) or a pump like a motor part does.
               PLC outputs DI1…DI6 (terminal functions set by drive parameters) and AI (word: 0–27648 = 0–10 V or 4–20 mA);
               PLC inputs RUN (output terminal, default: running), FAULT (relay, default: fault) and AO (word: output frequency)
  pump         centrifugal pump driven by a drive, feeding a pipe network with a pressure tank and a varying demand
  pressure_tx  pressure transmitter 4–20 mA on an analog input module (word 0–27648 over the range)
"""
from __future__ import annotations

from ..i18n import _tr

P = lambda label, t, default, unit='', help='', **kw: {'label': label, 't': t, 'default': default, 'unit': unit, 'help': help, **kw}  # noqa: E731

TYPES = {
    'vfd': {'label': '变频器', 'cat': '电气', 'size': [0.3, 0.4],
            'params': {'dialect': P('参数习惯', 'enum', 'generic', options={'generic': '通用', 'siemens': '西门子习惯', 'mitsubishi': '三菱习惯'}),
                       'pv': P('参数值', 'json', {}, help='变频器参数（编号 → 值）；在变频器面板上改参数时自动维护'),
                       'pu': P('PU 运行模式', 'bool', False, help='三菱习惯 Pr.79 = 0 时用 PU/EXT 键选的模式（面板自动维护）'),
                       'starts': P('任务初始参数', 'json', {}, help='各参数习惯的初始参数 {习惯: {编号: 值}}：切换参数习惯时变频器恢复成这一组（任务场景用）'),
                       'kw': P('电机功率', 'num', 4.0, 'kW'), 'rpm': P('电机额定转速', 'num', 1440, 'r/min'),
                       'amps': P('电机额定电流', 'num', 8.8, 'A'),
                       'inertia': P('负载转动惯量', 'num', 0.25, 'kg·m²', '折算到电机轴上的负载转动惯量'),
                       'load': P('负载转矩', 'num', 0.3, '', '恒转矩负载，额定转矩的倍数'),
                       'quad': P('风机水泵负载', 'num', 0.0, '', '额定转速时的平方转矩负载，额定转矩的倍数'),
                       'ai_sig': P('模拟量给定信号', 'enum', 'V', options={'V': '0–10 V', 'mA': '4–20 mA'},
                                   help='PLC 模拟量输出接到变频器的信号类型（PLC 侧的字 0–27648 对应满量程）')},
            'help': 'V/f 变频器带电机：输送线、水泵的"由电机驱动"填它的编号。输出 DI1…DI6 是变频器数字输入端子（功能由参数决定），'
                    'AI 是频率给定（字）；输入 RUN、FAULT 是变频器输出端子（默认：运行中、故障），AO 是输出频率（字）。参数在变频器面板上改'},
    'pump': {'label': '水泵', 'cat': '工艺设备', 'size': [0.5, 0.4],
             'params': {'motor': P('由电机驱动', 'text', 'VF1', help='填变频器部件编号'),
                        'head': P('额定转速关死压力', 'num', 8.0, 'bar'), 'flow': P('额定转速最大流量', 'num', 30.0, 'm³/h'),
                        'tank': P('管网容量', 'num', 4.0, 'm³/h per bar/s', '压力罐和管网的缓冲：流量差 4 m³/h 时压力每秒变 1 bar'),
                        'demand': P('用水量', 'num', 7.5, 'm³/h per √bar', '用户阀门的流量系数（压力 4 bar 时约 15 m³/h）'),
                        'profile': P('用水量变化', 'json', [[0, 1.0], [40, 1.0], [45, 1.3], [90, 1.3], [95, 0.75], [140, 0.75], [145, 1.0]],
                                     help='[[时间 s, 倍数], …]：用水量随时间的变化（线性插值，到最后一点后保持），另外叠加 ±6% 的波动'),
                        'band': P('压力合格带', 'json', [3.7, 4.3], 'bar', '统计"压力在合格带内的时间比例"用'),
                        'warm': P('统计起点', 'num', 20.0, 's', '这之前的启动过程不计入压力统计')},
             'help': '变频器拖动的离心泵 + 管网：泵的压力随转速平方变化，用户用水量按时间变化（扰动）。配压力变送器读管网压力'},
    'pressure_tx': {'label': '压力变送器', 'cat': '工艺设备', 'size': [0.12, 0.12],
                    'params': {'src': P('测量对象', 'text', 'PU1', help='填水泵部件编号'), 'range': P('量程', 'num', 10.0, 'bar'),
                               'signal': P('输出信号', 'enum', '4-20mA', options={'4-20mA': '4–20 mA', '0-10V': '0–10 V'})},
                    'help': '两线制压力变送器，接模拟量输入模块：0–量程 对应 4–20 mA，模块读数 0–27648'},
}
PREFIX = {'vfd': 'VF', 'pump': 'PU', 'pressure_tx': 'PT'}
FAULTS = {'vfd_mains_loss': '变频器进线失电', 'vfd_phase_loss': '变频器进线缺相', 'vfd_motor_phase': '电机线断一相',
          'tx_offset': '变送器零点漂移（读数偏高）', 'tx_damping': '取压管堵塞（读数反应慢）'}
FAULTS_FOR = {'vfd': ['vfd_mains_loss', 'vfd_phase_loss', 'vfd_motor_phase', 'motor_overload', 'actuator_jam', 'wire_break'],
              'pump': ['actuator_jam'],
              'pressure_tx': ['tx_offset', 'tx_damping', 'sensor_stuck_off', 'wire_break']}


def signals(c):
    t = c.get('type')
    I, O = [], []
    if t == 'vfd':
        O += [(f'di{k}', 'BOOL', _tr('变频器数字输入 DI{k}', k=k)) for k in range(1, 7)]
        O.append(('ai', 'INT', _tr('频率给定（模拟量，0–27648）')))
        I += [('run', 'BOOL', _tr('运行信号（输出端子）')), ('fault', 'BOOL', _tr('故障信号（继电器）')), ('ao', 'INT', _tr('输出频率（模拟量，0–27648）'))]
    elif t == 'pressure_tx':
        I.append(('value', 'INT', _tr('管网压力（0–27648）')))
    return {'in': I, 'out': O}


def register(K):
    """K: the globals of control/catalog.py."""
    K['COMP_TYPES'].update(TYPES)
    K['ID_PREFIX'].update(PREFIX)
    K['FAULTS'].update(FAULTS)
    for t in TYPES:
        K['EXT_SIGNALS'][t] = signals
        K['EXT_FAULTS'][t] = FAULTS_FOR[t]
