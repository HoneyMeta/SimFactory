"""程序 / 项目 → 编译结果。

6.0 程序 = {"id","name","lang":"LD"|"ST","vars":[…],"source": ST 文本 或 LD JSON}；7.0 项目（plc/project.py）有多个块、数据块、UDT、变量表。
6.0 程序按"只有 OB1 的项目"编译，结果和 6.0 一样（全局变量、行号、哈希、报错格式都不变）。

变量来源（按优先级）：块接口 vars 表、SCL 源程序里的 VAR 段、控制单元的 I/O 表（自动成为全局变量，名字就是 I/O 名）、项目变量表、数据块。
OB1 的静态变量是全局变量（6.0 的程序变量）；FB 的参数和静态变量在实例里；FC 的参数和临时变量每次调用新建。
LD 里用到但没声明的功能块实例会自动声明（和博途放功能块时自动建背景数据一样）。
"""
from ..i18n import _tr
import copy
import json
import re

from . import project as P
from . import st
from .addr import parse as parse_addr
from .compiler import (MAX_DEPTH, BlockC, CompileError, Ctx, Emitter, Mem, Sym, TypeReg, UserFB, UserFC, _struct_of, const_value, finalize,
                       img_acc, is_array, is_struct, is_ufb, layout_struct, parse_type, sym_getter, sym_setter, tname, wrapper, zero)
from .fb import FBInst
from .ld import compile_ld, fb_instances, iter_elements
from .project import program_hash

IDENT = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
CYCLIC = range(30, 39)
ELEM_IMMUTABLE = (bool, int, float, str, type(None))


def blank_program(lang='LD', name='主程序'):
    return {'id': 'main', 'name': name, 'lang': lang, 'vars': [],
            'source': {'rungs': [{'comment': '', 'elements': []}]} if lang == 'LD' else 'PROGRAM Main\nVAR\nEND_VAR\n\nEND_PROGRAM\n'}


class Compiled:
    def __init__(self):
        self.ok = False
        self.errors, self.warnings = [], []
        self.code = ()
        self.syms: list[Sym] = []          # 全局符号（I/O、变量表、OB1 变量、数据块、背景数据）
        self.lang = 'ST'
        self.lines = []          # OB1 可以设断点的行（LD：梯级号+1）
        self.rungs = 0
        self.hash = ''
        self.program = None      # 编译时的程序（6.0 视图：OB1；LD 已补齐元素 id）
        self.used_addrs = {}
        self.in_map, self.out_map = [], []
        self.xref = {}
        # 7.0
        self.legacy = True       # 编译的是 6.0 程序（结果不带块信息）
        self.project = None      # 规整后的项目（LD 已补齐元素 id）
        self.project_hash = ''
        self.blocks = {}         # 大写块名 → BlockC
        self.main = None         # OB1
        self.startup = []        # OB100
        self.cyclic = []         # [(BlockC, 周期微秒)]
        self.dialect = 'iec'
        self.nostop = False
        self.device = None
        self.reg = None
        self.keymap = {}         # 存储键 → 全局符号（含程序里直接用到的地址）
        self.dbs = []            # [{name, number, kind, optimized, size, of}]
        self.retain_members = {}  # 全局符号键 → [保持型成员名]（优化 DB）
        self.statics = []        # 其它 OB 的静态变量（全局存放，键 块名:变量名）
        self.ctx = None          # 编译用的全局上下文（在线监视按路径取值时编译表达式用）

    # ------------------------------------------------------------ 结果
    def result(self):
        r = {'ok': self.ok, 'errors': self.errors, 'warnings': self.warnings, 'lang': self.lang, 'hash': self.hash, 'xref': self.xref,
             'lines': self.lines, 'rungs': self.rungs,
             'symbols': [sym_info(s) for s in self.syms]}
        if not self.legacy:
            r['dialect'] = self.dialect
            r['project_hash'] = self.project_hash
            r['blocks'] = {b.name: {'kind': b.kind, 'number': b.number, 'lang': 'LAD' if b.lang == 'LD' else 'SCL', 'lines': b.lines,
                                    'rungs': b.rungs, 'hash': b.hash, 'calls': sorted(b.calls),
                                    'interface': [sym_info(s) for s in b.syms]} for b in self.blocks.values()}
            r['instances'] = self.instance_paths()
            r['dbs'] = self.dbs
        return r

    def block(self, name):
        """块名（不分大小写；None / '' = OB1）→ BlockC。"""
        if not name:
            return self.main
        return self.blocks.get(str(name).strip().strip('"').upper())

    # ------------------------------------------------------------ 内存
    def new_memory(self):
        m = Mem()
        for s in self.syms:
            init_sym(m, s, self.reg)
        for s in self.statics:
            init_sym(m, s, self.reg)
        m.rungs = [False] * self.rungs
        m.root = (m.ld, m.rungs, m.edge)
        return m

    def acc(self, key):
        """全局存储键（变量键或地址）→ (读, 写, 类型)；不认识返回 None。"""
        s = self.keymap.get(key)
        if s is None:
            if not (isinstance(key, str) and key.startswith('%')):
                return None
            a = parse_addr(key)
            if a is None:
                return None
            s = Sym(key, a.norm, self.used_addrs.get(a.norm) or _addr_t(a), addr=a.norm, implicit=True)
            try:
                img_acc(a.norm, s.type)
            except CompileError:
                return None
            if a.area == 'DB' and not any(d['number'] == a.db and not d['optimized'] for d in self.dbs):
                return None
            self.keymap[key] = s
        if s.where == 'DBI':
            return sym_getter(s), None, s.type
        return sym_getter(s), sym_setter(s), s.type

    def get(self, m, key, default=None):
        a = self.acc(key)
        if a is None:
            return default
        try:
            return a[0](m)
        except (KeyError, IndexError, AttributeError):
            return default

    def put(self, m, key, v):
        a = self.acc(key)
        if a is None or a[1] is None:
            return False
        a[1](m, v)
        return True

    def instance_paths(self):
        """用户 FB → 全部实例路径（背景 DB 名、"多重背景"路径、数组元素），在线监视选调用环境用。"""
        out = {}

        def walk(path, t, depth=0):
            if depth > 8:
                return
            if is_ufb(t):
                u = self.reg.fbs.get(t[1].upper())
                if u is None:
                    return
                out.setdefault(u.name, []).append(path)
                for dn, mt, sec, _i in u.members.values():
                    if sec in ('VAR', 'VAR_INPUT', 'VAR_OUTPUT', 'VAR_IN_OUT'):
                        walk(f'{path}.{dn}', mt, depth + 1)
            elif is_array(t) and (is_ufb(t[3]) or is_array(t[3])):
                for i in range(t[1], min(t[2], t[1] + 63) + 1):
                    walk(f'{path}[{i}]', t[3], depth + 1)
        if self.reg is not None:
            for s in self.syms:
                walk(s.name, s.type)
        return out


def _addr_t(a):
    return {'X': 'BOOL', 'B': 'BYTE', 'W': 'INT', 'D': 'DINT', 'L': 'LINT'}[a.size]


def init_sym(m, s, reg):
    """新内存里给全局符号放初值（变量、字节映像、数据块）。"""
    w = s.where
    if w == 'G':
        m.v[s.key] = copy.deepcopy(s.init) if s.init is not None else zero(s.type, reg)
    elif w == 'IMG':
        if s.init is not None:
            try:
                sym_setter(s)(m, wrapper(s.type)(s.init))
            except (TypeError, ValueError, OverflowError):
                pass
    elif w == 'DBI':
        n, t = s.db
        size = layout_struct(t)[1] // 8
        buf = m.img.declare_db(n, size)
        buf[:] = bytes(len(buf))
        _write_db_inits(m, n, t, 0, s.init)


def _write_db_inits(m, n, t, off, init):
    """非优化 DB 的起始值（按布局写进字节）。init：结构体初值字典（成员声明名 → 值），None 用类型里的成员初值。"""
    from . import image as _img
    key = (0x84, n)
    lay, _ = layout_struct(t)
    for _up, dn, mt, mi in t[2]:
        o, _ = lay[dn]
        v = (init or {}).get(dn) if isinstance(init, dict) and dn in init else (mi.v if mi is not None else None)
        _write_val(m, key, mt, off + o, v, _img)


def _write_val(m, key, t, off, v, _img):
    if v is None:
        return
    if is_struct(t):
        lay, _ = layout_struct(t)
        for _up, dn, mt, mi in t[2]:
            vv = v.get(dn) if isinstance(v, dict) else None
            _write_val(m, key, mt, off + lay[dn][0], vv, _img)
        return
    if is_array(t):
        from .compiler import _stride
        st_ = _stride(t[3])
        for i, x in enumerate(v if isinstance(v, list) else []):
            _write_val(m, key, t[3], off + i * st_, x, _img)
        return
    _img.dyn_setter(lambda mm: mm.A[key], t)(m, off >> 3, off & 7, wrapper(t)(v))


def sym_info(s: Sym):
    return {'name': s.name, 'type': tname(s.type), 'addr': s.addr, 'section': s.section, 'constant': s.constant, 'retain': s.retain,
            'comment': s.comment, 'io': (s.io or {}).get('dir'), 'implicit': s.implicit, 'line': s.line}


def _var_error(errs, name, msg, line=0, block=None):
    d = {'var': name, 'msg': msg}
    if line:
        d['line'] = line
    if block:
        d['block'] = block
    errs.append(d)


def compile_program(program, io=None):
    """编译 6.0 程序或 7.0 项目。不论写成什么样都返回 Compiled（意外异常转成一条中文错误），不会让接口 500。"""
    try:
        if P.is_project(program):
            return _compile(P.normalize(program), io, None)
        return _compile(P.from_program(program), io, copy.deepcopy(program or {}))
    except RecursionError:
        c = Compiled()
        c.errors.append({'line': 0, 'msg': _tr('程序嵌套太深（括号或 IF/FOR 套了太多层），请拆开写')})
        return c
    except Exception as e:                    # noqa: BLE001
        import logging
        logging.getLogger('vfactory.plc').exception(_tr('编译器内部错误'))
        c = Compiled()
        c.errors.append({'line': 0, 'msg': _tr('编译器没能处理这个程序（{v}），请检查最近改动的地方；这是软件的问题，欢迎反馈', v=type(e).__name__)})
        return c


# ---------------------------------------------------------------- 声明行
class _Row:
    __slots__ = ('name', 'type', 'addr', 'section', 'init', 'retain', 'constant', 'comment', 'line', 'node')

    def __init__(self, name, typ, addr, section, init, retain, constant, comment, line, node):
        self.name, self.type, self.addr, self.section, self.init = name, typ, addr, section, init
        self.retain, self.constant, self.comment, self.line, self.node = retain, constant, comment, line, node


def _json_init_node(iv, typ):
    if iv is None or str(iv).strip() == '':
        return None
    if isinstance(iv, bool):
        return st.Num(iv, 'BOOL')
    if isinstance(iv, (int, float)):
        if typ == 'TIME':
            return st.Num(iv, 'TIME')
        return st.Num(iv, 'INT' if isinstance(iv, int) else 'REAL')
    try:
        return st.Parser(str(iv)).init_value()
    except st.StError as e:
        raise CompileError(_tr('初值“{iv}”写法不对：{msg}', iv=iv, msg=e.msg))


def _json_row(d, nm, ctx):
    typ = parse_type(d.get('type') or 'BOOL', ctx)
    addr = None
    if d.get('addr'):
        na = st.norm_addr(str(d['addr']))
        if not na:
            raise CompileError(_tr('地址 {addr} 写法不对（例：%IX0.0、%QX0.1、%MX2.0、%MW10）', addr=d["addr"]))
        addr = na[0]
    sec = str(d.get('section') or 'VAR').upper()
    init_node = _json_init_node(d.get('init'), typ)
    return _Row(nm, typ, addr, sec, init_node, bool(d.get('retain')), bool(d.get('constant')) or sec == 'VAR_CONSTANT',
                d.get('comment') or '', 0, None)


def _st_row(d, ctx):
    typ = parse_type(d.type, ctx, node=d)
    return _Row(d.name, typ, d.addr, d.section, d.init, d.retain, d.constant, d.comment, d.line, d)


def _has_fb(t, reg):
    if is_array(t):
        return _has_fb(t[3], reg)
    if is_struct(t):
        return any(_has_fb(x[2], reg) for x in t[2])
    return is_ufb(t) or (isinstance(t, str) and t in reg.defs)


def _check_addr_type(s, ctx, node=None):
    """地址和类型是否匹配（6.0 的报错原样保留），地址是否在范围内、DB 是否存在。"""
    a = parse_addr(s.addr)
    if a.size != 'X' and s.type == 'BOOL':
        raise CompileError(_tr('布尔量要用位地址（例如 %MX0.0），{addr} 是字地址', addr=s.addr))
    if a.size == 'X' and s.type != 'BOOL':
        raise CompileError(_tr('位地址 {addr} 只能放布尔量，{nm} 是 {tname}', addr=s.addr, nm=s.name, tname=tname(s.type)))
    if ctx.dialect == 'siemens' and isinstance(s.type, str) and s.type not in ('BOOL', 'STRING'):
        from .image import TYPE_BYTES
        from .addr import NBYTES
        if TYPE_BYTES.get(s.type, 0) > NBYTES[a.size]:
            raise CompileError(_tr('{nm} 是 {tname}（{n} 字节），地址 {addr} 只有 {k} 字节', nm=s.name, tname=tname(s.type),
                                   n=TYPE_BYTES[s.type], addr=s.addr, k=NBYTES[a.size]))
    img_acc(s.addr, s.type, ctx, node)


# ---------------------------------------------------------------- 编译
def _compile(proj, io, legacy_prog):
    legacy = legacy_prog is not None
    c = Compiled()
    c.legacy = legacy
    c.project = proj
    dialect = proj.get('dialect') or 'iec'
    device = proj.get('device') if isinstance(proj.get('device'), dict) else None
    reg = TypeReg(dialect)
    ctx = Ctx(io, reg=reg, dialect=dialect)
    on_error = (device or {}).get('on_error') or proj.get('on_error') or ('diag' if dialect == 'siemens' else 'stop')
    ctx.nostop = dialect == 'siemens' and on_error == 'diag'
    c.dialect, c.device, c.nostop, c.reg = dialect, device, ctx.nostop, reg
    errs = c.errors

    def blk_err(e_or_msg, bname, **kw):
        if isinstance(e_or_msg, CompileError):
            d = {'line': e_or_msg.line, 'col': e_or_msg.col, 'msg': e_or_msg.msg, **e_or_msg.extra}
        else:
            d = {'msg': e_or_msg}
        d.update(kw)
        if not legacy and bname:
            d['block'] = bname
        errs.append(d)

    blocks = [b for b in proj.get('blocks') or [] if isinstance(b, dict)]
    main_def = P.ob1(proj)
    if main_def is None:
        errs.append({'msg': _tr('项目里没有主程序 OB1（每个项目都要有一个 OB1）'), 'block': ''})
        return c

    # 1) I/O 表
    for ent in io or []:
        nm = str(ent.get('name') or '').strip()
        if not IDENT.match(nm):
            _var_error(errs, nm, _tr('I/O 名称“{nm}”不能当变量名（只能用字母、数字、下划线，且不以数字开头）', nm=nm))
            continue
        addr = None
        if ent.get('addr'):
            na = st.norm_addr(str(ent['addr']))
            if not na:
                _var_error(errs, nm, _tr('I/O {nm} 的地址 {addr} 写法不对', nm=nm, addr=ent["addr"]))
                continue
            addr = na[0]
        try:
            typ = parse_type(ent.get('type') or 'BOOL')
        except CompileError as e:
            _var_error(errs, nm, _tr('I/O {nm}：{msg}', nm=nm, msg=e.msg))
            continue
        s = Sym(nm, addr or nm.upper(), typ, addr=addr, section='IO', comment=ent.get('comment') or ent.get('desc') or '', io=ent)
        try:
            if addr:
                _check_addr_type(s, ctx)
            ctx.declare(s)
        except CompileError as e:
            _var_error(errs, nm, e.msg)

    # 2) UDT（可以互相引用：多轮，直到不再有进展）
    pending_udts = [u for u in proj.get('udts') or [] if isinstance(u, dict)]
    for _round in range(len(pending_udts) + 1):
        left, last_err = [], {}
        for u in pending_udts:
            nm = str(u.get('name') or '').strip().strip('"')
            if not nm:
                continue
            members = []
            try:
                for mrow in u.get('members') or []:
                    members.append(st.VarDecl(str(mrow.get('name') or ''), str(mrow.get('type') or 'BOOL'), None,
                                              _json_init_node(mrow.get('init'), None), 'STRUCT', False, False, mrow.get('comment') or ''))
                reg.udts[nm.upper()] = _struct_of_rows(members, nm, ctx)
            except CompileError as e:
                left.append(u)
                last_err[nm] = e.msg
        if not left or len(left) == len(pending_udts):
            for u in left:
                nm = str(u.get('name') or '').strip().strip('"')
                errs.append({'msg': _tr('数据类型 {nm}：{msg}', nm=nm, msg=last_err.get(nm, '')), 'udt': nm, **({} if legacy else {'block': ''})})
            break
        pending_udts = left

    # 3) 块头：名字、种类、编号；解析源程序
    bc_of = {}                       # id(块定义) → BlockC
    parsed = {}                      # 块名大写 → (decl 行, 语句, LD 源)
    seen_num = {}
    for b in blocks:
        kind = str(b.get('kind') or '').upper()
        name = str(b.get('name') or '').strip()
        is_main = b is main_def
        if not is_main and (not IDENT.match(name) or name.upper() in st.KEYWORDS):
            blk_err(_tr('块名“{name}”不合法（只能用字母、数字、下划线，且不以数字开头）', name=name), name)
            continue
        if is_main and not IDENT.match(name):
            name = 'Main'
        if kind not in P.KINDS:
            blk_err(_tr('块 {name} 的种类 {kind} 不对（OB、FB、FC）', name=name, kind=kind), name)
            continue
        try:
            number = int(b.get('number') or 0)
        except (TypeError, ValueError):
            number = 0
        if kind == 'OB' and number not in (1, 100) and number not in CYCLIC:
            blk_err(_tr('不支持 OB{n}（支持 OB1 主程序、OB100 启动、OB30~OB38 循环中断）', n=number), name)
            continue
        if name.upper() in reg.blocks or name.upper() in st.KEYWORDS:
            blk_err(_tr('块名 {name} 重复', name=name), name)
            continue
        if number and (kind, number) in seen_num:
            blk_err(_tr('{kind}{n} 重复（{a} 和 {b}）', kind=kind, n=number, a=seen_num[(kind, number)], b=name), name)
            continue
        if number:
            seen_num[(kind, number)] = name
        lang = P.internal_lang(b.get('lang') or ('ST' if isinstance(b.get('source'), str) else 'LD'))
        if lang not in ('ST', 'LD'):
            blk_err(_tr('不支持的语言 {lang}（支持 LD 梯形图、ST 结构化文本）', lang=lang), name)
            continue
        blk = BlockC(name, kind, number, lang)
        blk.reg = reg
        blk.src = b
        blk.hash = P.block_hash(b)
        if kind == 'OB' and number in CYCLIC:
            try:
                blk.cycle_ms = max(1, int(b.get('cycle_ms') or 100))
            except (TypeError, ValueError):
                blk.cycle_ms = 100
        decls, body, ld_src = [], [], None
        ret_ref = None
        if lang == 'ST':
            src = b.get('source') or ''
            if not isinstance(src, str):
                blk_err(_tr('ST 程序应该是文本'), name, line=0)
                src = ''
            try:
                if st.is_unit_source(src):
                    units = st.parse_units(src)
                    us = [u for u in units if u.kind in ('OB', 'FB', 'FC')]
                    if len(units) != 1 or len(us) != 1:
                        raise st.StError(_tr('一个块里只能写一个单元（FUNCTION_BLOCK / FUNCTION / ORGANIZATION_BLOCK）'), units[0].line if units else 0, 0)
                    u = us[0]
                    if u.kind != kind:
                        raise st.StError(_tr('块 {name} 是 {kind}，源程序写的是 {k2}', name=name, kind=kind, k2=u.kind), u.line, 0)
                    decls, body = u.decls, u.body
                    ret_ref = u.ret
                else:
                    prog = st.parse(src)
                    decls, body = prog.decls, prog.body
            except st.StError as e:
                d = e.as_dict()
                if not legacy:
                    d['block'] = name
                errs.append(d)
        else:
            src = b.get('source')
            if isinstance(src, str):
                try:
                    src = json.loads(src) if src.strip() else {'rungs': []}
                except ValueError:
                    blk_err(_tr('梯形图内容不是合法的 JSON'), name, rung=0)
                    src = {'rungs': []}
                b['source'] = src
            if not isinstance(src, dict):
                if src not in (None, [], ''):
                    blk_err(_tr('梯形图格式不对：应该是 {"rungs": [梯级, …]}'), name, rung=0)
                src = {'rungs': []}
                b['source'] = src
            ld_src = src
        bc_of[id(b)] = blk
        parsed[name.upper()] = (decls, body, ld_src, ret_ref)
        reg.blocks[name.upper()] = blk
        if is_main:
            c.main = blk
        if kind == 'FB':
            blk.fb = reg.fbs[name.upper()] = UserFB(name, blk)
        elif kind == 'FC':
            blk.fc = reg.fcs[name.upper()] = UserFC(name, blk, None)
    if c.main is None:
        c.errors.sort(key=_err_key)
        return c
    c.lang = c.main.lang
    main = c.main
    # 块名不能和标准功能块、UDT 重名
    for up, blk in reg.blocks.items():
        if up in reg.defs or up in reg.udts:
            blk_err(_tr('块名 {name} 和{what} {name} 重名', name=blk.name, what=_tr('标准功能块') if up in reg.defs else _tr('数据类型')), blk.name)

    # 4) FC 返回类型
    for up, fc in reg.fcs.items():
        b = fc.block.src
        rt = b.get('ret')
        ret_ref = parsed[up][3]
        try:
            if ret_ref is not None and not rt:
                fc.ret = parse_type(ret_ref, ctx)
            elif rt and str(rt).strip().upper() not in ('VOID', ''):
                fc.ret = parse_type(str(rt), ctx)
            if fc.ret is not None and _has_fb(fc.ret, reg):
                raise CompileError(_tr('函数的返回值不能是功能块'))
        except CompileError as e:
            blk_err(e.msg, fc.name, var='ret')

    # 5) 项目变量表（全局，可以带地址）
    pending = []
    for v in proj.get('tags') or []:
        if not isinstance(v, dict):
            continue
        nm = str(v.get('name') or '').strip().strip('"')
        if not IDENT.match(nm) or nm.upper() in st.KEYWORDS:
            _var_error(errs, nm, _tr('变量名“{nm}”不合法（只能用字母、数字、下划线，且不以数字开头）', nm=nm), block='' if not legacy else None)
            continue
        try:
            row = _json_row(v, nm, ctx)
            row.section = 'TAG'
            s = _declare_global(row, ctx, None)
            pending.append((s, row, None))
        except CompileError as e:
            _var_error(errs, nm, e.msg, block='')

    # 6) 数据块
    _declare_dbs(proj, ctx, c, reg, pending, blk_err)

    # 7) 接口：OB1 的变量是全局变量（6.0），其它块的是局部变量
    locals_of = {}
    for b in blocks:
        blk = bc_of.get(id(b))
        if blk is None:
            continue
        decls = parsed[blk.name.upper()][0]
        rows = []
        for v in b.get('vars') or []:
            if not isinstance(v, dict):
                continue
            nm = str(v.get('name') or '').strip()
            if not IDENT.match(nm):
                _var_error(errs, nm, _tr('变量名“{nm}”不合法（只能用字母、数字、下划线，且不以数字开头）', nm=nm), block=None if legacy else blk.name)
                continue
            if nm.upper() in st.KEYWORDS:
                _var_error(errs, nm, _tr('“{nm}”是关键字，不能当变量名', nm=nm), block=None if legacy else blk.name)
                continue
            rows.append(('json', v, nm))
        rows += [('st', d, d.name) for d in decls]
        ctx.lsyms = {}
        ctx.blk = blk
        for kind, d, nm in rows:
            try:
                row = _json_row(d, nm, ctx) if kind == 'json' else _st_row(d, ctx)
                if blk is main and row.section != 'VAR_TEMP' and not (row.constant and ctx.dialect == 'siemens'):
                    s = _declare_global(row, ctx, d if kind == 'st' else None)
                else:
                    s = _declare_local(row, ctx, blk, d if kind == 'st' else None)
                pending.append((s, row, blk))
            except CompileError as e:
                if kind == 'st':
                    blk_err(e, blk.name, line=e.line or d.line, col=e.col or d.col)
                else:
                    _var_error(errs, nm, e.msg, block=None if legacy else blk.name)
        _implicit_locals(blk, ctx, reg)
        locals_of[blk.name.upper()] = ctx.lsyms
        ctx.lsyms = {}
        ctx.blk = None

    # 8) LD 自动声明功能块实例（OB1 / FC / 其它 OB：全局实例；FB：多重背景）
    for up, (decls, body, ld_src, _r) in parsed.items():
        if ld_src is None:
            continue
        blk = reg.blocks[up]
        for inst, typ in fb_instances(ld_src).items():
            if isinstance(typ, tuple):
                if typ[1].upper() not in reg.fbs:
                    continue
                t = ('FB', reg.fbs[typ[1].upper()].name)
            elif typ in reg.defs:
                t = typ
            else:
                continue
            name = inst.strip()
            if name.startswith('"') and name.endswith('"'):
                name = name[1:-1]
            if not IDENT.match(name):
                if not any(ch in name for ch in '.[#"'):
                    blk_err(_tr('功能块实例名“{inst}”不合法', inst=inst), blk.name, rung=0)
                continue
            lsy = locals_of[up]
            if blk.kind == 'FB' and name.upper() not in ctx.syms:
                if name.upper() not in lsy:
                    s = Sym(name, name, t, comment=_tr('{cn}（自动声明）', cn=_fb_cn(t, reg)), store='I', blk=blk.name, implicit=False)
                    s.section = 'VAR'
                    lsy[name.upper()] = s
                    blk.fb.add(name, t, 'VAR', None)
                continue
            if name.upper() not in ctx.syms and name.upper() not in lsy:
                ctx.declare(Sym(name, name.upper(), t, comment=_tr('{cn}（自动声明）', cn=_fb_cn(t, reg))))

    # 初值：常量先算（后面的初值可以引用前面的常量）
    for s, row, blk in pending:
        if row.init is None:
            continue
        ctx.lsyms = locals_of.get(blk.name.upper(), {}) if blk is not None and blk is not main else {}
        try:
            s.init = const_value(row.init, ctx, s.type)
            if blk is not None and blk.kind == 'FB' and s.store == 'I':
                dn, t, sec, _i = blk.fb.members[s.name.upper()]
                blk.fb.members[s.name.upper()] = (dn, t, sec, s.init)
        except CompileError as e:
            if row.node is not None:
                blk_err(e, blk.name if blk is not None else '', line=e.line or row.line, col=e.col)
            else:
                _var_error(errs, row.name, e.msg, block=None if legacy else (blk.name if blk is not None else ''))
    ctx.lsyms = {}
    # 常量（局部 'C'）需要初值
    for s, row, blk in pending:
        if s.store == 'C' and s.init is None:
            s.init = zero(s.type, reg)

    # 背景 DB 套自己（FB 的静态变量是自己的实例）→ 无限嵌套
    _check_fb_nesting(reg, blk_err)

    # 临时变量模板
    for up, lsy in locals_of.items():
        blk = reg.blocks[up]
        seen = set()
        proto = []
        for s in lsy.values():
            if s.store == 'T' and s.key not in seen:
                seen.add(s.key)
                proto.append((s.key, s.type, s.init))
        blk.tmp_proto = proto
        blk.simple_tmp = all(isinstance(t, str) and t not in reg.defs and isinstance(v, ELEM_IMMUTABLE) for _k, t, v in proto)
        if blk.simple_tmp:
            blk.tmp_proto = [(k, t, v if v is not None else zero(t, reg)) for k, t, v in proto]
        blk.syms = [s for s in lsy.values() if s.name.upper() not in ('ENO',) and not (s.key == '$RET' and s.name.upper() == 'RET_VAL')]

    # 9) 程序体
    ctx_xref_all = {}
    for up, (decls, body, ld_src, _r) in parsed.items():
        blk = reg.blocks[up]
        ctx.lsyms = locals_of.get(up, {})
        ctx.blk = blk
        ctx.xref = {}
        ctx.loc = {}
        ctx.precalls = []
        n_err, n_warn = len(ctx.errors), len(ctx.warnings)
        em = Emitter(ctx)
        if blk.lang == 'ST':
            em.stmts(body)
            em.flush(0)
            em.link_gotos()
            blk.rungs = 0
        else:
            blk.ld = True
            blk.rungs = compile_ld(ld_src, ctx, em)
            if blk.rungs:
                blk.src['source'] = ld_src
            # 双线圈：同一个变量在两个以上梯级里用普通线圈（--( )-- / --(/)--）输出，后面的会覆盖前面的。
            # 传送、运算、转换盒子的输出只在 EN 有能流时才写，不算（和规范检查的 double_coil 一致）
            coil_ids = {e.get('id') for rg in ((ld_src or {}).get('rungs') or []) if isinstance(rg, dict)
                        for e in iter_elements(rg.get('elements')) if str(e.get('t') or '').upper() in ('COIL', 'NCOIL', 'OUT')}
            for nm, refs in ctx.xref.items():
                rs = sorted({r['rung'] for r in refs if r['k'] == 'W' and r.get('rung') is not None and not r.get('f') and r.get('elem') in coil_ids})
                if len(rs) > 1:
                    ctx.warnings.append({'rung': rs[-1], 'msg': _tr('双线圈：{nm} 在梯级 {join} 都有输出，后面的梯级会覆盖前面的结果（要分开控制请用中间变量，或用置位/复位线圈）', nm=nm, join=_tr('、').join(str(x + 1) for x in rs)), 'var': nm})
        blk.code = finalize(em.code)
        blk.lines = sorted({ins[4] for ins in blk.code if ins[4]})
        blk.xref = ctx.xref
        ctx_xref_all[blk.name] = ctx.xref
        if not legacy:
            for d in ctx.errors[n_err:] + ctx.warnings[n_warn:]:
                d.setdefault('block', blk.name)
    ctx.lsyms = {}
    ctx.blk = None
    c.xref = main.xref
    errs += ctx.errors
    c.warnings += ctx.warnings

    # 10) 链接：递归、嵌套深度；入口 OB
    _link(reg, c, blk_err)
    for blk in reg.blocks.values():
        if blk.kind == 'OB' and blk.number == 100:
            c.startup.append(blk)
        elif blk.kind == 'OB' and blk.number in CYCLIC:
            c.cyclic.append((blk, blk.cycle_ms * 1000))
    c.cyclic.sort(key=lambda x: x[0].number)
    c.blocks = reg.blocks
    for blk in reg.blocks.values():
        c.statics += blk.__dict__.get('statics', [])

    ctx.lsyms, ctx.loc, ctx.xref, ctx.precalls = {}, {}, {}, []
    c.ctx = ctx
    c.code = main.code
    c.lines = main.lines
    c.rungs = main.rungs
    seen = set()
    c.syms = []
    for s in ctx.syms.values():
        if id(s) not in seen:
            seen.add(id(s))
            c.syms.append(s)
    c.used_addrs = {a: t for a, t in ctx.used_addrs.items()}
    c.keymap = {s.key: s for s in c.syms}
    for a, s in ctx.addr_syms.items():
        c.keymap.setdefault(a, s)
    if legacy:
        prog = legacy_prog
        if main.lang == 'LD':
            prog['source'] = main_def.get('source')
        c.program = prog
        c.hash = program_hash(prog)
        c.project_hash = P.project_hash(proj)
    else:
        c.program = P.to_program(proj)
        c.hash = c.project_hash = P.project_hash(proj)
    c.errors.sort(key=_err_key)
    c.ok = not c.errors
    # I/O 映射：(名称, 键, 规整函数, 写入) / (名称, 键, 类型, 读取)
    for ent in io or []:
        nm = str(ent.get('name') or '').strip()
        s = ctx.syms.get(nm.upper())
        if not s:
            continue
        if ent.get('dir') == 'out':
            c.out_map.append((nm, s.key, s.type, _safe_getter(s)))
        else:
            c.in_map.append((nm, s.key, wrapper(s.type), sym_setter(s) if s.where != 'DBI' else None))
    if not io:
        for s in c.syms:
            if (s.addr and s.addr.startswith('%Q')) or s.section == 'VAR_OUTPUT':
                c.out_map.append((s.name, s.key, s.type, _safe_getter(s)))
    return c


def _safe_getter(s):
    try:
        return sym_getter(s)
    except CompileError:
        return lambda m, z=zero(s.type) if isinstance(s.type, str) else None: z


def _err_key(e):
    return (e.get('block') or '', e.get('rung', -1) if isinstance(e.get('rung', -1), int) else -1, e.get('line', 0) or 0, e.get('col', 0) or 0)


def _fb_cn(t, reg):
    if isinstance(t, str):
        return reg.defs[t]['cn']
    return _tr('功能块 {name}', name=t[1])


def _struct_of_rows(members, name, ctx):
    """UDT 成员（VarDecl，type 是文字）→ STRUCT 类型。"""
    out, seen = [], set()
    from .compiler import _Init
    for d in members:
        if not IDENT.match(d.name):
            raise CompileError(_tr('成员名“{name}”不合法', name=d.name))
        if d.name.upper() in seen:
            raise CompileError(_tr('结构体成员 {name} 重复', name=d.name))
        seen.add(d.name.upper())
        t = parse_type(d.type, ctx)
        if _has_fb(t, ctx.reg):
            raise CompileError(_tr('结构体里不能放功能块实例（{name}）', name=d.name))
        init = const_value(d.init, ctx, t) if d.init is not None else None
        out.append((d.name.upper(), d.name, t, _Init(init)))
    return ('STRUCT', name, tuple(out))


def _declare_global(row, ctx, node):
    """全局符号（I/O、变量表、OB1 变量）：6.0 的规则。"""
    nm, typ = row.name, row.type
    s = Sym(nm, None, typ, addr=row.addr, section=row.section, constant=row.constant, retain=row.retain, comment=row.comment, line=row.line)
    if s.addr and (ctx.reg.is_fb(typ) or isinstance(typ, tuple)):
        raise CompileError(_tr('功能块实例和数组不能分配地址'))
    if row.section in ('VAR_IN_OUT',) and node is not None and False:
        pass
    io_sym = ctx.syms.get(nm.upper())
    if io_sym is not None and io_sym.io is not None:
        if not s.addr:
            s.addr = io_sym.addr
        if s.addr == io_sym.addr and typ != io_sym.type:
            raise CompileError(_tr('{nm} 在 I/O 表里是 {tname}，这里声明成了 {tname2}', nm=nm, tname=tname(io_sym.type), tname2=tname(typ)))
    if s.addr:
        prev = ctx.addr_syms.get(s.addr)
        if prev is not None and prev.type != typ and not prev.implicit:
            raise CompileError(_tr('地址 {addr} 已经是 {tname}（{name}），不能再声明成 {tname2}', addr=s.addr, tname=tname(prev.type), name=prev.name, tname2=tname(typ)))
    s.key = s.addr or nm.upper()
    if s.addr:
        _check_addr_type(s, ctx, node)
    ctx.declare(s, node)
    return s


def _declare_local(row, ctx, blk, node):
    """块的局部符号：FB 参数和静态变量在实例里（'I'），临时变量和 FC 参数每次调用新建（'T'），常量内联（'C'），其它 OB 的静态变量全局存放。"""
    sec = row.section
    if sec in ('VAR_GLOBAL', 'VAR_EXTERNAL'):
        raise CompileError(_tr('块里不能声明全局变量（{sec}），全局变量放在变量表或数据块里', sec=sec))
    if row.addr:
        raise CompileError(_tr('块接口里的变量不能分配绝对地址（{name}）', name=row.name))
    kind = blk.kind
    dn = row.name
    if row.constant:
        store, key = 'C', dn
    elif kind == 'FB':
        if sec in ('VAR_TEMP',):
            store, key = 'T', dn
        else:
            store, key = 'I', dn
    elif kind == 'FC':
        if _has_fb(row.type, ctx.reg):
            raise CompileError(_tr('函数（FC）里不能声明功能块实例 {name}：改用 FB，或者用全局的背景数据块', name=dn))
        store, key = 'T', dn
    else:
        if sec in ('VAR_INPUT', 'VAR_OUTPUT', 'VAR_IN_OUT'):
            raise CompileError(_tr('组织块（OB）没有输入输出参数（{name}）', name=dn))
        if sec == 'VAR_TEMP':
            store, key = 'T', dn
        else:
            store, key = 'G', f'{blk.name.upper()}:{dn.upper()}'
    if row.retain and store == 'T':
        raise CompileError(_tr('临时变量 {name} 不能是保持型', name=dn))
    s = Sym(dn, key, row.type, section=sec, constant=row.constant, retain=row.retain, comment=row.comment, line=row.line, store=store,
            blk=blk.name)
    ctx.declare(s, node, local=True)
    if store == 'I':
        blk.fb.add(dn, row.type, sec, None)
    elif kind == 'FC' and sec in ('VAR_INPUT', 'VAR_OUTPUT', 'VAR_IN_OUT'):
        blk.fc.params[dn.upper()] = (dn, row.type, sec, None)
        blk.fc.order.append((sec, dn))
    if store == 'G':
        blk.__dict__.setdefault('statics', []).append(s)
    return s


def _implicit_locals(blk, ctx, reg):
    """FC 的返回值（#块名 / RET_VAL）和 ENO。"""
    if blk.kind == 'FC' and blk.fc.ret is not None:
        if blk.name.upper() not in ctx.lsyms:
            ctx.lsyms[blk.name.upper()] = Sym(blk.name, '$RET', blk.fc.ret, section='RETURN', store='T', blk=blk.name)
        ctx.lsyms.setdefault('RET_VAL', Sym('RET_VAL', '$RET', blk.fc.ret, section='RETURN', store='T', blk=blk.name))
    if blk.kind in ('FB', 'FC') and 'ENO' not in ctx.lsyms:
        ctx.lsyms['ENO'] = Sym('ENO', 'ENO', 'BOOL', section='VAR_TEMP', store='T', blk=blk.name, init=True)


def _declare_dbs(proj, ctx, c, reg, pending, blk_err):
    used_numbers = set()
    dbs = [d for d in proj.get('dbs') or [] if isinstance(d, dict)]
    for d in dbs:
        try:
            if int(d.get('number') or 0) > 0:
                used_numbers.add(int(d.get('number')))
        except (TypeError, ValueError):
            pass
    nxt = 1
    for d in dbs:
        name = str(d.get('name') or '').strip().strip('"')
        if not IDENT.match(name) or name.upper() in st.KEYWORDS:
            blk_err(_tr('数据块名“{name}”不合法（只能用字母、数字、下划线，且不以数字开头）', name=name), name)
            continue
        try:
            n = int(d.get('number') or 0)
        except (TypeError, ValueError):
            n = 0
        if n <= 0:
            while nxt in used_numbers:
                nxt += 1
            n = nxt
            used_numbers.add(n)
        if n in ctx.dbs:
            blk_err(_tr('DB{n} 重复（{a} 和 {b}）', n=n, a=ctx.dbs[n]['name'], b=name), name)
            continue
        if name.upper() in reg.blocks or name.upper() in ctx.syms:
            blk_err(_tr('数据块名 {name} 和块或变量重名', name=name), name)
            continue
        kind = str(d.get('kind') or 'global').lower()
        info = {'name': name, 'number': n, 'kind': kind, 'optimized': True, 'size': 0, 'of': None}
        try:
            if kind == 'instance':
                of = str(d.get('of') or '').strip().strip('"')
                up = st.TYPE_ALIAS.get(of.upper(), of.upper())
                if up in reg.fbs:
                    t = ('FB', reg.fbs[up].name)
                elif up in reg.defs:
                    t = up
                else:
                    raise CompileError(_tr('背景数据块 {name} 所属的功能块 {of} 不存在', name=name, of=of))
                info['of'] = tname(t)
                s = Sym(name, name.upper(), t, section='DB', comment=d.get('comment') or _tr('背景数据块'))
                s.retain = bool(d.get('retain'))
            else:
                optimized = d.get('optimized')
                optimized = True if optimized is None else bool(optimized)
                info['optimized'] = optimized
                members = []
                retain_m = []
                for v in d.get('vars') or []:
                    if not isinstance(v, dict):
                        continue
                    nm = str(v.get('name') or '').strip()
                    members.append(st.VarDecl(nm, str(v.get('type') or 'BOOL'), None, _json_init_node(v.get('init'), None), 'STRUCT', False, False,
                                              v.get('comment') or ''))
                    if v.get('retain'):
                        retain_m.append(nm)
                t = _struct_of_rows(members, name, ctx)
                s = Sym(name, name.upper(), t, section='DB', comment=d.get('comment') or '')
                if not optimized:
                    s.store = 'DBI'
                    s.db = (n, t)
                    info['size'] = layout_struct(t)[1] // 8
                    s.retain = bool(d.get('retain')) or bool(retain_m)
                else:
                    if retain_m:
                        c.retain_members[s.key] = retain_m
                    s.retain = bool(d.get('retain'))
            ctx.declare(s)
            ctx.dbs[n] = info
            c.dbs.append(info)
        except CompileError as e:
            blk_err(_tr('数据块 {name}：{msg}', name=name, msg=e.msg), name)


def _check_fb_nesting(reg, blk_err):
    def contains(t, acc):
        if is_array(t):
            contains(t[3], acc)
        elif is_ufb(t):
            acc.add(t[1].upper())
    graph = {}
    for up, u in reg.fbs.items():
        acc = set()
        for dn, t, sec, _i in u.members.values():
            contains(t, acc)
        graph[up] = acc
    state = {}

    def dfs(x, path):
        state[x] = 1
        for y in graph.get(x, ()):
            if state.get(y) == 1:
                cyc = path[path.index(y):] + [y] if y in path else [x, y]
                raise CompileError(' → '.join(reg.fbs[k].name for k in cyc))
            if state.get(y) is None:
                dfs(y, path + [y])
        state[x] = 2
    for up in graph:
        if state.get(up) is None:
            try:
                dfs(up, [up])
            except CompileError as e:
                blk_err(_tr('功能块的静态变量套了自己（{path}），实例会无限嵌套', path=e.msg), reg.fbs[up].name)
                for k in graph:
                    graph[k] = set()


def _link(reg, c, blk_err):
    """调用关系：递归是编译错误（PLC 不支持递归），嵌套深度不超过 MAX_DEPTH。"""
    state, depth = {}, {}

    def dfs(up, path):
        state[up] = 1
        d = 0
        for v in sorted(reg.blocks[up].calls):
            if v not in reg.blocks:
                continue
            if state.get(v) == 1:
                cyc = path[path.index(v):] + [v]
                blk_err(_tr('块 {name} 递归调用（{path}）：本软件不支持递归调用，请改成循环', name=reg.blocks[v].name,
                            path=' → '.join(reg.blocks[k].name for k in cyc)), reg.blocks[v].name)
                continue
            if state.get(v) is None:
                dfs(v, path + [v])
            d = max(d, depth.get(v, 0) + 1)
        depth[up] = d
        state[up] = 2
    for up in reg.blocks:
        if state.get(up) is None:
            dfs(up, [up])
    for up, blk in reg.blocks.items():
        if blk.kind == 'OB' and depth.get(up, 0) > MAX_DEPTH:
            blk_err(_tr('从 {name} 开始的块调用嵌套 {n} 层，超过 {m} 层', name=blk.name, n=depth[up], m=MAX_DEPTH), blk.name)


def check(program, io=None):
    """compile(program) -> {ok, errors:[{line|rung, msg}], warnings}"""
    return compile_program(program, io).result()


__all__ = ['Compiled', 'compile_program', 'check', 'blank_program', 'program_hash', 'init_sym', 'IDENT', 'FBInst', 'Mem']
