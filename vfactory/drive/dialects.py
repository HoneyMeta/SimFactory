"""Parameter dialects of the drive (vfactory/drive): one drive model, three ways of numbering and operating it.

  generic     our own plain numbering F00…F50 ("通用")
  siemens     the numbering and habits of common Siemens-style small drives ("西门子习惯"): P0003 user access level, P0010 commissioning
              filter (nameplate P0304…P0311 can only be written with P0010 = 1, the drive does not run unless P0010 = 0), P0700 command
              source, P1000 setpoint source, DI functions P0701…P0706, fixed frequencies P1001…P1007, ramps P1120 / P1121, factory reset
              P0970 (with P0010 = 30); faults F0001…
  mitsubishi  the numbering and habits of common Mitsubishi-style small drives ("三菱习惯"): Pr.1…Pr.9 simple mode, Pr.79 operation
              mode (PU / EXT / combined), Pr.160 extended display, input terminal functions Pr.178…Pr.184, all clear ALLC; faults E.OC1…

A parameter: id, name, unit, range (lo / hi / step) or options, default, xref (the row of the cross-reference table), level (Siemens
user access level), simple (shown in the Mitsubishi simple mode), run (may be written while running), needs ('qc': Siemens quick
commissioning P0010 = 1), review (number, default or value set not yet checked against a manual).
canon(dialect, pv, motor, pu) turns the native values into the settings the model works with.
"""
from __future__ import annotations

DIALECTS = ('generic', 'siemens', 'mitsubishi')
DIALECT_LABEL = {'generic': '通用', 'siemens': '西门子习惯', 'mitsubishi': '三菱习惯'}

# Rows of the cross-reference table (and what the model does with them)
XREF = [
    ('cmd', '命令源（谁来启动）'), ('ref', '频率给定源'), ('panel_f', '面板设定频率'), ('f_max', '最高频率'), ('f_min', '最低频率'),
    ('f_base', '基准频率'), ('acc', '加速时间'), ('dec', '减速时间'), ('acc_ref', '加减速时间对应的频率'), ('stop', '停机方式'),
    ('di1', 'DI1 端子功能'), ('di2', 'DI2 端子功能'), ('di3', 'DI3 端子功能'), ('di4', 'DI4 端子功能'), ('di5', 'DI5 端子功能'),
    ('di6', 'DI6 端子功能'), ('ff1', '多段速 1'), ('ff2', '多段速 2'), ('ff3', '多段速 3'), ('ff4', '多段速 4'), ('ff5', '多段速 5'),
    ('ff6', '多段速 6'), ('ff7', '多段速 7'), ('ai_type', '模拟量输入类型 / 量程'), ('ai_x1', '模拟量标定：最小输入'),
    ('ai_y1', '模拟量标定：最小输入对应频率'), ('ai_x2', '模拟量标定：最大输入'), ('ai_y2', '模拟量标定：最大输入对应频率'),
    ('ao_full', '模拟量输出满量程频率'), ('ro_fn', '继电器输出功能'), ('do_fn', '第二路输出功能'), ('m_v', '电机额定电压'),
    ('m_i', '电机额定电流'), ('m_kw', '电机额定功率'), ('m_f', '电机额定频率'), ('m_rpm', '电机额定转速'), ('ol', '电机过载保护电流'),
    ('init', '恢复出厂参数'), ('access', '参数显示范围'), ('commission', '调试状态'),
]

# Fault kinds of the model -> name; display code per dialect (Mitsubishi-style over current / over voltage carry the phase: 1 accel,
# 2 constant speed, 3 decel or stop)
FAULT_NAME = {'oc': '过电流', 'ov': '过电压', 'lu': '欠电压', 'ol': '电机过载', 'olinv': '变频器过载', 'lp': '输入缺相', 'lf': '输出缺相'}
FAULT_CODE = {
    'generic': {'oc': 'OC', 'ov': 'OV', 'lu': 'LU', 'ol': 'OL', 'olinv': 'OL2', 'lp': 'LP', 'lf': 'LF'},
    'siemens': {'oc': 'F0001', 'ov': 'F0002', 'lu': 'F0003', 'olinv': 'F0005', 'ol': 'F0011', 'lp': 'F0020', 'lf': 'F0023'},
    'mitsubishi': {'oc': 'E.OC', 'ov': 'E.OV', 'lu': 'E.UVT', 'ol': 'E.THM', 'olinv': 'E.THT', 'lp': 'E.ILF', 'lf': 'E.LF'},
}
FAULT_REVIEW = {('siemens', 'lp'), ('siemens', 'lf'), ('mitsubishi', 'lp')}
PHASE_NO = {'acc': '1', 'const': '2', 'dec': '3', 'stop': '3'}


def fault_code(dialect, kind, phase='const'):
    code = FAULT_CODE.get(dialect, FAULT_CODE['generic']).get(kind, kind.upper())
    if dialect == 'mitsubishi' and kind in ('oc', 'ov'):
        code += PHASE_NO.get(phase, '2')
    return code


def _p(pid, name, default, unit='', lo=None, hi=None, step=None, opts=None, xref=None, level=1, simple=False, run=False, needs=None,
       review=False, hidden=False):
    d = {'id': pid, 'name': name, 'default': default, 'unit': unit, 'xref': xref, 'level': level, 'simple': simple, 'run': run}
    if opts is not None:
        d['opts'] = opts
    else:
        d.update(lo=lo, hi=hi, step=step or 1)
    if needs:
        d['needs'] = needs
    if review:
        d['review'] = True
    if hidden:
        d['hidden'] = True
    return d


# ======================================================================= generic
GEN_DI = {0: '无功能', 1: '正转运行', 2: '反转运行', 3: '多段速端子 1', 4: '多段速端子 2', 5: '多段速端子 3', 6: '故障复位', 7: '自由停车'}
GEN_DI_FN = {1: 'fwd', 2: 'rev', 3: 'ms1', 4: 'ms2', 5: 'ms3', 6: 'reset', 7: 'coast'}
GEN_OUT = {0: '故障', 1: '运行中'}
GENERIC = [
    _p('F00', '命令源选择', 0, opts={0: '面板', 1: '端子'}, xref='cmd'),
    _p('F01', '频率源选择', 0, opts={0: '面板数字设定', 1: '模拟量输入 AI', 2: '多段速'}, xref='ref'),
    _p('F02', '面板设定频率', 10.0, 'Hz', 0.0, 400.0, 0.1, xref='panel_f', run=True),
    _p('F03', '最高频率', 50.0, 'Hz', 1.0, 400.0, 0.1, xref='f_max'),
    _p('F04', '最低频率', 0.0, 'Hz', 0.0, 400.0, 0.1, xref='f_min', run=True),
    _p('F05', '加速时间', 10.0, 's', 0.1, 600.0, 0.1, xref='acc', run=True),
    _p('F06', '减速时间', 10.0, 's', 0.1, 600.0, 0.1, xref='dec', run=True),
    _p('F07', '停机方式', 0, opts={0: '减速停机', 1: '自由停机'}, xref='stop'),
    _p('F08', '模拟量输出满量程频率', 50.0, 'Hz', 1.0, 400.0, 0.1, xref='ao_full'),
    *[_p(f'F{10 + k}', f'DI{k + 1} 端子功能', d, opts=GEN_DI, xref=f'di{k + 1}') for k, d in enumerate((1, 2, 3, 4, 5, 6))],
    _p('F16', '模拟量输入类型', 0, opts={0: '电压 0–10 V', 1: '电流 0–20 mA'}, xref='ai_type'),
    _p('F17', '模拟量最小输入', 0.0, 'V/mA', 0.0, 20.0, 0.1, xref='ai_x1'),
    _p('F18', '最小输入对应频率', 0.0, 'Hz', 0.0, 400.0, 0.1, xref='ai_y1'),
    _p('F19', '模拟量最大输入', 10.0, 'V/mA', 0.0, 20.0, 0.1, xref='ai_x2'),
    _p('F20', '最大输入对应频率', 50.0, 'Hz', 0.0, 400.0, 0.1, xref='ai_y2'),
    *[_p(f'F{21 + k}', f'多段速 {k + 1}', d, 'Hz', 0.0, 400.0, 0.1, xref=f'ff{k + 1}', run=True) for k, d in enumerate((5.0, 10.0, 15.0, 20.0, 25.0, 30.0, 40.0))],
    _p('F30', '继电器 TA/TC 输出功能', 0, opts=GEN_OUT, xref='ro_fn'),
    _p('F31', '晶体管 Y1 输出功能', 1, opts=GEN_OUT, xref='do_fn'),
    _p('F40', '电机额定功率', 4.0, 'kW', 0.1, 1000.0, 0.1, xref='m_kw'),
    _p('F41', '电机额定电压', 380, 'V', 100, 690, 1, xref='m_v'),
    _p('F42', '电机额定电流', 8.8, 'A', 0.1, 2000.0, 0.1, xref='m_i'),
    _p('F43', '电机额定频率', 50.0, 'Hz', 10.0, 400.0, 0.1, xref='m_f'),
    _p('F44', '电机额定转速', 1440, 'r/min', 100, 24000, 1, xref='m_rpm'),
    _p('F45', '电机过载保护系数', 100, '%', 20, 200, 1, xref='ol'),
    _p('F50', '恢复出厂参数', 0, opts={0: '不动作', 1: '恢复出厂参数'}, xref='init'),
]

# ======================================================================= Siemens-style
SI_DI = {0: '禁用', 1: 'ON/OFF1（正转启动）', 2: 'ON 反转/OFF1', 3: 'OFF2 自由停车', 9: '故障确认', 12: '反转', 15: '固定频率直接选择',
         16: '固定频率直接选择 + ON', 17: '固定频率二进制选择 + ON'}
SI_OUT = {52.2: '变频器运行中', 52.3: '变频器故障'}
SI_DI_NAME = ('数字输入 1 的功能', '数字输入 2 的功能', '数字输入 3 的功能', '数字输入 4 的功能', '数字输入 5 的功能', '数字输入 6 的功能')
SI_FF_NAME = ('固定频率 1', '固定频率 2', '固定频率 3', '固定频率 4', '固定频率 5', '固定频率 6', '固定频率 7')
SIEMENS = [
    _p('P0003', '用户访问级', 1, opts={1: '标准级', 2: '扩展级', 3: '专家级'}, xref='access', run=True),
    _p('P0010', '调试参数过滤', 0, opts={0: '准备运行', 1: '快速调试', 30: '出厂设置'}, xref='commission'),
    _p('P0304', '电机额定电压', 400, 'V', 10, 2000, 1, xref='m_v', needs='qc'),
    _p('P0305', '电机额定电流', 8.8, 'A', 0.01, 10000.0, 0.01, xref='m_i', needs='qc'),
    _p('P0307', '电机额定功率', 4.0, 'kW', 0.01, 2000.0, 0.01, xref='m_kw', needs='qc'),
    _p('P0308', '电机额定功率因数', 0.82, '', 0.0, 1.0, 0.01, level=2, needs='qc'),
    _p('P0310', '电机额定频率', 50.0, 'Hz', 12.0, 650.0, 0.01, xref='m_f', needs='qc'),
    _p('P0311', '电机额定转速', 1440, 'r/min', 0, 40000, 1, xref='m_rpm', needs='qc'),
    _p('P0700', '选择命令源', 2, opts={1: 'BOP（面板）', 2: '端子'}, xref='cmd'),
    *[_p(f'P070{k + 1}', SI_DI_NAME[k], d, opts=SI_DI, xref=f'di{k + 1}', level=2) for k, d in enumerate((1, 12, 9, 15, 15, 15))],
    _p('P0731', '数字输出 1 的功能（继电器 1）', 52.3, opts=SI_OUT, xref='ro_fn', level=2),
    _p('P0732', '数字输出 2 的功能（继电器 2）', 52.2, opts=SI_OUT, xref='do_fn', level=2, review=True),
    _p('P0756', 'ADC 的类型', 0, opts={0: '单极性电压输入 0–10 V', 2: '单极性电流输入 0–20 mA'}, xref='ai_type', level=2),
    _p('P0757', 'ADC 标定 x1', 0.0, 'V/mA', 0.0, 20.0, 0.1, xref='ai_x1', level=2),
    _p('P0758', 'ADC 标定 y1', 0.0, '%', -300.0, 300.0, 0.1, xref='ai_y1', level=2),
    _p('P0759', 'ADC 标定 x2', 10.0, 'V/mA', 0.0, 20.0, 0.1, xref='ai_x2', level=2),
    _p('P0760', 'ADC 标定 y2', 100.0, '%', -300.0, 300.0, 0.1, xref='ai_y2', level=2),
    _p('P0970', '工厂复位', 0, opts={0: '禁止复位', 1: '参数复位'}, xref='init'),
    _p('P1000', '频率设定值的选择', 2, opts={1: '电动电位计设定（面板 ▲▼）', 2: '模拟设定值', 3: '固定频率'}, xref='ref'),
    *[_p(f'P100{k + 1}', SI_FF_NAME[k], d, 'Hz', -650.0, 650.0, 0.01, xref=f'ff{k + 1}', level=2, run=True)
      for k, d in enumerate((0.0, 5.0, 10.0, 15.0, 20.0, 25.0, 30.0))],
    _p('P1040', '电动电位计的设定值', 5.0, 'Hz', 0.0, 650.0, 0.01, xref='panel_f', level=2, run=True),
    _p('P1080', '最低频率', 0.0, 'Hz', 0.0, 650.0, 0.01, xref='f_min', run=True),
    _p('P1082', '最高频率', 50.0, 'Hz', 0.0, 650.0, 0.01, xref='f_max'),
    _p('P1120', '斜坡上升时间', 10.0, 's', 0.0, 650.0, 0.01, xref='acc', run=True),
    _p('P1121', '斜坡下降时间', 10.0, 's', 0.0, 650.0, 0.01, xref='dec', run=True),
    _p('P2000', '基准频率', 50.0, 'Hz', 1.0, 650.0, 0.01, xref='ao_full', level=2, review=True),
]
SI_DI_FN = {1: 'on', 2: 'onrev', 3: 'coast', 9: 'reset', 12: 'revdir', 15: 'ffd', 16: 'ffdon', 17: 'ffb'}

# ======================================================================= Mitsubishi-style
MI_DI = {60: 'STF 正转启动', 61: 'STR 反转启动', 0: 'RL 低速', 1: 'RM 中速', 2: 'RH 高速', 4: 'AU 端子 4 输入选择', 24: 'MRS 输出停止',
         62: 'RES 复位', 9999: '无功能'}
MI_DI_FN = {60: 'fwd', 61: 'rev', 0: 'rl', 1: 'rm', 2: 'rh', 4: 'au', 24: 'coast', 62: 'reset'}
MI_OUT = {0: 'RUN 运行中', 99: 'ALM 故障'}
MI_TERM = ('STF', 'STR', 'RL', 'RM', 'RH', 'RES')
MI_TERM_NAME = ('STF 端子功能选择', 'STR 端子功能选择', 'RL 端子功能选择', 'RM 端子功能选择', 'RH 端子功能选择')
MI_MS_NAME = ('多段速设定（4 速）', '多段速设定（5 速）', '多段速设定（6 速）', '多段速设定（7 速）')
MITSUBISHI = [
    _p('Pr.1', '上限频率', 120.0, 'Hz', 0.0, 120.0, 0.01, xref='f_max', simple=True),
    _p('Pr.2', '下限频率', 0.0, 'Hz', 0.0, 120.0, 0.01, xref='f_min', simple=True, run=True),
    _p('Pr.3', '基准频率', 50.0, 'Hz', 0.0, 400.0, 0.01, xref='f_base', simple=True, review=True),
    _p('Pr.4', '多段速设定（高速）', 50.0, 'Hz', 0.0, 400.0, 0.01, xref='ff1', simple=True, run=True, review=True),
    _p('Pr.5', '多段速设定（中速）', 30.0, 'Hz', 0.0, 400.0, 0.01, xref='ff2', simple=True, run=True),
    _p('Pr.6', '多段速设定（低速）', 10.0, 'Hz', 0.0, 400.0, 0.01, xref='ff3', simple=True, run=True),
    _p('Pr.7', '加速时间', 5.0, 's', 0.0, 3600.0, 0.1, xref='acc', simple=True, run=True),
    _p('Pr.8', '减速时间', 5.0, 's', 0.0, 3600.0, 0.1, xref='dec', simple=True, run=True),
    _p('Pr.9', '电子过电流保护', 8.8, 'A', 0.0, 500.0, 0.01, xref='ol', simple=True, run=True),
    _p('Pr.20', '加减速基准频率', 50.0, 'Hz', 1.0, 400.0, 0.01, xref='acc_ref', review=True),
    *[_p(f'Pr.{24 + k}', MI_MS_NAME[k], 9999, 'Hz', 0.0, 400.0, 0.01, xref=f'ff{4 + k}', run=True, review=True) for k in range(4)],
    _p('Pr.55', '频率监视基准', 50.0, 'Hz', 0.0, 400.0, 0.01, xref='ao_full', review=True),
    _p('Pr.73', '模拟量输入选择', 1, opts={0: '端子 2：0–10 V', 1: '端子 2：0–5 V'}, xref='ai_type', review=True),
    _p('Pr.79', '运行模式选择', 0, opts={0: '外部/PU 切换（上电为外部）', 1: 'PU 运行模式固定', 2: '外部运行模式固定',
                                       3: '外部/PU 组合 1（外部启动，PU 设定频率）', 4: '外部/PU 组合 2（PU 启动，外部设定频率）'},
       xref='cmd', simple=True),
    _p('Pr.125', '端子 2 频率设定增益频率', 50.0, 'Hz', 0.0, 400.0, 0.01, xref='ai_y2', simple=True, review=True),
    _p('Pr.126', '端子 4 频率设定增益频率', 50.0, 'Hz', 0.0, 400.0, 0.01, simple=True, review=True),
    _p('Pr.160', '扩展功能显示选择', 9999, opts={9999: '只显示简单模式参数', 0: '显示全部参数'}, xref='access', simple=True, review=True),
    *[_p(f'Pr.{178 + k}', MI_TERM_NAME[k], d, opts=MI_DI, xref=f'di{k + 1}') for k, d in enumerate((60, 61, 0, 1, 2))],
    _p('Pr.184', 'RES 端子功能选择', 62, opts=MI_DI, xref='di6', review=True),
    _p('Pr.190', 'RUN 端子功能选择', 0, opts=MI_OUT, xref='do_fn', review=True),
    _p('Pr.192', 'A、B、C 端子功能选择', 99, opts=MI_OUT, xref='ro_fn', review=True),
    _p('Pr.250', '停止选择', 9999, opts={9999: '减速停止', 0: '自由停止'}, xref='stop', review=True),
    _p('ALLC', '参数全部清除', 0, opts={0: '不清除', 1: '全部清除'}, xref='init', simple=True),
    _p('PU.F', 'PU 设定频率', 0.0, 'Hz', 0.0, 400.0, 0.01, xref='panel_f', run=True, hidden=True),
]

TABLES = {'generic': GENERIC, 'siemens': SIEMENS, 'mitsubishi': MITSUBISHI}
BY_ID = {d: {p['id']: p for p in t} for d, t in TABLES.items()}
# Nameplate parameters follow the motor of the part (like a drive delivered for its motor)
NAMEPLATE = {'generic': {'F40': 'kw', 'F41': 'v', 'F42': 'i', 'F43': 'f', 'F44': 'rpm'},
             'siemens': {'P0304': 'v', 'P0305': 'i', 'P0307': 'kw', 'P0310': 'f', 'P0311': 'rpm'},
             'mitsubishi': {'Pr.9': 'i'}}
# Display texts of what cannot be expressed as one parameter
XREF_NOTE = {
    ('mitsubishi', 'ref'): 'Pr.79（与命令源同一个参数）', ('mitsubishi', 'panel_f'): '监视模式下转旋钮、按 SET 写入（无参数号）',
    ('mitsubishi', 'ai_type'): 'Pr.73（端子 2 电压量程）；4–20 mA 接端子 4 并接通 AU', ('mitsubishi', 'ai_x1'): '—（端子 2 从 0 V 起）',
    ('mitsubishi', 'ai_y1'): '—（0 Hz）', ('mitsubishi', 'ai_x2'): '—（Pr.73 决定 5 V / 10 V）', ('mitsubishi', 'm_v'): '—',
    ('mitsubishi', 'm_kw'): '—', ('mitsubishi', 'm_f'): 'Pr.3', ('mitsubishi', 'm_rpm'): '—', ('mitsubishi', 'commission'): '—',
    ('mitsubishi', 'm_i'): 'Pr.9（电子过电流保护按电机额定电流设）',
    ('siemens', 'f_base'): 'P0310（电机额定频率）', ('siemens', 'acc_ref'): 'P1082（最高频率）', ('siemens', 'stop'): 'OFF1 减速停车；OFF2 自由停车由 DI 功能 3 给出',
    ('siemens', 'ol'): 'P0305（按电机额定电流做 I²t 保护）', ('siemens', 'ai_y1'): 'P0758（% 的 P2000）', ('siemens', 'ai_y2'): 'P0760（% 的 P2000）',
    ('generic', 'f_base'): 'F43（电机额定频率）', ('generic', 'acc_ref'): 'F03（最高频率）', ('generic', 'access'): '—（全部显示）',
    ('generic', 'commission'): '—',
}


def table(dialect):
    return TABLES.get(dialect, GENERIC)


def spec(dialect, pid):
    return BY_ID.get(dialect, BY_ID['generic']).get(pid)


def defaults(dialect, motor=None):
    pv = {p['id']: p['default'] for p in table(dialect)}
    for pid, k in NAMEPLATE.get(dialect, {}).items():
        if motor and motor.get(k) is not None:
            pv[pid] = motor[k]
    return pv


def check_value(dialect, pid, v):
    """(value, error): the value on the parameter's grid, or an error text id."""
    sp = spec(dialect, pid)
    if sp is None:
        return None, 'no_param'
    if 'opts' in sp:
        for k in sp['opts']:
            try:
                if abs(float(k) - float(v)) < 1e-6:
                    return k, ''
            except (TypeError, ValueError):
                return None, 'range'
        return None, 'range'
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None, 'range'
    if sp['default'] == 9999 and abs(x - 9999) < 1e-6:
        return 9999, ''
    if x < sp['lo'] - 1e-9 or x > sp['hi'] + 1e-9:
        return None, 'range'
    st = sp.get('step') or 1
    x = round(round(x / st) * st, 4)
    if isinstance(sp['default'], int) and float(st).is_integer():
        x = int(x)
    return x, ''


def _f(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def canon(dialect, pv, motor, pu=False):
    """Native values -> model settings:
    cmd 'panel' | 'terminal'; ref 'panel' | 'ai' | 'fixed'; ms_over (multi-speed terminals override the reference); ms 'binary' |
    'siemens' | 'mitsubishi'; f_max f_min f_base acc dec acc_ref (Hz, s); stop 'ramp' | 'coast'; di [six functions: str or (kind, n)];
    fixed {1..7: Hz or None}; ai {type 'V' | 'mA', x1, y1, x2, y2} (y in Hz), ai4 (Mitsubishi terminal 4) ; ao_full; ro / do 'fault' |
    'run'; m {kw, v, i, f, rpm}; ol (A, 0 = off); run_ok (False: the drive refuses to start, with the reason in block)."""
    g = lambda k, d=0.0: _f(pv.get(k), d)  # noqa: E731
    m = dict(motor or {})
    c = {'m': m, 'run_ok': True, 'block': '', 'stop': 'ramp', 'ms_over': False, 'ai4': None}
    if dialect == 'siemens':
        c['cmd'] = 'panel' if int(g('P0700', 2)) == 1 else 'terminal'
        c['ref'] = {1: 'panel', 2: 'ai', 3: 'fixed'}.get(int(g('P1000', 2)), 'ai')
        c['panel_f'] = g('P1040')
        c['f_max'], c['f_min'] = g('P1082', 50), g('P1080')
        c['acc'], c['dec'] = g('P1120', 10), g('P1121', 10)
        c['acc_ref'] = c['f_max']
        c['di'] = []
        for k in range(6):
            fn = SI_DI_FN.get(int(g(f'P070{k + 1}')))
            c['di'].append((fn, k + 1) if fn in ('ffd', 'ffdon') else fn)
        c['fixed'] = {k: g(f'P100{k}') for k in range(1, 8)}
        c['ms'] = 'siemens'
        ref = g('P2000', 50)
        c['ai'] = {'type': 'mA' if int(g('P0756')) == 2 else 'V', 'x1': g('P0757'), 'y1': g('P0758') / 100 * ref, 'x2': g('P0759', 10),
                   'y2': g('P0760', 100) / 100 * ref}
        c['ao_full'] = ref
        c['ro'] = 'run' if abs(g('P0731', 52.3) - 52.2) < 1e-6 else 'fault'
        c['do'] = 'run' if abs(g('P0732', 52.2) - 52.2) < 1e-6 else 'fault'
        m.update(v=g('P0304', 400), i=g('P0305', 8.8), kw=g('P0307', 4), f=g('P0310', 50), rpm=g('P0311', 1440))
        c['f_base'] = m['f']
        c['ol'] = m['i']
        if int(g('P0010')) != 0:
            c['run_ok'], c['block'] = False, 'p0010'
    elif dialect == 'mitsubishi':
        mode = int(g('Pr.79'))
        if mode == 0:
            mode = 1 if pu else 2
        c['mode'] = {1: 'PU', 2: 'EXT', 3: 'PU+EXT1', 4: 'PU+EXT2'}.get(mode, 'EXT')
        c['cmd'] = 'panel' if mode in (1, 4) else 'terminal'
        c['ref'] = 'panel' if mode in (1, 3) else 'ai'
        c['ms_over'] = mode in (2, 3, 4)
        c['panel_f'] = g('PU.F')
        c['f_max'], c['f_min'], c['f_base'] = g('Pr.1', 120), g('Pr.2'), g('Pr.3', 50)
        c['acc'], c['dec'], c['acc_ref'] = g('Pr.7', 5), g('Pr.8', 5), g('Pr.20', 50)
        c['di'] = [MI_DI_FN.get(int(g(pid, 9999))) for pid in ('Pr.178', 'Pr.179', 'Pr.180', 'Pr.181', 'Pr.182', 'Pr.184')]
        c['fixed'] = {1: g('Pr.4'), 2: g('Pr.5'), 3: g('Pr.6')}
        for k in range(4):
            v = g(f'Pr.{24 + k}', 9999)
            c['fixed'][4 + k] = None if abs(v - 9999) < 1e-6 else v
        c['ms'] = 'mitsubishi'
        c['ai'] = {'type': 'V', 'x1': 0.0, 'y1': 0.0, 'x2': 5.0 if int(g('Pr.73', 1)) == 1 else 10.0, 'y2': g('Pr.125', 50)}
        c['ai4'] = {'type': 'mA', 'x1': 4.0, 'y1': 0.0, 'x2': 20.0, 'y2': g('Pr.126', 50)}
        c['ao_full'] = g('Pr.55', 50)
        c['ro'] = 'run' if int(g('Pr.192', 99)) == 0 else 'fault'
        c['do'] = 'run' if int(g('Pr.190')) == 0 else 'fault'
        c['stop'] = 'coast' if int(g('Pr.250', 9999)) == 0 else 'ramp'
        c['ol'] = g('Pr.9')
    else:
        c['cmd'] = 'panel' if int(g('F00')) == 0 else 'terminal'
        c['ref'] = {0: 'panel', 1: 'ai', 2: 'fixed'}.get(int(g('F01')), 'panel')
        c['panel_f'] = g('F02')
        c['f_max'], c['f_min'] = g('F03', 50), g('F04')
        c['acc'], c['dec'] = g('F05', 10), g('F06', 10)
        c['acc_ref'] = c['f_max']
        c['stop'] = 'coast' if int(g('F07')) == 1 else 'ramp'
        c['ao_full'] = g('F08', 50)
        c['di'] = [GEN_DI_FN.get(int(g(f'F{10 + k}'))) for k in range(6)]
        c['ai'] = {'type': 'mA' if int(g('F16')) == 1 else 'V', 'x1': g('F17'), 'y1': g('F18'), 'x2': g('F19', 10), 'y2': g('F20', 50)}
        c['fixed'] = {k: g(f'F{20 + k}') for k in range(1, 8)}
        c['ms'] = 'binary'
        c['ro'] = 'run' if int(g('F30')) == 1 else 'fault'
        c['do'] = 'run' if int(g('F31', 1)) == 1 else 'fault'
        m.update(kw=g('F40', 4), v=g('F41', 380), i=g('F42', 8.8), f=g('F43', 50), rpm=g('F44', 1440))
        c['f_base'] = m['f']
        c['ol'] = m['i'] * g('F45', 100) / 100
    c['acc'], c['dec'] = max(0.05, c['acc']), max(0.05, c['dec'])
    c['f_max'] = max(0.5, c['f_max'])
    c['f_min'] = min(max(0.0, c['f_min']), c['f_max'])
    c['acc_ref'] = max(1.0, c['acc_ref'])
    return c


def visible(dialect, pv):
    """Parameters the keypad lists, in order (Siemens: up to the access level P0003; Mitsubishi: simple mode unless Pr.160 = 0)."""
    out = []
    for p in table(dialect):
        if p.get('hidden'):
            continue
        if dialect == 'siemens' and p['level'] > int(_f(pv.get('P0003'), 1)):
            continue
        if dialect == 'mitsubishi' and not p['simple'] and int(_f(pv.get('Pr.160'), 9999)) != 0:
            continue
        out.append(p['id'])
    return out


def xref_rows():
    """Cross-reference table: [{key, label, generic, siemens, mitsubishi}] (ids, or a note where there is no single parameter)."""
    rows = []
    for key, label in XREF:
        r = {'key': key, 'label': label}
        for d in DIALECTS:
            ids = [p['id'] for p in table(d) if p.get('xref') == key and not p.get('hidden')]
            note = XREF_NOTE.get((d, key))
            r[d] = note if note else (' / '.join(ids) if ids else '—')
        rows.append(r)
    return rows

# Texts for the drive panel: command / setpoint source and the configured function of each digital input.
SRC_LABEL = {'panel': '面板', 'terminal': '端子', 'ai': '模拟量', 'fixed': '固定频率', 'ms': '多段速'}
DI_PARAMS = {'generic': tuple(f'F{10 + k}' for k in range(6)), 'siemens': tuple(f'P070{k + 1}' for k in range(6)),
             'mitsubishi': ('Pr.178', 'Pr.179', 'Pr.180', 'Pr.181', 'Pr.182', 'Pr.184')}


def src_labels(dialect, c):
    """(command source, setpoint source) as untranslated texts from the canonical settings c."""
    ref = 'ms' if dialect == 'generic' and c.get('ref') == 'fixed' else c.get('ref')
    return SRC_LABEL.get(c.get('cmd'), c.get('cmd') or ''), SRC_LABEL.get(ref, ref or '')


def di_labels(dialect, pv):
    """The option text (untranslated) of each digital input's function parameter; '' when the value has no option."""
    out = []
    for pid in DI_PARAMS[dialect]:
        sp = BY_ID[dialect].get(pid) or {}
        dv = sp.get('default', 0)
        try:
            v = int(_f(pv.get(pid), dv))
        except (TypeError, ValueError):
            v = dv
        out.append((sp.get('opts') or {}).get(v, ''))
    return out
