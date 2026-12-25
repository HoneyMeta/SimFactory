"""规范检查（7.0 K.3；7.1 加了第 15 条 PID 停在手动）：15 条编程规范，每条给出位置、原因和改法。说明见 docs/plc-projects.md。

    lint(target, io=None, comps=None, rules=None, compiled=None) -> {ok, errors, findings, counts, rules}

target 是 7.0 项目或 6.0 程序（和 compile_program 一样）。io 是 I/O 表（带 contact：NO 常开 / NC 常闭），comps 是部件 {编号: 部件}
（判断按钮、急停用）。rules 是规则设置 {规则号: {enabled, severity}}（老师按作业配置），没写的规则用默认。
每条结果：{rule, severity, block, rung|line, elems, var, msg, fix_hint}；rung 从 0 数（和编译错误一样），line 从 1 数；
I/O 表里的问题（按钮接线）没有块，给 io（I/O 名）。编译不过时只做 I/O 表检查，程序检查要先改好编译错误。

检查只读编译结果（交叉引用、符号）和源程序（梯形图结构、SCL 语法树），不运行程序。
"""
import re

from ..i18n import _tr
from . import st
from .ld import iter_elements, norm_t

SEVERITIES = ('error', 'warning', 'hint')
_ORDER = ('double_coil', 'stop_button_no', 'estop_no', 'fwd_rev_interlock', 'star_delta', 'instance_reuse', 'write_only', 'input_write',
          'unused_var', 'fb_global_io', 'addr_overlap', 'edge_bit_reuse', 'temp_read_before_write', 'analog_no_limit', 'pid_manual')
DEFAULTS = {'double_coil': 'warning', 'stop_button_no': 'hint', 'estop_no': 'warning', 'fwd_rev_interlock': 'warning', 'star_delta': 'warning',
            'instance_reuse': 'warning', 'write_only': 'hint', 'input_write': 'warning', 'unused_var': 'hint', 'fb_global_io': 'warning',
            'addr_overlap': 'warning', 'edge_bit_reuse': 'warning', 'temp_read_before_write': 'warning', 'analog_no_limit': 'warning',
            'pid_manual': 'warning'}
TIMERS = {'TON', 'TOF', 'TP', 'TONR'}


def catalogue():
    """规则目录（界面的规则列表、老师的作业设置用）：[{id, title, severity, scope, desc}]。scope：io = 只看 I/O 表；program = 看程序。"""
    t = {
        'double_coil': (_tr('双线圈'), _tr('同一个变量在两个以上梯级里用线圈输出，只有最后一个梯级的结果有效。')),
        'stop_button_no': (_tr('停止按钮接成常开'), _tr('只看外部接线（I/O 表的触点形式）：停止按钮应该接常闭触点，断线时设备也能停下。')),
        'estop_no': (_tr('急停接成常开'), _tr('只看外部接线（I/O 表的触点形式）：急停按钮必须接常闭触点。')),
        'fwd_rev_interlock': (_tr('正反转没有互锁'), _tr('正转、反转（左、右）一对输出的接通条件里没有对方的常闭触点，两个输出可能同时为 1。')),
        'star_delta': (_tr('星三角切换没有互锁或延时'), _tr('星形、三角形接触器要互锁，三角形接通前要有延时。')),
        'instance_reuse': (_tr('背景数据重复使用'), _tr('同一个定时器、计数器、边沿或功能块实例在两处以上调用。')),
        'write_only': (_tr('变量只写不读'), _tr('变量被赋值了，但程序里没有地方用到它的值。')),
        'input_write': (_tr('写了输入'), _tr('程序给输入（I 区）赋值；输入映像每个扫描周期都会被现场值覆盖。')),
        'unused_var': (_tr('未使用的变量'), _tr('声明了但程序里从来没有用到的变量。')),
        'fb_global_io': (_tr('FB 里直接用全局 I/O'), _tr('功能块、函数里直接读写 I/O，换个地方调用就不能重用；应该通过块参数传进来。')),
        'addr_overlap': (_tr('地址重叠访问'), _tr('两个地址占用同一块存储（例如 MW10 和 MD10、M10.0 和 MB10），写一个会改掉另一个。')),
        'edge_bit_reuse': (_tr('边沿存储位重复使用'), _tr('两个边沿触点共用一个边沿存储位，或者边沿存储位在别处也被读写。')),
        'temp_read_before_write': (_tr('Temp 先读后写'), _tr('临时变量在赋值之前就被读取，读到的是不确定的值。')),
        'analog_no_limit': (_tr('模拟量输出没有限幅'), _tr('模拟量输出直接送计算结果，没有用 LIMIT / MIN / MAX 限制在量程内。')),
        'pid_manual': (_tr('PID 控制器停在手动'),
                       _tr('PID_Compact 背景里 Mode 的起始值是 4（手动）：程序里没有写 Mode，控制器不会自己切到自动，输出一直等于 ManualValue。')),
    }
    io_rules = ('stop_button_no', 'estop_no')
    return [{'id': k, 'title': t[k][0], 'severity': DEFAULTS[k], 'scope': 'io' if k in io_rules else 'program', 'desc': t[k][1]} for k in _ORDER]


def clean_config(v):
    """老师给的规则设置 → {规则号: {enabled, severity}}（只留和默认不同的项）；格式不对抛 ValueError。
    每项可以写 {enabled: bool, severity: error|warning|hint}、true/false，或者直接写级别（off = 关掉）。"""
    if v in (None, '', {}):
        return {}
    if not isinstance(v, dict):
        raise ValueError(_tr('规范检查设置应该是 {规则号: {enabled, severity}}'))
    out = {}
    for k, x in v.items():
        if k not in DEFAULTS:
            raise ValueError(_tr('没有这条规范检查规则：{k}', k=k))
        if isinstance(x, bool):
            x = {'enabled': x}
        elif isinstance(x, str):
            x = {'enabled': False} if x == 'off' else {'severity': x}
        if not isinstance(x, dict):
            raise ValueError(_tr('规则 {k} 的设置格式不对', k=k))
        d = {}
        if 'enabled' in x:
            d['enabled'] = bool(x['enabled'])
        if x.get('severity') is not None:
            if x['severity'] not in SEVERITIES:
                raise ValueError(_tr('规则 {k} 的级别只能是 error / warning / hint', k=k))
            d['severity'] = x['severity']
        d = {a: b for a, b in d.items() if not (a == 'enabled' and b) and not (a == 'severity' and b == DEFAULTS[k])}
        if d:
            out[k] = d
    return out


def effective(config=None):
    """默认 + 设置 → {规则号: {enabled, severity}}（每条都有）。"""
    try:
        cfg = clean_config(config)
    except ValueError:
        cfg = {}
    return {k: {'enabled': cfg.get(k, {}).get('enabled', True), 'severity': cfg.get(k, {}).get('severity', DEFAULTS[k])} for k in _ORDER}


# ---------------------------------------------------------------- 条件（布尔式的简化形式，判断互锁、互斥用）
# ('T',) 恒真；('F',) 恒假；('?',) 不知道；('v', 名) 变量为 1；('n', c) 取反；('&', [..]) 与；('|', [..]) 或；('eq', 名, 值) 变量等于常数
T, F, U = ('T',), ('F',), ('?',)


def AND(*cs):
    out = []
    for c in cs:
        if c == T:
            continue
        if c == F:
            return F
        out += c[1] if c[0] == '&' else [c]
    return T if not out else out[0] if len(out) == 1 else ('&', out)


def OR(*cs):
    out = []
    for c in cs:
        if c == T:
            return T
        if c == F:
            continue
        out += c[1] if c[0] == '|' else [c]
    return F if not out else out[0] if len(out) == 1 else ('|', out)


def NOT(c):
    if c == T:
        return F
    if c == F:
        return T
    if c[0] == 'n':
        return c[1]
    return ('n', c)


def implies_not(c, x):
    """条件 c 成立时变量 x 一定是 0（c 里串了 x 的常闭触点）。"""
    k = c[0]
    if k == 'F':
        return True
    if k == 'n':
        return c[1] == ('v', x)
    if k == '&':
        return any(implies_not(y, x) for y in c[1])
    if k == '|':
        return all(implies_not(y, x) for y in c[1])
    return False


def _lits(c):
    """c 成立时一定成立的文字：{('v', 名, True/False)}。"""
    k = c[0]
    if k == 'v':
        return {(c[1], True)}
    if k == 'n' and c[1][0] == 'v':
        return {(c[1][1], False)}
    if k == '&':
        out = set()
        for y in c[1]:
            out |= _lits(y)
        return out
    if k == '|':
        sets = [_lits(y) for y in c[1]]
        return set.intersection(*sets) if sets else set()
    return set()


def _eqsets(c):
    """c 成立时变量只能取的值：{名: {值}}。"""
    k = c[0]
    if k == 'F':
        return None                                      # 恒假：和谁都互斥
    if k == 'eq':
        return {c[1]: {c[2]}}
    if k == '&':
        out = {}
        for y in c[1]:
            d = _eqsets(y)
            if d is None:
                return None
            for n, s in d.items():
                out[n] = out[n] & s if n in out else set(s)
        return out
    if k == '|':
        ds = [_eqsets(y) for y in c[1]]
        ds = [d for d in ds if d is not None]
        if not ds:
            return None
        keys = set.intersection(*[set(d) for d in ds])
        return {n: set().union(*[d[n] for d in ds]) for n in keys}
    return {}


def exclusive(a, b):
    """两个条件不会同时成立（能看出来的情况：一个里有 x、另一个里有 NOT x；或者同一个变量要等于不同的常数）。"""
    if a == F or b == F:
        return True
    la, lb = _lits(a), _lits(b)
    if any((n, not v) in lb for n, v in la):
        return True
    ea, eb = _eqsets(a), _eqsets(b)
    if ea is None or eb is None:
        return True
    return any(n in eb and not (ea[n] & eb[n]) for n in ea)


def mentions(c, pred):
    k = c[0]
    if k == 'v':
        return pred(c[1])
    if k == 'eq':
        return pred(c[1])
    if k == 'n':
        return mentions(c[1], pred)
    if k in ('&', '|'):
        return any(mentions(y, pred) for y in c[1])
    return False


# ---------------------------------------------------------------- 名字
def key_of(n):
    """表达式节点 → 名字键（大写；地址规整；成员 a.b；数组 a[]）；不是变量时 None。"""
    if isinstance(n, (st.Name, st.LName, st.GName)):
        return str(n.name).upper()
    if isinstance(n, st.Addr):
        a = st.norm_addr(n.addr) if isinstance(n.addr, str) else None
        return a[0] if a else str(n.addr).upper()
    if isinstance(n, st.Member):
        b = key_of(n.base)
        return f'{b}.{str(n.field).upper()}' if b else None
    if isinstance(n, st.Index):
        b = key_of(n.base)
        return f'{b}[]' if b else None
    return None


def base_of(k):
    """'T1.Q' → 'T1'；'A[]' → 'A'。"""
    if not k:
        return k
    if k.startswith('%'):
        return k
    return re.split(r'[.\[]', k, 1)[0]


_PARSED = {}


def parse_text(text):
    """梯形图元件里的操作数（ST 表达式写法）→ 语法树；写错了 None。"""
    s = str(text).strip()
    if s in _PARSED:
        return _PARSED[s]
    try:
        r = st.parse_expr(s)
    except Exception:                                    # noqa: BLE001
        r = None
    if len(_PARSED) < 20000:
        _PARSED[s] = r
    return r


def cond_of(e):
    """ST 表达式 → 条件。"""
    if e is None:
        return U
    if isinstance(e, st.Num):
        if e.kind == 'BOOL':
            return T if e.value else F
        return U
    if isinstance(e, st.Unary) and e.op == 'NOT':
        return NOT(cond_of(e.e))
    if isinstance(e, st.Bin):
        if e.op == 'AND':
            return AND(cond_of(e.a), cond_of(e.b))
        if e.op == 'OR':
            return OR(cond_of(e.a), cond_of(e.b))
        if e.op in ('=', '<>'):
            a, b = e.a, e.b
            if isinstance(a, st.Num) and not isinstance(b, st.Num):
                a, b = b, a
            k = key_of(a)
            if k and isinstance(b, st.Num) and b.kind != 'BOOL':
                c = ('eq', k, b.value)
                return c if e.op == '=' else NOT(c)
        return U
    k = key_of(e)
    if k:
        return ('v', k)
    return U


def _text_cond(text):
    return cond_of(parse_text(text)) if text is not None else U


# ---------------------------------------------------------------- 写入（带接通条件）
class W:
    """一次写入：kind W 线圈/赋值（每个扫描重新算）、S 置位（保持）、RS 复位、O 功能块/运算输出。"""
    __slots__ = ('key', 'kind', 'cond', 'value', 'loc', 'ctx', 'el', 'how')

    def __init__(self, key, kind, cond, value, loc, ctx, el=None, how=''):
        self.key, self.kind, self.cond, self.value, self.loc, self.ctx, self.el, self.how = key, kind, cond, value, loc, ctx, el, how


def ld_writes(source):
    """梯形图 → [W]（loc = {rung, elems}）+ 用到的定时器输出。"""
    out = []
    rungs = source.get('rungs') if isinstance(source, dict) else None
    for ri, r in enumerate(rungs if isinstance(rungs, list) else []):
        if not isinstance(r, dict):
            continue

        def node(x, cond):
            if isinstance(x, list):
                for y in x:
                    cond = node(y, cond)
                return cond
            if not isinstance(x, dict):
                return U
            if 'par' in x:
                bs = x['par'] if isinstance(x['par'], list) else []
                return OR(*[node(b if isinstance(b, list) else [b], cond) for b in bs]) if bs else cond
            if 'ser' in x:
                return node(x['ser'] if isinstance(x['ser'], list) else [], cond)
            return elem(x, cond)

        def put(target, kind, cond, value, el, how=''):
            p = parse_text(target) if target is not None else None
            k = key_of(p) if p is not None else None
            if k:
                out.append(W(k, kind, cond, value, {'rung': ri, 'elems': [el.get('id')] if el.get('id') else []}, ('r', ri), el, how))

        def elem(el, cond):
            t = norm_t(el.get('t'))
            if t == 'NO':
                return AND(cond, _text_cond(el.get('var')))
            if t == 'NC':
                return AND(cond, NOT(_text_cond(el.get('var'))))
            if t in ('P', 'N'):
                return AND(cond, U)
            if t in ('COIL', 'NCOIL'):
                put(el.get('var'), 'W', cond if t == 'COIL' else NOT(cond), None, el, 'coil')
                return cond
            if t in ('SET', 'RESET'):
                put(el.get('var'), 'S' if t == 'SET' else 'RS', cond, None, el, 'coil')
                return cond
            if t == 'CMP':
                op = {'GT': '>', 'GE': '>=', 'EQ': '=', 'NE': '<>', 'LT': '<', 'LE': '<=', '==': '=', '!=': '<>'}.get(str(el.get('op') or '').upper(),
                                                                                                                 str(el.get('op') or ''))
                if op in ('=', '<>'):
                    a, b = parse_text(el.get('a')), parse_text(el.get('b'))
                    if a is not None and b is not None:
                        return AND(cond, cond_of(st.Bin(op, a, b)))
                return AND(cond, U)
            if t == 'FB':
                inst = parse_text(el.get('inst')) if el.get('inst') else None
                ik = key_of(inst) if inst is not None else None
                for k, v in (el.get('out') or {}).items() if isinstance(el.get('out'), dict) else ():
                    put(v, 'O', U, ('fb', str(el.get('fb') or '').upper(), k), el, 'fb')
                return ('v', ik + '.Q') if ik else U
            if t in ('MOVE', 'MATH', 'CONV', 'NORM_X', 'SCALE_X', 'FUNC'):
                if el.get('out') is not None and not isinstance(el.get('out'), dict):
                    put(el.get('out'), 'O', cond, (t, el), el, t.lower())
                elif isinstance(el.get('out'), dict):
                    for _k, v in el['out'].items():
                        put(v, 'O', cond, (t, el), el, t.lower())
                return cond
            if t == 'CALL':
                for k, v in (el.get('out') or {}).items() if isinstance(el.get('out'), dict) else ():
                    put(v, 'O', cond, ('call', el.get('block'), k), el, 'call')
                for k, v in (el.get('inout') or {}).items() if isinstance(el.get('inout'), dict) else ():
                    put(v, 'O', cond, ('call', el.get('block'), k), el, 'call')
                return U
            if t in ('SR', 'RS'):
                put(el.get('var'), 'S', U, None, el, 'flipflop')
                return _text_cond(el.get('var'))
            return cond

        node(r.get('elements', []), T)
    return out


def scl_writes(body):
    """SCL 语句 → [W]（loc = {line}；ctx = 所在语句表，同一个 IF 分支里的语句 ctx 相同）。"""
    out = []
    seq = [0]

    def new_ctx():
        seq[0] += 1
        return ('s', seq[0])

    def tgt(n):
        return key_of(n)

    def walk(stmts, cond, ctx):
        for s in stmts or []:
            line = getattr(s, 'line', 0) or 0
            if isinstance(s, st.Assign):
                k = tgt(s.target)
                if not k:
                    continue
                v = s.value
                if isinstance(v, st.Num) and v.kind == 'BOOL':
                    out.append(W(k, 'S' if v.value else 'RS', cond, v, {'line': line}, ctx, how='const'))
                else:
                    out.append(W(k, 'W', AND(cond, cond_of(v)), v, {'line': line}, ctx, how='assign'))
            elif isinstance(s, st.If):
                prev = []
                for arm in s.arms:
                    c = cond_of(arm[0])
                    walk(arm[1], AND(cond, *[NOT(p) for p in prev], c), new_ctx())
                    prev.append(c)
                if s.else_:
                    walk(s.else_, AND(cond, *[NOT(p) for p in prev]), new_ctx())
            elif isinstance(s, st.Case):
                sk = key_of(s.sel)
                prev = []
                for arm in s.arms:
                    labels, body = arm[0], arm[1]
                    cs = []
                    for lo, hi in labels:
                        if sk and isinstance(lo, st.Num) and isinstance(hi, st.Num) and 0 <= hi.value - lo.value <= 64:
                            cs += [('eq', sk, v) for v in range(lo.value, hi.value + 1)]
                        else:
                            cs.append(U)
                    c = OR(*cs) if cs else U
                    walk(body, AND(cond, c), new_ctx())
                    prev.append(c)
                if s.else_:
                    walk(s.else_, AND(cond, *[NOT(p) for p in prev]), new_ctx())
            elif isinstance(s, st.Region):
                walk(s.body, cond, ctx)
            elif isinstance(s, (st.For, st.While, st.Repeat)):
                if isinstance(s, st.For):
                    k = tgt(s.var)
                    if k:
                        out.append(W(k, 'O', cond, None, {'line': line}, ctx, how='for'))
                walk(s.body, AND(cond, U), new_ctx())
            elif isinstance(s, st.FbCall):
                for o in s.outputs or []:
                    k = tgt(o[1])
                    if k:
                        out.append(W(k, 'O', cond, ('fbout', s.inst, o[0]), {'line': line}, ctx, how='fb'))
    walk(body, T, ('s', 0))
    return out


def scl_body(blk):
    """编译后的块 → SCL 语句表（重新解析源程序，和编译器同一套规则）。"""
    src = (blk.src or {}).get('source') or ''
    if not isinstance(src, str):
        return []
    try:
        if st.is_unit_source(src):
            us = [u for u in st.parse_units(src) if u.kind in ('OB', 'FB', 'FC')]
            return us[0].body if us else []
        return st.parse(src).body
    except st.StError:
        return []


def _walk_exprs(stmts):
    """SCL 语句表里所有表达式节点（含嵌套）。"""
    def ex(e):
        if e is None or not isinstance(e, st.Node):
            if isinstance(e, (list, tuple)):
                for x in e:
                    yield from ex(x)
            return
        yield e
        for f in getattr(e, 'fields', ()):
            v = getattr(e, f, None)
            if isinstance(v, (st.Node, list, tuple)):
                yield from ex(v)
    yield from ex(list(stmts or []))


def _ld_order(source):
    """梯形图元件 id → (梯级, 序号)：temp 先读后写按这个顺序。"""
    out = {}
    rungs = source.get('rungs') if isinstance(source, dict) else None
    for ri, r in enumerate(rungs if isinstance(rungs, list) else []):
        if isinstance(r, dict):
            for i, el in enumerate(iter_elements(r.get('elements', []))):
                if el.get('id'):
                    out[el['id']] = (ri, i)
    return out


# ---------------------------------------------------------------- 检查
_STOP_RX = re.compile(r'(?i)(^|[^A-Z])(STOP|STP)([^A-Z]|$)|停止|停车')
_ESTOP_RX = re.compile(r'(?i)E_?STOP|EMERG|NOT_?AUS|急停|紧急')
_PAIRS = [('FWD', 'REV'), ('FORWARD', 'REVERSE'), ('CW', 'CCW'), ('LEFT', 'RIGHT'), ('ZZ', 'FZ')]
_PAIR_SIG = [('fwd', 'rev'), ('forward', 'reverse'), ('cw', 'ccw'), ('left', 'right')]
_STAR_RX = re.compile(r'(?i)(^|_)(STAR|Y)(_|$|\d)|星')
_DELTA_RX = re.compile(r'(?i)(^|_)(DELTA|D|DEL)(_|$|\d)|三角|角形')
_CONV_RX = re.compile(r'(?i)_TO_|^(TRUNC|ROUND|CEIL|FLOOR|CONVERT)$')
_ANALOG_RX = re.compile(r'(?i)(^|_)(AQ|AO|ANALOG|SPEED|FREQ|VFD)(_|$|\d)|模拟|转速|频率|开度')


def output_pairs(outs):
    """正反转（左右）一对输出：outs = {大写名: (显示名, I/O 行或 None)} → [(大写名 a, 大写名 b)]。
    部件信号按信号名配对（fwd / rev、left / right…）；名字配对（M1_FWD / M1_REV、正转 / 反转注释）只用在至少一个不是部件信号的输出上（指示灯不算）。"""
    seen, out = set(), []

    def add(a, b):
        k = tuple(sorted((a, b)))
        if a != b and k not in seen and a in outs and b in outs:
            seen.add(k)
            out.append((a, b))
    rows = [(k, e) for k, (_n, e) in outs.items() if e is not None]
    for ka, ea in rows:
        for kb, eb in rows:
            if ea.get('comp') and ea.get('comp') == eb.get('comp'):
                sa, sb = str(ea.get('signal') or '').lower(), str(eb.get('signal') or '').lower()
                for x, y in _PAIR_SIG:
                    if (sa == x and sb == y) or (sa.endswith('_' + x) and sb == sa[:-len(x)] + y):
                        add(ka, kb)
    for ka in outs:
        for x, y in _PAIRS:
            for m in re.finditer(r'(?<![A-Z])' + x + r'(?![A-Z])', ka):
                kb = ka[:m.start()] + y + ka[m.end():]
                if kb in outs and not ((outs[ka][1] or {}).get('comp') and (outs[kb][1] or {}).get('comp')):
                    add(ka, kb)
    for ka, (_n, ea) in outs.items():
        ca = str((ea or {}).get('comment') or '')
        if '正转' in ca:
            for kb, (_n2, eb) in outs.items():
                if str((eb or {}).get('comment') or '') == ca.replace('正转', '反转'):
                    add(ka, kb)
    return out


class _Lint:
    def __init__(self, c, io, comps, cfg):
        self.c, self.io, self.comps, self.cfg = c, io or [], comps or {}, cfg
        self.findings = []
        self.io_by = {str(e.get('name') or '').upper(): e for e in self.io if isinstance(e, dict) and e.get('name')}
        self.G = {}
        for s in getattr(c, 'syms', None) or []:
            self.G.setdefault(s.name.upper(), s)
        self.keymap = getattr(c, 'keymap', None) or {}
        self.blocks = list((getattr(c, 'blocks', None) or {}).values())
        self.L = {b.name.upper(): {s.name.upper(): s for s in (b.syms or [])} for b in self.blocks}
        self.legacy = getattr(c, 'legacy', True)

    # -- 结果
    def add(self, rule, block, loc, var, msg, fix, **kw):
        r = self.cfg.get(rule) or {}
        if not r.get('enabled', True):
            return
        d = {'rule': rule, 'severity': r.get('severity') or DEFAULTS[rule], 'block': block or ''}
        if loc:
            if loc.get('rung') is not None:
                d['rung'] = loc['rung']
            elif loc.get('line') is not None:
                d['line'] = loc['line']
            d['elems'] = [e for e in (loc.get('elems') or ([loc['elem']] if loc.get('elem') else [])) if e]
        else:
            d['elems'] = []
        if var:
            d['var'] = var
        d['msg'] = msg
        d['fix_hint'] = fix
        d.update(kw)
        self.findings.append(d)

    def on(self, rule):
        return (self.cfg.get(rule) or {}).get('enabled', True)

    # -- 符号
    def sym(self, blk, name):
        """xref / 源程序里的名字 → (作用域键, 符号)；作用域键 ('L', 块, 名) / ('G', 名) / ('A', 地址)。"""
        up = str(name).upper()
        if up.startswith('%'):
            a = st.norm_addr(up)
            a = a[0] if a else up
            s = self.keymap.get(a)
            return (('G', s.name.upper()) if s is not None and not s.implicit else ('A', a)), s
        loc = self.L.get(blk.name.upper(), {}) if blk is not None else {}
        if up in loc:
            return ('L', blk.name.upper(), up), loc[up]
        s = self.G.get(up)
        return ('G', up), s

    def addr_of(self, s, key):
        if key[0] == 'A':
            return key[1]
        return s.addr if s is not None else None

    def is_input(self, s, key):
        e = self.io_by.get(s.name.upper()) if s is not None and s.io is not None else None
        if e is not None:
            return e.get('dir') == 'in'
        a = self.addr_of(s, key)
        return bool(a) and a[1:2] == 'I'

    def is_output(self, s, key):
        e = self.io_by.get(s.name.upper()) if s is not None and s.io is not None else None
        if e is not None:
            return e.get('dir') == 'out'
        a = self.addr_of(s, key)
        return bool(a) and a[1:2] == 'Q'

    def is_io(self, s, key):
        if s is not None and s.io is not None:
            return True
        a = self.addr_of(s, key)
        return bool(a) and a[1:2] in ('I', 'Q')

    def disp(self, key):
        if key[0] == 'A':
            return adisp(key[1])
        if key[0] == 'L':
            s = self.L.get(key[1], {}).get(key[2])
            return s.name if s is not None else key[2]
        s = self.G.get(key[1])
        return s.name if s is not None else key[1]

    def where(self, blk, ref):
        if ref.get('rung') is not None:
            return {'rung': ref['rung'], 'elems': [ref['elem']] if ref.get('elem') else []}
        return {'line': ref.get('line') or 0}

    def place(self, blk, loc):
        """位置的文字：块 + 梯级 / 行。"""
        pre = '' if self.legacy else str(blk) + ' '
        if loc.get('rung') is not None:
            return pre + _tr('梯级 {n}', n=loc['rung'] + 1)
        return pre + _tr('第 {n} 行', n=loc.get('line') or 0)

    # -- 全部引用
    def all_refs(self):
        """作用域键 → [(块, 引用)]。"""
        if hasattr(self, '_refs'):
            return self._refs
        out = {}
        for b in self.blocks:
            for nm, refs in (b.xref or {}).items():
                key, _s = self.sym(b, nm)
                for r in refs:
                    out.setdefault(key, []).append((b, r))
        self._refs = out
        return out

    def writes(self, blk):
        if not hasattr(self, '_w'):
            self._w = {}
        k = blk.name.upper()
        if k not in self._w:
            if blk.lang == 'ST':
                self._w[k] = scl_writes(scl_body(blk))
            else:
                self._w[k] = ld_writes((blk.src or {}).get('source'))
        return self._w[k]

    # ------------------------------------------------------------ 1 双线圈
    def double_coil(self):
        by = {}
        for b in self.blocks:
            if b.lang == 'ST':
                continue
            for w in self.writes(b):
                if w.how != 'coil' or w.kind != 'W':
                    continue
                key, _s = self.sym(b, base_of(w.key))
                by.setdefault((key, w.key), []).append((b, w))
        for key, ws in by.items():
            spots = []
            for b, w in ws:
                p = (b.name, w.loc['rung'])
                if p not in spots:
                    spots.append(p)
            if len(spots) < 2:
                continue
            b, w = ws[-1]
            var = str(w.el.get('var') or '').strip()
            if re.fullmatch(r'"[^"]*"', var):                # "Lamp" → Lamp；"DB".x 这种成员原样显示
                var = var[1:-1]
            places = _tr('、').join(self.place(bn, {'rung': r}) for bn, r in spots)
            self.add('double_coil', b.name, w.loc, var,
                     _tr('双线圈：{var} 在 {places} 都用线圈输出，只有最后一个梯级的结果有效', var=var, places=places),
                     _tr('把各个梯级的条件并联到同一个线圈上；要分开控制就用中间变量，或者改用置位 / 复位线圈'),
                     others=[{'block': bn, 'rung': r} for bn, r in spots[:-1]])

    # ------------------------------------------------------------ 2、3 按钮接线（只看 I/O 表）
    def wiring(self):
        for e in self.io:
            if not isinstance(e, dict) or e.get('dir') != 'in' or (e.get('type') or 'BOOL').upper() != 'BOOL':
                continue
            c = self.comps.get(e.get('comp')) or self.comps.get(e.get('point')) or {}
            ctype = c.get('type')
            label = str(((c.get('params') or {}).get('label')) or '')
            text = ' '.join(str(x or '') for x in (e.get('name'), e.get('comment'), label))
            contact = str(e.get('contact') or '').upper()
            if contact not in ('NO', 'NC'):
                continue
            is_estop = ctype == 'estop' or (ctype in (None, 'button', 'switch') and bool(_ESTOP_RX.search(text)))
            if is_estop:
                if contact == 'NO':
                    self.add('estop_no', '', None, e['name'], _tr('急停 {name} 接成了常开触点：断线时拍急停没有反应', name=e['name']),
                             _tr('急停按钮外部接常闭触点（拍下断开），程序里用常开触点；急停还要串在硬件安全回路里'), io=e['name'])
                continue
            if ctype in (None, 'button') and _STOP_RX.search(text) and contact == 'NO':
                self.add('stop_button_no', '', None, e['name'], _tr('停止按钮 {name} 接成了常开触点：断线时按停止也停不下来', name=e['name']),
                         _tr('停止按钮外部接常闭触点（按下断开，断线也等于停止），程序里用常开触点'), io=e['name'])

    # ------------------------------------------------------------ 4、5 互锁
    def outputs(self):
        """物理输出（I/O 表的输出、Q 区地址的变量）：{大写名: (显示名, I/O 行或 None)}。"""
        out = {}
        for e in self.io:
            if isinstance(e, dict) and e.get('dir') == 'out' and e.get('name') and (e.get('type') or 'BOOL').upper() == 'BOOL':
                out[str(e['name']).upper()] = (e['name'], e)
        for s in self.G.values():
            if s.io is None and s.addr and s.addr[1:2] == 'Q' and s.type == 'BOOL':
                out.setdefault(s.name.upper(), (s.name, None))
        return out

    def turn_on(self, key):
        """输出的接通写入（线圈、赋值、置位）：[(块, W)]；FB / 运算输出 → 返回 None（看不出条件）。"""
        out = []
        for b in self.blocks:
            loc = self.L.get(b.name.upper(), {})
            for w in self.writes(b):
                if w.key != key or base_of(w.key) in loc:
                    continue
                if w.kind == 'O':
                    return None
                if w.kind in ('W', 'S'):
                    out.append((b, w))
        return out

    def turns_off_in(self, key, blk, ctx):
        return any(w.key == key and w.kind == 'RS' and w.ctx == ctx for w in self.writes(blk))

    def _interlocked(self, a, b, wa, wb, strict=False):
        """a 的每次接通都能保证 b 不同时为 1。strict（星三角）：一定要串对方的常闭触点（或同一分支里先复位对方），互斥的步不算。"""
        for blk, w in wa:
            if implies_not(w.cond, b):
                continue
            if self.turns_off_in(b, blk, w.ctx):              # 同一个分支里先把对方复位（换向）
                continue
            if not strict and w.kind == 'W' and all(v.kind == 'W' and exclusive(w.cond, v.cond) for _b2, v in wb):
                continue
            return blk, w
        return None

    def pairs(self):
        outs = self.outputs()
        return output_pairs(outs), outs

    def interlock(self):
        prs, outs = self.pairs()
        for a, b in prs:
            wa, wb = self.turn_on(a), self.turn_on(b)
            if not wa or not wb:                              # 有一个从来不接通，或者由 FB 输出驱动（看不出条件）
                continue
            bad = self._interlocked(a, b, wa, wb) or self._interlocked(b, a, wb, wa)
            if bad:
                blk, w = bad
                na, nb = outs[a][0], outs[b][0]
                self.add('fwd_rev_interlock', blk.name, w.loc, na if w.key == a else nb,
                         _tr('{a} 和 {b} 没有互锁：两个输出可能同时为 1（正反转同时得电会短路）', a=na, b=nb),
                         _tr('在 {a} 的接通条件里串 {b} 的常闭触点（SCL 写 AND NOT {b}），在 {b} 的接通条件里串 {a} 的常闭触点', a=na, b=nb))

    def star_delta(self):
        outs = self.outputs()
        def text(k):
            n, e = outs[k]
            return n + ' ' + str((e or {}).get('comment') or '')
        stars = [k for k in outs if _STAR_RX.search(text(k)) and not _DELTA_RX.search(text(k))]
        deltas = [k for k in outs if _DELTA_RX.search(text(k)) and not _STAR_RX.search(text(k))]
        if len(stars) != 1 or len(deltas) != 1:
            return
        y, d = stars[0], deltas[0]
        wy, wd = self.turn_on(y), self.turn_on(d)
        if not wy or not wd:
            return
        ny, nd = outs[y][0], outs[d][0]
        bad = self._interlocked(y, d, wy, wd, True) or self._interlocked(d, y, wd, wy, True)
        if bad:
            blk, w = bad
            self.add('star_delta', blk.name, w.loc, nd, _tr('星形 {y} 和三角形 {d} 没有互锁：两个接触器同时吸合会相间短路', y=ny, d=nd),
                     _tr('{y} 的条件里串 {d} 的常闭触点，{d} 的条件里串 {y} 的常闭触点', y=ny, d=nd))
            return
        timers = self.timer_keys()

        def timed(c):
            return mentions(c, lambda k: base_of(k) in timers)
        if not any(timed(w.cond) for _b, w in wd) and not timers:
            blk, w = wd[0]
            self.add('star_delta', blk.name, w.loc, nd, _tr('三角形 {d} 接通前没有延时：星形还没断开就切换会短路', d=nd),
                     _tr('星形运行用定时器计时，时间到先断开 {y}，再接通 {d}', y=ny, d=nd))

    def timer_keys(self):
        out = set()
        for key, refs in self.all_refs().items():
            s = self._sym_of(key)
            if s is not None and s.type in TIMERS and any(r.get('k') == 'C' for _b, r in refs):
                out.add(key[-1])
        return out

    def _sym_of(self, key):
        if key[0] == 'L':
            return self.L.get(key[1], {}).get(key[2])
        if key[0] == 'G':
            return self.G.get(key[1])
        return self.keymap.get(key[1])

    # ------------------------------------------------------------ 6 背景数据重复使用
    def instance_reuse(self):
        from .compiler import is_ufb
        for key, refs in self.all_refs().items():
            s = self._sym_of(key)
            if s is None or not (isinstance(s.type, str) and s.type in self.c.reg.defs or is_ufb(s.type)):
                continue
            spots = []
            for b, r in refs:
                if r.get('k') != 'C':
                    continue
                p = (b.name, r.get('rung'), None if r.get('rung') is not None else r.get('line'))
                if p not in [x[0] for x in spots]:
                    spots.append((p, b, r))
            if len(spots) < 2:
                continue
            _p, b, r = spots[1]
            var = s.name
            places = _tr('、').join(self.place(x[1].name, self.where(x[1], x[2])) for x in spots)
            tn = s.type if isinstance(s.type, str) else s.type[1]
            self.add('instance_reuse', b.name, self.where(b, r), var,
                     _tr('背景数据 {var}（{t}）在 {places} 调用了 {n} 次：每次调用都会改它的状态，结果互相干扰', var=var, t=tn, places=places, n=len(spots)),
                     _tr('每个调用用自己的背景数据：再声明一个 {t} 实例（或者用多重背景）', t=tn))

    # ------------------------------------------------------------ 7、9 只写不读、未使用
    def _decl_vars(self):
        """用户声明的变量（不含 I/O、参数、数据块、自动声明）：[(作用域键, 符号, 块名)]。"""
        out = []
        for s in self.G.values():
            if s.io is not None or s.implicit or s.section in ('IO', 'DB') or s.store == 'DBI':
                continue
            if s.section not in ('VAR', 'TAG', 'VAR_TEMP', 'VAR_STAT'):
                continue
            main = getattr(self.c, 'main', None)
            out.append((('G', s.name.upper()), s, main.name if s.section != 'TAG' and main is not None else ''))
        for b in self.blocks:
            for up, s in self.L.get(b.name.upper(), {}).items():
                if s.section not in ('VAR', 'VAR_TEMP', 'VAR_STAT') or s.implicit:
                    continue
                out.append((('L', b.name.upper(), up), s, b.name))
        return out

    def edge_mems(self):
        """梯形图边沿触点的存储位：{作用域键: [(块, 梯级, 元件)]}。"""
        if hasattr(self, '_edges'):
            return self._edges
        edges = {}
        for b in self.blocks:
            if b.lang == 'ST':
                continue
            src = (b.src or {}).get('source')
            rungs = src.get('rungs') if isinstance(src, dict) else None
            for ri, r in enumerate(rungs if isinstance(rungs, list) else []):
                if not isinstance(r, dict):
                    continue
                for el in iter_elements(r.get('elements', [])):
                    if norm_t(el.get('t')) in ('P', 'N') and el.get('mem'):
                        p = parse_text(el['mem'])
                        k = key_of(p) if p is not None else None
                        if k:
                            key, _s = self.sym(b, k)
                            edges.setdefault(key, []).append((b, ri, el))
        self._edges = edges
        return edges

    def usage(self):
        refs = self.all_refs()
        edges = self.edge_mems()
        for key, s, bname in self._decl_vars():
            rs = list(refs.get(key, []))
            if s.addr:
                rs += refs.get(('A', s.addr), [])
            if not rs:
                if s.constant:
                    continue
                self.add('unused_var', bname, {'line': s.line} if s.line else None, s.name, _tr('变量 {var} 声明了但没有用到', var=s.name),
                         _tr('删掉没用的变量，或者检查是不是该用它的地方写错了名字'), decl=True)
                continue
            if any(r.get('k') in ('R', 'C') for _b, r in rs) or key in edges:     # 边沿存储位只给边沿触点自己用
                continue
            if self.is_output(s, key) or (isinstance(s.type, tuple) and s.type[:1] == ('FB',)) or s.type in getattr(self.c.reg, 'defs', {}):
                continue
            b, r = next(((b, r) for b, r in rs if r.get('k') in ('W', 'S', 'RS')), rs[0])
            self.add('write_only', b.name, self.where(b, r), s.name, _tr('{var} 只写不读：写进去的值没有被用到', var=s.name),
                     _tr('检查是不是漏了用它的地方；不需要就删掉'))

    # ------------------------------------------------------------ 8 写了输入
    def input_write(self):
        for key, refs in self.all_refs().items():
            s = self._sym_of(key)
            if not self.is_input(s, key):
                continue
            for b, r in refs:
                if r.get('k') in ('W', 'S', 'RS'):
                    var = self.disp(key)
                    self.add('input_write', b.name, self.where(b, r), var, _tr('程序给输入 {var} 赋值：输入映像每个扫描周期都会被现场值覆盖', var=var),
                             _tr('输入只读；需要可写的值请用中间变量（M 区或变量）'))
                    break

    # ------------------------------------------------------------ 10 FB 里直接用全局 I/O
    def fb_global_io(self):
        for b in self.blocks:
            if b.kind not in ('FB', 'FC'):
                continue
            for nm, refs in (b.xref or {}).items():
                key, s = self.sym(b, nm)
                if key[0] == 'L' or not self.is_io(s, key) or not refs:
                    continue
                var = self.disp(key)
                self.add('fb_global_io', b.name, self.where(b, refs[0]), var,
                         _tr('{block} 里直接用了全局 I/O {var}：这个块换个地方调用就不能重用', block=b.name, var=var),
                         _tr('把 {var} 做成块的输入 / 输出参数，调用的地方再接到 I/O', var=var))

    # ------------------------------------------------------------ 11 地址重叠
    def addr_overlap(self):
        refs = self.all_refs()
        addrs = {}
        for key, rs in refs.items():
            s = self._sym_of(key)
            a = self.addr_of(s, key)
            if a and rs:
                addrs.setdefault(a, rs[0])
        hits = overlaps(list(addrs))
        disp = adisp
        for a, b in hits:
            (blk, r) = addrs[b]
            self.add('addr_overlap', blk.name, self.where(blk, r), disp(b), _tr('地址 {a} 和 {b} 重叠：写一个会改掉另一个', a=disp(a), b=disp(b)),
                     _tr('换成不重叠的地址（例如 MW10 占 MB10、MB11，MD10 占 MB10～MB13）'), other=disp(a))

    # ------------------------------------------------------------ 12 边沿存储位
    def edge_bits(self):
        edges = self.edge_mems()
        refs = self.all_refs()
        n_inst = self._fb_instances()
        for key, els in edges.items():
            var = self.disp(key)
            b, ri, el = els[-1]
            loc = {'rung': ri, 'elems': [el.get('id')] if el.get('id') else []}
            if len(els) > 1:
                self.add('edge_bit_reuse', b.name, loc, var, _tr('边沿存储位 {mem} 被 {n} 个边沿触点共用：前一个触点更新了它，后一个就检测不到边沿', mem=var, n=len(els)),
                         _tr('每个边沿触点用自己的存储位'), others=[{'block': x[0].name, 'rung': x[1], 'elems': [x[2].get('id')]} for x in els[:-1]])
                continue
            mine = {x[2].get('id') for x in els}
            other = [(bb, r) for bb, r in refs.get(key, []) if not (r.get('elem') in mine and bb is b)]
            if other:
                bb, r = other[0]
                self.add('edge_bit_reuse', bb.name, self.where(bb, r), var, _tr('边沿存储位 {mem} 在别的地方也被读写：它只能给一个边沿触点用', mem=var),
                         _tr('换一个没用过的存储位给边沿触点'))
                continue
            if b.kind == 'FB' and key[0] != 'L' and n_inst.get(b.name.upper(), 0) > 1:
                self.add('edge_bit_reuse', b.name, loc, var,
                         _tr('功能块 {block} 有 {n} 个实例，共用全局边沿存储位 {mem}：一个实例更新了它，别的实例就检测不到边沿', block=b.name, n=n_inst[b.name.upper()], mem=var),
                         _tr('边沿存储位用功能块的静态变量（每个实例一份）'))

    def _fb_instances(self):
        from .compiler import is_ufb
        out = {}
        for key, refs in self.all_refs().items():
            s = self._sym_of(key)
            if s is not None and is_ufb(s.type) and any(r.get('k') == 'C' for _b, r in refs):
                out[s.type[1].upper()] = out.get(s.type[1].upper(), 0) + 1
        return out

    # ------------------------------------------------------------ 13 Temp 先读后写
    def temp_rbw(self):
        for b in self.blocks:
            loc = self.L.get(b.name.upper(), {})
            temps = {up for up, s in loc.items() if s.store == 'T' and s.section in ('VAR_TEMP', 'VAR') and up not in ('ENO', 'RET_VAL')}
            if not temps:
                continue
            order = _ld_order((b.src or {}).get('source')) if b.lang != 'ST' else {}
            src = (b.src or {}).get('source') if b.lang == 'ST' else None
            lines = src.split('\n') if isinstance(src, str) else []
            for nm, refs in (b.xref or {}).items():
                if nm.upper() not in temps or not refs:
                    continue
                if lines:                    # FOR #i := …：循环头给 i 赋值，它的终值比较不算"先读"
                    fx = re.compile(r'\s*FOR\s+#?' + re.escape(nm) + r'\s*:=', re.I)
                    refs = [r for r in refs if not (r.get('k') == 'R' and 0 < (r.get('line') or 0) <= len(lines) and fx.match(lines[r['line'] - 1]))]
                    if not refs:
                        continue

                def k(r):
                    if r.get('rung') is not None:
                        ri, i = order.get(r.get('elem'), (r['rung'], 0))
                        return (ri, i, 0 if r.get('k') in ('R', 'C') else 1)
                    return (r.get('line') or 0, 0, 0 if r.get('k') in ('R', 'C') else 1)
                first = min(refs, key=k)
                if first.get('k') in ('R', 'C'):
                    s = loc[nm.upper()]
                    self.add('temp_read_before_write', b.name, self.where(b, first), s.name,
                             _tr('临时变量 {var} 在赋值之前就被读取：临时变量每次调用的初值不确定', var=s.name),
                             _tr('先给 {var} 赋值再用；要保留上一个周期的值，改用静态变量（FB 的 VAR）或全局变量', var=s.name))

    # ------------------------------------------------------------ 14 模拟量限幅
    def analog_outputs(self):
        out = {}
        aq = []
        dev = getattr(self.c, 'device', None)
        if dev:
            try:
                from .hw import layout
                aq = [tuple(r['bytes']) for r in layout(dev)['rows'] if r.get('kind') == 'AQ']
            except Exception:                              # noqa: BLE001
                aq = []

        def in_aq(a):
            na = st.norm_addr(a) if a else None
            return bool(na) and na[1] == 'Q' and any(lo <= na[3] <= hi for lo, hi in aq)
        for e in self.io:
            if not isinstance(e, dict) or e.get('dir') != 'out' or not e.get('name'):
                continue
            t = (e.get('type') or 'BOOL').upper()
            if t == 'BOOL':
                continue
            text = ' '.join(str(e.get(k) or '') for k in ('name', 'comment', 'signal'))
            if in_aq(str(e.get('addr') or '')) or t in ('REAL', 'LREAL') or _ANALOG_RX.search(text):
                out[str(e['name']).upper()] = e['name']
        for s in self.G.values():
            if s.io is None and s.addr and in_aq(s.addr):
                out.setdefault(s.name.upper(), s.name)
        for key in self.all_refs():
            if key[0] == 'A' and in_aq(key[1]):
                out.setdefault(key[1], adisp(key[1]))
        return out

    def analog(self):
        outs = self.analog_outputs()
        if not outs:
            return
        allw = {}
        for b in self.blocks:
            for w in self.writes(b):
                allw.setdefault(w.key, []).append((b, w))
        clamped = set()
        for b in self.blocks:
            if b.lang != 'ST':
                continue
            for s in _walk_exprs(scl_body(b)):
                if isinstance(s, st.If):
                    for arm in s.arms:
                        for e in _walk_exprs([arm[0]]):
                            if isinstance(e, st.Bin) and e.op in ('>', '>=', '<', '<='):
                                for side in (e.a, e.b):
                                    k = key_of(side)
                                    if k and any(isinstance(x, st.Assign) and key_of(x.target) == k for x in arm[1]):
                                        clamped.add(k)

        def lim_expr(e, seen):
            """常数、LIMIT / MIN / MAX 的结果、限过幅的变量（以及它们的类型转换）算限幅；算式（例如 Level * 2）不算。"""
            if e is None:
                return False
            if isinstance(e, st.Num):
                return True
            if any(isinstance(x, st.Call) and str(x.name).upper() in ('LIMIT', 'MIN', 'MAX') for x in _walk_exprs([e])):
                return True
            if isinstance(e, st.Call) and _CONV_RX.search(str(e.name)) and len(e.args or []) + len(e.named or []) == 1:
                return lim_expr((list(e.args or []) + [x[1] for x in e.named or []])[0], seen)
            k = key_of(e)
            return bool(k) and lim_var(k, seen)

        def lim_w(w, seen):
            if w.how == 'func':
                el = w.value[1] if isinstance(w.value, tuple) else {}
                if str(el.get('fn') or '').upper() in ('LIMIT', 'MIN', 'MAX'):
                    return True
                return False
            if w.how in ('fb', 'call'):
                return True                                # 功能块输出（例如 PID_Compact）自带限幅，看不出来的不报
            if w.how == 'move':
                el = w.value[1]
                return lim_expr(parse_text(el.get('in')), seen)
            if w.how == 'conv':
                el = w.value[1]
                return lim_expr(parse_text(el.get('in')), seen)
            if w.how in ('math', 'norm_x', 'scale_x'):
                return False
            if w.how in ('assign',):
                return lim_expr(w.value, seen)
            return True

        def lim_var(k, seen):
            if k in clamped:
                return True
            if k in seen:
                return True
            seen = seen | {k}
            ws = allw.get(k, [])
            if not ws:                                     # 输入、常量：量程由硬件决定
                return True
            return all(lim_w(w, seen) for _b, w in ws)

        for k, name in outs.items():
            if k in clamped:
                continue
            for b, w in allw.get(k, []):
                if not lim_w(w, {k}):
                    self.add('analog_no_limit', b.name, w.loc, name, _tr('模拟量输出 {var} 没有限幅：超出量程的值会直接送到执行器', var=name),
                             _tr('先用 LIMIT(MN := 下限, IN := 值, MX := 上限) 限制在量程内（例如 0～27648）再输出'))
                    break

    # ------------------------------------------------------------ 15 PID 停在手动（7.1）
    def pid_manual(self):
        """PID_Compact 背景里 Mode 的起始值是 4（手动，输出等于 ManualValue）：调用了它，程序里却没有给 Mode 赋值、
        调用时也没接 Mode，控制器就一直停在手动。只接 ModeActivate 不算：它切换到的还是 Mode 的值。"""
        pids = {}
        for key, refs in self.all_refs().items():
            s = self._sym_of(key)
            if s is None or s.type != 'PID_COMPACT':
                continue
            calls = [(b, r) for b, r in refs if r.get('k') == 'C']
            if calls and not any(r.get('f') == 'MODE' and r.get('k') in ('W', 'S', 'RS') for _b, r in refs):
                pids[key] = (s, calls)
        if not pids:
            return
        for b in self.blocks:                              # 调用时接了 Mode（SCL 的参数、梯形图盒子的输入）
            if b.lang == 'ST':
                for x in _walk_exprs(scl_body(b)):
                    if isinstance(x, st.FbCall) and any(str(a[0]).upper() == 'MODE' for a in x.inputs or []):
                        k = key_of(x.inst)
                        if k:
                            pids.pop(self.sym(b, k)[0], None)
                continue
            src = (b.src or {}).get('source')
            rungs = src.get('rungs') if isinstance(src, dict) else None
            for r in rungs if isinstance(rungs, list) else []:
                if not isinstance(r, dict):
                    continue
                for el in iter_elements(r.get('elements', [])):
                    if norm_t(el.get('t')) == 'FB' and isinstance(el.get('in'), dict) and any(str(n).upper() == 'MODE' for n in el['in']):
                        p = parse_text(el['inst']) if el.get('inst') else None
                        k = key_of(p) if p is not None else None
                        if k:
                            pids.pop(self.sym(b, k)[0], None)
        for key, (s, calls) in pids.items():
            b, r = calls[0]
            var = self.disp(key)
            code = ('#' + s.name if key[0] == 'L' else s.name if self.legacy else '"' + s.name + '"') + '.Mode := 3;'
            fix = (_tr('程序里写 {code}（3 = 自动），或者调用时接上 Mode', code=code) if self.legacy else
                   _tr('在启动组织块 OB100 里写 {code}（3 = 自动），或者调用时接上 Mode', code=code))
            self.add('pid_manual', b.name, self.where(b, r), var,
                     _tr('PID 控制器 {var} 一直停在手动：背景里 Mode 的起始值是 4（手动），程序里没有写 Mode，输出一直等于 ManualValue（默认 0）',
                         var=var), fix)

    def run(self, program_ok):
        self.wiring()
        if not program_ok:
            return
        for f in (self.double_coil, self.interlock, self.star_delta, self.instance_reuse, self.usage, self.input_write, self.fb_global_io,
                  self.addr_overlap, self.edge_bits, self.temp_rbw, self.analog, self.pid_manual):
            f()


_W = {'X': 0, 'B': 1, 'W': 2, 'D': 4, 'L': 8}


def adisp(a):
    """规整地址的西门子写法：%IX20.0 → %I20.0（字节、字、双字不变）。"""
    return re.sub(r'^%([IQM])X(\d+\.\d+)$', r'%\1\2', str(a))


def overlaps(addrs):
    """规整后的地址里存储重叠的对（同一字节的两个位不算）：[(a, b)]。"""
    rs = []
    for a in sorted(set(addrs)):
        na = st.norm_addr(a)
        if na:
            rs.append(na[:5])
    hits = []
    for i in range(len(rs)):
        for j in range(i + 1, len(rs)):
            a, b = rs[i], rs[j]
            if a[1] != b[1] or a[0] == b[0] or (a[2] == 'X' and b[2] == 'X'):
                continue
            a0, a1 = a[3], a[3] + max(1, _W[a[2]])
            b0, b1 = b[3], b[3] + max(1, _W[b[2]])
            if a0 < b1 and b0 < a1:
                hits.append((a[0], b[0]))
    return hits


def lint(target, io=None, comps=None, rules=None, compiled=None):
    """规范检查 → {ok, errors, findings, counts, rules}。ok = 程序编译通过（编译不过时只做 I/O 表检查）。"""
    from .program import compile_program
    cfg = effective(rules)
    c = compiled if compiled is not None else compile_program(target, io or [])
    L = _Lint(c, io, comps if isinstance(comps, dict) else {x.get('id'): x for x in comps or [] if isinstance(x, dict)}, cfg)
    L.run(bool(c.ok))
    order = {k: i for i, k in enumerate(_ORDER)}
    sev = {k: i for i, k in enumerate(SEVERITIES)}
    fs = sorted(L.findings, key=lambda d: (sev[d['severity']], d['block'], d.get('rung', -1), d.get('line', 0), order[d['rule']]))
    counts = {k: sum(1 for d in fs if d['severity'] == k) for k in SEVERITIES}
    return {'ok': bool(c.ok), 'errors': list(c.errors), 'findings': fs, 'counts': counts, 'rules': cfg}
