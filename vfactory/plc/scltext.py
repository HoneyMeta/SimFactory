"""SCL 文本工具（顺控转梯形图、SCL 导出共用）：语法树 → SCL 表达式 / 语句文本，地址写成西门子写法，名字按 TIA 习惯加 # / 引号。

    expr(e, name=None)          表达式节点 → 文本；name(节点) 决定 Name / LName / GName 怎么写（默认原样）
    stmts(body, name=None)      语句表 → 多行文本（缩进 4 格）
    qualify(text, rename)       源程序文本里的名字改写（裸名字加 # / 引号、换成 "DB".x），保留注释和排版；rename(形式, 名字) → 新文本 | None
    tia_addr(a)                 %IX0.0 → %I0.0（字节、字、双字不变）
"""
import re

from . import st

PREC = {'OR': 1, 'XOR': 2, 'AND': 3, '=': 4, '<>': 4, '<': 5, '>': 5, '<=': 5, '>=': 5, '+': 6, '-': 6, '*': 7, '/': 7, 'MOD': 7, '**': 8}
ASSOC = {'AND', 'OR', 'XOR', '+', '*'}


def tia_addr(a):
    s = str(a or '').strip()
    na = st.norm_addr(s)
    if not na:
        return s
    norm, area, size, n, bit = na[:5]
    if size == 'X' and area in ('I', 'Q', 'M'):
        return f'%{area}{n}.{bit}'
    return norm


def num(e):
    k, v = e.kind, e.value
    if k == 'BOOL':
        return 'TRUE' if v else 'FALSE'
    if k == 'TIME':
        return st.fmt_time(v)
    if k == 'STR':
        return "'" + str(v).replace('$', '$$').replace("'", "$'") + "'"
    if k == 'REAL' or isinstance(v, float):
        s = repr(float(v))
        if 'e' in s or 'E' in s:
            m, x = s.lower().split('e')
            if '.' not in m:
                m += '.0'
            s = f'{m}E{int(x):+03d}'
        elif '.' not in s and 'inf' not in s and 'nan' not in s:
            s += '.0'
        return s if k in ('REAL', 'INT') else f'{k}#{s}'
    if k in ('INT', None):
        return str(v)
    return f'{k}#{v}'


def _default_name(e):
    if isinstance(e, st.LName):
        return '#' + e.name
    if isinstance(e, st.GName):
        return '"' + e.name + '"'
    return e.name


def expr(e, name=None, field=None):
    """表达式节点 → SCL 文本。field(大写成员名) → 原来的大小写（语法树里成员名都大写了）。"""
    nm = name or _default_name

    def go(x, parent=None, right=False):
        if isinstance(x, st.Num):
            s = num(x)
            return f'({s})' if s.startswith('-') and parent is not None else s
        if isinstance(x, (st.Name, st.LName, st.GName)):
            return nm(x)
        if isinstance(x, st.Addr):
            return tia_addr(x.addr)
        if isinstance(x, st.Member):
            f = x.field
            f = field(f) if field and not str(f).isdigit() else f
            if isinstance(f, str) and not re.match(r'^[A-Za-z_]\w*$|^\d+$', f):
                f = '"' + f + '"'
            return go(x.base, x) + '.' + str(f)
        if isinstance(x, st.Index):
            idx = []
            b = x
            while isinstance(b, st.Index):
                idx.insert(0, go(b.index))
                b = b.base
            return go(b, x) + '[' + ', '.join(idx) + ']'
        if isinstance(x, st.Unary):
            inner = go(x.e, x)
            if isinstance(x.e, st.Bin):
                inner = '(' + inner + ')'
            s = ('NOT ' + inner) if x.op == 'NOT' else ('-' + inner)
            return '(' + s + ')' if isinstance(parent, st.Bin) and x.op == '-' else s
        if isinstance(x, st.Bin):
            p = PREC.get(x.op, 9)
            a = go(x.a, x)
            b = go(x.b, x, True)
            if isinstance(x.a, st.Bin) and (PREC.get(x.a.op, 9) < p or (x.op == '**')):
                a = '(' + a + ')'
            if isinstance(x.b, st.Bin) and (PREC.get(x.b.op, 9) < p or (PREC.get(x.b.op, 9) == p and not (x.op == x.b.op and x.op in ASSOC))):
                b = '(' + b + ')'
            return f'{a} {x.op} {b}'
        if isinstance(x, st.Call):
            if x.name == '__ARRAY__':
                return '[' + ', '.join(go(a) for a in x.args or []) + ']'
            parts = [go(a) for a in x.args or []]
            parts += [f'{k} := {go(v)}' for k, v in x.named or []]
            parts += [f'{k} => {go(v)}' for k, v in x.outs or []]
            n = ('"' + x.name + '"') if x.quoted else x.name
            return n + '(' + ', '.join(parts) + ')'
        return '?'
    return go(e)


def stmts(body, name=None, field=None, indent=0):
    """语句表 → SCL 文本行（结尾有分号；缩进 4 格）。"""
    out = []
    pad = '    ' * indent

    def E(e):
        return expr(e, name, field)

    for s in body or []:
        if isinstance(s, st.Assign):
            out.append(f'{pad}{E(s.target)} := {E(s.value)};')
        elif isinstance(s, st.FbCall):
            parts = [E(a) for a in s.pos or []]
            parts += [f'{k} := {E(v)}' for k, v in (x[:2] for x in s.inputs or [])]
            parts += [f'{o[0]} => {E(o[1])}' for o in s.outputs or []]
            out.append(f'{pad}{E(s.inst)}({", ".join(parts)});')
        elif isinstance(s, st.If):
            for i, arm in enumerate(s.arms):
                out.append(f'{pad}{"IF" if i == 0 else "ELSIF"} {E(arm[0])} THEN')
                out += stmts(arm[1], name, field, indent + 1)
            if s.else_:
                out.append(f'{pad}ELSE')
                out += stmts(s.else_, name, field, indent + 1)
            out.append(f'{pad}END_IF;')
        elif isinstance(s, st.Case):
            out.append(f'{pad}CASE {E(s.sel)} OF')
            for arm in s.arms:
                labels = ', '.join(E(lo) if lo is hi or E(lo) == E(hi) else f'{E(lo)}..{E(hi)}' for lo, hi in arm[0])
                out.append(f'{pad}    {labels}:')
                out += stmts(arm[1], name, field, indent + 2)
            if s.else_:
                out.append(f'{pad}    ELSE')
                out += stmts(s.else_, name, field, indent + 2)
            out.append(f'{pad}END_CASE;')
        elif isinstance(s, st.For):
            by = f' BY {E(s.step)}' if s.step is not None else ''
            out.append(f'{pad}FOR {E(s.var)} := {E(s.start)} TO {E(s.end)}{by} DO')
            out += stmts(s.body, name, field, indent + 1)
            out.append(f'{pad}END_FOR;')
        elif isinstance(s, st.While):
            out.append(f'{pad}WHILE {E(s.cond)} DO')
            out += stmts(s.body, name, field, indent + 1)
            out.append(f'{pad}END_WHILE;')
        elif isinstance(s, st.Repeat):
            out.append(f'{pad}REPEAT')
            out += stmts(s.body, name, field, indent + 1)
            out.append(f'{pad}UNTIL {E(s.cond)}')
            out.append(f'{pad}END_REPEAT;')
        elif isinstance(s, st.Region):
            out.append(f'{pad}REGION')
            out += stmts(s.body, name, field, indent + 1)
            out.append(f'{pad}END_REGION')
        elif isinstance(s, st.Exit):
            out.append(f'{pad}EXIT;')
        elif isinstance(s, st.Continue):
            out.append(f'{pad}CONTINUE;')
        elif isinstance(s, st.Return):
            out.append(f'{pad}RETURN;')
        elif isinstance(s, st.Goto):
            out.append(f'{pad}GOTO {s.label};')
        elif isinstance(s, st.Label):
            out.append(f'{s.name}:')
    return out


# ---------------------------------------------------------------- 文本里的名字加 # / 引号
_KEEP = set(st.KEYWORDS) | {'TRUE', 'FALSE', 'AND', 'OR', 'XOR', 'NOT', 'MOD', 'THEN', 'DO', 'OF', 'TO', 'BY', 'ELSE', 'ELSIF', 'END_IF', 'END_CASE',
                            'END_FOR', 'END_WHILE', 'END_REPEAT', 'UNTIL', 'REGION', 'END_REGION', 'RETURN', 'EXIT', 'CONTINUE', 'GOTO', 'IF',
                            'CASE', 'FOR', 'WHILE', 'REPEAT', 'BEGIN'}
_TOKEN = re.compile(r"""\(\*.*?\*\)|/\*.*?\*/|//[^\n]*|'(?:\$.|[^'$])*'|"(?:[^"])*"|\#[A-Za-z_]\w*|%[A-Za-z]+\d+(?:\.\d+)?|"""
                    r"""(?i:L?T(?:IME)?|TOD|D(?:ATE)?|DT|S5T)\#[^\s;,)]+|[A-Za-z_]\w*\#\S+?(?=[\s;,)]|$)|\d+\#[0-9A-Za-z_]+|[A-Za-z_]\w*|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|:=|=>|\.\.|\S""", re.S)


_END_SEMI = {'END_IF', 'END_CASE', 'END_FOR', 'END_WHILE', 'END_REPEAT'}


def qualify(text, rename, addr=True):
    """SCL 源程序文本里的名字改写。rename(形式, 名字) → 新文本，None = 不动；形式：'' 裸名字、'#' #局部、'"' "全局"。
    成员名（. 后面）、命名参数（括号里 := / => 前面）、跳转标号、GOTO 的目标不改；地址改西门子写法；注释、字符串、REGION 标题原样保留。
    END_IF / END_CASE / END_FOR / END_WHILE / END_REPEAT 后面没有分号的补上：本软件不要求，西门子编程软件从源生成和当场编译也能过，
    但项目保存、重新打开以后再编译报"缺少分号"（7.1 T5 在 V21 实测；它自己导出的源文件都带分号）。"""
    out = []
    toks = [(m.start(), m.end(), m.group(0)) for m in _TOKEN.finditer(text)]
    pos = 0
    depth = 0
    region_line = None
    for i, (a, b, t) in enumerate(toks):
        out.append(text[pos:a])
        pos = b
        if region_line is not None:
            if '\n' in text[region_line:a]:
                region_line = None
            else:
                out.append(t)
                continue
        if t == '(':
            depth += 1
        elif t == ')':
            depth = max(0, depth - 1)
        if t.upper() == 'REGION':
            region_line = b
            out.append(t)
            continue
        if addr and t.startswith('%'):
            out.append(tia_addr(t))
            continue
        prev = toks[i - 1][2].upper() if i else ''
        nxt = toks[i + 1][2] if i + 1 < len(toks) else ''
        r = None
        if prev != '.':
            if t.startswith('#') and len(t) > 1:
                r = rename('#', t[1:])
            elif t.startswith('"') and t.endswith('"') and len(t) > 2:
                r = rename('"', t[1:-1])
            elif re.match(r'^[A-Za-z_]\w*$', t) and t.upper() not in _KEEP:
                named = depth > 0 and nxt in (':=', '=>')
                label = nxt == ':' and depth == 0 and prev in (';', '', 'THEN', 'ELSE', 'DO')
                if not (named or label or prev == 'GOTO'):
                    r = rename('', t)
        out.append(t if r is None else r)
        if t.upper() in _END_SEMI:
            j = i + 1
            while j < len(toks) and toks[j][2].startswith(('//', '(*', '/*')):
                j += 1
            if j >= len(toks) or toks[j][2] != ';':
                out.append(';')
    out.append(text[pos:])
    return ''.join(out)
