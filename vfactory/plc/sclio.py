"""SCL 导出 / 导入（7.0 K.3）：项目 ↔ TIA 外部源文件。说明见 docs/plc-projects.md；往返结果见 tests/gold/tia_k4/README.md。

导出 export_files(project, io) → {路径: bytes}（export_zip 打成 zip）：
    Sources/1_UDT/<名>.udt          TYPE "…" STRUCT … END_STRUCT; END_TYPE
    Sources/2_FB_FC/<序号>_<名>.scl  FUNCTION_BLOCK / FUNCTION（按依赖排序：被调用的在前）
    Sources/3_DB/<名>.db             DATA_BLOCK（全局：VAR 段；背景："FB" 名）
    Sources/4_OB/<名>.scl            ORGANIZATION_BLOCK（头部注释 // OB<n>）
    PLC_Tags.xlsx                    TIA 变量表格式（PLC Tags 页；I/O 表的行在 VF_IO 表里）
    IO_map.csv  README.txt  vfproject.json（清单：每个文件的内容哈希 + 原来的块 / 数据块 / UDT，导入时原样还原）
  - 梯形图块翻译成 SCL：每个梯级一段，触点 → AND / OR 表达式，线圈 → 赋值，置位 / 复位 / 盒子 → IF；
    能流要用两次且中间有写操作时先存进临时变量 vfP<n>；沿触点 → vfP<n> := 新 AND NOT 旧; 旧 := 新;（没写沿存储位的用静态位 vfEdge<n>）。
  - TIA 的 OB 没有静态变量：OB 的静态变量放到全局数据块 "<OB>_Data"（功能块实例 —— 用户 FB 和 TON 这种标准功能块 —— 放到同名的背景数据块，
    带地址的放到变量表）。
  - 名字按 TIA 写法：局部 #x，全局 "x"，地址 %I0.0，定时器类型 TON_TIME。
导入 import_files({路径: bytes | str}, io, base) → {ok, errors, warnings, project, project_hash, files, exact, compile}：
  - 文件内容和清单里的哈希一样 → 原样还原（梯形图还是梯形图，project_hash 不变）；OB 和它的 _Data 数据块一起判断。
  - 改过的文件、没有清单的文件 → 按 SCL 子集解析（9.3 节）：块 → SCL 块（声明 → 变量表，BEGIN … END 之间的原文 → 程序），
    DATA_BLOCK → 数据块，TYPE → UDT；有清单时编号用清单里的，OB 编号看头部注释 // OB<n>。
  - 有清单：项目按导出包重建；没有清单：并到 base（同名的块 / 数据块 / UDT 替换）。
"""
import copy
import csv
import hashlib
import io as _io
import json
import posixpath
import re
import textwrap
import time
import zipfile

from ..i18n import _tr
from . import project as P
from . import scltext as T
from . import st
from .fb import CTR_Q, fb_defs
from .ld import JUMPS, fb_instances, iter_elements, norm_t

FORMAT = 'vf-scl-export'
VERSION = 1
MANIFEST = 'vfproject.json'
IO_TABLE = 'VF_IO'
DEFAULT_TABLE = 'Default tag table'
TAG_SHEET = 'PLC Tags'
TAG_COLS = ('Name', 'Path', 'Data Type', 'Logical Address', 'Comment', 'Hmi Visible', 'Hmi Accessible', 'Hmi Writeable', 'Typeobject ID', 'Version ID')
TIA_FB = {'TON': 'TON_TIME', 'TOF': 'TOF_TIME', 'TP': 'TP_TIME', 'TONR': 'TONR_TIME', 'CTU': 'CTU_INT', 'CTD': 'CTD_INT', 'CTUD': 'CTUD_INT'}
# 单独的背景数据块（不在 FB 里的定时器、计数器实例）：西门子编程软件里类型是 IEC_TIMER / IEC_COUNTER，
# 调用要写成 "TM".TON(…)、"C1".CTU(…)；写成 "TM"(…) 会报"无效的函数名"（2026-12 在真软件里实测）。
SYS_INST = {'TON': 'IEC_TIMER', 'TOF': 'IEC_TIMER', 'TP': 'IEC_TIMER', 'TONR': 'IEC_TIMER',
            'CTU': 'IEC_COUNTER', 'CTD': 'IEC_COUNTER', 'CTUD': 'IEC_COUNTER'}
GENERIC_INST = {'IEC_TIMER': ('TON', 'TOF', 'TP', 'TONR')}
GENERIC_INST.update({k: ('CTU', 'CTD', 'CTUD') for k in ('IEC_COUNTER', 'IEC_UCOUNTER', 'IEC_SCOUNTER', 'IEC_DCOUNTER', 'IEC_UDCOUNTER',
                                                         'IEC_USCOUNTER', 'IEC_LCOUNTER', 'IEC_ULCOUNTER')})
TIA_ELEM = {'BOOL': 'Bool', 'BYTE': 'Byte', 'WORD': 'Word', 'DWORD': 'DWord', 'LWORD': 'LWord', 'SINT': 'SInt', 'INT': 'Int', 'DINT': 'DInt',
            'LINT': 'LInt', 'USINT': 'USInt', 'UINT': 'UInt', 'UDINT': 'UDInt', 'ULINT': 'ULInt', 'REAL': 'Real', 'LREAL': 'LReal', 'TIME': 'Time',
            'STRING': 'String', 'CHAR': 'Char', 'DATE': 'Date', 'TOD': 'Time_Of_Day', 'TIME_OF_DAY': 'Time_Of_Day', 'ARRAY': 'Array', 'OF': 'of',
            'STRUCT': 'Struct', 'VOID': 'Void'}
UNIT_HDR = {'OB': 'ORGANIZATION_BLOCK', 'FB': 'FUNCTION_BLOCK', 'FC': 'FUNCTION'}
SECT_ORDER = ('VAR_INPUT', 'VAR_OUTPUT', 'VAR_IN_OUT', 'VAR', 'VAR_TEMP', 'VAR_CONSTANT')
IDENT = re.compile(r'^[A-Za-z_]\w*$')
EFFECTS = {'COIL', 'NCOIL', 'SET', 'RESET', 'SR', 'RS', 'FB', 'MATH', 'MOVE', 'CONV', 'NORM_X', 'SCALE_X', 'FUNC', 'CALL', 'P', 'N'}
BLK_FUNCS = {'MOVE_BLK', 'UMOVE_BLK', 'FILL_BLK', 'UFILL_BLK', 'MOVE_BLK_VARIANT'}
MAX_FILES = 400
MAX_BYTES = 10 * 1024 * 1024


def _norm_text(s):
    s = str(s or '').replace('\r\n', '\n').replace('\r', '\n').lstrip('\ufeff')
    return '\n'.join(x.rstrip() for x in s.split('\n')).strip('\n')


def text_sha(s):
    """导出文件的内容哈希（换行、行尾空格、文件头的 BOM 不算）。"""
    return hashlib.sha1(_norm_text(s).encode('utf-8')).hexdigest()[:16]


def _rows_sha(rows):
    return hashlib.sha1(json.dumps(rows, ensure_ascii=False).encode('utf-8')).hexdigest()[:16]


def _walk(n):
    if isinstance(n, st.Node):
        yield n
        for f in n.fields:
            yield from _walk(getattr(n, f))
    elif isinstance(n, (list, tuple)):
        for x in n:
            yield from _walk(x)


def _sec(row, kind=None):
    s = str(row.get('section') or 'VAR').upper().replace(' ', '_')
    if s in ('VAR_STAT', 'STATIC'):
        s = 'VAR'
    if row.get('constant'):
        s = 'VAR_CONSTANT'
    return s


def _tname(text):
    return str(text or '').strip().strip('"')


# ================================================================ 类型 / 初值 文本
def type_text(tr):
    """语法树里的类型 → 本软件变量表的类型文本（UDT / FB 加引号）。"""
    if tr is None:
        return 'VOID'
    if tr.name == 'ARRAY':
        dims = []
        while tr is not None and tr.name == 'ARRAY':
            dims.append(f'{tr.lo}..{tr.hi}')
            tr = tr.elem
        return f'ARRAY[{", ".join(dims)}] OF {type_text(tr)}'
    if tr.name == 'STRUCT':
        ms = ' '.join(f'{m.name} : {type_text(m.type)}' + (f' := {init_text(m.init)}' if m.init is not None else '') + ';' for m in tr.members or [])
        return f'STRUCT {ms} END_STRUCT'
    if tr.quoted:
        return f'"{tr.name}"'
    return tr.name


def init_text(node):
    if isinstance(node, st.Call) and node.name == '__ARRAY__':
        parts = []
        for a in node.args or []:
            if isinstance(a, tuple) and a and a[0] == 'rep':
                parts.append(f'{T.expr(a[1])}({T.expr(a[2])})')
            else:
                parts.append(T.expr(a))
        return '[' + ', '.join(parts) + ']'
    return T.expr(node)


def _init_out(v, typ):
    """变量表里的初值（JSON：布尔、数、文本）→ SCL 文本。"""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool):
        return 'TRUE' if v else 'FALSE'
    if isinstance(v, (int, float)):
        if str(typ or '').strip().upper() == 'TIME':
            return st.fmt_time(v)
        return T.num(st.Num(v, 'REAL' if isinstance(v, float) else 'INT'))
    return str(v).strip()


def row_of_decl(d, section=True):
    row = {'name': d.name, 'type': type_text(d.type)}
    if d.init is not None:
        row['init'] = init_text(d.init)
    if section:
        row['section'] = 'VAR_CONSTANT' if d.constant else (d.section if d.section in P.SECTIONS else 'VAR')
    if d.retain:
        row['retain'] = True
    if d.addr:
        row['addr'] = d.addr
    if d.comment:
        row['comment'] = d.comment
    return row


# ================================================================ SCL 源程序：声明 / 语句 拆开
def _line_starts(text):
    out = [0]
    for i, c in enumerate(text):
        if c == '\n':
            out.append(i + 1)
    return out


def _pos(starts, tok):
    return starts[tok.line - 1] + tok.col - 1 if 0 < tok.line <= len(starts) else 0


def _tok_end(starts, tok):
    return _pos(starts, tok) + len(str(tok.v)) if tok.k in ('ID', 'KW', 'OP') else _pos(starts, tok)


def split_scl(src):
    """SCL 块的源程序 → (变量行, 语句原文, FC 返回类型文本 | None)。源程序可以是单元（FUNCTION_BLOCK …）或 6.0 写法（可带 VAR 段）。"""
    src = src or ''
    if st.is_unit_source(src):
        units = [u for u in st.parse_units(src) if u.kind in ('OB', 'FB', 'FC')]
        spans = unit_spans(src)
        if not units or not spans:
            return [], src, None
        u, sp = units[0], spans[0]
        return [row_of_decl(d) for d in u.decls], sp['body'], (type_text(u.ret) if u.ret is not None else None)
    prog = st.parse(src)
    toks = st.lex(src)
    starts = _line_starts(src)
    i = 0
    had_prog = toks and toks[0].k == 'KW' and toks[0].v == 'PROGRAM'
    if had_prog:
        i = 2
    while toks[i].k == 'KW' and toks[i].v in st._SECTIONS:
        while toks[i].k != 'EOF' and not (toks[i].k == 'KW' and toks[i].v == 'END_VAR'):
            i += 1
        if toks[i].k == 'EOF':
            break
        i += 1
        if toks[i].k == 'OP' and toks[i].v == ';':
            i += 1
    if toks[i].k == 'ID' and toks[i].v.upper() == 'BEGIN' and not (toks[i + 1].k == 'OP' and toks[i + 1].v in (':=', '(', '.', '[')):
        i += 1
    start = _tok_end(starts, toks[i - 1]) if i else 0
    end = len(src)
    if had_prog:
        ends = [t for t in toks if t.k == 'KW' and t.v == 'END_PROGRAM']
        if ends:
            end = _pos(starts, ends[-1])
    return [row_of_decl(d) for d in prog.decls], src[start:end], None


def unit_spans(text):
    """SCL 源文件里每个单元的位置：[{kind, name, start, end, body, header}]（body = BEGIN 和 END_… 之间的原文，header = 单元头到第一个声明段 / BEGIN 之间的原文）。"""
    toks = st.lex(text)
    starts = _line_starts(text)
    out = []
    i = 0
    n = len(toks)
    while i < n and toks[i].k != 'EOF':
        t = toks[i]
        nx = toks[i + 1] if i + 1 < n else t
        if t.k == 'ID' and t.v.upper() in st.UNIT_KW and (nx.k in ('QID', 'ID') or (nx.k == 'KW' and t.v.upper() == 'TYPE')):
            kind = st.UNIT_KW[t.v.upper()]
            endkw = st.UNIT_END[kind]
            j = i + 1
            begin = first_sec = None
            while j < n and toks[j].k != 'EOF' and not (toks[j].k == 'KW' and toks[j].v == endkw):
                tj = toks[j]
                if first_sec is None and tj.k == 'KW' and tj.v in st._SECTIONS:
                    first_sec = j
                if begin is None and tj.k == 'ID' and tj.v.upper() == 'BEGIN' and not (toks[j + 1].k == 'OP' and toks[j + 1].v in (':=', '(', '.', '[')):
                    begin = j
                j += 1
            end_pos = _pos(starts, toks[j]) if j < n and toks[j].k != 'EOF' else len(text)
            body = ''
            if begin is not None:
                body = text[_tok_end(starts, toks[begin]):end_pos]
            elif kind in ('OB', 'FB', 'FC'):
                k = j - 1
                last_end = None
                for q in range(i, j):
                    if toks[q].k == 'KW' and toks[q].v == 'END_VAR':
                        last_end = q
                if last_end is not None:
                    q = last_end + 1 if not (toks[last_end + 1].k == 'OP' and toks[last_end + 1].v == ';') else last_end + 2
                    body = text[_pos(starts, toks[q]) if q <= k else end_pos:end_pos]
            hstop = first_sec if first_sec is not None else begin if begin is not None else j
            header = text[_pos(starts, t):_pos(starts, toks[hstop]) if hstop < n else end_pos]
            out.append({'kind': kind, 'name': nx.v, 'start': _pos(starts, t), 'end': end_pos, 'body': body, 'header': header})
            i = j + 1
            continue
        i += 1
    return out


def _dedent(body):
    lines = textwrap.dedent(body.replace('\t', '    ')).split('\n')
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return '\n'.join(x.rstrip() for x in lines)


# ================================================================ 导出
class _Ctx:
    """整个项目的名字表。"""

    def __init__(self, proj, io):
        self.p = proj
        self.io = [r for r in io or [] if isinstance(r, dict) and r.get('name')]
        self.dialect = proj.get('dialect') or 'iec'
        self.defs = fb_defs(self.dialect)
        self.case = {}
        self.blocks = {str(b.get('name') or '').strip().upper(): b for b in P.blocks_of(proj)}
        self.fbs = {u: str(b['name']).strip() for u, b in self.blocks.items() if str(b.get('kind')).upper() == 'FB'}
        self.fcs = {u: str(b['name']).strip() for u, b in self.blocks.items() if str(b.get('kind')).upper() == 'FC'}
        self.udts = {_tname(u.get('name')).upper(): _tname(u.get('name')) for u in proj.get('udts') or [] if isinstance(u, dict) and u.get('name')}
        self.utypes = dict(self.udts, **self.fbs)
        self.globals = {}
        for r in self.io:
            self.globals[str(r['name']).upper()] = str(r['name'])
        for t in proj.get('tags') or []:
            if isinstance(t, dict) and t.get('name'):
                self.globals[_tname(t['name']).upper()] = _tname(t['name'])
        for d in proj.get('dbs') or []:
            if isinstance(d, dict) and d.get('name'):
                self.globals[_tname(d['name']).upper()] = _tname(d['name'])
        for u, b in self.blocks.items():
            self.globals.setdefault(u, str(b.get('name')).strip())
        self.real_globals = dict(self.globals)
        self.sys_calls = {}                  # 写出来的名字（"TM"）→ 调用时要加的指令名（TON、CTU…）
        for d in proj.get('dbs') or []:
            if isinstance(d, dict) and d.get('name') and str(d.get('kind') or '').lower() == 'instance':
                t = _tname(d.get('of')).upper()
                t = st.TYPE_ALIAS.get(t, t)
                if t in SYS_INST:
                    self.sys_calls['"' + _tname(d['name']) + '"'] = t
        self.global_rep = {}
        self.edge_rows = []                  # FC 里没写沿存储位的沿触点：全局数据块 VF_Edges
        self.edge_db = None
        for d in [b.get('vars') for b in P.blocks_of(proj)] + [d.get('vars') for d in proj.get('dbs') or [] if isinstance(d, dict)] + \
                [u.get('members') for u in proj.get('udts') or [] if isinstance(u, dict)]:
            for v in d or []:
                if isinstance(v, dict) and v.get('name'):
                    self.case.setdefault(str(v['name']).upper(), str(v['name']))
        for d in self.defs.values():
            for k in list((d.get('in') or {})) + list((d.get('out') or {})):
                self.case.setdefault(str(k).upper(), str(k))

    def field(self, f):
        return self.case.get(str(f).upper(), f)

    def free(self, base):
        n, i = base, 1
        while n.upper() in self.globals:
            i += 1
            n = f'{base}{i}'
        self.globals[n.upper()] = n
        return n

    def tia_type(self, text):
        """类型文本 → TIA 写法：UDT / FB 加引号，TON → TON_TIME，Bool / Int 这种大小写。"""
        def sub(m):
            w = m.group(0)
            if w.startswith('"'):
                return w
            up = w.upper()
            if up in TIA_FB:
                return TIA_FB[up]
            if up in self.utypes:
                return '"' + self.utypes[up] + '"'
            return TIA_ELEM.get(up, w)
        return re.sub(r'"[^"]*"|[A-Za-z_]\w*', sub, str(text or 'Bool'))


class _Blk:
    """一个块：变量（含自动声明的实例、生成的临时变量）、名字怎么写。"""

    def __init__(self, cx, b):
        self.cx, self.b = cx, b
        self.name = str(b.get('name') or 'Main').strip()
        self.kind = str(b.get('kind') or 'FC').upper()
        self.number = P._num(b.get('number'))
        self.lang = P.internal_lang(b.get('lang') or ('ST' if isinstance(b.get('source'), str) else 'LD'))
        self.rows = [dict(v) for v in b.get('vars') or [] if isinstance(v, dict) and v.get('name')]
        self.body = ''
        self.ret = b.get('ret')
        self.warn = []
        self.ld = None
        if self.lang == 'ST':
            try:
                rows, self.body, ret = split_scl(b.get('source') if isinstance(b.get('source'), str) else '')
                self.rows += rows
                if ret and not self.ret:
                    self.ret = ret
            except st.StError as e:
                self.body = b.get('source') if isinstance(b.get('source'), str) else ''
                self.warn.append(_tr('块 {name} 的程序有语法错误（第 {line} 行：{msg}），原样导出', name=self.name, line=e.line, msg=e.msg))
        else:
            src = b.get('source')
            if isinstance(src, str):
                try:
                    src = json.loads(src) if src.strip() else {'rungs': []}
                except ValueError:
                    src = {'rungs': []}
            self.ld = src if isinstance(src, dict) else {'rungs': []}
            have = {str(r['name']).upper() for r in self.rows}
            for inst, typ in fb_instances(self.ld).items():
                if not IDENT.match(inst) or inst.upper() in have or inst.upper() in cx.real_globals:
                    continue
                self.rows.append({'name': inst, 'type': typ if isinstance(typ, str) else typ[1], 'section': 'VAR'})
                have.add(inst.upper())
        self.local = {}
        self.rep = {}
        self.temps = []
        self.statics_out = []
        self.inst_dbs = []
        self.tags_out = []
        self.data_db = None
        self.extra_statics = []
        self.used = set()

    # -------------------------------------------------- OB 的静态变量搬家、局部名字表
    def plan(self):
        cx = self.cx
        for r in self.rows:
            nm = str(r['name'])
            sec = _sec(r)
            if self.kind != 'OB' or sec in ('VAR_TEMP', 'VAR_CONSTANT'):
                self.local[nm.upper()] = nm
                continue
            if r.get('addr'):
                self.rep[nm.upper()] = f'"{nm}"'
                self.tags_out.append({'name': nm, 'type': r.get('type') or 'BOOL', 'addr': r['addr'], 'comment': r.get('comment') or '',
                                      'table': f'{self.name}_Vars'})
                continue
            t = _tname(r.get('type')).upper()
            t = st.TYPE_ALIAS.get(t, t)
            if (t in cx.fbs or t in cx.defs) and not t.startswith('ARRAY'):
                # 功能块实例（用户 FB 和定时器、计数器这种标准功能块）：全局数据块里不能放，单独做成背景数据块
                db = nm if nm.upper() not in cx.globals else cx.free(f'{self.name}_{nm}')
                cx.globals[db.upper()] = db
                self.rep[nm.upper()] = f'"{db}"'
                self.inst_dbs.append((db, cx.fbs.get(t) or t, r))
                if t in SYS_INST and t not in cx.fbs:
                    cx.sys_calls[f'"{db}"'] = t
                continue
            if self.data_db is None:
                self.data_db = cx.free(f'{self.name}_Data')
            self.rep[nm.upper()] = f'"{self.data_db}".{nm}'
            self.statics_out.append({k: v for k, v in r.items() if k != 'section'})
        if self.kind == 'OB' and self.number == 1:
            cx.global_rep.update(self.rep)

    def taken(self, n):
        up = n.upper()
        return up in self.local or up in self.rep or up in self.cx.globals or up in self.cx.global_rep

    def new_temp(self, base='vfP'):
        i = len(self.temps) + 1
        while self.taken(f'{base}{i}'):
            i += 1
        n = f'{base}{i}'
        self.local[n.upper()] = n
        self.temps.append({'name': n, 'type': 'Bool', 'section': 'VAR_TEMP'})
        return n

    def edge_bit(self):
        """没写沿存储位的沿触点（IEC 写法）：FB 用静态位，OB 放到 _Data 数据块，FC 放到全局数据块 VF_Edges。→ 名字节点。"""
        cx = self.cx
        i = 1
        while self.taken(f'vfEdge{i}') or any(r['name'].upper() == f'VFEDGE{i}' for r in self.extra_statics + self.statics_out):
            i += 1
        n = f'vfEdge{i}'
        if self.kind == 'FB':
            self.local[n.upper()] = n
            self.extra_statics.append({'name': n, 'type': 'Bool', 'section': 'VAR'})
        elif self.kind == 'OB':
            if self.data_db is None:
                self.data_db = cx.free(f'{self.name}_Data')
            self.rep[n.upper()] = f'"{self.data_db}".{n}'
            self.statics_out.append({'name': n, 'type': 'Bool'})
        else:
            if cx.edge_db is None:
                cx.edge_db = cx.free('VF_Edges')
            m = f'{self.name}_{n}'
            cx.edge_rows.append({'name': m, 'type': 'Bool'})
            self.rep[n.upper()] = f'"{cx.edge_db}".{m}'
        cx.case.setdefault(n.upper(), n)
        return st.LName(n)

    # -------------------------------------------------- 名字怎么写
    def rename(self, form, name):
        cx = self.cx
        up = name.upper()
        if form == '"':
            if up in cx.real_globals:
                return None
            return self.rep.get(up) or cx.global_rep.get(up)
        if form == '#':
            if up in self.local:
                return None
            return self.rep.get(up) or (cx.global_rep.get(up) if self.kind == 'OB' and self.number == 1 else None)
        if up in self.local:
            return '#' + self.local[up]
        if self.kind == 'FC' and up in (self.name.upper(), 'RET_VAL'):
            return '#' + self.name
        if up in self.rep:
            return self.rep[up]
        if up in cx.global_rep:
            return cx.global_rep[up]
        if up in cx.globals:
            return '"' + cx.globals[up] + '"'
        return None

    def node_name(self, e):
        form = '#' if isinstance(e, st.LName) else '"' if isinstance(e, st.GName) else ''
        r = self.rename(form, e.name)
        if r is not None:
            return r
        return ('#' + e.name) if form == '#' else ('"' + e.name + '"') if form == '"' else e.name

    def E(self, node):
        return T.expr(node, self.node_name, self.cx.field)

    def parse(self, text):
        node = st.parse_expr(str(text))
        for n in _walk(node):
            if isinstance(n, st.Call) and not n.quoted and str(n.name).upper() in self.cx.fcs:
                n.quoted = True
                n.name = self.cx.fcs[str(n.name).upper()]
        return node

    # -------------------------------------------------- 语句部分
    def body_lines(self):
        if self.lang == 'ST':
            txt = T.qualify(self.body, self.rename)
            return _dedent(txt).split('\n') if txt.strip() else []
        out = []
        for ri, r in enumerate(self.ld.get('rungs') or []):
            if not isinstance(r, dict):
                continue
            try:
                lines = _Ld(self).rung(r)
            except (st.StError, KeyError, TypeError, ValueError, StopIteration) as e:
                msg = getattr(e, 'msg', None) or str(e)
                self.warn.append(_tr('块 {name} 梯级 {n} 翻译不了（{msg}），在 SCL 里写成了注释', name=self.name, n=ri + 1, msg=msg))
                lines = ['// ' + _tr('（这个梯级没能翻译成 SCL：{msg}）', msg=msg)]
            head = [f'// {_tr("程序段 {n}", n=ri + 1)}' + (f': {r["title"]}' if r.get('title') else '')]
            head += ['// ' + x for x in str(r.get('comment') or '').splitlines() if x.strip()]
            if r.get('label'):
                lines = [f'{str(r["label"]).strip()}:'] + (lines or [';'])
            if out:
                out.append('')
            out += head + lines
        return out

    # -------------------------------------------------- 声明
    def decl_rows(self):
        rows = [r for r in self.rows if not (self.kind == 'OB' and _sec(r) not in ('VAR_TEMP', 'VAR_CONSTANT'))]
        return rows + self.extra_statics + self.temps

    def ctr_fix(self, lines):
        """计数器实例的输出：本软件读 CNT.Q，西门子要写 #CNT.QU（CTU）/ #CNT.QD（CTD），写 .Q 编译不过。"""
        forms = {}
        for r in self.rows:
            t = _tname(r.get('type')).upper()
            t = st.TYPE_ALIAS.get(t, t)
            if t in CTR_Q:
                w = self.rename('', str(r['name']))
                if w:
                    forms[w.upper()] = CTR_Q[t]
        if not forms:
            return lines
        pat = re.compile('(' + '|'.join(re.escape(w) for w in sorted(forms, key=len, reverse=True)) + r')\s*\.\s*Q\b', re.I)
        return [pat.sub(lambda m: m.group(1) + '.' + forms[m.group(1).upper()], x) for x in lines]

    def inst_fix(self, lines):
        """单独的定时器、计数器背景数据块："TM"(IN := …) → "TM".TON(IN := …)（西门子的写法）。"""
        forms = {k.upper(): v for k, v in self.cx.sys_calls.items()}
        if not forms:
            return lines
        pat = re.compile('(' + '|'.join(re.escape(w) for w in sorted(forms, key=len, reverse=True)) + r')(\s*)\(', re.I)
        return [pat.sub(lambda m: m.group(1) + '.' + forms[m.group(1).upper()] + '(', x) for x in lines]

    def text(self):
        cx = self.cx
        body = self.inst_fix(self.ctr_fix(self.body_lines()))
        hdr = UNIT_HDR[self.kind]
        first = f'{hdr} "{self.name}"'
        if self.kind == 'FC':
            first += ' : ' + (cx.tia_type(self.ret) if self.ret and str(self.ret).strip().upper() != 'VOID' else 'Void')
        out = [first]
        title = str(self.b.get('title') or '').strip()
        if title:
            out.append("TITLE = '" + title.replace('$', '$$').replace("'", "$'") + "'")
        out.append("{ S7_Optimized_Access := 'TRUE' }")
        out.append('VERSION : 0.1')
        if self.kind == 'OB':
            extra = f' (cycle {self.b.get("cycle_ms") or 100} ms)' if self.number in P.CYCLIC_OBS else ''
            out.append(f'// OB{self.number}{extra}')
        out += ['//' + (' ' + x if x else '') for x in str(self.b.get('comment') or '').splitlines()]
        out += decl_sections(self.decl_rows(), cx, self.kind)
        out += ['', 'BEGIN']
        out += [('    ' + x) if x else '' for x in body]
        out.append('END_' + hdr)
        return '\n'.join(out) + '\n'


def _decl_line(r, cx):
    typ = cx.tia_type(r.get('type') or 'Bool')
    init = _init_out(r.get('init'), r.get('type'))
    s = f'{r["name"]} : {typ}' + (f' := {init}' if init is not None else '') + ';'
    cm = ' '.join(str(r.get('comment') or '').split())
    return s + (f'   // {cm}' if cm else '')


def decl_sections(rows, cx, kind):
    out = []
    groups = {}
    for r in rows:
        sec = _sec(r)
        if kind == 'FC' and sec == 'VAR':
            sec = 'VAR_TEMP'
        key = (sec, bool(r.get('retain')) and sec == 'VAR')
        groups.setdefault(key, []).append(r)
    for sec in SECT_ORDER:
        for ret in (False, True):
            rs = groups.get((sec, ret))
            if not rs:
                continue
            head = 'VAR CONSTANT' if sec == 'VAR_CONSTANT' else ('VAR RETAIN' if ret else sec)
            out.append(f'   {head} ')
            out += ['      ' + _decl_line(r, cx) for r in rs]
            out.append('   END_VAR')
            out.append('')
    return [''] + out if out else []


def db_text(name, rows, cx, optimized=True, of=None, comment='', retain=False):
    out = [f'DATA_BLOCK "{name}"', "{ S7_Optimized_Access := '" + ('TRUE' if optimized else 'FALSE') + "' }", 'VERSION : 0.1']
    if not optimized and not of and not retain and not any(r.get('retain') for r in rows):
        out.append('NON_RETAIN')        # 标准访问的数据块整块保持；不写 NON_RETAIN，西门子编程软件生成出来是保持型
    out += ['//' + (' ' + x if x else '') for x in str(comment or '').splitlines()]
    if of:
        up = st.TYPE_ALIAS.get(_tname(of).upper(), _tname(of).upper())
        if up in SYS_INST and up not in cx.fbs:
            out.append(SYS_INST[up])
        else:
            out.append(TIA_FB.get(up, up) if up in cx.defs else '"' + (cx.fbs.get(up) or _tname(of)) + '"')
    else:
        plain = [r for r in rows if not r.get('retain')]
        ret = [r for r in rows if r.get('retain')]
        for head, rs in (('VAR', plain), ('VAR RETAIN', ret)):
            if rs:
                out.append(f'   {head} ')
                out += ['      ' + _decl_line(r, cx) for r in rs]
                out.append('   END_VAR')
    out += ['', '', 'BEGIN', '', 'END_DATA_BLOCK']
    return '\n'.join(out) + '\n'


def udt_text(u, cx):
    name = _tname(u.get('name'))
    out = [f'TYPE "{name}"', 'VERSION : 0.1']
    out += ['//' + (' ' + x if x else '') for x in str(u.get('comment') or '').splitlines()]
    out.append('   STRUCT')
    out += ['      ' + _decl_line(r, cx) for r in u.get('members') or [] if isinstance(r, dict) and r.get('name')]
    out += ['   END_STRUCT;', '', 'END_TYPE']
    return '\n'.join(out) + '\n'


# ---------------------------------------------------------------- 梯形图 → SCL
class _Ld:
    def __init__(self, k):
        self.k, self.cx = k, k.cx
        self.lines = []
        self.mine = set()

    def emit(self, s):
        self.lines.append(s)

    def E(self, node):
        return self.k.E(node)

    def P(self, text, what='var'):
        if text is None or str(text).strip() == '':
            raise ValueError(_tr('缺少 {what}', what=what))
        return self.k.parse(text)

    @staticmethod
    def and_(a, b):
        return b if a is None else st.Bin('AND', a, b)

    @staticmethod
    def or_(xs):
        if any(x is None for x in xs):
            return None
        out = xs[0]
        for x in xs[1:]:
            out = st.Bin('OR', out, x)
        return out

    def cond(self, pin):
        return 'TRUE' if pin is None else self.E(pin)

    def mat(self, pin):
        if pin is None or isinstance(pin, st.Num) or (isinstance(pin, st.LName) and pin.name in self.mine):
            return pin
        t = self.k.new_temp('vfP')
        self.mine.add(t)
        self.emit(f'#{t} := {self.E(pin)};')
        return st.LName(t)

    def guarded(self, pin, stmts):
        if pin is None:
            self.lines += stmts
        else:
            self.emit(f'IF {self.E(pin)} THEN')
            self.lines += ['    ' + s for s in stmts]
            self.emit('END_IF;')

    @staticmethod
    def effect(x):
        return any(norm_t(el.get('t')) in EFFECTS for el in iter_elements(x))

    def rung(self, r):
        els = list(r.get('elements') or [])
        jump = None
        last = els[-1] if els and isinstance(els[-1], dict) and 'par' not in els[-1] and 'ser' not in els[-1] else None
        if last is not None and norm_t(last.get('t')) in JUMPS:
            jump, els = last, els[:-1]
        pin = self.ser(els, None, jump is not None)
        if jump is not None:
            t = norm_t(jump.get('t'))
            if t == 'RET':
                self.guarded(pin, ['RETURN;'])
            else:
                lab = str(jump.get('label') or '').strip()
                if not lab:
                    raise ValueError(_tr('{t} 缺少跳转标号（label）', t=t))
                if t == 'JMP':
                    self.guarded(pin, [f'GOTO {lab};'])
                elif pin is not None:
                    self.emit(f'IF {self.E(st.Unary("NOT", pin))} THEN')
                    self.emit(f'    GOTO {lab};')
                    self.emit('END_IF;')
        return self.lines

    def ser(self, els, pin, need):
        els = [x for x in els if isinstance(x, (dict, list))]
        for i, x in enumerate(els):
            pin = self.node(x, pin, need or i < len(els) - 1)
        return pin

    def node(self, x, pin, more):
        if isinstance(x, list):
            return self.ser(x, pin, more)
        if 'par' in x:
            return self.par(x['par'] if isinstance(x['par'], list) else [], pin, more)
        if 'ser' in x:
            return self.ser(x['ser'] if isinstance(x['ser'], list) else [], pin, more)
        return self.el(x, pin, more)

    def par(self, branches, pin, more):
        bs = [b if isinstance(b, list) else [b] for b in branches]
        if not bs:
            return pin
        eff = [self.effect(b) for b in bs]
        if any(eff) and (len(bs) > 1 or more):
            pin = self.mat(pin)
        outs = []
        for j, b in enumerate(bs):
            o = self.ser(b, pin, more)
            if more and any(eff[j + 1:]):
                o = self.mat(o)
            outs.append(o)
        return self.or_(outs) if more else None

    def el(self, el, pin, more):
        t = norm_t(el.get('t'))
        if t in ('NO', 'NC'):
            v = self.P(el.get('var'))
            if isinstance(v, st.Num) and v.kind == 'BOOL':
                return pin if bool(v.value) == (t == 'NO') else st.Num(False, 'BOOL')
            return self.and_(pin, v if t == 'NO' else st.Unary('NOT', v))
        if t == 'CMP':
            op = {'GT': '>', 'GE': '>=', 'EQ': '=', 'NE': '<>', 'LT': '<', 'LE': '<=', '==': '=', '!=': '<>'}.get(str(el.get('op') or '').upper(),
                                                                                                         str(el.get('op') or ''))
            return self.and_(pin, st.Bin(op, self.P(el.get('a'), 'a'), self.P(el.get('b'), 'b')))
        if t in ('P', 'N'):
            v = self.P(el.get('var'))
            mem = self.P(el['mem']) if el.get('mem') and str(el['mem']).strip() else self.k.edge_bit()
            pin = self.mat(pin)
            c = self.k.new_temp('vfP')
            self.mine.add(c)
            e = st.Bin('AND', v, st.Unary('NOT', mem)) if t == 'P' else st.Bin('AND', mem, st.Unary('NOT', v))
            self.emit(f'#{c} := {self.E(e)};')
            self.emit(f'{self.E(mem)} := {self.E(v)};')
            return self.and_(pin, st.LName(c))
        if t in ('COIL', 'NCOIL', 'SET', 'RESET'):
            if more:
                pin = self.mat(pin)
            v = self.E(self.P(el.get('var')))
            if t == 'COIL':
                self.emit(f'{v} := {self.cond(pin)};')
            elif t == 'NCOIL':
                self.emit(f'{v} := {"FALSE" if pin is None else self.E(st.Unary("NOT", pin))};')
            else:
                self.guarded(pin, [f'{v} := {"TRUE" if t == "SET" else "FALSE"};'])
            return pin
        if t in ('SR', 'RS'):
            siemens = self.cx.dialect == 'siemens'
            ins = {str(k).upper(): v for k, v in (el.get('in') or {}).items() if v is not None and str(v).strip() != ''}
            if t == 'SR':
                names = ('R1', 'R') if siemens else ('R', 'R1')
            else:
                names = ('S1', 'S') if siemens else ('R1', 'S1')
            other = self.E(self.P(next(ins[k] for k in names if k in ins)))
            var = self.P(el.get('var'))
            vs = self.E(var)
            c = self.cond(pin)
            if (t == 'SR' and siemens) or (t == 'RS' and not siemens):
                first, a1, a2 = other, 'FALSE', 'TRUE'
            elif t == 'RS':
                first, a1, a2 = other, 'TRUE', 'FALSE'
            else:
                first, a1, a2 = c, 'TRUE', 'FALSE'
                c = other
            self.emit(f'IF {first} THEN')
            self.emit(f'    {vs} := {a1};')
            self.emit('ELSE' if c == 'TRUE' else f'ELSIF {c} THEN')
            self.emit(f'    {vs} := {a2};')
            self.emit('END_IF;')
            return var
        if t == 'FB':
            typ = str(el.get('fb') or '').upper()
            typ = st.TYPE_ALIAS.get(typ, typ)
            d = self.cx.defs.get(typ) or {'pin': 'IN', 'pout': 'Q'}
            inst = self.P(el.get('inst'), 'inst')
            if d['pin'] == 'EN':                # EN / ENO 盒子（PID_Compact）：有能流才调用，往后送的还是这条能流
                if more:
                    pin = self.mat(pin)
                parts = []
                for k, v in (el.get('in') or {}).items():
                    if v is not None and str(v).strip() != '':
                        parts.append(f'{d.get("names", {}).get(str(k).upper(), k)} := {self.E(self.P(v))}')
                for k, v in (el.get('out') or {}).items():
                    if v is not None and str(v).strip() != '':
                        parts.append(f'{d.get("names", {}).get(str(k).upper(), k)} => {self.E(self.P(v))}')
                self.guarded(pin, [f'{self.E(inst)}({", ".join(parts)});'])
                return pin
            parts = [f'{d["pin"]} := {self.cond(pin)}']
            for k, v in (el.get('in') or {}).items():
                if str(k).upper() != d['pin'] and v is not None and str(v).strip() != '':
                    parts.append(f'{str(k).upper()} := {self.E(self.P(v))}')
            for k, v in (el.get('out') or {}).items():
                if v is not None and str(v).strip() != '':
                    parts.append(f'{str(k).upper()} => {self.E(self.P(v))}')
            self.emit(f'{self.E(inst)}({", ".join(parts)});')
            return st.Member(inst, d['pout'])
        if t in ('MATH', 'MOVE', 'CONV', 'NORM_X', 'SCALE_X', 'FUNC'):
            if more:
                pin = self.mat(pin)
            self.guarded(pin, [self.box(el, t)])
            return pin
        if t == 'CALL':
            if more:
                pin = self.mat(pin)
            bname = str(el.get('block') or '').strip().strip('"')
            up = bname.upper()
            parts = []
            for key in ('in', 'inout'):
                for k, v in (el.get(key) or {}).items():
                    if v is not None and str(v).strip() != '':
                        parts.append(f'{k} := {self.E(self.P(v))}')
            ret = None
            for k, v in (el.get('out') or {}).items():
                if v is None or str(v).strip() == '':
                    continue
                if str(k).upper() == 'RET_VAL':
                    ret = self.E(self.P(v))
                else:
                    parts.append(f'{k} => {self.E(self.P(v))}')
            if up in self.cx.fcs:
                call = f'"{self.cx.fcs[up]}"({", ".join(parts)})'
            else:
                call = f'{self.E(self.P(el.get("inst"), "inst"))}({", ".join(parts)})'
            self.guarded(pin, [f'{ret} := {call};' if ret else f'{call};'])
            return pin
        raise ValueError(_tr('不认识的梯形图元素类型：{get}', get=el.get('t')))

    def box(self, el, t):
        E, P_ = self.E, self.P
        if t == 'FUNC':
            fn = str(el.get('fn') or '').strip().upper()
            ins = el.get('in')
            if isinstance(ins, list):
                args = ', '.join(E(P_(v)) for v in ins)
            else:
                args = ', '.join(f'{str(k).upper()} := {E(P_(v))}' for k, v in (ins or {}).items() if v is not None and str(v).strip() != '')
            out = el.get('out')
            if fn in BLK_FUNCS:
                outs = out.items() if isinstance(out, dict) else ([('OUT', out)] if out not in (None, '') else [])
                args = ', '.join([a for a in [args] if a] + [f'{str(k).upper()} => {E(P_(v))}' for k, v in outs if v not in (None, '')])
                return f'{fn}({args});'
            if out in (None, ''):
                return f'{fn}({args});'
            return f'{E(P_(out))} := {fn}({args});'
        out = E(P_(el.get('out'), 'out'))
        if t == 'MATH':
            op = {'ADD': '+', 'SUB': '-', 'MUL': '*', 'DIV': '/', 'MOD': 'MOD'}.get(str(el.get('op') or '').upper(), str(el.get('op') or ''))
            return f'{out} := {E(st.Bin(op, P_(el.get("a"), "a"), P_(el.get("b"), "b")))};'
        if t == 'MOVE':
            return f'{out} := {E(P_(el.get("in"), "in"))};'
        if t in ('NORM_X', 'SCALE_X'):
            return f'{out} := {t}(MIN := {E(P_(el.get("min"), "min"))}, VALUE := {E(P_(el.get("value"), "value"))}, MAX := {E(P_(el.get("max"), "max"))});'
        src_t = str(el.get('from') or '').strip().upper()
        dst_t = str(el.get('to') or '').strip().upper()
        fn = f'{src_t}_TO_{dst_t}' if src_t and dst_t else f'TO_{dst_t}' if dst_t else 'CONVERT'
        return f'{out} := {fn}({E(P_(el.get("in"), "in"))});'


# ---------------------------------------------------------------- 文件
def _deps(k, cx):
    out = set()
    for r in k.rows:
        for w in re.findall(r'[A-Za-z_]\w*', str(r.get('type') or '')):
            if w.upper() in cx.blocks:
                out.add(w.upper())
    if k.ld is not None:
        for el in iter_elements([r.get('elements') or [] for r in k.ld.get('rungs') or [] if isinstance(r, dict)]):
            if norm_t(el.get('t')) == 'CALL' and el.get('block'):
                out.add(_tname(el['block']).upper())
    else:
        for w in re.findall(r'[A-Za-z_]\w*', k.body or ''):
            if w.upper() in cx.blocks and w.upper() != k.name.upper():
                out.add(w.upper())
    return out - {k.name.upper()}


def _order(ks, cx):
    """被调用的块在前（有环时按原来的顺序）。"""
    by = {k.name.upper(): k for k in ks}
    deps = {k.name.upper(): {d for d in _deps(k, cx) if d in by} for k in ks}
    out, done = [], set()

    def visit(u, path):
        if u in done or u in path:
            return
        path.add(u)
        for d in sorted(deps[u], key=lambda x: [k.name.upper() for k in ks].index(x)):
            visit(d, path)
        path.discard(u)
        done.add(u)
        out.append(by[u])
    for k in ks:
        visit(k.name.upper(), set())
    return out


def _io_type(r):
    t = str(r.get('type') or '').strip()
    if t:
        return t
    na = st.norm_addr(str(r.get('addr') or ''))
    return {'X': 'BOOL', 'B': 'BYTE', 'W': 'INT', 'D': 'DINT'}.get(na[2] if na else 'X', 'BOOL')


def _tag_rows(proj, io, cx, extra):
    """变量表的行（不含 I/O 表的行）：[名, 表, 类型, 地址, 注释]。
    和 I/O 表同名的变量不再写（I/O 表里已经有；编程软件导入时同名变量报"对象已存在"，导回时也按 I/O 表算），同名的只留第一个。"""
    seen = {str(r.get('name')).upper() for r in io or [] if isinstance(r, dict)}
    rows = []
    for t in list(proj.get('tags') or []) + extra:
        if not isinstance(t, dict) or not t.get('name'):
            continue
        n = _tname(t['name'])
        if n.upper() in seen:
            continue
        seen.add(n.upper())
        rows.append([n, str(t.get('table') or DEFAULT_TABLE), cx.tia_type(t.get('type') or 'Bool'),
                     T.tia_addr(t.get('addr')) if t.get('addr') else '', str(t.get('comment') or '')])
    return rows


def _xlsx(io_rows, rows, cx):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = TAG_SHEET
    ws.append(list(TAG_COLS))
    for r in io_rows:
        ws.append([str(r['name']), IO_TABLE, cx.tia_type(_io_type(r)), T.tia_addr(r.get('addr')) if r.get('addr') else '',
                   str(r.get('comment') or ''), 'True', 'True', 'True', '', ''])
    for r in rows:
        ws.append(r + ['True', 'True', 'True', '', ''])
    uc = wb.create_sheet('User Constants')
    uc.append(['Name', 'Path', 'Data Type', 'Value', 'Comment'])
    buf = _io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _io_csv(io, cx):
    buf = _io.StringIO()
    w = csv.writer(buf, lineterminator='\r\n')
    w.writerow(['Name', 'Direction', 'Address', 'S7 address', 'Data type', 'Component', 'Signal', 'Contact', 'Comment'])
    for r in io:
        w.writerow([r.get('name'), r.get('dir'), r.get('addr') or '', T.tia_addr(r.get('addr')) if r.get('addr') else '', cx.tia_type(_io_type(r)),
                    r.get('comp') or '', r.get('signal') or '', (r.get('contact') or 'NO') if str(r.get('dir')) == 'in' else '', r.get('comment') or ''])
    return buf.getvalue().encode('utf-8-sig')


def _readme(name, files, notes, cyclic=()):
    L = [_tr('{name}：SCL 导出（西门子编程软件的外部源文件）', name=name), '',
         _tr('注意：文件按西门子编程软件的外部源文件格式写，用到的指令和写法没有全部在西门子编程软件里实测过，导入后请先检查编译结果。'), '',
         _tr('文件：'),
         '  Sources/1_UDT/*.udt      ' + _tr('数据类型（UDT）'),
         '  Sources/2_FB_FC/*.scl    ' + _tr('功能块和函数（文件名前面的序号 = 生成顺序，被调用的在前）'),
         '  Sources/3_DB/*.db        ' + _tr('数据块（全局 / 背景）'),
         '  Sources/4_OB/*.scl       ' + _tr('组织块（第一行注释 // OB<n> 是 OB 编号）'),
         '  PLC_Tags.xlsx            ' + _tr('PLC 变量表（西门子编程软件的导入格式，I/O 表在 VF_IO 表里）'),
         '  IO_map.csv               ' + _tr('I/O 对照表：名字、地址、接到哪个设备'),
         '  vfproject.json           ' + _tr('给本软件导入用的清单（不要删，删了改成按 SCL 解析）'), '',
         _tr('导入西门子编程软件的步骤：'),
         # 7.0.3：组态了输入模块的地址每个周期被模块覆盖（一直是 0），网络写进去的输入收不到；只有 CPU 时写进去的输入留得住
         '  1. ' + _tr('新建项目，只添加 CPU，型号和本项目一样（用仿真器时选 S7-1500 系列）。'
                       '不要加 I/O 模块：本软件通过网络读写 I/Q 区，组态了输入模块的地址每个周期会被模块的值覆盖，'
                       '程序收不到本软件写的输入。'),
         '  2. ' + _tr('PLC 变量 → 导入：选 PLC_Tags.xlsx。说文件里没有版本号的警告可以不管；'
                       'I/O 变量进 VF_IO 表，其余进 Default tag table 表（中文界面会因此多出一张表，不影响）。'),
         '  3. ' + _tr('外部源文件 → 添加新的外部文件：把 Sources 下的文件都加进来'
                       '（对话框一次只能选一个文件夹里的文件：逐个文件夹进去，全选，打开）。')]
    n = 4
    if cyclic:                 # 从源生成循环中断 OB 得到的是程序循环 OB123；先手动建好同名 OB，再生成就保留编号和周期
        L += [f'  {n}. ' + _tr('（有循环中断 OB，先做这一步）程序块 → 添加新块 → 组织块 → 循环中断（中文界面这里也写英文 Cyclic interrupt）：'
                               '名称改成下面列的名字，编号和循环时间也照下面填（循环时间的单位是 µs）。'
                               '要先建好再从源生成：不先建，从源生成出来的是程序循环 OB（OB123）。')]
        L += ['      ' + _tr('{name}：OB{n}，循环时间 {ms} ms（填 {us} µs）', name=nm, n=num, ms=ms, us=ms * 1000) for nm, num, ms in cyclic]
        n += 1
    L += [f'  {n}. ' + _tr('按 1_UDT、2_FB_FC（按序号）、3_DB、4_OB 的顺序，一个文件夹一个文件夹地右键 → 从源生成块'
                           '（全选一起生成会按文件名的顺序生成，用到的数据块还没生成就报错；提示“块可能会覆盖”点确定）。'),
          f'  {n + 1}. ' + _tr('编译下载前检查每个 OB 的编号和类型（.scl 源文件的 OB 编号和循环时间写在第一行的注释里）。'
                               '编译时说组态的硬件里没有用到的输入输出，是因为没加 I/O 模块，不用管。'), '']
    L += [
         _tr('说明：'),
         '  - ' + _tr('梯形图块导出成 SCL（西门子编程软件不能从文本导入梯形图）；临时变量 vfP<n> 存能流，vfEdge<n> 是沿存储位。'),
         '  - ' + _tr('西门子的 OB 没有静态变量：OB 里的静态变量放到全局数据块 <OB>_Data，功能块实例（包括定时器、计数器）放到同名背景数据块。'),
         '  - ' + _tr('导回本软件：直接导入这个 zip。没改过的文件原样还原（梯形图还是梯形图），改过的 .scl 文件按 SCL 读进来。'), '']
    if notes:
        L += [_tr('导出时的提示：')] + ['  - ' + x for x in notes] + ['']
    L += [_tr('导出时间：{t}', t=time.strftime('%Y-%m-%d %H:%M:%S'))]
    return '\r\n'.join(L) + '\r\n'


def export_files(project, io=None, name=None):
    """项目（或 6.0 程序）→ {路径: bytes}。不改传进来的项目；不会因为程序有错就失败（有问题的地方写进 README 的提示）。"""
    proj = P.normalize(project if P.is_project(project) else P.from_program(project or {}))
    io = [r for r in io or [] if isinstance(r, dict) and r.get('name')]
    cx = _Ctx(proj, io)
    ks = [_Blk(cx, b) for b in P.blocks_of(proj) if str(b.get('kind') or '').upper() in UNIT_HDR]
    for k in ks:
        k.plan()
    texts = {}
    for k in ks:
        texts[id(k)] = k.text()
    files, entries, notes = {}, [], []
    for u in proj.get('udts') or []:
        if isinstance(u, dict) and u.get('name'):
            path = f'Sources/1_UDT/{_tname(u["name"])}.udt'
            txt = udt_text(u, cx)
            files[path] = txt
            entries.append({'path': path, 'kind': 'udt', 'name': _tname(u['name']), 'sha': text_sha(txt), 'object': u})
    code = _order([k for k in ks if k.kind != 'OB'], cx)
    for i, k in enumerate(code):
        path = f'Sources/2_FB_FC/{i + 1:02d}_{k.name}.scl'
        files[path] = texts[id(k)]
        entries.append({'path': path, 'kind': 'block', 'name': k.name, 'sha': text_sha(texts[id(k)]), 'object': k.b})
    for d in proj.get('dbs') or []:
        if isinstance(d, dict) and d.get('name'):
            path = f'Sources/3_DB/{_tname(d["name"])}.db'
            txt = db_text(_tname(d['name']), [v for v in d.get('vars') or [] if isinstance(v, dict) and v.get('name')], cx,
                          d.get('optimized') is not False, d.get('of') if str(d.get('kind') or '').lower() == 'instance' else None, d.get('comment'),
                          bool(d.get('retain')))
            files[path] = txt
            entries.append({'path': path, 'kind': 'db', 'name': _tname(d['name']), 'sha': text_sha(txt), 'object': d})
    extra_tags = []
    for k in ks:
        if k.kind != 'OB':
            continue
        data = []
        if k.data_db:
            path = f'Sources/3_DB/{k.data_db}.db'
            files[path] = db_text(k.data_db, k.statics_out, cx, comment=_tr('{ob} 的静态变量（西门子的 OB 没有静态变量）', ob=k.name))
            data.append(path)
        for db, fb, _r in k.inst_dbs:
            path = f'Sources/3_DB/{db}.db'
            files[path] = db_text(db, [], cx, of=fb, comment=_tr('{ob} 的静态变量 {v}', ob=k.name, v=_r['name']))
            data.append(path)
        for path in data:
            entries.append({'path': path, 'kind': 'ob_data', 'name': posixpath.basename(path)[:-3], 'ob': k.name, 'sha': text_sha(files[path])})
        extra_tags += k.tags_out
        path = f'Sources/4_OB/{k.name}.scl'
        files[path] = texts[id(k)]
        entries.append({'path': path, 'kind': 'block', 'name': k.name, 'sha': text_sha(texts[id(k)]), 'object': k.b, 'data_files': data})
    if cx.edge_db:
        path = f'Sources/3_DB/{cx.edge_db}.db'
        files[path] = db_text(cx.edge_db, cx.edge_rows, cx, comment=_tr('函数里沿触点的沿存储位'))
        entries.append({'path': path, 'kind': 'ob_data', 'name': cx.edge_db, 'ob': None, 'sha': text_sha(files[path])})
    for k in ks:
        notes += k.warn
    tag_rows = _tag_rows(proj, io, cx, extra_tags)
    files['PLC_Tags.xlsx'] = _xlsx(io, tag_rows, cx)
    files['IO_map.csv'] = _io_csv(io, cx)
    title = name or (proj.get('legacy') or {}).get('name') or 'PLC'
    cyclic = [(k.name, k.number, int(k.b.get('cycle_ms') or 100)) for k in ks if k.kind == 'OB' and k.number in P.CYCLIC_OBS]
    files['README.txt'] = _readme(title, files, notes, cyclic)
    man = {'format': FORMAT, 'version': VERSION, 'generator': 'VirtualFactory', 'verified_s7': False,
           'exported_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'project_hash': P.project_hash(proj),
           'project': {k: v for k, v in proj.items() if k not in ('blocks', 'dbs', 'udts', 'tags')},
           'tags': proj.get('tags') or [], 'tags_sha': _rows_sha(_tag_rows(proj, io, cx, [])),
           'order': {'blocks': [str(b.get('name')) for b in P.blocks_of(proj)], 'dbs': [str(d.get('name')) for d in proj.get('dbs') or [] if isinstance(d, dict)],
                     'udts': [str(u.get('name')) for u in proj.get('udts') or [] if isinstance(u, dict)]},
           'ob_tags': [{'name': t['name'], 'ob': t['table'][:-5], 'tag': {k: v for k, v in t.items() if v not in ('', None)}} for t in extra_tags],
           'io': [r.get('name') for r in io], 'files': entries, 'notes': notes}
    files[MANIFEST] = json.dumps(man, ensure_ascii=False, indent=1)
    return {p: _encode(p, v) for p, v in files.items()}


def _encode(path, v):
    """源文件和 README 带 BOM：西门子编程软件见到 BOM 才按 UTF-8 读，没有 BOM 按系统代码页（中文 Windows 是 GBK）读，
    中文注释和标题会乱码，乱码还会吞掉后面的引号或注释结尾（2026-12-11 在 PLCSIM Advanced 实测）。清单 json 不带。"""
    if not isinstance(v, str):
        return v
    return v.encode('utf-8-sig' if path.lower().endswith(('.scl', '.db', '.udt', '.txt')) else 'utf-8')


def export_zip(project, io=None, name=None):
    files = export_files(project, io, name)
    buf = _io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for p, data in files.items():
            z.writestr(p, data)
    return buf.getvalue()


# ================================================================ 导入
def _decode(data):
    if isinstance(data, str):
        return data
    for enc in ('utf-8-sig', 'gb18030', 'latin-1'):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode('utf-8', 'replace')


def read_zip(data):
    """zip → {路径: bytes}（跳过目录、__MACOSX；最多 MAX_FILES 个文件、解压后最多 MAX_BYTES）。"""
    out, total = {}, 0
    try:
        z = zipfile.ZipFile(_io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError(_tr('不是 zip 文件'))
    for info in z.infolist():
        if info.is_dir() or '__MACOSX' in info.filename:
            continue
        total += info.file_size
        if len(out) >= MAX_FILES or total > MAX_BYTES:
            raise ValueError(_tr('压缩包太大（最多 {n} 个文件、{m} MB）', n=MAX_FILES, m=MAX_BYTES // 1024 // 1024))
        out[info.filename] = z.read(info)
    return out


def _tag_rows_xlsx(data):
    from openpyxl import load_workbook
    wb = load_workbook(_io.BytesIO(data), read_only=True, data_only=True)
    ws = wb[TAG_SHEET] if TAG_SHEET in wb.sheetnames else wb.worksheets[0]
    it = ws.iter_rows(values_only=True)
    head = [str(x or '').strip() for x in next(it, [])]
    col = {h.lower(): i for i, h in enumerate(head)}

    def g(row, name):
        i = col.get(name.lower())
        v = row[i] if i is not None and i < len(row) else None
        return '' if v is None else str(v).strip()
    rows = []
    for row in it:
        if not row or not g(row, 'Name'):
            continue
        rows.append([g(row, 'Name'), g(row, 'Path') or DEFAULT_TABLE, g(row, 'Data Type') or 'Bool', g(row, 'Logical Address'), g(row, 'Comment')])
    return rows


def _ob_marker(header):
    m = re.search(r'(?im)^\s*//\s*OB\s*(\d+)\b(?:[^\n]*?\bcycle\s+(\d+)\s*ms)?', header or '')
    return (int(m.group(1)), int(m.group(2)) if m.group(2) else None) if m else (None, None)


def _header_comment(header):
    out = []
    for x in (header or '').split('\n')[1:]:
        m = re.match(r'^\s*//\s?(.*)$', x)
        if m and not re.match(r'^\s*OB\s*\d+\b', m.group(1)):
            out.append(m.group(1).rstrip())
    return '\n'.join(out).strip('\n')


def _units_of(text):
    """一个源文件 → [(单元, 位置信息)]。"""
    units = st.parse_units(text)
    spans = unit_spans(text)
    return list(zip(units, spans))


def _obj_of(u, sp, known_types):
    """解析出来的单元 → ('block' | 'db' | 'udt', 对象)。"""
    def fix(row):
        t = row.get('type') or ''
        up = t.strip().upper()
        if up in known_types:
            row['type'] = '"' + known_types[up] + '"'
        return row
    if u.kind == 'TYPE':
        members = [fix(row_of_decl(d, section=False)) for d in (u.type.members if u.type is not None and u.type.members else [])]
        return 'udt', {'name': u.name, 'comment': _header_comment(sp['header']), 'members': members}
    if u.kind == 'DB':
        d = {'name': u.name, 'number': 0, 'kind': 'instance' if u.of else 'global'}
        if u.of:
            of = _tname(u.of)
            d['of'] = st.TYPE_ALIAS.get(of.upper(), known_types.get(of.upper(), of))
            if of.upper() in GENERIC_INST and of.upper() not in known_types:
                d['_generic'] = GENERIC_INST[of.upper()]
        else:
            rows = [fix(row_of_decl(x, section=False)) for x in u.decls]
            by = {r['name'].upper(): r for r in rows}
            for a in u.inits or []:
                if isinstance(a, st.Assign) and isinstance(a.target, (st.Name, st.LName)) and a.target.name.upper() in by:
                    by[a.target.name.upper()]['init'] = init_text(a.value)
            d['vars'] = rows
            if u.optimized is False:
                d['optimized'] = False
                if u.retain is not False:
                    d['retain'] = True          # 标准访问的数据块：没有 NON_RETAIN 就是保持型（和西门子编程软件一样）
        cm = _header_comment(sp['header'])
        if cm:
            d['comment'] = cm
        return 'db', d
    rows = [fix(row_of_decl(x)) for x in u.decls]
    b = {'name': u.name, 'kind': u.kind, 'number': 0, 'lang': 'SCL', 'title': u.title or '', 'comment': _header_comment(sp['header']),
         'vars': rows, 'source': _dedent(sp['body'])}
    if u.kind == 'FC':
        b['ret'] = type_text(u.ret) if u.ret is not None else 'Void'
    if u.kind == 'OB':
        num, cyc = _ob_marker(sp['header'])
        if num:
            b['number'] = num
        if cyc:
            b['cycle_ms'] = cyc
    return 'block', b


def _infer_generic(objs, warnings):
    """IEC_TIMER / IEC_COUNTER 类型的数据块：看程序里怎么调用（"TM".TOF(…)）定是哪种定时器、计数器；没调用的按 TON / CTU。"""
    gen = [d for d in objs['db'] if d.get('_generic')]
    if not gen:
        return
    srcs = [b.get('source') for b in objs['block'] if isinstance(b.get('source'), str)]
    for d in gen:
        allowed = d.pop('_generic')
        pat = re.compile('"' + re.escape(_tname(d['name'])) + r'"\s*\.\s*(\w+)\s*\(', re.I)
        hits = sorted({m.group(1).upper() for x in srcs for m in pat.finditer(x)} & set(allowed))
        if hits:
            d['of'] = hits[0]
        if len(hits) > 1:
            warnings.append({'file': '', 'msg': _tr('数据块 {db} 被当成几种指令调用（{kinds}），按 {first} 导入',
                                                   db=d['name'], kinds=', '.join(hits), first=hits[0])})


def import_files(files, io=None, base=None):
    """导出包（或几个 SCL 源文件）→ 项目。files：{路径: bytes | str}。base：没有清单时并进去的项目（None = 新的西门子写法项目）。"""
    from .program import compile_program
    io = [r for r in io or [] if isinstance(r, dict) and r.get('name')]
    texts, xlsx, man, report, errors, warnings = {}, None, None, [], [], []
    xmls = {}
    for path, data in (files or {}).items():
        p = str(path).replace('\\', '/')
        low = p.lower()
        if low.endswith('/') or '__macosx' in low:
            continue
        if low.endswith('.xlsx'):
            xlsx = data if isinstance(data, (bytes, bytearray)) else None
            continue
        if posixpath.basename(low) == MANIFEST:
            try:
                m = json.loads(_decode(data))
                if isinstance(m, dict) and m.get('format') == FORMAT:
                    man = m
                else:
                    warnings.append({'file': p, 'msg': _tr('{f} 不是本软件导出的清单，按 SCL 解析', f=p)})
            except ValueError:
                warnings.append({'file': p, 'msg': _tr('{f} 读不出来，按 SCL 解析', f=p)})
            continue
        if low.endswith(('.scl', '.db', '.udt', '.st')):
            texts[p] = _decode(data)
        elif low.endswith('.xml'):
            xmls[p] = _decode(data)
        elif not low.endswith(('.txt', '.csv', '.md')):
            report.append({'file': p, 'how': 'skipped', 'units': []})
    entries = (man or {}).get('files') or []

    def find_entry(p):
        b = posixpath.basename(p).lower()
        for e in entries:
            ep = str(e.get('path') or '')
            if ep == p or p.endswith('/' + ep) or posixpath.basename(ep).lower() == b:
                return e
        return None
    for p, txt in xmls.items():     # 梯形图版导出包里的块文件（7.1）：没改过的按清单原样还原；不解析 SimaticML
        e = find_entry(p)
        if e is not None and e.get('sha') == text_sha(txt):
            texts[p] = txt
            continue
        report.append({'file': p, 'how': 'skipped', 'units': []})
        if e is not None or 'SW.Blocks.' in txt:
            warnings.append({'file': p, 'msg': _tr('{f} 是梯形图块文件（XML），只有和导出时完全一样（连同它的数据块）才能导回来；'
                                                       '在西门子编程软件里改过的梯形图块，请在本软件里照着改一遍（那边不能把梯形图块生成 SCL 源文件）', f=p)})
    exact = {}
    for p, txt in texts.items():
        e = find_entry(p)
        if e is not None and e.get('sha') == text_sha(txt):
            exact[p] = e
    exact_paths = {e['path'] for e in exact.values()}
    for p, e in list(exact.items()):
        if e.get('kind') == 'block' and e.get('data_files') and not all(df in exact_paths for df in e['data_files']):
            del exact[p]
    ob_ok = {e['name'] for e in exact.values() if e.get('kind') == 'block'}
    for p, e in list(exact.items()):
        if e.get('kind') == 'ob_data' and e.get('ob') is not None and e['ob'] not in ob_ok:
            del exact[p]
        elif e.get('kind') == 'ob_data' and e.get('ob') is None and not all(x.get('kind') != 'block' or x['name'] in ob_ok for x in entries):
            del exact[p]
    for p in [p for p in texts if p in xmls and p not in exact]:     # 块文件本身没改、它的数据块改过
        del texts[p]
        report.append({'file': p, 'how': 'skipped', 'units': []})
        warnings.append({'file': p, 'msg': _tr('{f} 是梯形图块文件（XML），只有和导出时完全一样（连同它的数据块）才能导回来；'
                                                       '在西门子编程软件里改过的梯形图块，请在本软件里照着改一遍（那边不能把梯形图块生成 SCL 源文件）', f=p)})
    objs = {'block': [], 'db': [], 'udt': []}
    known = {}
    parsed = []
    for p, txt in texts.items():
        if p in exact:
            e = exact[p]
            if e.get('kind') in objs:
                objs[e['kind']].append(copy.deepcopy(e['object']))
                report.append({'file': p, 'how': 'exact', 'units': [e['name']]})
            else:
                report.append({'file': p, 'how': 'exact', 'units': []})
            continue
        try:
            us = _units_of(txt)
            if not us:
                raise st.StError(_tr('文件里没有 FUNCTION_BLOCK、FUNCTION、ORGANIZATION_BLOCK、DATA_BLOCK 或 TYPE'), 1, 1)
            parsed.append((p, us))
            for u, _sp in us:
                if u.kind in ('FB', 'TYPE'):
                    known[u.name.upper()] = u.name
        except st.StError as ex:
            errors.append({'file': p, 'line': ex.line, 'col': ex.col, 'msg': ex.msg})
            report.append({'file': p, 'how': 'error', 'units': []})
    for o in objs['block']:
        if str(o.get('kind')).upper() == 'FB':
            known[_tname(o.get('name')).upper()] = _tname(o.get('name'))
    for o in objs['udt']:
        known[_tname(o.get('name')).upper()] = _tname(o.get('name'))
    for p, us in parsed:
        names = []
        for u, sp in us:
            kind, o = _obj_of(u, sp, known)
            objs[kind].append(o)
            names.append(u.name)
        report.append({'file': p, 'how': 'parsed', 'units': names})
    _infer_generic(objs, warnings)
    # 项目骨架
    if man:
        mp = man.get('project') if isinstance(man.get('project'), dict) else {}
        proj = dict(copy.deepcopy(mp), tags=[], udts=[], blocks=[], dbs=[])
        proj.setdefault('dialect', 'siemens')
        mode = 'replace'
    elif base is not None:
        proj = P.normalize(base if P.is_project(base) else P.from_program(base))
        mode = 'merge'
    else:
        proj = P.normalize({'format': P.FORMAT, 'dialect': 'siemens', 'blocks': []})
        mode = 'new'
    # 编号：清单 → base 里同名的 → OB 注释 / 常见名字 → 空闲号
    old = {}
    for e in entries:
        o = e.get('object')
        if isinstance(o, dict) and e.get('kind') in ('block', 'db'):
            old[(e['kind'], _tname(o.get('name')).upper())] = o
    if mode == 'merge':
        for b in P.blocks_of(proj):
            old.setdefault(('block', _tname(b.get('name')).upper()), b)
        for d in proj.get('dbs') or []:
            old.setdefault(('db', _tname(d.get('name')).upper()), d)
    for b in objs['block']:
        if not P._num(b.get('number')):
            o = old.get(('block', _tname(b['name']).upper()))
            if o and str(o.get('kind')).upper() == b['kind']:
                b['number'] = P._num(o.get('number'))
                if o.get('cycle_ms') and not b.get('cycle_ms'):
                    b['cycle_ms'] = o['cycle_ms']
    for d in objs['db']:
        if not P._num(d.get('number')):
            o = old.get(('db', _tname(d['name']).upper()))
            if o:
                d['number'] = P._num(o.get('number'))
    # 放进项目（并入时同名替换）
    def put(lst, o, key='name'):
        up = _tname(o.get(key)).upper()
        for i, x in enumerate(lst):
            if isinstance(x, dict) and _tname(x.get(key)).upper() == up:
                lst[i] = o
                return
        lst.append(o)
    for o in objs['udt']:
        put(proj['udts'], o)
    for o in objs['block']:
        put(proj['blocks'], o)
    for o in objs['db']:
        put(proj['dbs'], o)
    if man:
        order = man.get('order') or {}
        for key, lst in (('blocks', proj['blocks']), ('dbs', proj['dbs']), ('udts', proj['udts'])):
            idx = {str(n).upper(): i for i, n in enumerate(order.get(key) or [])}
            lst.sort(key=lambda x: idx.get(_tname(x.get('name')).upper(), 10 ** 6))
    _numbers(proj)
    # 变量表。OB 里带地址的变量导出时放在变量表里（<OB>_Vars 表）：OB 原样还原时它们还在 OB 里，不再算变量表的
    ionames = {str(r['name']).upper() for r in io}
    blk_ok = {_tname(e['name']).upper() for e in exact.values() if e.get('kind') == 'block'}
    ob_tags = {str(t.get('name')).upper(): t for t in (man or {}).get('ob_tags') or [] if isinstance(t, dict)}
    moved = [copy.deepcopy(t['tag']) for t in ob_tags.values() if str(t.get('ob') or '').upper() not in blk_ok and isinstance(t.get('tag'), dict)]
    man_tags = copy.deepcopy((man or {}).get('tags') or [])
    if xlsx is not None:
        try:
            rows_all = [r for r in _tag_rows_xlsx(xlsx) if r[1] != IO_TABLE and r[0].upper() not in ionames]
            rows = [r for r in rows_all if r[0].upper() not in ob_tags]
            if man and man.get('tags_sha') == _rows_sha(rows):
                proj['tags'] = man_tags + moved
            else:
                keep = [r for r in rows_all if r[0].upper() not in ob_tags or str(ob_tags[r[0].upper()].get('ob') or '').upper() not in blk_ok]
                tags = [_tag_of_row(r) for r in keep]
                proj['tags'] = tags if mode != 'merge' else _merge_tags(proj.get('tags') or [], tags)
        except Exception as ex:                                  # noqa: BLE001
            warnings.append({'file': 'PLC_Tags.xlsx', 'msg': _tr('变量表读不出来：{msg}', msg=str(ex)[:200])})
            if man:
                proj['tags'] = man_tags + moved
    elif man:
        proj['tags'] = man_tags + moved
    if man:
        missing = [e['path'] for e in entries if e.get('kind') in ('block', 'db', 'udt') and not any(r['file'] == e['path'] or r['file'].endswith('/' + e['path'])
                                                                                                     or posixpath.basename(r['file']) == posixpath.basename(e['path'])
                                                                                                     for r in report)]
        for p in missing:
            warnings.append({'file': p, 'msg': _tr('导出包里少了 {f}，这个块没有导入', f=p)})
    proj = P.normalize(proj)
    target = P.to_program(proj) if P.is_legacy(proj) else proj
    c = compile_program(target, io)
    all_exact = man is not None and all(r['how'] == 'exact' for r in report if r['file'] in texts)
    cerr = c.errors
    if errors:              # 有文件没解析出来，它里面的块就没导入："没有 OB1"只是这个错误的后果，不再单独报
        no_ob1 = _tr('项目里没有主程序 OB1（每个项目都要有一个 OB1）')
        cerr = [e for e in cerr if e.get('msg') != no_ob1]
    return {'ok': not errors and c.ok, 'errors': errors + [dict(e, compile=True) for e in cerr], 'warnings': warnings + list(c.warnings),
            'project': proj, 'project_hash': P.project_hash(proj), 'files': sorted(report, key=lambda r: r['file']), 'exact': all_exact, 'mode': mode,
            'compile': {'ok': c.ok, 'errors': c.errors}, 'verified_s7': False}


def _tag_of_row(r):
    name, table, typ, addr, cm = r
    t = {'name': name, 'type': st.TYPE_ALIAS.get(typ.upper(), typ)}
    if table and table != DEFAULT_TABLE:
        t['table'] = table
    if addr:
        t['addr'] = addr
    if cm:
        t['comment'] = cm
    return t


def _merge_tags(old, new):
    out = [t for t in old if isinstance(t, dict)]
    for t in new:
        for i, x in enumerate(out):
            if _tname(x.get('name')).upper() == t['name'].upper():
                out[i] = t
                break
        else:
            out.append(t)
    return out


def _numbers(proj):
    """没有编号的块 / 数据块：OB 按名字猜（Main → 1、Startup → 100），其余用空闲号。"""
    blocks = P.blocks_of(proj)
    used = {}
    for b in blocks:
        n = P._num(b.get('number'))
        if n:
            used.setdefault(b['kind'], set()).add(n)
    for b in blocks:
        if P._num(b.get('number')):
            continue
        k = b['kind']
        nums = used.setdefault(k, set())
        n = 0
        if k == 'OB':
            nm = _tname(b.get('name')).upper()
            if 1 not in nums and (nm in ('MAIN', 'OB1') or 'MAIN' in nm or 'CYCLE' in nm):
                n = 1
            elif 100 not in nums and ('STARTUP' in nm or nm == 'OB100'):
                n = 100
            elif 1 not in nums:
                n = 1
            else:
                n = next((x for x in range(30, 39) if x not in nums), 0)
                if n:
                    b.setdefault('cycle_ms', 100)
        if not n:
            n = 1
            while n in nums:
                n += 1
        b['number'] = n
        nums.add(n)
    dn = {P._num(d.get('number')) for d in proj.get('dbs') or [] if isinstance(d, dict)}
    for d in proj.get('dbs') or []:
        if isinstance(d, dict) and not P._num(d.get('number')):
            n = 1
            while n in dn:
                n += 1
            d['number'] = n
            dn.add(n)


def import_zip(data, io=None, base=None):
    return import_files(read_zip(data), io, base)
