"""标准功能块（IEC 61131-3）与标准函数。

时间统一用整数：PLC 内部时钟 now 是微秒，TIME 类型的值是毫秒。
功能块实例是普通对象（可 deepcopy），字段名大写；下划线开头的是内部状态，不在在线监视里显示。
"""
import math
import struct

INT_MAX, INT_MIN = 32767, -32768


class FBInst:
    """功能块实例。标准功能块：t 是类型名（'TON'），f 是参数和内部状态；用户 FB（7.0）：t 是块名，f 按声明名存参数和静态变量，user=True。"""
    user = False
    def __init__(self, typ, defs=None):
        self.t = typ
        d = (defs or FB_DEFS)[typ]
        self.f = {k: _zero(v) for k, v in {**d['in'], **d['out'], **d.get('stat', {})}.items()}
        self.f.update(d.get('init', {}))
        self.f.update(d.get('state', {}))

    def public(self):
        return {k: v for k, v in self.f.items() if not k.startswith('_')}

    def __repr__(self):
        return f'{self.t}{self.public()}'


def _zero(t):
    return False if t == 'BOOL' else 0.0 if t in ('REAL', 'LREAL') else 0


def _ton(f, now):
    if f['IN']:
        if not f['_R']:
            f['_R'], f['_S'] = True, now
        et = (now - f['_S']) // 1000
        pt = max(0, int(f['PT']))
        if et >= pt:
            f['Q'], f['ET'] = True, pt
        else:
            f['Q'], f['ET'] = False, et
    else:
        f['_R'], f['Q'], f['ET'] = False, False, 0


def _tof(f, now):
    if f['IN']:
        f['Q'], f['ET'], f['_R'] = True, 0, False
    elif f['Q'] or f['_R']:
        if not f['_R']:
            f['_R'], f['_S'] = True, now
        et = (now - f['_S']) // 1000
        pt = max(0, int(f['PT']))
        if et >= pt:
            f['Q'], f['ET'] = False, pt
        else:
            f['ET'] = et


def _tp(f, now):
    pin, f['_P'] = f['_P'], f['IN']
    if not f['_R'] and f['IN'] and not pin and not f['Q']:
        f['_R'], f['_S'] = True, now
    if f['_R']:
        et = (now - f['_S']) // 1000
        pt = max(0, int(f['PT']))
        if et >= pt:
            f['_R'], f['Q'], f['ET'] = False, False, pt
        else:
            f['Q'], f['ET'] = True, et
    elif not f['IN']:
        f['ET'] = 0


def _ctu(f, now):
    if f['R']:
        f['CV'] = 0
    elif f['CU'] and not f['_M'] and f['CV'] < INT_MAX:
        f['CV'] += 1
    f['_M'] = f['CU']
    f['Q'] = f['CV'] >= f['PV']


def _ctd(f, now):
    if f['LD']:
        f['CV'] = f['PV']
    elif f['CD'] and not f['_M'] and f['CV'] > INT_MIN:
        f['CV'] -= 1
    f['_M'] = f['CD']
    f['Q'] = f['CV'] <= 0


def _ctud(f, now):
    if f['R']:
        f['CV'] = 0
    elif f['LD']:
        f['CV'] = f['PV']
    else:
        if f['CU'] and not f['_MU'] and f['CV'] < INT_MAX:
            f['CV'] += 1
        if f['CD'] and not f['_MD'] and f['CV'] > INT_MIN:
            f['CV'] -= 1
    f['_MU'], f['_MD'] = f['CU'], f['CD']
    f['QU'] = f['CV'] >= f['PV']
    f['QD'] = f['CV'] <= 0


def _rtrig(f, now):
    f['Q'] = bool(f['CLK'] and not f['_M'])
    f['_M'] = f['CLK']


def _ftrig(f, now):
    # 按"下降沿"的本意实现：上一次为真、这一次为假才输出一个扫描周期（避免首次调用误触发）
    f['Q'] = bool(f['_M'] and not f['CLK'])
    f['_M'] = f['CLK']


def _sr(f, now):
    f['Q1'] = bool(f['S1'] or (not f['R'] and f['Q1']))


def _rs(f, now):
    f['Q1'] = bool(not f['R1'] and (f['S'] or f['Q1']))


# 西门子写法（TIA Portal）：SR 是复位优先（S、R1 → Q），RS 是置位优先（R、S1 → Q），和 IEC 正好相反
def _sr_s7(f, now):
    f['Q'] = bool(not f['R1'] and (f['S'] or f['Q']))


def _rs_s7(f, now):
    f['Q'] = bool(f['S1'] or (not f['R'] and f['Q']))


def _tonr(f, now):
    """时间累加器（西门子 TONR）：IN 接通时累计时间，断开时保持；R 清零。累计到 PT 后 Q 保持接通直到复位。"""
    if f['R']:
        f['_A'], f['_R'], f['ET'], f['Q'] = 0, False, 0, False
        return
    if f['IN']:
        if not f['_R']:
            f['_R'], f['_S'] = True, now
        acc = f['_A'] + now - f['_S']
    else:
        if f['_R']:
            f['_A'] += now - f['_S']
            f['_R'] = False
        acc = f['_A']
    pt = max(0, int(f['PT']))
    et = acc // 1000
    if et >= pt:
        f['Q'], f['ET'] = True, pt
    else:
        f['Q'], f['ET'] = False, et


def _pid_compact(f, now):
    """PID_Compact（西门子 V2.x）：Mode 3 自动 / 4 手动，ManualEnable 强制手动，Reset 停用。不做自整定（Mode 1/2 当自动）。
    算法细节（PID_Compact V2.4 的行为）：
    - 算法采样时间是背景里的 Retain.CtrlParams.Cycle（默认 1.0 s）：每 n 次调用算一次（n = Cycle ÷ 调用间隔，向下取整，
      至少 1），中间输出保持；算的时候用的测量值是上次计算以来每次调用测量值的平均（含本次）。
    - Output = Gain ×（(b·SP − PV) + IntegralSum + D）；IntegralSum += (SP − PV) × h / Ti（h = 距上次计算的时间，
      停用 / 手动后第一次算取 n 个调用间隔）；D 作用在 c·SP − PV 上，一阶滤波时间 TdFiltRatio × Td（至少半个采样时间），
      按双线性（Tustin）离散。b = PWeighting、c = DWeighting，背景默认都是 1.0，TdFiltRatio 默认 0.2。
    - 输出限幅 OutputLowerLimit..OutputUpperLimit（默认 0..100）；按加这一步之前的积分算出的输出已经顶到限幅、
      偏差还往外推时，积分不动。
    - Input_PER 按 0..27648 → InputScaleLow..High 换算（InputPerOn = TRUE 时用；真 PLC 背景默认 TRUE，本软件默认 FALSE）。
    - Mode 的起始值是 4（手动，和西门子背景一样）：新背景不写 Mode 时输出停在 ManualValue（0）；程序在 OB100 里写 Mode := 3
      才是自动。真 PLC 只在 CPU 启动、Reset 的下降沿、ModeActivate 的上升沿切换到 Mode；本软件每次调用都按 Mode 运行
      （ModeActivate 收下不用）。"""
    dt = (now - f['_T']) / 1e6 if f['_T'] >= 0 else 0.0
    f['_T'] = now
    if f['INPUTPERON']:
        pv = f['INPUT_PER'] / 27648.0 * (f['INPUTSCALEHIGH'] - f['INPUTSCALELOW']) + f['INPUTSCALELOW']
    else:
        pv = float(f['INPUT'])
    f['SCALEDINPUT'] = pv
    err = not (f['INPUTLOWERLIMIT'] <= pv <= f['INPUTUPPERLIMIT'])
    f['ERROR'] = err
    f['ERRORBITS'] = 1 if err else 0
    lo, hi = float(f['OUTPUTLOWERLIMIT']), float(f['OUTPUTUPPERLIMIT'])
    k, ti, td = float(f['GAIN']), float(f['TI']), float(f['TD'])
    b, c, a = float(f['PWEIGHTING']), float(f['DWEIGHTING']), max(0.0, float(f['TDFILTRATIO']))
    cyc = max(0.0, float(f['CYCLE']))
    w = float(f['SETPOINT'])
    if f['RESET'] or f['MODE'] == 0:
        f['STATE'], f['OUTPUT'], f['INTEGRALSUM'] = 0, 0.0, 0.0
        f['_AUTO'], f['_ACC'], f['_N'], f['_EL'], f['_D'], f['_Y'] = False, 0.0, 0, 0.0, 0.0, None
    elif f['MANUALENABLE'] or f['MODE'] == 4:
        f['STATE'] = 4
        out = min(max(float(f['MANUALVALUE']), lo), hi)
        f['OUTPUT'] = out
        f['INTEGRALSUM'] = (out / k if k else 0.0) - (b * w - pv)         # 切回自动时无扰动
        f['_AUTO'], f['_ACC'], f['_N'], f['_EL'], f['_D'], f['_Y'] = False, 0.0, 0, 0.0, 0.0, None
    else:
        f['STATE'] = 3
        f['_ACC'] += pv
        f['_N'] += 1
        f['_EL'] += dt
        first = not f['_AUTO']
        n = max(1, int(cyc / dt + 1e-6)) if cyc > 0 and dt > 0 else 1       # 每 n 次调用算一次：Cycle ÷ 调用间隔，向下取整
        if first or f['_N'] >= n:
            x = f['_ACC'] / f['_N']
            h = (n * dt if dt > 0 else cyc) if first else f['_EL']
            f['_AUTO'], f['_ACC'], f['_N'], f['_EL'] = True, 0.0, 0, 0.0
            e = w - x
            y = c * w - x
            d = 0.0
            if td > 0 and h > 0:
                yp = y if f['_Y'] is None else f['_Y']
                t1 = max(a * td, h / 2)                 # 微分滤波时间 TdFiltRatio × Td，至少半个采样时间（TdFiltRatio = 0 时就是后向差分）
                d = ((2 * t1 - h) * f['_D'] + 2 * td * (y - yp)) / (2 * t1 + h)
            f['_D'], f['_Y'] = d, y
            i = float(f['INTEGRALSUM'])
            if ti > 0 and h > 0:
                ni = i + e * h / ti
                raw = k * ((b * w - x) + i + d)          # 用加这一步之前的积分判断是否顶在限幅上
                if not ((raw > hi and e > 0) or (raw < lo and e < 0)):   # 抗积分饱和：输出顶到限幅时不再往外积
                    i = ni
            elif ti <= 0:
                i = 0.0
            f['INTEGRALSUM'] = i
            f['OUTPUT'] = min(max(k * ((b * w - x) + i + d), lo), hi)
    f['OUTPUT_PER'] = min(max(int(round(f['OUTPUT'] / 100.0 * 27648)), INT_MIN), INT_MAX)     # 100 % = 27648（西门子模拟量满量程）


# power_in / power_out：梯形图里功能块盒子左边接能流的输入、右边送出能流的输出
FB_DEFS = {
    'TON': {'in': {'IN': 'BOOL', 'PT': 'TIME'}, 'out': {'Q': 'BOOL', 'ET': 'TIME'}, 'state': {'_R': False, '_S': 0}, 'run': _ton,
            'pin': 'IN', 'pout': 'Q', 'cn': '接通延时定时器'},
    'TOF': {'in': {'IN': 'BOOL', 'PT': 'TIME'}, 'out': {'Q': 'BOOL', 'ET': 'TIME'}, 'state': {'_R': False, '_S': 0}, 'run': _tof,
            'pin': 'IN', 'pout': 'Q', 'cn': '断开延时定时器'},
    'TP': {'in': {'IN': 'BOOL', 'PT': 'TIME'}, 'out': {'Q': 'BOOL', 'ET': 'TIME'}, 'state': {'_R': False, '_S': 0, '_P': False}, 'run': _tp,
           'pin': 'IN', 'pout': 'Q', 'cn': '脉冲定时器'},
    'CTU': {'in': {'CU': 'BOOL', 'R': 'BOOL', 'PV': 'INT'}, 'out': {'Q': 'BOOL', 'CV': 'INT'}, 'state': {'_M': False}, 'run': _ctu,
            'pin': 'CU', 'pout': 'Q', 'cn': '加计数器'},
    'CTD': {'in': {'CD': 'BOOL', 'LD': 'BOOL', 'PV': 'INT'}, 'out': {'Q': 'BOOL', 'CV': 'INT'}, 'state': {'_M': False}, 'run': _ctd,
            'pin': 'CD', 'pout': 'Q', 'cn': '减计数器'},
    'CTUD': {'in': {'CU': 'BOOL', 'CD': 'BOOL', 'R': 'BOOL', 'LD': 'BOOL', 'PV': 'INT'}, 'out': {'QU': 'BOOL', 'QD': 'BOOL', 'CV': 'INT'},
             'state': {'_MU': False, '_MD': False}, 'run': _ctud, 'pin': 'CU', 'pout': 'QU', 'cn': '加减计数器'},
    'R_TRIG': {'in': {'CLK': 'BOOL'}, 'out': {'Q': 'BOOL'}, 'state': {'_M': False}, 'run': _rtrig, 'pin': 'CLK', 'pout': 'Q', 'cn': '上升沿检测'},
    'F_TRIG': {'in': {'CLK': 'BOOL'}, 'out': {'Q': 'BOOL'}, 'state': {'_M': False}, 'run': _ftrig, 'pin': 'CLK', 'pout': 'Q', 'cn': '下降沿检测'},
    'SR': {'in': {'S1': 'BOOL', 'R': 'BOOL'}, 'out': {'Q1': 'BOOL'}, 'run': _sr, 'pin': 'S1', 'pout': 'Q1', 'cn': '置位优先触发器'},
    'RS': {'in': {'S': 'BOOL', 'R1': 'BOOL'}, 'out': {'Q1': 'BOOL'}, 'run': _rs, 'pin': 'S', 'pout': 'Q1', 'cn': '复位优先触发器'},
    'TONR': {'in': {'IN': 'BOOL', 'R': 'BOOL', 'PT': 'TIME'}, 'out': {'Q': 'BOOL', 'ET': 'TIME'}, 'state': {'_R': False, '_S': 0, '_A': 0},
             'run': _tonr, 'pin': 'IN', 'pout': 'Q', 'cn': '时间累加器'},
    'PID_COMPACT': {
        'in': {'SETPOINT': 'REAL', 'INPUT': 'REAL', 'INPUT_PER': 'INT', 'MANUALENABLE': 'BOOL', 'MANUALVALUE': 'REAL', 'RESET': 'BOOL', 'MODE': 'INT',
               'MODEACTIVATE': 'BOOL'},
        'out': {'SCALEDINPUT': 'REAL', 'OUTPUT': 'REAL', 'OUTPUT_PER': 'INT', 'STATE': 'INT', 'ERROR': 'BOOL', 'ERRORBITS': 'DWORD'},
        'stat': {'GAIN': 'REAL', 'TI': 'REAL', 'TD': 'REAL', 'INPUTPERON': 'BOOL', 'INPUTSCALELOW': 'REAL', 'INPUTSCALEHIGH': 'REAL',
                 'INPUTLOWERLIMIT': 'REAL', 'INPUTUPPERLIMIT': 'REAL', 'OUTPUTLOWERLIMIT': 'REAL', 'OUTPUTUPPERLIMIT': 'REAL',
                 'TDFILTRATIO': 'REAL', 'PWEIGHTING': 'REAL', 'DWEIGHTING': 'REAL', 'CYCLE': 'REAL', 'INTEGRALSUM': 'REAL'},
        'init': {'MODE': 4, 'GAIN': 1.0, 'TI': 20.0, 'TD': 0.0, 'INPUTSCALEHIGH': 100.0, 'INPUTUPPERLIMIT': 120.0, 'OUTPUTUPPERLIMIT': 100.0,
                 'TDFILTRATIO': 0.2, 'PWEIGHTING': 1.0, 'DWEIGHTING': 1.0, 'CYCLE': 1.0},
        'state': {'_T': -1, '_AUTO': False, '_ACC': 0.0, '_N': 0, '_EL': 0.0, '_D': 0.0, '_Y': None},
        'run': _pid_compact, 'pin': 'EN', 'pout': 'ENO',      # 梯形图盒子：能流接 EN（不调用就不算），ENO = EN
        'cn': 'PID 控制器（PID_Compact）',
        'names': {'SETPOINT': 'Setpoint', 'INPUT': 'Input', 'INPUT_PER': 'Input_PER', 'MANUALENABLE': 'ManualEnable', 'MANUALVALUE': 'ManualValue',
                  'RESET': 'Reset', 'MODE': 'Mode', 'MODEACTIVATE': 'ModeActivate', 'SCALEDINPUT': 'ScaledInput', 'OUTPUT': 'Output', 'OUTPUT_PER': 'Output_PER', 'STATE': 'State',
                  'ERROR': 'Error', 'ERRORBITS': 'ErrorBits', 'GAIN': 'Gain', 'TI': 'Ti', 'TD': 'Td', 'INPUTPERON': 'InputPerOn',
                  'INPUTSCALELOW': 'InputScaleLow', 'INPUTSCALEHIGH': 'InputScaleHigh', 'INPUTLOWERLIMIT': 'InputLowerLimit',
                  'INPUTUPPERLIMIT': 'InputUpperLimit', 'OUTPUTLOWERLIMIT': 'OutputLowerLimit', 'OUTPUTUPPERLIMIT': 'OutputUpperLimit',
                  'TDFILTRATIO': 'TdFiltRatio', 'PWEIGHTING': 'PWeighting', 'DWEIGHTING': 'DWeighting', 'CYCLE': 'Cycle',
                  'INTEGRALSUM': 'IntegralSum'}},
}
# 西门子 PID_Compact 背景数据块里参数的实际位置（V2.x）：本软件把它们放在实例的顶层，两种写法都认
FB_DEFS['PID_COMPACT']['paths'] = {
    'Retain.CtrlParams.Gain': 'GAIN', 'Retain.CtrlParams.Ti': 'TI', 'Retain.CtrlParams.Td': 'TD',
    'Retain.CtrlParams.TdFiltRatio': 'TDFILTRATIO', 'Retain.CtrlParams.PWeighting': 'PWEIGHTING',
    'Retain.CtrlParams.DWeighting': 'DWEIGHTING', 'Retain.CtrlParams.Cycle': 'CYCLE', 'PIDCtrl.IntegralSum': 'INTEGRALSUM',
    'Config.InputPerOn': 'INPUTPERON', 'Config.InputUpperLimit': 'INPUTUPPERLIMIT', 'Config.InputLowerLimit': 'INPUTLOWERLIMIT',
    'Config.OutputUpperLimit': 'OUTPUTUPPERLIMIT', 'Config.OutputLowerLimit': 'OUTPUTLOWERLIMIT',
    'Config.InputScaling.UpperPointOut': 'INPUTSCALEHIGH', 'Config.InputScaling.LowerPointOut': 'INPUTSCALELOW'}
FB_DEFS_S7 = dict(FB_DEFS)
FB_DEFS_S7['SR'] = {'in': {'S': 'BOOL', 'R1': 'BOOL'}, 'out': {'Q': 'BOOL'}, 'run': _sr_s7, 'pin': 'S', 'pout': 'Q', 'cn': '复位优先触发器（SR）'}
FB_DEFS_S7['RS'] = {'in': {'R': 'BOOL', 'S1': 'BOOL'}, 'out': {'Q': 'BOOL'}, 'run': _rs_s7, 'pin': 'R', 'pout': 'Q', 'cn': '置位优先触发器（RS）'}
# 西门子 S7-1500 的计数器实例（IEC_COUNTER）里，CTU 的输出 Q 存在成员 QU，CTD 的存在 QD：
# 调用时写 Q => …，读实例成员却要写 #实例.QU / #实例.QD（写 #实例.Q 西门子编程软件报“未定义”，PLCSIM 实测）。
# 两种写法都认 .QU / .QD（导出改过的文件导回 IEC 写法的项目时也能编译）；西门子写法里读 .Q 编译器给提示
CTR_Q = {'CTU': 'QU', 'CTD': 'QD'}
for _t, _m in CTR_Q.items():
    FB_DEFS[_t]['alias'] = {_m: 'Q'}


def member_key(d, fld):
    """标准功能块成员名（大写）→ 实例里存放的键：西门子写法的 CTU.QU / CTD.QD → Q。"""
    return (d.get('alias') or {}).get(fld, fld)


def fb_defs(dialect='iec'):
    """方言 → 标准功能块表。西门子写法：SR 复位优先、RS 置位优先（和 IEC 相反）。"""
    return FB_DEFS_S7 if dialect == 'siemens' else FB_DEFS


def defs_of(inst):
    """实例 → 它的定义（标准功能块）；用户 FB 返回 None。西门子写法的 SR / RS 输出叫 Q（IEC 叫 Q1）。"""
    if inst.user:
        return None
    if inst.t in ('SR', 'RS') and 'Q' in inst.f:
        return FB_DEFS_S7[inst.t]
    return FB_DEFS.get(inst.t)


# ---------------------------------------------------------------- 标准函数（纯函数，类型检查在编译器里做）
def _real(x):
    return float(x)


def _round_half_away(x):
    return int(math.floor(x + 0.5)) if x >= 0 else -int(math.floor(-x + 0.5))


# ---------------------------------------------------------------- 西门子 S7-1500 的数值细节（PLCSIM Advanced V2.9 实测，tests/gold/plcsim）
_FMT = {4: struct.Struct('>f'), 8: struct.Struct('>d')}


def real_bits(x, nbytes=4):
    """REAL（4 字节）/ LREAL（8 字节）的位模式（无符号整数）；超出 REAL 范围的数先变成 ±无穷大。"""
    try:
        return int.from_bytes(_FMT[nbytes].pack(x), 'big')
    except OverflowError:
        return int.from_bytes(_FMT[nbytes].pack(math.copysign(math.inf, x)), 'big')


def s7_to_int(x, g, lo, hi, nbytes=4):
    """实数 → 整数（g = round / math.ceil / math.floor / math.trunc；round 是正中间取偶数）。
    结果超出目标类型、或者是 NaN / 无穷大：西门子不报错，结果是这个实数的位模式截到目标位宽（例如 REAL_TO_INT(40000.0) = 16#4000）。"""
    if isinstance(x, int):
        r = x
    elif math.isfinite(x):
        r = int(g(x))
    else:
        r = None
    if r is not None and lo <= r <= hi:
        return r
    span = hi - lo + 1
    v = real_bits(float(x), nbytes) & (span - 1)
    return v - span if lo < 0 and v > hi else v


def ieee1(name, g, x):
    """单参数数学函数，按 IEEE 754 给结果，不报错（西门子：SQRT(-1) = NaN）。"""
    try:
        return float(g(x))
    except OverflowError:
        return math.inf
    except ValueError:
        if name in ('LN', 'LOG') and x == 0:
            return -math.inf
        return math.nan


def ieee_pow(a, b):
    try:
        return math.pow(a, b)
    except OverflowError:
        return math.inf
    except (ValueError, ZeroDivisionError):
        return math.inf if a == 0 else math.nan


MATH1 = {'SQRT': math.sqrt, 'LN': math.log, 'LOG': math.log10, 'EXP': math.exp, 'SIN': math.sin, 'COS': math.cos, 'TAN': math.tan,
         'ASIN': math.asin, 'ACOS': math.acos, 'ATAN': math.atan}
FUNC_CN = {
    'ABS': '绝对值', 'MIN': '最小值', 'MAX': '最大值', 'LIMIT': '限幅 LIMIT(MN, IN, MX)', 'SEL': '二选一 SEL(G, IN0, IN1)',
    'MUX': '多选一 MUX(K, IN0, IN1, …)', 'SQRT': '平方根', 'LN': '自然对数', 'LOG': '常用对数', 'EXP': '指数', 'SIN': '正弦', 'COS': '余弦',
    'TAN': '正切', 'ASIN': '反正弦', 'ACOS': '反余弦', 'ATAN': '反正切', 'EXPT': '乘方 EXPT(底, 指数)', 'TRUNC': '取整（截断）',
    'SHL': '左移 SHL(IN, N)', 'SHR': '右移 SHR(IN, N)', 'ROL': '循环左移', 'ROR': '循环右移', 'MOVE': '传送',
    'ROUND': '四舍五入取整', 'CEIL': '向上取整', 'FLOOR': '向下取整', 'SWAP': '字节交换',
    'NORM_X': '标准化 NORM_X(MIN, VALUE, MAX)', 'SCALE_X': '缩放 SCALE_X(MIN, VALUE, MAX)',
    'MOVE_BLK': '块传送', 'UMOVE_BLK': '块传送（不可中断）', 'FILL_BLK': '块填充', 'UFILL_BLK': '块填充（不可中断）',
}
