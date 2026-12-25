"""编译器：ST(SCL) / LD 程序 → 中间表示（指令表 + Python 闭包）。

不使用 exec / eval：每个表达式编译成一个闭包 fn(m)，m 是 PLC 内存（Mem）；闭包只捕获编译期常量和子闭包，
所以同一份编译结果可以被多个内存副本共享（工厂 deepcopy 时安全）。

指令表（每条是一个元组 (op, a, b, c, 行号)）：
  STMT  a=fn(m)                       一条语句（赋值、功能块调用、梯形图的一个梯级）
  JF    a=cond(m), b=目标             条件为假就跳转
  J     b=目标                        无条件跳转
  CASE  a=sel(m), b=[(lo,hi,目标)], c=ELSE 目标
  RET                                 返回（OB 里 = 结束这个 OB）
  CALL  a=CallSpec                    调用用户块（FB / FC）：压一个调用帧，执行被调块，RET（或执行到块尾）时弹帧、取输出（7.0）
行号：ST 是源程序行号；LD 是 梯级序号+1（断点、单步按这个停，断点按 (块, 行号) 记）。0 表示不能停。

7.0 存储（Mem）：
  m.v      全局变量（按存储键）：I/O 表里没地址的、变量表、DB、背景 DB、OB1 的静态变量（6.0 程序的变量）
  m.I/Q/M  过程映像和位存储器的字节映像（plc/image.py 的 S7Memory，和 S7 服务端同一份）；非优化 DB 在 m.A[(0x84, n)]
  m.inst   当前调用帧的 FB 实例（FBInst，静态变量和参数在 inst.f 里，按声明名）
  m.tmp    当前调用帧的临时变量（Temp、FC 参数、FC 返回值、函数调用的中间结果），每次调用新建
  m.ld / m.rungs / m.edge   当前块的梯形图元件状态（OB1 是根；FB 按实例存，FC / 其它 OB 按块存）
"""
from ..i18n import _tr
import copy
import difflib
import math
import struct

from . import st
from . import image as _img
from .addr import AREA_BYTES, parse as _parse_addr
from .fb import CTR_Q, FB_DEFS, FUNC_CN, MATH1, FBInst, _round_half_away, fb_defs, ieee1, ieee_pow, member_key, s7_to_int

STMT, JF, J, CASE, RET, CALL = range(6)
WATCHDOG = 200000            # 一次扫描最多执行的指令数，超过视为死循环
MAX_DEPTH = 16               # 块嵌套调用的最大深度（S7-1200：从 OB 起 16 层）

INT_RANGE = {'SINT': (-128, 127), 'INT': (-32768, 32767), 'DINT': (-2 ** 31, 2 ** 31 - 1), 'LINT': (-2 ** 63, 2 ** 63 - 1),
             'USINT': (0, 255), 'UINT': (0, 65535), 'UDINT': (0, 2 ** 32 - 1), 'ULINT': (0, 2 ** 64 - 1),
             'BYTE': (0, 255), 'WORD': (0, 65535), 'DWORD': (0, 2 ** 32 - 1), 'LWORD': (0, 2 ** 64 - 1)}
REALS = {'REAL', 'LREAL'}
BITSTR = {'BYTE', 'WORD', 'DWORD', 'LWORD'}
ELEMENTARY = set(INT_RANGE) | REALS | {'BOOL', 'TIME', 'STRING'}
TYPE_CN = {'BOOL': '布尔', 'INT': '整数', 'DINT': '双整数', 'REAL': '实数', 'TIME': '时间'}
_NOBP = frozenset()


class PlcError(Exception):
    """运行时错误（除数为零、下标越界、看门狗…）。"""
    def __init__(self, msg, line=0, block=None):
        super().__init__(msg)
        self.msg, self.line, self.block = msg, line, block


class CompileError(Exception):
    def __init__(self, msg, line=0, col=0, **extra):
        super().__init__(msg)
        self.msg, self.line, self.col, self.extra = msg, line, col, extra


# ---------------------------------------------------------------- 类型
# 类型：基本类型是字符串（'INT'）；标准功能块是字符串（'TON'）；
#   ('ARRAY', lo, hi, 元素类型)（多维 = 套娃）；('STRUCT', 名称或'', ((大写名, 声明名, 类型, _Init), …))；('FB', 块名) 用户 FB
class _Init:
    """结构体成员的初值（按身份比较，让类型元组可以哈希）。"""
    __slots__ = ('v',)

    def __init__(self, v):
        self.v = v

    def __hash__(self):
        return id(self)

    def __eq__(self, o):
        return self is o

    def __repr__(self):
        return f'={self.v!r}'


def is_array(t):
    return isinstance(t, tuple) and t[0] == 'ARRAY'


def is_struct(t):
    return isinstance(t, tuple) and t[0] == 'STRUCT'


def is_ufb(t):
    return isinstance(t, tuple) and t[0] == 'FB'


def is_int(t):
    return t in INT_RANGE or t == 'ANY_INT'


def is_real(t):
    return t in REALS or t == 'ANY_REAL'


def is_num(t):
    return is_int(t) or is_real(t)


def tname(t):
    if is_array(t):
        return f'ARRAY[{t[1]}..{t[2]}] OF {tname(t[3])}'
    if is_struct(t):
        return t[1] or 'STRUCT'
    if is_ufb(t):
        return t[1]
    if isinstance(t, tuple):
        return str(t)
    return {'ANY_INT': _tr('整数常量'), 'ANY_REAL': _tr('实数常量')}.get(t, t)


def same_type(a, b):
    if a == b:
        return True
    if is_array(a) and is_array(b):
        return a[2] - a[1] == b[2] - b[1] and same_type(a[3], b[3])
    if is_struct(a) and is_struct(b):
        if a[1] and b[1]:
            return a[1].upper() == b[1].upper()
        return len(a[2]) == len(b[2]) and all(x[0] == y[0] and same_type(x[2], y[2]) for x, y in zip(a[2], b[2]))
    return False


_F32 = struct.Struct('<f')
FLT_MIN = 1.1754943508222875e-38


def f32(v, pk=_F32.pack, up=_F32.unpack):
    """REAL 的取值：单精度（32 位）舍入；超出范围变成 ±无穷大，非规格化数变成 0。
    S7-1500 每一步运算都按 REAL 算（临时变量、同一个表达式里、FC 里都一样，7.1）。"""
    try:
        r = up(pk(v))[0]
    except OverflowError:
        return math.copysign(math.inf, v)
    if -FLT_MIN < r < FLT_MIN and r:
        return math.copysign(0.0, r)
    return r


def num_wrapper(t):
    """数值运算结果的规整：只有常量参加的实数运算（类型还是 ANY_REAL）先按双精度算，等遇到 REAL / LREAL 再定。"""
    return float if t == 'ANY_REAL' else wrapper(concrete(t))


def wrapper(t):
    """把一个值规整成类型 t 的取值（整数按位宽回绕，和真实 PLC 一样溢出；REAL 按单精度舍入）。"""
    if t == 'BOOL':
        return bool
    if t in INT_RANGE:
        lo, hi = INT_RANGE[t]
        span = hi - lo + 1

        def w(v, lo=lo, hi=hi, span=span):
            v = int(v)
            if lo <= v <= hi:
                return v
            return (v - lo) % span + lo
        return w
    if t == 'REAL':
        return f32
    if t == 'LREAL':
        return float
    if t == 'TIME':
        def wt(v):
            v = int(v)
            return v if -2 ** 31 <= v < 2 ** 31 else (v + 2 ** 31) % 2 ** 32 - 2 ** 31
        return wt
    if t == 'STRING':
        return str
    if is_array(t):
        return _copy_list
    if is_struct(t):
        return copy.deepcopy
    return lambda v: v


def _copy_list(v):
    return copy.deepcopy(list(v))


def zero(t, reg=None):
    if is_array(t):
        return [zero(t[3], reg) for _ in range(t[2] - t[1] + 1)]
    if is_struct(t):
        return {dn: (copy.deepcopy(init.v) if init is not None and init.v is not None else zero(mt, reg)) for _up, dn, mt, init in t[2]}
    if is_ufb(t):
        if reg is None or t[1].upper() not in reg.fbs:
            raise CompileError(_tr('功能块 {name} 没有定义', name=t[1]))
        return reg.fbs[t[1].upper()].new_instance(reg)
    defs = reg.defs if reg is not None else FB_DEFS
    if t in defs:
        return FBInst(t, defs)
    return False if t == 'BOOL' else 0.0 if t in REALS else '' if t == 'STRING' else 0


def type_sig(t):
    return tname(t)


# ---------------------------------------------------------------- 内存
class Mem:
    """PLC 内存：变量值、字节映像、时钟（微秒）、调用帧、梯形图元件通断和沿记忆。可 deepcopy / pickle。"""
    def __init__(self):
        self.v = {}
        self.now = 0
        self.ld = {}          # 元件编号 → (左侧能流, 右侧能流, 触点闭合/条件)
        self.edge = {}        # 沿触点的上一次值
        self.rungs = []       # 每个梯级末端能流
        self.img = _img.S7Memory()
        self.A = self.img.areas
        self.I, self.Q, self.M = self.A[(0x81, 0)], self.A[(0x82, 0)], self.A[(0x83, 0)]
        self.inst = None      # 当前 FB 实例
        self.tmp = {}         # 当前临时变量
        self.root = (self.ld, self.rungs, self.edge)
        self.bst = {}         # FC / 其它 OB 的梯形图状态：块名 → (ld, rungs, edge)
        self.events = []      # 不停机的运行错误（西门子写法 on_error=diag）：[(文字, 块, 行)]，运行时搬进诊断缓冲区
        self.lt = {}          # 块名 → 最近一次调用结束时的临时变量（在线监视 FC 用）
        self.p = False

    def diag_add(self, msg, blk='', line=0):
        if len(self.events) < 100:
            self.events.append((msg, blk, line))

    def __setstate__(self, d):
        self.__dict__.update(d)
        if 'img' not in d:                       # 6.x 的快照：没有字节映像
            self.img = _img.S7Memory()
            self.A = self.img.areas
            self.I, self.Q, self.M = self.A[(0x81, 0)], self.A[(0x82, 0)], self.A[(0x83, 0)]
            self.inst, self.tmp, self.bst, self.events = None, {}, {}, []
            self.root = (self.ld, self.rungs, self.edge)
        if 'lt' not in d:
            self.lt = {}


class Sym:
    __slots__ = ('name', 'key', 'type', 'addr', 'section', 'constant', 'retain', 'init', 'comment', 'io', 'line', 'implicit',
                 'store', 'blk', 'db', '_acc')

    def __init__(self, name, key, typ, addr=None, section='VAR', constant=False, retain=False, init=None, comment='', io=None, line=0,
                 implicit=False, store=None, blk=None):
        self.name, self.key, self.type, self.addr, self.section = name, key, typ, addr, section
        self.constant, self.retain, self.init, self.comment, self.io, self.line = constant, retain, init, comment, io, line
        self.implicit = implicit
        self.store = store          # None = 全局（键是地址时在字节映像里）；'I' 实例；'T' 临时；'C' 内联常量；'DBI' 非优化 DB
        self.blk = blk              # 局部变量所属块名
        self.db = None              # 非优化 DB：(DB 号, 布局)
        self._acc = None

    @property
    def where(self):
        if self.store:
            return self.store
        return 'IMG' if isinstance(self.key, str) and self.key.startswith('%') else 'G'


def addr_type(addr):
    a = _parse_addr(addr)
    if not a:
        return None
    return {'X': 'BOOL', 'B': 'BYTE', 'W': 'INT', 'D': 'DINT', 'L': 'LINT'}[a.size]


# ---------------------------------------------------------------- 字节映像访问
def img_acc(addr, typ, ctx=None, node=None):
    """地址 + 声明类型 → (读闭包, 写闭包)。"""
    a = _parse_addr(addr)
    if a is None:
        raise CompileError(_tr('地址 {addr} 写法不对', addr=addr), getattr(node, 'line', 0))
    t = typ if isinstance(typ, str) else 'DINT'
    nb = max(1, {'X': 0, 'B': 1, 'W': 2, 'D': 4, 'L': 8}[a.size])
    if a.area == 'DB':
        if ctx is not None:
            ctx.need_db(a.db, a.byte + nb, node)
    elif a.byte + nb > AREA_BYTES[a.area]:
        lim = AREA_BYTES[a.area] - 1
        raise CompileError(_tr('地址 {addr} 超出范围（{area} 区字节 0..{lim}）', addr=addr, area=a.area, lim=lim), getattr(node, 'line', 0))
    if t == 'STRING':
        raise CompileError(_tr('字符串不能放在绝对地址上（{addr}）', addr=addr), getattr(node, 'line', 0))
    if t in REALS and _img.width_problem(a.size, t):
        raise CompileError(_tr('{t} 要放在 {n} 字节的地址上（例如 %MD4），{addr} 不行', t=t, n=_img.TYPE_BYTES[t], addr=addr), getattr(node, 'line', 0))
    return _img.getter(a.area, a.db, a.byte, a.bit, a.size, t), _img.setter(a.area, a.db, a.byte, a.bit, a.size, t)


def sym_getter(s):
    """符号 → 读闭包 fn(m)（按存储位置）。"""
    acc = s._acc
    if acc is not None and acc[0] is not None:
        return acc[0]
    w = s.where
    k = s.key
    if w == 'G':
        g = lambda m, k=k: m.v[k]                            # noqa: E731
    elif w == 'IMG':
        g = img_acc(k, s.type)[0]
    elif w == 'I':
        g = lambda m, k=k: m.inst.f[k]                       # noqa: E731
    elif w == 'T':
        g = lambda m, k=k: m.tmp[k]                          # noqa: E731
    elif w == 'C':
        cv = s.init if s.init is not None else zero(s.type)
        g = lambda m, v=cv: v                                # noqa: E731
    elif w == 'DBI':
        g = _dbimg_value_getter(s)
    else:
        raise CompileError(_tr('内部错误：未知存储 {w}', w=w))
    s._acc = (g, acc[1] if acc else None)
    return g


def sym_setter(s):
    """符号 → 写闭包 fn(m, v)（v 已按类型规整）。"""
    acc = s._acc
    if acc is not None and acc[1] is not None:
        return acc[1]
    w = s.where
    k = s.key
    if w == 'G':
        def f(m, v, k=k):
            m.v[k] = v
    elif w == 'IMG':
        f = img_acc(k, s.type)[1]
    elif w == 'I':
        def f(m, v, k=k):
            m.inst.f[k] = v
    elif w == 'T':
        def f(m, v, k=k):
            m.tmp[k] = v
    else:
        f = None
    s._acc = (acc[0] if acc else None, f)
    return f


# ---------------------------------------------------------------- 非优化 DB 的布局（S7 规则：BOOL 按位紧排，字节按字节，其余偶数字节对齐）
def type_bits(t):
    """非优化存储里占多少位（结构体、数组按偶数字节取整）。"""
    if t == 'BOOL':
        return 1
    if isinstance(t, str) and t in _img.TYPE_BYTES:
        return _img.TYPE_BYTES[t] * 8
    if is_array(t):
        n = t[2] - t[1] + 1
        return _round_even_bits(n * _stride(t[3]))
    if is_struct(t):
        return layout_struct(t)[1]
    raise CompileError(_tr('{t} 不能放进非优化的数据块（只支持基本类型、数组和结构体，不支持字符串和功能块）', t=tname(t)))


def _round_even_bits(bits):
    by = (bits + 7) // 8
    return (by + (by & 1)) * 8


def _align(t):
    """起始位置对齐：BOOL 不对齐（连续的紧排），1 字节类型按字节，其余按偶数字节。"""
    if t == 'BOOL':
        return 1
    if isinstance(t, str) and _img.TYPE_BYTES.get(t) == 1:
        return 8
    return 16


def _stride(t):
    if t == 'BOOL':
        return 1
    b = type_bits(t)
    return b if _align(t) <= 8 else _round_even_bits(b) if not (isinstance(t, str) and t in _img.TYPE_BYTES) else b


def layout_struct(t):
    """STRUCT 类型 → ({声明名: (位偏移, 类型)}, 总位数)。"""
    off, out = 0, {}
    prev_bool = False
    for _up, dn, mt, _init in t[2]:
        al = _align(mt)
        if mt != 'BOOL' and prev_bool:
            off = (off + 7) // 8 * 8
        if al > 1:
            off = (off + al - 1) // al * al
        out[dn] = (off, mt)
        off += type_bits(mt)
        prev_bool = mt == 'BOOL'
    return out, _round_even_bits(off) if off else 16


def _dbimg_value_getter(s):
    """非优化 DB 整体的值（在线监视用）：读出每个成员 → 字典。"""
    dbn, typ = s.db
    key = (0x84, dbn)

    def rd(m, t, bit_off):
        if t == 'BOOL':
            return (m.A[key][bit_off >> 3] >> (bit_off & 7)) & 1 == 1
        if isinstance(t, str):
            return _img.dyn_getter(lambda mm: mm.A[key], t)(m, bit_off >> 3, 0)
        if is_array(t):
            st_ = _stride(t[3])
            return [rd(m, t[3], bit_off + i * st_) for i in range(t[2] - t[1] + 1)]
        lay, _ = layout_struct(t)
        return {dn: rd(m, mt, bit_off + o) for dn, (o, mt) in lay.items()}
    return lambda m: rd(m, typ, 0)


# ---------------------------------------------------------------- 类型登记（每次编译一份）
class UserFB:
    """用户 FB 的接口（编译期）。参数和静态变量按声明名存在实例的 f 里。"""
    def __init__(self, name, block):
        self.name, self.block = name, block
        self.members = {}      # 大写名 → (声明名, 类型, 段, 初值)
        self.order = []        # [(段, 声明名)]

    def add(self, dn, typ, section, init):
        self.members[dn.upper()] = (dn, typ, section, init)
        self.order.append((section, dn))

    def member(self, name):
        return self.members.get(str(name).upper())

    def new_instance(self, reg):
        inst = FBInst.__new__(FBInst)
        inst.t = self.name
        inst.user = True
        f = {}
        for dn, typ, sec, init in self.members.values():
            f[dn] = copy.deepcopy(init) if init is not None else zero(typ, reg)
        inst.f = f
        return inst


class UserFC:
    def __init__(self, name, block, ret):
        self.name, self.block, self.ret = name, block, ret
        self.params = {}       # 大写名 → (声明名, 类型, 段, 初值)
        self.order = []


class TypeReg:
    def __init__(self, dialect='iec'):
        self.dialect = dialect
        self.defs = fb_defs(dialect)       # 标准功能块（西门子写法下 SR / RS 对调）
        self.fbs = {}                      # 大写名 → UserFB
        self.fcs = {}                      # 大写名 → UserFC
        self.udts = {}                     # 大写名 → STRUCT 类型
        self.blocks = {}                   # 大写名 → BlockC

    def fbdef(self, t):
        """标准功能块类型 → FB_DEFS 条目；用户 FB → None。"""
        return self.defs.get(t) if isinstance(t, str) else None

    def is_fb(self, t):
        return (isinstance(t, str) and t in self.defs) or is_ufb(t)


_DEFAULT_REG = None


def default_reg():
    global _DEFAULT_REG
    if _DEFAULT_REG is None:
        _DEFAULT_REG = TypeReg('iec')
    return _DEFAULT_REG


# ---------------------------------------------------------------- 编译后的块
class BlockC:
    """一个编译后的块（OB / FB / FC）。CALL 指令引用它（链接前 code 为空，编译完填上）。"""
    def __init__(self, name, kind, number=0, lang='ST'):
        self.name, self.kind, self.number, self.lang = name, kind, number, lang
        self.code = ()
        self.lines = []
        self.rungs = 0
        self.syms = []                 # 局部符号
        self.tmp_proto = []            # [(键, 类型, 初值)]
        self.simple_tmp = True
        self.ld = False                # 有梯形图状态（LD 块）
        self.fb = None                 # UserFB
        self.fc = None                 # UserFC
        self.cycle_ms = 0
        self.src = None                # 规整后的块定义（LD 已补齐元件 id）
        self.hash = ''
        self.calls = set()             # 调用的块（大写名）
        self.xref = {}
        self.reg = None

    def new_tmp(self):
        if self.simple_tmp:
            return {k: v for k, _t, v in self.tmp_proto}
        return {k: (copy.deepcopy(v) if v is not None else zero(t, self.reg)) for k, t, v in self.tmp_proto}

    def ldstate(self, m, inst):
        """梯形图元件状态：FB 跟着实例走，FC / OB 跟着块走。"""
        if inst is not None and self.kind == 'FB':
            d = inst.__dict__
            s = d.get('_lds')
            if s is None:
                s = d['_lds'] = ({}, [False] * self.rungs, {})
            return s
        s = m.bst.get(self.name)
        if s is None:
            s = m.bst[self.name] = ({}, [False] * self.rungs, {})
        return s


class CallSpec:
    """CALL 指令的参数：被调块、进入（在调用者环境里求输入、建实例/临时变量）、离开（取输出）。"""
    __slots__ = ('block', 'enter', 'leave', 'en', 'skip', 'inst_desc')

    def __init__(self, block, enter, leave, en=None, skip=None, inst_desc=''):
        self.block, self.enter, self.leave, self.en, self.skip, self.inst_desc = block, enter, leave, en, skip, inst_desc


# ---------------------------------------------------------------- 编译上下文
class Ctx:
    def __init__(self, io=None, reg=None, dialect='iec'):
        self.syms: dict[str, Sym] = {}         # 全局：大写名 → 符号
        self.lsyms: dict[str, Sym] = {}        # 当前块的局部符号
        self.addr_syms: dict[str, Sym] = {}    # 地址 → 符号
        self.errors, self.warnings = [], []
        self.io = io or []
        self.loc = {}                          # 当前位置附加信息（梯形图：rung / elem）
        self.used_addrs = {}
        self.xref = {}                         # 交叉引用：变量名 → [{k: R 读 / W 写 / S 置位 / R 复位 / C 调用, line|rung, elem, f}]
        self.wkind = 'W'                       # compile_target 记录的写入种类（梯形图置位/复位线圈临时改成 S / RS）
        self.noref = False
        self.reg = reg or default_reg()
        self.dialect = dialect
        self.blk = None                        # 当前在编译的块（BlockC）
        self.precalls = []                     # 表达式里的函数（FC）调用：先于语句执行（CallSpec 列表）
        self.slot = 0
        self.nostop = False                    # 西门子写法 on_error=diag：除零、越界不停机，写诊断缓冲区
        self.dbs = {}                          # DB 号 → {'name','optimized','size'}
        self.hint = None                       # 赋值目标的类型（SCALE_X 用）
        self.labels = {}

    @property
    def bname(self):
        return self.blk.name if self.blk is not None else ''

    def ref(self, name, kind, node=None, field=None):
        if self.noref or not name:
            return
        if self.loc.get('rung') is not None:
            d = {'k': kind, 'rung': self.loc['rung'], 'elem': self.loc.get('elem')}
        else:
            d = {'k': kind, 'line': getattr(node, 'line', 0) or 0}
        if field:
            d['f'] = field
        lst = self.xref.setdefault(name, [])
        if d not in lst:
            lst.append(d)

    # -- 报错
    def error(self, msg, node=None, line=0, col=0, **kw):
        line = getattr(node, 'line', line) if node is not None else line
        col = getattr(node, 'col', col) if node is not None else col
        raise CompileError(msg, line, col, **kw)

    def warn(self, msg, node=None, line=0):
        d = {'line': getattr(node, 'line', line) if node is not None else line, 'msg': msg}
        d.update(self.loc)
        self.warnings.append(d)

    # -- 符号
    def declare(self, sym: Sym, node=None, local=False):
        up = sym.name.upper()
        table = self.lsyms if local else self.syms
        if up in table and not table[up].implicit:
            prev = table[up]
            if prev.io is not None and sym.io is None:
                # 程序里重新声明了 I/O 表里的同名变量：以程序为准，但地址类型必须一致
                if sym.addr and sym.addr != prev.addr:
                    self.warn(_tr('变量 {name} 在 I/O 表里是 {addr}，程序里声明成了 {addr2}，按程序的地址', name=sym.name, addr=prev.addr, addr2=sym.addr))
            else:
                self.error(_tr('变量 {name} 重复声明', name=sym.name) + (_tr('（第 {line} 行已经声明过）', line=prev.line) if prev.line else ''), node)
        if sym.addr:
            other = self.addr_syms.get(sym.addr)
            if other and other.name.upper() != up and other.io is None and sym.io is None:
                self.warn(_tr('地址 {addr} 同时给了 {name} 和 {name2}，两个名字指向同一个存储单元', addr=sym.addr, name=other.name, name2=sym.name))
            self.addr_syms[sym.addr] = sym
        table[up] = sym

    def lookup(self, name, node=None, scope='any'):
        up = name.upper()
        s = None
        if scope in ('any', 'local'):
            s = self.lsyms.get(up)
        if s is None and scope in ('any', 'global'):
            s = self.syms.get(up)
        if s is None:
            pool = list(self.lsyms) if scope == 'local' else list(self.syms) if scope == 'global' else list(self.lsyms) + list(self.syms)
            cands = difflib.get_close_matches(up, pool, n=1, cutoff=0.6)
            cs = (self.lsyms.get(cands[0]) or self.syms.get(cands[0])) if cands else None
            hint = _tr('，是不是 {name}？', name=cs.name) if cs else _tr('，请先在变量表里声明')
            if scope == 'local':
                self.error(_tr('块 {blk} 的接口里没有 #{name}{hint}', blk=self.bname, name=name, hint=hint), node)
            self.error(_tr('没有声明变量 {name}{hint}', name=name, hint=hint), node)
        return s

    def find(self, name, scope='any'):
        up = str(name).upper()
        s = self.lsyms.get(up) if scope in ('any', 'local') else None
        if s is None and scope in ('any', 'global'):
            s = self.syms.get(up)
        return s

    def addr_sym(self, addr):
        s = self.addr_syms.get(addr)
        if s:
            return s
        t = addr_type(addr)
        s = Sym(addr, addr, t, addr=addr, implicit=True)
        self.addr_syms[addr] = s
        return s

    def need_db(self, n, end, node=None):
        d = self.dbs.get(n)
        if d is None:
            self.error(_tr('DB{n} 不存在（先在项目里建这个数据块）', n=n), node)
        if d['optimized']:
            self.error(_tr('“{name}”（DB{n}）是优化访问的数据块，不能用绝对地址访问；用符号访问（"{name}".变量），或在数据块属性里取消“优化的块访问”',
                           name=d['name'], n=n), node)
        if end > d['size']:
            self.error(_tr('地址超出 DB{n} 的范围（{size} 字节）', n=n, size=d['size']), node)

    def new_slot(self):
        self.slot += 1
        return ('$r', self.slot)

    def runtime_error(self, msg, node):
        """不停机模式下的运行错误：返回 fn(m) 记诊断事件；停机模式返回 None（调用者 raise PlcError）。"""
        if not self.nostop:
            return None
        blk, line = self.bname, getattr(node, 'line', 0) or 0
        return lambda m, msg=msg, blk=blk, line=line: m.diag_add(msg, blk, line)


def parse_type(text, ctx=None, node=None):
    """'BOOL' / 'TON' / 'ARRAY[0..9] OF INT' / 'Motor_t' → 类型（字符串或元组）。"""
    if isinstance(text, st.Node):
        tr = text
    else:
        s = str(text or '').strip()
        if not s:
            raise CompileError(_tr('缺少数据类型'), getattr(node, 'line', 0))
        if s.startswith('"') and s.endswith('"') and len(s) > 2:
            s = s[1:-1]
            if ctx is not None and s.upper() in (ctx.reg.udts.keys() | ctx.reg.fbs.keys()):
                return _type_of_ref(st.TypeRef(s, None, None, None, None, True), ctx)
        try:
            p = st.Parser(s)
            tr = p.type_ref()
            if not p.is_('EOF'):
                raise st.StError(_tr('类型写法不对'))
        except st.StError:
            raise CompileError(_tr('不认识的数据类型：{s}', s=s), getattr(node, 'line', 0))
    return _type_of_ref(tr, ctx)


def _type_of_ref(tr, ctx=None):
    reg = ctx.reg if ctx is not None else default_reg()
    if tr.name == 'ARRAY':
        e = _type_of_ref(tr.elem, ctx)
        if tr.hi < tr.lo:
            raise CompileError(_tr('数组上界小于下界'), tr.line, tr.col)
        if tr.hi - tr.lo > 10000:
            raise CompileError(_tr('数组太大（最多 10001 个元素）'), tr.line, tr.col)
        return ('ARRAY', tr.lo, tr.hi, e)
    if tr.name == 'STRUCT':
        return _struct_of(tr.members or [], '', ctx)
    n = tr.name.upper()
    n = st.TYPE_ALIAS.get(n, n)
    if not tr.quoted and (n in ELEMENTARY or n in reg.defs):
        return n
    if n in reg.udts:
        return reg.udts[n]
    if n in reg.fbs:
        return ('FB', reg.fbs[n].name)
    if tr.quoted and (n in ELEMENTARY or n in reg.defs):
        return n
    if n in reg.fcs:
        raise CompileError(_tr('{name} 是函数（FC），不能当数据类型（只有 FB 能建实例）', name=tr.name), tr.line, tr.col)
    pool = list(ELEMENTARY | set(reg.defs)) + [u.name for u in reg.fbs.values()] + [t[1] for t in reg.udts.values()]
    cands = difflib.get_close_matches(n, [x.upper() for x in pool], n=1, cutoff=0.6)
    raise CompileError(_tr('不认识的数据类型：{name}', name=tr.name) + (_tr('，是不是 {v}？', v=cands[0]) if cands else _tr('（可用：BOOL、INT、DINT、REAL、TIME、TON、TOF、TP、CTU、CTD…）')),
                       tr.line, tr.col)


def _struct_of(members, name, ctx):
    out, seen = [], set()
    for d in members:
        if d.name.upper() in seen:
            raise CompileError(_tr('结构体成员 {name} 重复', name=d.name), d.line, d.col)
        seen.add(d.name.upper())
        t = _type_of_ref(d.type, ctx) if isinstance(d.type, st.Node) else parse_type(d.type, ctx)
        if (isinstance(t, str) and t in (ctx.reg.defs if ctx else FB_DEFS)) or is_ufb(t):
            raise CompileError(_tr('结构体里不能放功能块实例（{name}）', name=d.name), d.line, d.col)
        init = None
        if d.init is not None:
            init = const_value(d.init, ctx or Ctx(), t) if isinstance(d.init, st.Node) else d.init
        out.append((d.name.upper(), d.name, t, _Init(init)))
    return ('STRUCT', name, tuple(out))


# ---------------------------------------------------------------- 类型运算
def unify(a, b, ctx, node, what='运算'):
    if a == b:
        return a
    if a == 'ANY_INT' and is_num(b):
        return b
    if b == 'ANY_INT' and is_num(a):
        return a
    if a == 'ANY_REAL' and is_num(b):
        return b if is_real(b) else 'REAL'
    if b == 'ANY_REAL' and is_num(a):
        return a if is_real(a) else 'REAL'
    if is_int(a) and is_int(b):
        ra, rb = INT_RANGE[a], INT_RANGE[b]
        if ra[0] <= rb[0] and ra[1] >= rb[1]:
            return a
        if rb[0] <= ra[0] and rb[1] >= ra[1]:
            return b
        return 'LINT' if 'LINT' in (a, b) or 'ULINT' in (a, b) or 'UDINT' in (a, b) or 'DWORD' in (a, b) else 'DINT'
    if is_num(a) and is_num(b):
        return 'LREAL' if 'LREAL' in (a, b) else 'REAL'
    ctx.error(_tr('{what}两边类型不一致：{tname} 和 {tname2}', what=what, tname=tname(a), tname2=tname(b)), node)


def _lit_num(n):
    """字面常数（可带负号）→ 数值；不是字面常数 → None。"""
    neg = False
    if isinstance(n, st.Unary) and n.op == '-':
        n, neg = n.e, True
    if isinstance(n, st.Num) and n.kind in ('INT', 'REAL') and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
        return -n.value if neg else n.value
    return None


def _const_index(ix, lo, hi, nm, ctx):
    """常量下标超出数组范围：编译时就报（西门子编程软件也在编译时报）。"""
    i = _lit_num(ix)
    if isinstance(i, int) and isinstance(lo, int) and isinstance(hi, int) and not lo <= i <= hi:
        ctx.error(_tr('数组下标 {i} 超出 {nm} 的范围（{lo}..{hi}）', i=i, nm=nm, lo=lo, hi=hi), ix)


def check_assign(target_t, value_t, ctx, node, what='赋值'):
    """能否把 value_t 赋给 target_t；不行就报错，可能丢精度就警告。"""
    if target_t == value_t:
        return
    if isinstance(target_t, tuple) or isinstance(value_t, tuple):
        if same_type(target_t, value_t) and not is_ufb(target_t):
            return
        if is_ufb(target_t) or is_ufb(value_t):
            ctx.error(_tr('功能块实例不能直接赋值（{tname} → {tname2}）', tname=tname(value_t), tname2=tname(target_t)), node)
        ctx.error(_tr('{what}类型不匹配：不能把 {tname} 赋给 {tname2}', what=what, tname=tname(value_t), tname2=tname(target_t)), node)
    if target_t in ctx.reg.defs or value_t in ctx.reg.defs:
        ctx.error(_tr('功能块实例不能直接赋值（{tname} → {tname2}）', tname=tname(value_t), tname2=tname(target_t)), node)
    if value_t == 'ANY_INT' and (is_num(target_t)):
        v = _lit_num(node)
        if is_int(target_t) and isinstance(v, int) and target_t in INT_RANGE and not INT_RANGE[target_t][0] <= v <= INT_RANGE[target_t][1]:
            ctx.warn(_tr('常量 {v} 超出 {tname} 的范围（{lo}…{hi}）', v=v, tname=tname(target_t), lo=INT_RANGE[target_t][0],
                         hi=INT_RANGE[target_t][1]), node)
        return
    if value_t == 'ANY_INT' and target_t == 'TIME':
        ctx.error(_tr('{what}类型不匹配：时间要写成 T#2s 这种格式，或者用 DINT_TO_TIME(...)', what=what), node)
    if value_t == 'ANY_REAL' and is_real(target_t):
        return
    if is_int(value_t) and is_int(target_t):
        rv, rt = INT_RANGE.get(value_t, (0, 0)), INT_RANGE[target_t]
        if rv[0] < rt[0] or rv[1] > rt[1]:
            ctx.warn(_tr('把 {tname} 赋给 {tname2} 可能溢出（隐式转换）', tname=tname(value_t), tname2=tname(target_t)), node)
        return
    if is_int(value_t) and is_real(target_t):
        return
    if is_real(value_t) and is_real(target_t):
        return
    if is_real(value_t) and is_int(target_t):
        ctx.error(_tr('{what}类型不匹配：不能把 {tname} 赋给 {tname2}（会丢掉小数），请用 REAL_TO_{v}(...)', what=what, tname=tname(value_t), tname2=tname(target_t), v=target_t if target_t != "ANY_INT" else "INT"), node)
    if value_t == 'BOOL' or target_t == 'BOOL':
        ctx.error(_tr('{what}类型不匹配：不能把 {tname} 赋给 {tname2}', what=what, tname=tname(value_t), tname2=tname(target_t)) +
                  (_tr('（布尔量转数值用 BOOL_TO_INT(...)）') if value_t == 'BOOL' else _tr('（数值转布尔可以写成 x <> 0）')), node)
    if value_t == 'TIME' or target_t == 'TIME':
        ctx.error(_tr('{what}类型不匹配：不能把 {tname} 赋给 {tname2}（时间和数值互转用 TIME_TO_DINT / DINT_TO_TIME）', what=what, tname=tname(value_t), tname2=tname(target_t)), node)
    ctx.error(_tr('{what}类型不匹配：不能把 {tname} 赋给 {tname2}', what=what, tname=tname(value_t), tname2=tname(target_t)), node)


def concrete(t):
    return {'ANY_INT': 'DINT', 'ANY_REAL': 'REAL'}.get(t, t)


def _no_fault(m):
    """西门子写法的算术错误：不停机（on_error=diag 时另外写诊断缓冲区）。"""


def _idiv(a, b):
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def _imod(a, b):
    return a - _idiv(a, b) * b


# ---------------------------------------------------------------- 符号读取（按作用域）
def _resolve_name(e, ctx):
    """Name / LName / GName → 符号；GName 找不到且是 IEC 写法时返回 None（老程序把 "…" 当字符串）。"""
    if isinstance(e, st.LName):
        return ctx.lookup(e.name, e, 'local')
    if isinstance(e, st.GName):
        s = ctx.find(e.name, 'global')
        if s is None:
            if ctx.dialect != 'siemens' and ctx.find(e.name, 'local') is None and e.name.upper() not in ctx.reg.blocks:
                return None
            if e.name.upper() in ctx.reg.blocks:
                ctx.error(_tr('“{name}”是一个块，不是变量', name=e.name), e)
            return ctx.lookup(e.name, e, 'global')
        return s
    return ctx.lookup(e.name, e)


def _fb_path(e, ctx):
    """标准功能块实例的多级成员 → 本软件存放的成员：西门子 PID_Compact 背景里的 "PID".Retain.CtrlParams.Gain、
    "PID".Config.InputPerOn 等（定义里的 paths 表）。不是这种写法原样返回。"""
    fields = []
    x = e
    while isinstance(x, st.Member):
        fields.append(x.field)
        x = x.base
    if len(fields) < 2 or not isinstance(x, (st.Name, st.LName, st.GName)):
        return e
    s = ctx.find(x.name, 'local' if isinstance(x, st.LName) else 'global' if isinstance(x, st.GName) else 'any')
    if s is None or not isinstance(s.type, str) or s.type not in ctx.reg.defs:
        return e
    paths = ctx.reg.defs[s.type].get('paths')
    if not paths:
        return e
    path = '.'.join(reversed(fields))
    fld = next((v for k, v in paths.items() if k.upper() == path.upper()), None)
    if fld is None:
        ctx.error(_tr('{name} 没有成员 .{path}（本软件支持：{join}）', name=x.name, path=path, join=_tr('、').join('.' + k for k in paths)), e)
    return st.Member(x, fld, line=e.line, col=e.col)


# ---------------------------------------------------------------- 表达式
def compile_expr(e, ctx: Ctx):
    """→ (fn(m) -> 值, 类型)"""
    if isinstance(e, st.Num):
        v = e.value
        k = e.kind
        if k == 'INT':
            return (lambda m, v=v: v), 'ANY_INT'
        if k == 'REAL':
            return (lambda m, v=v: v), 'ANY_REAL'
        if k == 'BOOL':
            return (lambda m, v=v: v), 'BOOL'
        if k == 'TIME':
            iv = int(round(v))
            return (lambda m, v=iv: v), 'TIME'
        if k in INT_RANGE or k in REALS:             # 带类型的常量 WORD#16#FF
            tv = wrapper(k)(v)
            return (lambda m, v=tv: v), k
        return (lambda m, v=v: v), 'STRING'
    if isinstance(e, (st.Name, st.LName, st.GName)):
        s = _resolve_name(e, ctx)
        if s is None:                                # IEC：找不到的 "…" 是字符串常量（6.0 写法）
            return (lambda m, v=e.name: v), 'STRING'
        if s.type in ctx.reg.defs:
            ctx.error(_tr('{name} 是功能块实例，要读它的输出，例如 {name}.{pout}', name=s.name, pout=ctx.reg.defs[s.type]["pout"]), e)
        ctx.ref(s.name, 'R', e)
        if s.where == 'G':
            key = s.key
            return (lambda m, k=key: m.v[k]), s.type
        return sym_getter(s), s.type
    if isinstance(e, st.Addr):
        s = ctx.addr_sym(e.addr)
        ctx.used_addrs[e.addr] = s.type
        ctx.ref(s.name, 'R', e)
        if not s.implicit and s.where != 'IMG':
            return sym_getter(s), s.type
        return img_acc(e.addr, s.type, ctx, e)[0], s.type
    if isinstance(e, st.Member):
        return _member(_fb_path(e, ctx), ctx)
    if isinstance(e, st.Index):
        return _index(e, ctx)
    if isinstance(e, st.Unary):
        f, t = compile_expr(e.e, ctx)
        if e.op == 'NOT':
            if t == 'BOOL':
                return (lambda m, f=f: not f(m)), 'BOOL'
            if t in BITSTR or is_int(t):
                w = wrapper(concrete(t))
                return (lambda m, f=f, w=w: w(~f(m))), t
            ctx.error(_tr('NOT 只能用于布尔量或整数，这里是 {tname}', tname=tname(t)), e)
        if not (is_num(t) or t == 'TIME'):
            ctx.error(_tr('负号只能用于数值，这里是 {tname}', tname=tname(t)), e)
        w = num_wrapper(t)
        return (lambda m, f=f, w=w: w(-f(m))), t
    if isinstance(e, st.Bin):
        return _binop(e, ctx)
    if isinstance(e, st.Call):
        return _call(e, ctx)
    ctx.error(_tr('无法编译的表达式'), e)


def _ctr_q(ctx, t, fld, node):
    """西门子写法里读计数器实例的 .Q：能运行，但提示真实 PLC 上要写 .QU / .QD。"""
    if ctx.dialect == 'siemens' and fld == 'Q' and t in CTR_Q:
        ctx.warn(_tr('西门子的 {type} 实例里，输出 Q 要读成 .{good}：写 .Q 这里能运行，西门子编程软件会报“未定义”', type=t, good=CTR_Q[t]), node)


def _fb_member_type(ctx, t, fld, node, for_write=False):
    """功能块实例（标准或用户）的成员 → (存放的键, 类型, 是否输出)。"""
    d = ctx.reg.fbdef(t)
    if d is not None:
        fld = str(fld).upper()
        if not for_write:
            _ctr_q(ctx, t, fld, node)
        fld = member_key(d, fld)
        ft = d['out'].get(fld) or d['in'].get(fld) or (d.get('stat') or {}).get(fld)
        if not ft:
            ctx.error(_tr('{type} 没有成员 {fld}（可用：{join}）', type=t, fld=fld, join=_tr('、').join(list(d["in"]) + list(d["out"]))), node)
        return fld, ft, fld in d['out']
    u = ctx.reg.fbs[t[1].upper()]
    mm = u.member(fld)
    if mm is None or mm[2] == 'VAR_TEMP':
        ctx.error(_tr('{type} 没有成员 {fld}（可用：{join}）', type=u.name, fld=fld,
                      join=_tr('、').join(dn for dn, _t, sec, _i in u.members.values() if sec in ('VAR_INPUT', 'VAR_OUTPUT', 'VAR_IN_OUT', 'VAR'))), node)
    return mm[0], mm[1], mm[2] == 'VAR_OUTPUT'


def _member(e, ctx):
    base = e.base
    if isinstance(base, (st.Name, st.LName, st.GName)):
        s = _resolve_name(base, ctx)
        if s is not None and s.type in ctx.reg.defs and s.where == 'G':
            d = ctx.reg.defs[s.type]
            fld = e.field.upper()
            _ctr_q(ctx, s.type, fld, e)
            fld = member_key(d, fld)
            ft = d['out'].get(fld) or d['in'].get(fld) or (d.get('stat') or {}).get(fld)
            if not ft:
                ctx.error(_tr('{type} 没有成员 {fld}（可用：{join}）', type=s.type, fld=fld, join=_tr('、').join(list(d["in"]) + list(d["out"]))), e)
            ctx.ref(s.name, 'R', e, fld)
            key = s.key
            return (lambda m, k=key, f=fld: m.v[k].f[f]), ft
        if s is not None and s.where == 'DBI':
            ctx.ref(s.name, 'R', e, e.field)
            g, _s, t = _dbimg_place(e, ctx)
            return g, t
    if isinstance(base, (st.Member, st.Index)) and _is_dbimg(base, ctx):
        ctx.noref = True
        try:
            g, _s, t = _dbimg_place(e, ctx)
        finally:
            ctx.noref = False
        return g, t
    bf, bt = _base_expr(base, ctx)
    if ctx.reg.is_fb(bt):
        key, ft, _out = _fb_member_type(ctx, bt, e.field, e)
        if isinstance(base, (st.Name, st.LName, st.GName)):
            ctx.ref(getattr(base, 'name', ''), 'R', e, key)
        return (lambda m, bf=bf, k=key: bf(m).f[k]), ft
    if is_struct(bt):
        mm = next((x for x in bt[2] if x[0] == e.field.upper()), None)
        if mm is None:
            ctx.error(_tr('{tname} 没有成员 {fld}（可用：{join}）', tname=tname(bt), fld=e.field, join=_tr('、').join(x[1] for x in bt[2])), e)
        return (lambda m, bf=bf, k=mm[1]: bf(m)[k]), mm[2]
    if e.field.isdigit() and (is_int(bt)):
        bit = int(e.field)
        lo, hi = INT_RANGE.get(bt, (0, 0))
        if bit >= (hi - lo + 1).bit_length() - 1:
            ctx.error(_tr('{tname} 没有第 {bit} 位', tname=tname(bt), bit=bit), e)
        return (lambda m, bf=bf, b=bit: bool((bf(m) >> b) & 1)), 'BOOL'
    ctx.error(_tr('“.{field}”只能用在功能块实例上（例如 T1.Q）或整数取位（例如 w.3）', field=e.field), e)


def _base_expr(base, ctx):
    """成员 / 下标的基：可以是功能块实例、结构体、数组（不报"功能块实例要读输出"）。"""
    if isinstance(base, (st.Name, st.LName, st.GName)):
        s = _resolve_name(base, ctx)
        if s is None:
            ctx.error(_tr('没有声明变量 {name}', name=base.name), base)
        if s.where == 'G':
            return (lambda m, k=s.key: m.v[k]), s.type
        return sym_getter(s), s.type
    return compile_expr(base, ctx)


def _index(e, ctx):
    if _is_dbimg(e, ctx):
        g, _s, t = _dbimg_place(e, ctx)
        return g, t
    if isinstance(e.base, (st.Name, st.LName, st.GName)):
        bf, bt = _arr_ref(e.base, ctx)
    elif isinstance(e.base, (st.Member, st.Index)):
        bf, bt = _base_expr(e.base, ctx)
    else:
        bf, bt = compile_expr(e.base, ctx)
    if not is_array(bt):
        ctx.error(_tr('{getattr} 不是数组，不能用下标', getattr=getattr(e.base, "name", "")), e)
    xf, xt = compile_expr(e.index, ctx)
    if not is_int(xt):
        ctx.error(_tr('数组下标必须是整数，这里是 {tname}', tname=tname(xt)), e.index)
    lo, hi = bt[1], bt[2]
    nm = getattr(e.base, 'name', _tr('数组'))
    _const_index(e.index, lo, hi, nm, ctx)
    soft = ctx.runtime_error(_tr('数组下标越界：{nm}（范围 {lo}..{hi}）', nm=nm, lo=lo, hi=hi), e)
    if soft is not None:
        z = zero(bt[3], ctx.reg) if not ctx.reg.is_fb(bt[3]) else None

        def gets(m, bf=bf, xf=xf, lo=lo, hi=hi, soft=soft, z=z):
            i = xf(m)
            if i < lo or i > hi:
                soft(m)
                return copy.deepcopy(z)
            return bf(m)[i - lo]
        return gets, bt[3]

    def get(m, bf=bf, xf=xf, lo=lo, hi=hi, nm=nm):
        i = xf(m)
        if i < lo or i > hi:
            raise PlcError(_tr('数组下标越界：{nm}[{i}]（范围 {lo}..{hi}）', nm=nm, i=i, lo=lo, hi=hi))
        return bf(m)[i - lo]
    return get, bt[3]


def _arr_ref(name_node, ctx):
    s = _resolve_name(name_node, ctx)
    if s is None:
        ctx.error(_tr('没有声明变量 {name}', name=name_node.name), name_node)
    ctx.ref(s.name, 'R', name_node)
    if s.where == 'G':
        key = s.key
        return (lambda m, k=key: m.v[k]), s.type
    return sym_getter(s), s.type


# -------- 非优化 DB（字节映像里）的成员访问
def _is_dbimg(e, ctx):
    while isinstance(e, (st.Member, st.Index)):
        e = e.base
    if isinstance(e, (st.Name, st.LName, st.GName)):
        s = ctx.find(e.name, 'local' if isinstance(e, st.LName) else 'global' if isinstance(e, st.GName) else 'any')
        return s is not None and s.where == 'DBI'
    return False


def _dbimg_place(e, ctx):
    """非优化 DB 里的成员 → (读, 写, 类型)。位偏移编译期算好；数组下标在运行时算。"""
    chain = []
    x = e
    while isinstance(x, (st.Member, st.Index)):
        chain.append(x)
        x = x.base
    s = _resolve_name(x, ctx)
    dbn, t = s.db
    key = (0x84, dbn)
    off_c = 0                     # 常量位偏移
    dyn = []                      # [(下标闭包, lo, hi, 步长位数, 名称)]
    for node in reversed(chain):
        if isinstance(node, st.Member):
            if not is_struct(t):
                ctx.error(_tr('“.{field}”：{tname} 没有成员', field=node.field, tname=tname(t)), node)
            lay, _ = layout_struct(t)
            mm = next((x for x in t[2] if x[0] == node.field.upper()), None)
            if mm is None:
                ctx.error(_tr('{tname} 没有成员 {fld}（可用：{join}）', tname=tname(t) if t[1] else s.name, fld=node.field, join=_tr('、').join(x[1] for x in t[2])), node)
            off_c += lay[mm[1]][0]
            t = mm[2]
        else:
            if not is_array(t):
                ctx.error(_tr('{getattr} 不是数组，不能用下标', getattr=getattr(node.base, "name", "")), node)
            xf, xt = compile_expr(node.index, ctx)
            if not is_int(xt):
                ctx.error(_tr('数组下标必须是整数，这里是 {tname}', tname=tname(xt)), node.index)
            _const_index(node.index, t[1], t[2], s.name, ctx)
            dyn.append((xf, t[1], t[2], _stride(t[3]), s.name))
            t = t[3]
    if not isinstance(t, str) or (t not in _img.TYPE_BYTES):
        if t == 'BOOL' or isinstance(t, str):
            pass
        else:
            g = _dbimg_value_getter_at(key, t, off_c, dyn, ctx, e)
            return g, None, t
    soft = ctx.runtime_error(_tr('数组下标越界（{name}）', name=s.name), e)

    def offset(m, c=off_c, dyn=tuple(dyn), soft=soft):
        o = c
        for xf, lo, hi, stride, nm in dyn:
            i = xf(m)
            if i < lo or i > hi:
                if soft is not None:
                    soft(m)
                    return None
                raise PlcError(_tr('数组下标越界：{nm}[{i}]（范围 {lo}..{hi}）', nm=nm, i=i, lo=lo, hi=hi))
            o += (i - lo) * stride
        return o
    if not dyn:
        a = (f'%DB{dbn}.DBX{off_c >> 3}.{off_c & 7}' if t == 'BOOL' else
             f'%DB{dbn}.DB{ {1: "B", 2: "W", 4: "D", 8: "L"}[_img.TYPE_BYTES[t]] }{off_c >> 3}')
        g, sset = img_acc(a, t, ctx, e)
        w = wrapper(t)
        return g, (lambda m, v, sset=sset, w=w: sset(m, w(v))), t
    buf = (lambda m, k=key: m.A[k])
    dg, ds = _img.dyn_getter(buf, t), _img.dyn_setter(buf, t)
    z = zero(t)
    w = wrapper(t)

    def g(m, offset=offset, dg=dg, z=z):
        o = offset(m)
        return z if o is None else dg(m, o >> 3, o & 7)

    def sset(m, v, offset=offset, ds=ds, w=w):
        o = offset(m)
        if o is not None:
            ds(m, o >> 3, o & 7, w(v))
    return g, sset, t


def _dbimg_value_getter_at(key, t, off_c, dyn, ctx, node):
    if dyn:
        ctx.error(_tr('非优化数据块里的数组元素是结构体时，请访问到具体成员'), node)

    class _S:
        pass
    sym = _S()
    sym.db = (key[1], t)

    def g(m, inner=_dbimg_value_getter(sym), off=off_c):
        return inner(m) if off == 0 else _read_at(m, key, t, off)
    return g


def _read_at(m, key, t, off):
    if t == 'BOOL':
        return (m.A[key][off >> 3] >> (off & 7)) & 1 == 1
    if isinstance(t, str):
        return _img.dyn_getter(lambda mm: mm.A[key], t)(m, off >> 3, 0)
    if is_array(t):
        st_ = _stride(t[3])
        return [_read_at(m, key, t[3], off + i * st_) for i in range(t[2] - t[1] + 1)]
    lay, _ = layout_struct(t)
    return {dn: _read_at(m, key, mt, off + o) for dn, (o, mt) in lay.items()}


_CMP = {'=': lambda a, b: a == b, '<>': lambda a, b: a != b, '<': lambda a, b: a < b, '>': lambda a, b: a > b,
        '<=': lambda a, b: a <= b, '>=': lambda a, b: a >= b}


def _real_lit(f, tf, to):
    """实数常量和 REAL 一起运算 / 比较时按 REAL（单精度）取值（0.1 是 0.100000001…），和真实 PLC 一样。"""
    if tf != 'ANY_REAL' or to != 'REAL':
        return f
    try:
        c = f32(f(None))
    except Exception:  # noqa: BLE001 - 不是纯常量：运行时再舍入
        return lambda m, f=f: f32(f(m))
    return lambda m, c=c: c


def _binop(e, ctx):
    op = e.op
    fa, ta = compile_expr(e.a, ctx)
    fb_, tb = compile_expr(e.b, ctx)
    if 'ANY_REAL' in (ta, tb) and 'REAL' in (ta, tb):
        fa, fb_ = _real_lit(fa, ta, tb), _real_lit(fb_, tb, ta)
    if op in ('AND', 'OR', 'XOR'):
        if ta == 'BOOL' and tb == 'BOOL':
            if op == 'AND':
                return (lambda m, a=fa, b=fb_: bool(a(m) and b(m))), 'BOOL'      # 短路求值不影响结果（表达式无副作用）
            if op == 'OR':
                return (lambda m, a=fa, b=fb_: bool(a(m) or b(m))), 'BOOL'
            return (lambda m, a=fa, b=fb_: a(m) != b(m)), 'BOOL'
        if is_int(ta) and is_int(tb):
            t = unify(ta, tb, ctx, e)
            w = wrapper(concrete(t))
            f = {'AND': lambda x, y: x & y, 'OR': lambda x, y: x | y, 'XOR': lambda x, y: x ^ y}[op]
            return (lambda m, a=fa, b=fb_, f=f, w=w: w(f(a(m), b(m)))), t
        ctx.error(_tr('{op} 两边应该都是布尔量（或都是整数），这里是 {tname} 和 {tname2}', op=op, tname=tname(ta), tname2=tname(tb)), e)
    if op in _CMP:
        if ta == 'BOOL' and tb == 'BOOL' and op in ('=', '<>'):
            pass
        elif ta == 'TIME' and tb == 'TIME' or ta == 'STRING' and tb == 'STRING':
            pass
        elif is_num(ta) and is_num(tb):
            unify(ta, tb, ctx, e, _tr('比较'))
        else:
            hint = _tr('（时间要和 T#… 比较，例如 T1.ET >= T#2s）') if 'TIME' in (ta, tb) else ''
            ctx.error(_tr('不能比较 {tname} 和 {tname2}{hint}', tname=tname(ta), tname2=tname(tb), hint=hint), e)
        c = _CMP[op]
        return (lambda m, a=fa, b=fb_, c=c: c(a(m), b(m))), 'BOOL'
    # 算术
    if 'BOOL' in (ta, tb):
        ctx.error(_tr('布尔量不能做算术运算“{op}”（逻辑运算用 AND / OR / NOT）', op=op), e)
    if op in ('/', 'MOD') and _lit_num(e.b) == 0:
        ctx.error(_tr('除数是常量 0：不能除以 0'), e.b)
    soft = ctx.runtime_error(_tr('除数为零'), e) if op in ('/', 'MOD') else None
    s7 = ctx.dialect == 'siemens'
    if soft is None and s7 and op in ('/', 'MOD'):
        soft = _no_fault          # 西门子：除零不停机（PLCSIM 实测：整数结果 0，REAL 结果 NaN）
    if ta == 'TIME' or tb == 'TIME':
        if op in ('+', '-') and ta == tb == 'TIME':
            t = 'TIME'
        elif op in ('*', '/') and ta == 'TIME' and is_num(tb):
            t = 'TIME'
        elif op == '*' and tb == 'TIME' and is_num(ta):
            t = 'TIME'
        else:
            ctx.error(_tr('时间不能和 {tname} 做“{op}”运算', tname=tname(tb if ta == "TIME" else ta), op=op), e)
        w = wrapper('TIME')
        if op == '+':
            return (lambda m, a=fa, b=fb_, w=w: w(a(m) + b(m))), t
        if op == '-':
            return (lambda m, a=fa, b=fb_, w=w: w(a(m) - b(m))), t
        if op == '*':
            return (lambda m, a=fa, b=fb_, w=w: w(round(a(m) * b(m)))), t

        def tdiv(m, a=fa, b=fb_, w=w, soft=soft):
            y = b(m)
            if y == 0:
                if soft is not None:
                    soft(m)
                    return 0
                raise PlcError(_tr('除数为零'))
            return w(int(a(m) / y))
        return tdiv, t
    if not (is_num(ta) and is_num(tb)):
        ctx.error(_tr('“{op}”两边应该是数值，这里是 {tname} 和 {tname2}', op=op, tname=tname(ta), tname2=tname(tb)), e)
    t = unify(ta, tb, ctx, e)
    real = is_real(t)
    w = num_wrapper(t)
    if op == '+':
        return (lambda m, a=fa, b=fb_, w=w: w(a(m) + b(m))), t
    if op == '-':
        return (lambda m, a=fa, b=fb_, w=w: w(a(m) - b(m))), t
    if op == '*':
        return (lambda m, a=fa, b=fb_, w=w: w(a(m) * b(m))), t
    if op == '/':
        if real:
            daz = FLT_MIN if s7 and concrete(t) == 'REAL' else 0.0

            def rdiv(m, a=fa, b=fb_, soft=soft, z=math.nan if s7 else 0.0, w=w, daz=daz):
                y = b(m)
                if -daz < y < daz:
                    y = 0.0                       # S7：非规格化的除数当 0
                if y == 0 or y != y:
                    if y != y:
                        return math.nan
                    if soft is not None:
                        soft(m)
                        return z
                    raise PlcError(_tr('除数为零'))
                return w(a(m) / y)
            return rdiv, t

        def idiv(m, a=fa, b=fb_, w=w, soft=soft):
            y = b(m)
            if y == 0:
                if soft is not None:
                    soft(m)
                    return 0
                raise PlcError(_tr('除数为零'))
            return w(_idiv(a(m), y))
        return idiv, t
    if op == 'MOD':
        if real:
            ctx.error(_tr('MOD 只能用于整数'), e)

        def imod(m, a=fa, b=fb_, w=w, soft=soft):
            y = b(m)
            if y == 0:
                if soft is not None:
                    soft(m)
                    return 0
                raise PlcError(_tr('MOD 的除数为零'))
            return w(_imod(a(m), y))
        return imod, t
    if op == '**':
        if s7:
            if 'LREAL' in (ta, tb):
                return (lambda m, a=fa, b=fb_: ieee_pow(float(a(m)), float(b(m)))), 'REAL'
            return (lambda m, a=fa, b=fb_: f32(ieee_pow(float(a(m)), float(b(m))))), 'REAL'

        def pw(m, a=fa, b=fb_):
            try:
                return float(a(m)) ** float(b(m))
            except (OverflowError, ZeroDivisionError, ValueError):
                raise PlcError(_tr('乘方运算溢出或无意义'))
        return pw, 'REAL'
    ctx.error(_tr('不支持的运算符 {op}', op=op), e)


_CONV_TYPES = set(INT_RANGE) | REALS | {'BOOL', 'TIME', 'STRING'}


def _conv(src_t, dst_t, ctx, node):
    """类型转换函数 X_TO_Y 的实现。"""
    w = wrapper(dst_t)
    if dst_t == 'BOOL':
        return lambda v: bool(v)
    if dst_t == 'STRING':
        return lambda v: ('TRUE' if v else 'FALSE') if isinstance(v, bool) else str(v)
    if src_t == 'STRING':
        def fs(v, w=w, real=dst_t in REALS):
            try:
                return w(float(v) if real else int(float(v)))
            except ValueError:
                return w(0)
        return fs
    if is_real(src_t) and (dst_t in INT_RANGE or dst_t == 'TIME'):
        if getattr(ctx, 'dialect', None) == 'siemens':
            lo, hi = INT_RANGE.get(dst_t) or (-2 ** 31, 2 ** 31 - 1)
            nb = 8 if src_t == 'LREAL' else 4
            return lambda v, w=w, lo=lo, hi=hi, nb=nb: w(s7_to_int(v, round, lo, hi, nb))   # 正中间取偶数；溢出 → 位模式（PLCSIM 实测）
        return lambda v, w=w: w(_round_half_away(v))
    if dst_t in REALS:
        return lambda v, w=w: w(float(v))
    return lambda v, w=w: w(int(v))


def conv_fn(src_t, dst_t, ctx=None, node=None):
    """CONV 盒子 / CONVERT：src → dst 的转换函数（同 X_TO_Y）。"""
    return _conv(src_t, dst_t, ctx, node)


def _swap(v, t):
    n = {'WORD': 2, 'INT': 2, 'UINT': 2, 'DWORD': 4, 'DINT': 4, 'UDINT': 4, 'LWORD': 8}.get(t, 2)
    b = (int(v) & ((1 << (8 * n)) - 1)).to_bytes(n, 'big')
    return wrapper(t)(int.from_bytes(b[::-1], 'big'))


def _call(e, ctx):
    name = e.name
    up = name.upper()
    # 7.0：用户函数（FC）调用 —— 提到语句前面执行（CALL 指令），表达式里读它的返回值
    if up in ctx.reg.fcs and (e.quoted or ctx.find(up) is None) and up not in FUNC_CN:
        return _fc_in_expr(e, ctx)
    if e.quoted:
        ctx.error(_tr('没有叫“{name}”的函数（FC）', name=name), e)
    if up in ('NORM_X', 'SCALE_X'):
        return _norm_scale(e, ctx, up)
    args = [compile_expr(a, ctx) for a in e.args]
    named = {k: compile_expr(v, ctx) for k, v in e.named}
    if e.outs:
        ctx.error(_tr('函数 {name} 没有输出参数（=>）', name=name), e)
    if name == '__ARRAY__':
        ctx.error(_tr('数组初值只能用在变量声明里'), e)
    if name in ctx.reg.defs or up in ctx.reg.fbs:
        ctx.error(_tr('{name} 是功能块类型，要先声明实例（例如 T1 : {name};），再调用 T1(…)', name=name), e)
    # 类型转换 X_TO_Y / TO_Y / CONVERT
    if '_TO_' in name or name.startswith('TO_'):
        if name.startswith('TO_'):
            src, dst = None, name[3:]
        else:
            src, dst = name.split('_TO_', 1)
        if dst in _CONV_TYPES and (src is None or src in _CONV_TYPES) and len(args) == 1 and not named:
            f, t = args[0]
            if src and src != concrete(t) and not (t == 'ANY_INT' and is_int(src) or t == 'ANY_REAL' and is_real(src)) \
                    and not (is_int(src) and is_int(t)) and not (is_real(src) and is_real(t)):
                ctx.error(_tr('{name} 的参数应该是 {src}，这里是 {tname}', name=name, src=src, tname=tname(t)), e)
            c = _conv(src or concrete(t), dst, ctx, e)
            return (lambda m, f=f, c=c: c(f(m))), dst
    if named:
        order = {'LIMIT': ['MN', 'IN', 'MX'], 'SEL': ['G', 'IN0', 'IN1'], 'ROUND': ['IN'], 'CEIL': ['IN'], 'FLOOR': ['IN'], 'TRUNC': ['IN'],
                 'SWAP': ['IN'], 'ABS': ['IN'], 'SQRT': ['IN'], 'MOVE': ['IN'], 'SHL': ['IN', 'N'], 'SHR': ['IN', 'N'], 'ROL': ['IN', 'N'],
                 'ROR': ['IN', 'N'], 'MIN': ['IN1', 'IN2', 'IN3', 'IN4'], 'MAX': ['IN1', 'IN2', 'IN3', 'IN4']}.get(name)
        if not order or set(named) - set(order):
            ctx.error(_tr('函数 {name} 不支持按名称传参', name=name), e)
        args = args + [named[k] for k in order[len(args):] if k in named]

    def need(n, lo=None):
        if (lo is None and len(args) != n) or (lo is not None and len(args) < lo):
            ctx.error(_tr('{name}（{get}）需要 {v} 个参数，这里给了 {len} 个', name=name, get=FUNC_CN.get(name, ""), v=n if lo is None else _tr('至少 {lo}', lo=lo), len=len(args)), e)

    if name == 'ABS':
        need(1)
        f, t = args[0]
        if not is_num(t):
            ctx.error(_tr('ABS 的参数应该是数值'), e)
        w = num_wrapper(t)
        return (lambda m, f=f, w=w: w(abs(f(m)))), t
    if name in ('MIN', 'MAX'):
        need(0, 2)
        t = args[0][1]
        for _, tt in args[1:]:
            t = unify(t, tt, ctx, e, name) if t != tt else t
        if t == 'BOOL':
            ctx.error(_tr('{name} 的参数应该是数值或时间', name=name), e)
        fs = tuple(f for f, _ in args)
        g = min if name == 'MIN' else max
        return (lambda m, fs=fs, g=g: g(f(m) for f in fs)), t
    if name == 'LIMIT':
        need(3)
        (fmn, a), (fin, b), (fmx, c) = args
        t = unify(unify(a, b, ctx, e, 'LIMIT') if a != b else a, c, ctx, e, 'LIMIT') if not (a == b == c) else a
        if ctx.dialect == 'siemens':
            def lim(m, lo=fmn, x=fin, hi=fmx):
                a, v, b = lo(m), x(m), hi(m)
                return v if a > b else min(max(v, a), b)      # 西门子：MN > MX 时输出 IN（PLCSIM 实测）
            return lim, t
        return (lambda m, lo=fmn, x=fin, hi=fmx: min(max(x(m), lo(m)), hi(m))), t
    if name == 'SEL':
        need(3)
        (fg, tg), (f0, t0), (f1, t1) = args
        if tg != 'BOOL':
            ctx.error(_tr('SEL 的第一个参数应该是布尔量'), e)
        t = unify(t0, t1, ctx, e, 'SEL') if t0 != t1 else t0
        return (lambda m, g=fg, a=f0, b=f1: b(m) if g(m) else a(m)), t
    if name == 'MUX':
        need(0, 2)
        fk, tk = args[0]
        if not is_int(tk):
            ctx.error(_tr('MUX 的第一个参数应该是整数'), e)
        t = args[1][1]
        for _, tt in args[2:]:
            t = unify(t, tt, ctx, e, 'MUX') if t != tt else t
        fs = tuple(f for f, _ in args[1:])
        soft = ctx.runtime_error(_tr('MUX 选择号超出范围'), e)

        def mux(m, k=fk, fs=fs, soft=soft):
            i = k(m)
            if i < 0 or i >= len(fs):
                if soft is not None:
                    soft(m)
                    return fs[-1](m)
                raise PlcError(_tr('MUX 选择号 {i} 超出范围 0..{v}', i=i, v=len(fs) - 1))
            return fs[i](m)
        return mux, t
    if name in MATH1:
        need(1)
        f, t = args[0]
        if not is_num(t):
            ctx.error(_tr('{name} 的参数应该是数值', name=name), e)
        g = MATH1[name]
        if ctx.dialect == 'siemens':                                                      # 西门子：SQRT(-1) = NaN，不停机
            if t == 'LREAL':
                return (lambda m, f=f, g=g, nm=name: ieee1(nm, g, float(f(m)))), 'REAL'
            return (lambda m, f=f, g=g, nm=name: f32(ieee1(nm, g, float(f(m))))), 'REAL'

        def mf(m, f=f, g=g, nm=name):
            try:
                return float(g(float(f(m))))
            except (ValueError, OverflowError):
                raise PlcError(_tr('{nm} 的参数超出定义域', nm=nm))
        return mf, 'REAL'
    if name == 'EXPT':
        need(2)
        (fa, ta), (fb_, tb) = args
        if ctx.dialect == 'siemens':
            if 'LREAL' in (ta, tb):
                return (lambda m, a=fa, b=fb_: ieee_pow(float(a(m)), float(b(m)))), 'REAL'
            return (lambda m, a=fa, b=fb_: f32(ieee_pow(float(a(m)), float(b(m))))), 'REAL'

        def ex(m, a=fa, b=fb_):
            try:
                return float(a(m)) ** float(b(m))
            except (OverflowError, ZeroDivisionError, ValueError):
                raise PlcError(_tr('EXPT 溢出或无意义'))
        return ex, 'REAL'
    if name == 'TRUNC':
        need(1)
        f, t = args[0]
        if ctx.dialect == 'siemens':
            return (lambda m, f=f, lo=INT_RANGE['DINT'][0], hi=INT_RANGE['DINT'][1]: s7_to_int(f(m), math.trunc, lo, hi)), 'DINT'
        return (lambda m, f=f, w=wrapper('DINT'): w(math.trunc(f(m)))), 'DINT'
    if name in ('ROUND', 'CEIL', 'FLOOR'):
        need(1)
        f, t = args[0]
        if not is_num(t):
            ctx.error(_tr('{name} 的参数应该是数值', name=name), e)
        g = {'ROUND': round, 'CEIL': math.ceil, 'FLOOR': math.floor}[name]     # ROUND：正中间取偶数（PLCSIM 实测）
        if ctx.dialect == 'siemens':      # 超出 DINT、NaN、无穷大：结果是 REAL 的位模式（PLCSIM 实测）
            return (lambda m, f=f, g=g, lo=INT_RANGE['DINT'][0], hi=INT_RANGE['DINT'][1]: s7_to_int(f(m), g, lo, hi)), 'DINT'
        return (lambda m, f=f, g=g, w=wrapper('DINT'): w(g(f(m)))), 'DINT'
    if name == 'SWAP':
        need(1)
        f, t = args[0]
        if not is_int(t):
            ctx.error(_tr('SWAP 的参数应该是 WORD / DWORD'), e)
        tt = concrete(t) if t != 'ANY_INT' else 'WORD'
        return (lambda m, f=f, tt=tt: _swap(f(m), tt)), tt
    if name in ('SHL', 'SHR', 'ROL', 'ROR'):
        need(2)
        (fi, ti), (fn, tn) = args
        if not is_int(ti) or not is_int(tn):
            ctx.error(_tr('{name} 的参数应该是整数（位串）', name=name), e)
        t = concrete(ti)
        bits = (INT_RANGE[t][1] - INT_RANGE[t][0] + 1).bit_length() - 1
        mask = (1 << bits) - 1
        w = wrapper(t)

        def sh(m, fi=fi, fn=fn, op=name, bits=bits, mask=mask, w=w):
            x, n = fi(m) & mask, fn(m) % (bits if op in ('ROL', 'ROR') else 10 ** 6)
            if op == 'SHL':
                r = (x << n) & mask
            elif op == 'SHR':
                r = x >> n
            elif op == 'ROL':
                r = ((x << n) | (x >> (bits - n))) & mask
            else:
                r = ((x >> n) | (x << (bits - n))) & mask
            return w(r)
        return sh, ti
    if name == 'MOVE':
        need(1)
        return args[0]
    if up in BLK_FUNCS:
        ctx.error(_tr('{name} 要单独写成一条语句：{name}(IN := …, COUNT := …, OUT => …);', name=up), e)
    cands = difflib.get_close_matches(name, list(FUNC_CN) + list(ctx.reg.defs) + [f.name.upper() for f in ctx.reg.fcs.values()], n=1, cutoff=0.6)
    ctx.error(_tr('不认识的函数 {name}', name=name) + (_tr('，是不是 {v}？', v=cands[0]) if cands else ''), e)


def _norm_scale(e, ctx, which):
    """NORM_X(MIN, VALUE, MAX) → REAL（不限幅）；SCALE_X(MIN, VALUE, MAX) → MIN 和 MAX 的类型（整数时取整）。"""
    order = ['MIN', 'VALUE', 'MAX']
    named = dict(e.named)
    if set(named) - set(order):
        ctx.error(_tr('{name} 的参数是 MIN、VALUE、MAX', name=which), e)
    nodes = list(e.args) + [named[k] for k in order[len(e.args):] if k in named]
    if len(nodes) != 3:
        ctx.error(_tr('{name} 需要 MIN、VALUE、MAX 三个参数', name=which), e)
    (fmn, tmn), (fv, tv), (fmx, tmx) = [compile_expr(x, ctx) for x in nodes]
    for t in (tmn, tv, tmx):
        if not is_num(t):
            ctx.error(_tr('{name} 的参数应该是数值', name=which), e)
    s7 = ctx.dialect == 'siemens'
    if which == 'NORM_X':
        def nx(m, a=fmn, v=fv, b=fmx, s7=s7):
            lo, hi = a(m), b(m)
            if s7 and lo >= hi:
                return f32(float(v(m)))       # 西门子：MIN >= MAX 时输出 VALUE（PLCSIM 实测）
            if hi == lo:
                return 0.0
            return f32((float(v(m)) - lo) / float(hi - lo))
        return nx, 'REAL'
    t = unify(tmn, tmx, ctx, e, 'SCALE_X') if tmn != tmx else tmn
    if t in ('ANY_INT', 'ANY_REAL'):
        t = ctx.hint if is_num(ctx.hint) else 'REAL'
    if is_int(t):
        lo_, hi_ = INT_RANGE[concrete(t)]

        def sxi(m, a=fmn, v=fv, b=fmx, lo_=lo_, hi_=hi_, s7=s7, w=wrapper(concrete(t))):
            x, lo, hi = float(v(m)), a(m), b(m)
            y = x if s7 and lo >= hi else x * (hi - lo) + lo      # 西门子：MIN >= MAX 时输出 VALUE
            if not math.isfinite(y):
                return 0 if s7 else (hi_ if y == math.inf else lo_ if y == -math.inf else 0)
            r = round(y)                                          # 正中间取偶数
            if s7:      # PLCSIM 实测：超出上限 → 上限；低于下限 → 按位宽回绕；NaN / 无穷大 → 0
                return hi_ if r > hi_ else w(r)
            return min(max(r, lo_), hi_)
        return sxi, concrete(t)

    def sxr(m, a=fmn, v=fv, b=fmx, s7=s7):
        x, lo, hi = float(v(m)), a(m), b(m)
        return x if s7 and lo >= hi else x * (hi - lo) + lo
    return sxr, t


def const_value(e, ctx, typ):
    """声明里的初值：必须是常量表达式；按类型 typ 规整。"""
    if isinstance(e, st.Call) and e.name == '__ARRAY__':
        if not is_array(typ):
            ctx.error(_tr('只有数组才能用 [ … ] 初值'), e)
        n = typ[2] - typ[1] + 1
        vals = []
        for x in e.args:
            if isinstance(x, tuple) and x[0] == 'rep':
                cnt = const_value(x[1], ctx, 'DINT')
                v = const_value(x[2], ctx, typ[3])
                vals += [v] * int(cnt)
            else:
                vals.append(const_value(x, ctx, typ[3]))
        if len(vals) > n:
            ctx.error(_tr('数组初值有 {len} 个，超过数组长度 {n}', len=len(vals), n=n), e)
        z = zero(typ, ctx.reg)
        z[:len(vals)] = vals
        return z
    if isinstance(typ, tuple):
        ctx.error(_tr('数组初值写成 [1, 2, 3]'), e)
    if typ in ctx.reg.defs:
        ctx.error(_tr('功能块实例不能写初值'), e)
    sub = Ctx(reg=ctx.reg, dialect=ctx.dialect)
    sub.syms = {k: s for k, s in ctx.syms.items() if s.constant}
    sub.lsyms = {k: s for k, s in ctx.lsyms.items() if s.constant}
    f, t = compile_expr(e, sub)
    if sub.precalls:
        ctx.error(_tr('初值不能调用函数'), e)
    check_assign(typ, t, ctx, e, _tr('初值'))
    m = Mem()
    for s in list(sub.syms.values()) + list(sub.lsyms.values()):
        if s.where in ('G', 'C'):
            m.v[s.key] = s.init if s.init is not None else zero(s.type, ctx.reg)
    try:
        return wrapper(typ)(f(m))
    except PlcError as ex:
        ctx.error(_tr('初值计算出错：') + ex.msg, e)
    except (KeyError, TypeError, AttributeError):
        ctx.error(_tr('初值只能用常量'), e)


# ---------------------------------------------------------------- 赋值目标
def compile_target(e, ctx, allow_fb_input=True):
    """→ (setter(m, v), 类型)。v 在 setter 里按目标类型规整。"""
    if isinstance(e, st.Member):
        e = _fb_path(e, ctx)
    if isinstance(e, (st.Name, st.LName, st.GName)):
        s = _resolve_name(e, ctx)
        if s is None:
            ctx.error(_tr('“{name}”不能赋值（没有这个全局变量）', name=e.name), e)
        if s.constant:
            ctx.error(_tr('{name} 是常量（CONSTANT），不能赋值', name=s.name), e)
        if s.type in ctx.reg.defs or is_ufb(s.type):
            ctx.error(_tr('{name} 是功能块实例，不能直接赋值；调用写成 {name}(…);', name=s.name), e)
        if s.where == 'DBI':
            ctx.error(_tr('数据块 {name} 不能整体赋值，请给成员赋值', name=s.name), e)
        if isinstance(s.type, tuple):
            if s.where == 'G':
                key = s.key

                def sa(m, v, k=key):
                    m.v[k] = list(v) if isinstance(v, list) else copy.deepcopy(v)
                return sa, s.type
            ss = sym_setter(s)
            return (lambda m, v, ss=ss: ss(m, copy.deepcopy(v))), s.type
        if s.io and s.io.get('dir') == 'in':
            ctx.warn(_tr('给输入 {name}（{addr}）赋值：下一个扫描周期开始时会被现场信号覆盖', name=s.name, addr=s.addr), e)
        ctx.ref(s.name, ctx.wkind, e)
        w = wrapper(s.type)
        if s.where == 'G':
            key = s.key

            def setv(m, v, k=key, w=w):
                m.v[k] = w(v)
            return setv, s.type
        ss = sym_setter(s)
        if ss is None:
            ctx.error(_tr('{name} 不能赋值', name=s.name), e)
        return (lambda m, v, ss=ss, w=w: ss(m, w(v))), s.type
    if isinstance(e, st.Addr):
        s = ctx.addr_sym(e.addr)
        ctx.used_addrs[e.addr] = s.type
        ctx.ref(s.name, ctx.wkind, e)
        w = wrapper(s.type)
        if not s.implicit and s.where != 'IMG':
            ss = sym_setter(s)
        else:
            ss = img_acc(e.addr, s.type, ctx, e)[1]

        def seta(m, v, ss=ss, w=w):
            ss(m, w(v))
        return seta, s.type
    if isinstance(e, (st.Member, st.Index)) and _is_dbimg(e, ctx):
        g, ss, t = _dbimg_place(e, ctx)
        _root_ref(e, ctx)
        if ss is None:
            ctx.error(_tr('结构体不能整体赋值，请给成员赋值'), e)
        return ss, t
    if isinstance(e, st.Member) and isinstance(e.base, (st.Name, st.LName, st.GName)):
        s = _resolve_name(e.base, ctx)
        if s is not None and s.type in ctx.reg.defs:
            d = ctx.reg.defs[s.type]
            fld = member_key(d, e.field.upper())
            if fld in d['out']:
                ctx.error(_tr('{name}.{field} 是功能块输出，只能读不能写', name=s.name, field=e.field.upper()), e)
            if fld not in d['in'] and fld not in (d.get('stat') or {}):
                ctx.error(_tr('{type} 没有输入 {field}', type=s.type, field=fld), e)
            ft = d['in'].get(fld) or d['stat'][fld]
            ctx.ref(s.name, 'W', e, fld)
            w = wrapper(ft)
            if s.where == 'G':
                key = s.key

                def setf(m, v, k=key, f=fld, w=w):
                    m.v[k].f[f] = w(v)
                return setf, ft
            g = sym_getter(s)
            return (lambda m, v, g=g, f=fld, w=w: g(m).f.__setitem__(f, w(v))), ft
    if isinstance(e, st.Member) and e.field.isdigit():
        gf, gt = compile_expr(e.base, ctx)
        sf, _ = compile_target(e.base, ctx)
        if not is_int(gt):
            ctx.error(_tr('只能给整数变量的某一位赋值'), e)
        bit = int(e.field)

        def setbit(m, v, gf=gf, sf=sf, b=bit):
            x = gf(m)
            sf(m, (x | (1 << b)) if v else (x & ~(1 << b)))
        return setbit, 'BOOL'
    if isinstance(e, st.Member):
        bf, bt = _base_expr(e.base, ctx)
        if ctx.reg.is_fb(bt):
            key, ft, is_out = _fb_member_type(ctx, bt, e.field, e)
            if is_out and isinstance(bt, str):
                ctx.error(_tr('{name}.{field} 是功能块输出，只能读不能写', name=getattr(e.base, 'name', ''), field=key), e)
            ctx.ref(getattr(e.base, 'name', '') or '', 'W', e, key)
            w = wrapper(ft)
            return (lambda m, v, bf=bf, k=key, w=w: bf(m).f.__setitem__(k, w(v))), ft
        if is_struct(bt):
            mm = next((x for x in bt[2] if x[0] == e.field.upper()), None)
            if mm is None:
                ctx.error(_tr('{tname} 没有成员 {fld}（可用：{join}）', tname=tname(bt), fld=e.field, join=_tr('、').join(x[1] for x in bt[2])), e)
            _root_ref(e, ctx)
            w = wrapper(mm[2])
            return (lambda m, v, bf=bf, k=mm[1], w=w: bf(m).__setitem__(k, w(v))), mm[2]
        ctx.error(_tr('“.{field}”只能用在功能块实例上（例如 T1.Q）或整数取位（例如 w.3）', field=e.field), e)
    if isinstance(e, st.Index):
        if isinstance(e.base, (st.Name, st.LName, st.GName)):
            s = _resolve_name(e.base, ctx)
            if s is None:
                ctx.error(_tr('没有声明变量 {name}', name=e.base.name), e.base)
            if not is_array(s.type):
                ctx.error(_tr('{name} 不是数组，不能用下标', name=s.name), e)
            if s.constant:
                ctx.error(_tr('{name} 是常量，不能赋值', name=s.name), e)
            bf = (lambda m, k=s.key: m.v[k]) if s.where == 'G' else sym_getter(s)
            bt = s.type
            nm = s.name
            ctx.ref(s.name, 'W', e)
        else:
            bf, bt = _base_expr(e.base, ctx)
            if not is_array(bt):
                ctx.error(_tr('{getattr} 不是数组，不能用下标', getattr=getattr(e.base, "name", "")), e)
            nm = _root_ref(e, ctx)
        xf, xt = compile_expr(e.index, ctx)
        if not is_int(xt):
            ctx.error(_tr('数组下标必须是整数'), e.index)
        lo, hi, et = bt[1], bt[2], bt[3]
        _const_index(e.index, lo, hi, nm, ctx)
        w = wrapper(et)
        soft = ctx.runtime_error(_tr('数组下标越界：{nm}（范围 {lo}..{hi}）', nm=nm, lo=lo, hi=hi), e)

        def seti(m, v, bf=bf, xf=xf, lo=lo, hi=hi, w=w, nm=nm, soft=soft):
            i = xf(m)
            if i < lo or i > hi:
                if soft is not None:
                    soft(m)
                    return
                raise PlcError(_tr('数组下标越界：{nm}[{i}]（范围 {lo}..{hi}）', nm=nm, i=i, lo=lo, hi=hi))
            bf(m)[i - lo] = w(v)
        return seti, et
    ctx.error(_tr('赋值号左边应该是变量'), e)


def _root_ref(e, ctx):
    x = e
    while isinstance(x, (st.Member, st.Index)):
        x = x.base
    nm = getattr(x, 'name', '')
    if nm:
        ctx.ref(nm, 'W', e)
    return nm


# ---------------------------------------------------------------- 功能块调用
def compile_fb_call(inst_name, inputs, outputs, ctx, node, power=None, inst_node=None):
    """标准功能块（TON、CTU…）调用。inputs [(参数, 表达式节点 或 (fn, 类型))]，outputs [(参数, 目标节点)]。返回 fn(m)。
    inst_node：7.0 实例可以是任意表达式（#T1、"T_DB"、#Timers[i]）。"""
    if inst_node is not None and not isinstance(inst_node, st.Name):
        ig, itype = _base_expr(inst_node, ctx)
        disp = st_text(inst_node)
        ctx.ref(_root_name(inst_node), 'C', node)
        s = None
    else:
        s = ctx.lookup(inst_name, node)
        ctx.ref(s.name, 'C', node)
        itype, disp = s.type, s.name
        ig = None
    if itype not in ctx.reg.defs:
        ctx.error(_tr('{name} 不是功能块实例（类型是 {tname}），不能调用', name=disp, tname=tname(itype)), node)
    d = ctx.reg.defs[itype]
    sets = []
    for pn, ex, *pos in inputs:
        if pn not in d['in']:
            if pn in d['out']:
                ctx.error(_tr('{pn} 是 {type} 的输出，要写成 {pn}=>变量', pn=pn, type=itype), node, *pos[:1])
            ctx.error(_tr('{type} 没有输入参数 {pn}（输入：{join}）', type=itype, pn=pn, join=_tr('、').join(d["in"])), node)
        f, t = ex if isinstance(ex, tuple) else compile_expr(ex, ctx)
        check_assign(d['in'][pn], t, ctx, ex if not isinstance(ex, tuple) else node, _tr('参数 {pn} ', pn=pn))
        sets.append((pn, f, wrapper(d['in'][pn])))
    gets = []
    for pn, tg, *pos in outputs:
        if pn not in d['out']:
            ctx.error(_tr('{type} 没有输出参数 {pn}（输出：{join}）', type=itype, pn=pn, join=_tr('、').join(d["out"])), node)
        sf, tt = compile_target(tg, ctx)
        check_assign(tt, d['out'][pn], ctx, tg, _tr('输出 {pn} ', pn=pn))
        gets.append((pn, sf))
    run = d['run']
    sets, gets = tuple(sets), tuple(gets)
    if ig is None and s.where == 'G':
        key = s.key

        def call(m, k=key, sets=sets, gets=gets, run=run):
            inst = m.v[k]
            f = inst.f
            for pn, fn, w in sets:
                f[pn] = w(fn(m))
            run(f, m.now)
            for pn, sf in gets:
                sf(m, f[pn])
        return call
    if ig is None:
        ig = sym_getter(s)

    def call2(m, ig=ig, sets=sets, gets=gets, run=run):
        f = ig(m).f
        for pn, fn, w in sets:
            f[pn] = w(fn(m))
        run(f, m.now)
        for pn, sf in gets:
            sf(m, f[pn])
    return call2


def _root_name(e):
    while isinstance(e, (st.Member, st.Index)):
        e = e.base
    return getattr(e, 'name', '')


def st_text(e):
    """表达式节点 → 显示用文字（实例路径）。"""
    if isinstance(e, st.LName):
        return '#' + e.name
    if isinstance(e, st.GName):
        return f'"{e.name}"'
    if isinstance(e, st.Name):
        return e.name
    if isinstance(e, st.Member):
        return f'{st_text(e.base)}.{e.field}'
    if isinstance(e, st.Index):
        return f'{st_text(e.base)}[{st_text(e.index)}]'
    if isinstance(e, st.Num):
        return str(e.value)
    if isinstance(e, st.Addr):
        return e.addr
    return '…'


def _param_list(params, sections):
    return [(dn, t, sec) for dn, t, sec, _i in params if sec in sections]


def compile_user_call(target, inputs, outputs, ctx, node, pos=None, en=None, eno_reg=None):
    """用户 FB / FC 调用 → CallSpec（一条 CALL 指令）。
    target：FB 实例表达式（#M1、"Motor1_DB"、#Motors[i]、M1）或 FC 名（Name / GName）。
    inputs [(参数, 表达式节点 或 (fn, 类型), …)]，outputs [(参数, 目标节点, …)]，pos 位置参数（FC）。
    en：fn(m) → bool（梯形图的 EN），eno_reg：梯形图能流寄存器键（ENO 写到 m.tmp[键]）。"""
    fc = None
    if isinstance(target, (st.Name, st.GName)) and target.name.upper() in ctx.reg.fcs and \
            (isinstance(target, st.GName) and ctx.find(target.name, 'global') is None or ctx.find(target.name) is None):
        fc = ctx.reg.fcs[target.name.upper()]
    if fc is not None:
        return _fc_spec(fc, inputs, outputs, pos or [], ctx, node, None, en, eno_reg)
    ig, itype = _base_expr(target, ctx)
    if not is_ufb(itype):
        ctx.error(_tr('{name} 不是功能块实例（类型是 {tname}），不能调用', name=st_text(target), tname=tname(itype)), node)
    if pos:
        ctx.error(_tr('功能块参数要写成 名称:=值（输入）或 名称=>变量（输出），例如 T1(IN:=Start, PT:=T#2s);'), node)
    ctx.ref(_root_name(target), 'C', node)
    u = ctx.reg.fbs[itype[1].upper()]
    callee = u.block
    if ctx.blk is not None:
        ctx.blk.calls.add(callee.name.upper())
    sets, gets, inouts = [], [], []
    seen = set()
    for pn, ex, *p in inputs:
        mm = u.member(pn)
        if mm is None or mm[2] not in ('VAR_INPUT', 'VAR_IN_OUT'):
            if mm is not None and mm[2] == 'VAR_OUTPUT':
                ctx.error(_tr('{pn} 是 {type} 的输出，要写成 {pn}=>变量', pn=mm[0], type=u.name), node, *p[:1])
            ctx.error(_tr('{type} 没有输入参数 {pn}（输入：{join}）', type=u.name, pn=pn,
                          join=_tr('、').join(dn for s_, dn in u.order if s_ in ('VAR_INPUT', 'VAR_IN_OUT'))), node)
        seen.add(mm[0])
        if mm[2] == 'VAR_IN_OUT':
            if isinstance(ex, tuple):
                ctx.error(_tr('IN_OUT 参数 {pn} 要接变量', pn=mm[0]), node)
            gf, gt = compile_expr(ex, ctx)
            sf, _tt = compile_target(ex, ctx)
            check_assign(mm[1], gt, ctx, ex, _tr('参数 {pn} ', pn=mm[0]))
            inouts.append((mm[0], gf, sf, wrapper(mm[1])))
            continue
        f, t = ex if isinstance(ex, tuple) else compile_expr(ex, ctx)
        check_assign(mm[1], t, ctx, ex if not isinstance(ex, tuple) else node, _tr('参数 {pn} ', pn=mm[0]))
        sets.append((mm[0], f, wrapper(mm[1])))
    for pn, tg, *p in outputs:
        mm = u.member(pn)
        if mm is None or mm[2] != 'VAR_OUTPUT':
            ctx.error(_tr('{type} 没有输出参数 {pn}（输出：{join}）', type=u.name, pn=pn,
                          join=_tr('、').join(dn for s_, dn in u.order if s_ == 'VAR_OUTPUT')), node)
        sf, tt = compile_target(tg, ctx)
        check_assign(tt, mm[1], ctx, tg, _tr('输出 {pn} ', pn=mm[0]))
        gets.append((mm[0], sf))
    missing = [dn for s_, dn in u.order if s_ == 'VAR_IN_OUT' and dn not in seen]
    if missing and ctx.dialect == 'siemens':
        # 西门子：功能块的基本类型 IN_OUT 参数可以不接（用背景里存的值）；结构、数组、字符串要接
        missing = [dn for dn in missing if not (isinstance(u.member(dn)[1], str) and u.member(dn)[1] in ELEMENTARY and u.member(dn)[1] != 'STRING')]
    if missing:
        ctx.error(_tr('{type} 的 IN_OUT 参数 {join} 必须接变量', type=u.name, join=_tr('、').join(missing)), node)
    sets, gets, inouts = tuple(sets), tuple(gets), tuple(inouts)

    def enter(m, ig=ig, sets=sets, inouts=inouts, callee=callee):
        inst = ig(m)
        f = inst.f
        for pn, fn, w in sets:
            f[pn] = w(fn(m))
        for pn, gf, _sf, w in inouts:
            f[pn] = w(gf(m))
        tmp = callee.new_tmp()
        tmp['ENO'] = True
        return inst, tmp

    def leave(m, inst, tmp, gets=gets, inouts=inouts, eno_reg=eno_reg):
        f = inst.f
        for pn, sf in gets:
            sf(m, f[pn])
        for pn, _gf, sf, _w in inouts:
            sf(m, f[pn])
        if eno_reg is not None:
            m.tmp[eno_reg] = bool(tmp.get('ENO', True))

    skip = None
    if eno_reg is not None:
        def skip(m, r=eno_reg):
            m.tmp[r] = False
    return CallSpec(callee, enter, leave, en, skip, st_text(target))


def _fc_spec(fc, inputs, outputs, pos, ctx, node, result_slot, en=None, eno_reg=None):
    callee = fc.block
    if ctx.blk is not None:
        ctx.blk.calls.add(callee.name.upper())
    ctx.ref(fc.name, 'C', node)
    plist = [(dn, t, sec) for dn, t, sec, _i in fc.params.values()]
    ins_order = [p for p in plist if p[2] in ('VAR_INPUT', 'VAR_IN_OUT')]
    if pos:
        if len(pos) > len(ins_order):
            ctx.error(_tr('函数 {name} 只有 {n} 个输入参数，这里给了 {k} 个', name=fc.name, n=len(ins_order), k=len(pos)), node)
        inputs = [(ins_order[i][0].upper(), x) for i, x in enumerate(pos)] + list(inputs)
    sets, gets, inouts = [], [], []
    seen = set()
    for pn, ex, *p in inputs:
        mm = fc.params.get(str(pn).upper())
        if mm is None or mm[2] not in ('VAR_INPUT', 'VAR_IN_OUT'):
            if mm is not None and mm[2] == 'VAR_OUTPUT':
                ctx.error(_tr('{pn} 是 {type} 的输出，要写成 {pn}=>变量', pn=mm[0], type=fc.name), node)
            ctx.error(_tr('函数 {type} 没有输入参数 {pn}（输入：{join}）', type=fc.name, pn=pn, join=_tr('、').join(x[0] for x in ins_order)), node)
        seen.add(mm[0])
        if mm[2] == 'VAR_IN_OUT':
            if isinstance(ex, tuple):
                ctx.error(_tr('IN_OUT 参数 {pn} 要接变量', pn=mm[0]), node)
            gf, gt = compile_expr(ex, ctx)
            sf, _tt = compile_target(ex, ctx)
            check_assign(mm[1], gt, ctx, ex, _tr('参数 {pn} ', pn=mm[0]))
            inouts.append((mm[0], gf, sf, wrapper(mm[1])))
            continue
        f, t = ex if isinstance(ex, tuple) else compile_expr(ex, ctx)
        check_assign(mm[1], t, ctx, ex if not isinstance(ex, tuple) else node, _tr('参数 {pn} ', pn=mm[0]))
        sets.append((mm[0], f, wrapper(mm[1])))
    for pn, tg, *p in outputs:
        up = str(pn).upper()
        if up in ('RET_VAL', fc.name.upper()) and fc.ret is not None:
            sf, tt = compile_target(tg, ctx)
            check_assign(tt, fc.ret, ctx, tg, _tr('返回值 '))
            gets.append(('$RET', sf))
            continue
        mm = fc.params.get(up)
        if mm is None or mm[2] != 'VAR_OUTPUT':
            ctx.error(_tr('函数 {type} 没有输出参数 {pn}（输出：{join}）', type=fc.name, pn=pn,
                          join=_tr('、').join(x[0] for x in plist if x[2] == 'VAR_OUTPUT') or _tr('无')), node)
        sf, tt = compile_target(tg, ctx)
        check_assign(tt, mm[1], ctx, tg, _tr('输出 {pn} ', pn=mm[0]))
        gets.append((mm[0], sf))
    missing = [x[0] for x in plist if x[2] in ('VAR_INPUT', 'VAR_IN_OUT') and x[0] not in seen]
    if missing:
        ctx.error(_tr('调用函数 {name} 要给全部输入参数：缺 {join}', name=fc.name, join=_tr('、').join(missing)), node)
    sets, gets, inouts = tuple(sets), tuple(gets), tuple(inouts)

    def enter(m, sets=sets, inouts=inouts, callee=callee):
        tmp = callee.new_tmp()
        for pn, fn, w in sets:
            tmp[pn] = w(fn(m))
        for pn, gf, _sf, w in inouts:
            tmp[pn] = w(gf(m))
        tmp['ENO'] = True
        return None, tmp

    def leave(m, inst, tmp, gets=gets, inouts=inouts, slot=result_slot, eno_reg=eno_reg):
        for pn, sf in gets:
            sf(m, tmp[pn])
        for pn, _gf, sf, _w in inouts:
            sf(m, tmp[pn])
        if slot is not None:
            m.tmp[slot] = tmp.get('$RET')
        if eno_reg is not None:
            m.tmp[eno_reg] = bool(tmp.get('ENO', True))

    skip = None
    if eno_reg is not None:
        def skip(m, r=eno_reg):
            m.tmp[r] = False
    return CallSpec(callee, enter, leave, en, skip, fc.name)


def _fc_in_expr(e, ctx):
    fc = ctx.reg.fcs[e.name.upper()]
    if fc.ret is None:
        ctx.error(_tr('函数 {name} 没有返回值，不能用在表达式里；单独写成一条语句：{name}(…);', name=fc.name), e)
    slot = ctx.new_slot()
    spec = _fc_spec(fc, list(e.named or []), list(e.outs or []), list(e.args or []), ctx, e, slot)
    ctx.precalls.append(spec)
    return (lambda m, k=slot: m.tmp[k]), fc.ret


# -------- 块传送（语句）：MOVE_BLK / UMOVE_BLK / FILL_BLK / UFILL_BLK
BLK_FUNCS = {'MOVE_BLK', 'UMOVE_BLK', 'FILL_BLK', 'UFILL_BLK', 'MOVE_BLK_VARIANT'}


def _arr_elem_ref(ex, ctx, what):
    """#a[3] → (数组读闭包, 下标闭包, 数组类型)。"""
    if not isinstance(ex, st.Index):
        ctx.error(_tr('{what} 要写成数组元素，例如 #a[0]', what=what), ex)
    bf, bt = _base_expr(ex.base, ctx) if not isinstance(ex.base, (st.Name, st.LName, st.GName)) else _arr_ref(ex.base, ctx)
    if not is_array(bt):
        ctx.error(_tr('{getattr} 不是数组，不能用下标', getattr=getattr(ex.base, "name", "")), ex)
    xf, xt = compile_expr(ex.index, ctx)
    if not is_int(xt):
        ctx.error(_tr('数组下标必须是整数'), ex.index)
    return bf, xf, bt


def compile_blk_func(name, inputs, outputs, ctx, node):
    up = name.upper()
    ins = {pn: ex for pn, ex, *_ in inputs}
    outs = {pn: tg for pn, tg, *_ in outputs}
    if 'COUNT' not in ins or 'IN' not in ins or 'OUT' not in outs:
        ctx.error(_tr('{name} 写成 {name}(IN := …, COUNT := …, OUT => …);', name=up), node)
    cf, ct = compile_expr(ins['COUNT'], ctx)
    if not is_int(ct):
        ctx.error(_tr('COUNT 应该是整数'), node)
    of, ox, ot = _arr_elem_ref(outs['OUT'], ctx, 'OUT')
    _root_ref(outs['OUT'], ctx)
    w = wrapper(ot[3])
    soft = ctx.runtime_error(_tr('{name} 超出数组范围', name=up), node)
    if up.startswith('FILL') or up.startswith('UFILL'):
        vf, vt = compile_expr(ins['IN'], ctx)
        check_assign(ot[3], vt, ctx, node, 'IN ')

        def fill(m, vf=vf, cf=cf, of=of, ox=ox, lo=ot[1], hi=ot[2], w=w, soft=soft):
            n, i0, v = cf(m), ox(m), vf(m)
            if n <= 0:
                return
            if i0 < lo or i0 + n - 1 > hi:
                if soft is not None:
                    soft(m)
                    return
                raise PlcError(_tr('{name} 超出数组范围', name=up))
            a = of(m)
            for k in range(n):
                a[i0 - lo + k] = w(copy.deepcopy(v))
        return fill
    sf, sx, stt = _arr_elem_ref(ins['IN'], ctx, 'IN')
    check_assign(ot[3], stt[3], ctx, node, 'IN ')

    def move(m, sf=sf, sx=sx, slo=stt[1], shi=stt[2], cf=cf, of=of, ox=ox, lo=ot[1], hi=ot[2], soft=soft):
        n, i0, j0 = cf(m), sx(m), ox(m)
        if n <= 0:
            return
        if j0 < lo or j0 + n - 1 > hi or i0 < slo or i0 + n - 1 > shi:
            if soft is not None:
                soft(m)
                return
            raise PlcError(_tr('{name} 超出数组范围', name=up))
        vals = copy.deepcopy(sf(m)[i0 - slo:i0 - slo + n])
        dst = of(m)
        dst[j0 - lo:j0 - lo + n] = vals
    return move


# ---------------------------------------------------------------- 语句 → 指令
class Emitter:
    def __init__(self, ctx):
        self.ctx = ctx
        self.code = []
        self.loops = []          # [(exit 补丁表, continue 补丁表)]
        self.gotos = []          # [(指令位置, 标号, 节点)]
        self.labels = {}

    def emit(self, *ins):
        self.code.append(list(ins))
        return len(self.code) - 1

    def here(self):
        return len(self.code)

    def flush(self, line):
        """把表达式里的函数调用（FC）先发出去。返回发出的条数（>0 时后面那条指令不再带行号，免得单步停两次）。"""
        n = 0
        while self.ctx.precalls:
            spec = self.ctx.precalls.pop(0)
            self.emit(CALL, spec, None, None, line if n == 0 else 0)
            n += 1
        return n

    def stmts(self, ss):
        for s in ss:
            try:
                self.stmt(s)
            except CompileError as e:
                self.ctx.precalls = []
                self.ctx.errors.append({'line': e.line, 'col': e.col, 'msg': e.msg, **e.extra})

    def stmt(self, s):
        ctx = self.ctx
        if isinstance(s, st.Assign):
            sf, tt = compile_target(s.target, ctx)
            ctx.hint = tt
            try:
                vf, vt = compile_expr(s.value, ctx)
            finally:
                ctx.hint = None
            check_assign(tt, vt, ctx, s.value)
            n = self.flush(s.line)
            self.emit(STMT, (lambda m, sf=sf, vf=vf: sf(m, vf(m))), None, None, 0 if n else s.line)
        elif isinstance(s, st.FbCall):
            self._call_stmt(s)
        elif isinstance(s, st.Region):
            self.stmts(s.body)
        elif isinstance(s, st.Label):
            if s.name in self.labels:
                ctx.error(_tr('标号 {name} 重复', name=s.name), s)
            self.labels[s.name] = self.here()
        elif isinstance(s, st.Goto):
            self.gotos.append((self.emit(J, None, None, None, s.line), s.label, s))
        elif isinstance(s, st.If):
            ends = []
            for cond, body in s.arms:
                cf, ct = compile_expr(cond, ctx)
                if ct != 'BOOL':
                    ctx.precalls = []
                    ctx.errors.append({'line': cond.line, 'col': cond.col, 'msg': _tr('IF 条件应该是布尔量，这里是 {tname}', tname=tname(ct))})
                n = self.flush(cond.line or s.line)
                jf = self.emit(JF, cf, None, None, 0 if n else (cond.line or s.line))
                self.stmts(body)
                ends.append(self.emit(J, None, None, None, 0))
                self.code[jf][2] = self.here()
            self.stmts(s.else_)
            for j in ends:
                self.code[j][2] = self.here()
        elif isinstance(s, st.Case):
            sf, stt = compile_expr(s.sel, ctx)
            if not is_int(stt):
                ctx.error(_tr('CASE 的选择量应该是整数，这里是 {tname}', tname=tname(stt)), s.sel)
            n = self.flush(s.line)
            ci = self.emit(CASE, sf, [], None, 0 if n else s.line)
            ends = []
            table = []
            for labels, body, ln in s.arms:
                start = self.here()
                for lo, hi in labels:
                    table.append((self._case_const(lo), self._case_const(hi), start))
                self.stmts(body)
                ends.append(self.emit(J, None, None, None, 0))
            self.code[ci][3] = self.here()
            self.stmts(s.else_)
            for j in ends:
                self.code[j][2] = self.here()
            self.code[ci][2] = table
        elif isinstance(s, st.For):
            vs = _resolve_name(s.var, ctx)
            if vs is None:
                ctx.error(_tr('没有声明变量 {name}', name=s.var.name), s.var)
            if not is_int(vs.type):
                ctx.error(_tr('FOR 循环变量 {name} 应该是整数', name=vs.name), s.var)
            sf, _ = compile_target(s.var, ctx)
            gf, _ = compile_expr(s.var, ctx)
            af, at = compile_expr(s.start, ctx)
            n0 = self.flush(s.line)
            bf, bt = compile_expr(s.end, ctx)
            stf, stt = compile_expr(s.step, ctx) if s.step is not None else ((lambda m: 1), 'ANY_INT')
            for x, tt in ((s.start, at), (s.end, bt), (s.step, stt)):
                if not is_int(tt):
                    ctx.error(_tr('FOR 的起止值和步长应该是整数'), x)
            self.emit(STMT, (lambda m, sf=sf, af=af: sf(m, af(m))), None, None, 0 if n0 else s.line)
            top = self.here()
            self.flush(0)
            jtop = self.emit(JF, (lambda m, g=gf, b=bf, st_=stf: (g(m) <= b(m)) if st_(m) >= 0 else (g(m) >= b(m))), None, None, 0)
            self.loops.append(([], []))
            self.stmts(s.body)
            exits, conts = self.loops.pop()
            inc = self.emit(STMT, (lambda m, sf=sf, g=gf, st_=stf: sf(m, g(m) + st_(m))), None, None, 0)
            self.emit(J, None, top, None, 0)
            self.code[jtop][2] = self.here()
            for j in exits:
                self.code[j][2] = self.here()
            for j in conts:
                self.code[j][2] = inc
        elif isinstance(s, st.While):
            top = self.here()
            cf, ct = compile_expr(s.cond, ctx)
            if ct != 'BOOL':
                ctx.error(_tr('WHILE 条件应该是布尔量'), s.cond)
            n = self.flush(s.line)
            jtop = self.emit(JF, cf, None, None, 0 if n else s.line)
            self.loops.append(([], []))
            self.stmts(s.body)
            exits, conts = self.loops.pop()
            self.emit(J, None, top, None, 0)
            self.code[jtop][2] = self.here()
            for j in exits:
                self.code[j][2] = self.here()
            for j in conts:
                self.code[j][2] = top
        elif isinstance(s, st.Repeat):
            top = self.here()
            self.loops.append(([], []))
            self.stmts(s.body)
            exits, conts = self.loops.pop()
            chk0 = self.here()
            cf, ct = compile_expr(s.cond, ctx)
            if ct != 'BOOL':
                ctx.error(_tr('UNTIL 条件应该是布尔量'), s.cond)
            n = self.flush(s.cond.line)
            self.emit(JF, cf, top, None, 0 if n else s.cond.line)
            for j in exits:
                self.code[j][2] = self.here()
            for j in conts:
                self.code[j][2] = chk0
        elif isinstance(s, (st.Exit, st.Continue)):
            if not self.loops:
                ctx.error(('EXIT' if isinstance(s, st.Exit) else 'CONTINUE') + _tr(' 只能用在循环里'), s)
            j = self.emit(J, None, None, None, s.line)
            self.loops[-1][0 if isinstance(s, st.Exit) else 1].append(j)
        elif isinstance(s, st.Return):
            self.emit(RET, None, None, None, s.line)
        else:
            ctx.error(_tr('无法编译的语句'), s)

    def _call_stmt(self, s):
        ctx = self.ctx
        tgt = s.inst
        if isinstance(tgt, st.Name) and tgt.name.upper() in BLK_FUNCS and ctx.find(tgt.name) is None:
            fn = compile_blk_func(tgt.name, s.inputs, s.outputs, ctx, tgt)
            n = self.flush(s.line)
            self.emit(STMT, fn, None, None, 0 if n else s.line)
            return
        # 标准功能块：一条 STMT（6.0）
        std = None
        if isinstance(tgt, st.Name):
            sym = ctx.find(tgt.name)
            if sym is not None and sym.type in ctx.reg.defs:
                std = ('name', tgt.name)
            elif sym is None and tgt.name.upper() not in ctx.reg.fcs:
                if tgt.name.upper() in ctx.reg.defs or tgt.name.upper() in ctx.reg.fbs:
                    ctx.error(_tr('{name} 是功能块类型，要先声明实例（例如 T1 : {name};），再调用 T1(…)', name=tgt.name), tgt)
                ctx.lookup(tgt.name, tgt)                   # 报"没有声明"
        elif isinstance(tgt, st.Member) and tgt.field.upper() in ctx.reg.defs:
            bt = _base_expr(tgt.base, ctx)[1]                 # "T_DB".TON(…)
            if bt == tgt.field.upper():
                std = ('node', tgt.base)
        if std is None and not isinstance(tgt, (st.Name, st.GName)) or (std is None and isinstance(tgt, st.GName)):
            try:
                bt = _base_expr(tgt, ctx)[1] if not (isinstance(tgt, st.GName) and ctx.find(tgt.name, 'global') is None) else None
            except CompileError:
                bt = None
            if bt is not None and bt in ctx.reg.defs:
                std = ('node', tgt)
        if s.pos and std is not None:
            ctx.error(_tr('功能块参数要写成 名称:=值（输入）或 名称=>变量（输出），例如 T1(IN:=Start, PT:=T#2s);'), tgt)
        if std is not None:
            if std[0] == 'name':
                fn = compile_fb_call(std[1], s.inputs, s.outputs, ctx, tgt)
            else:
                fn = compile_fb_call(None, s.inputs, s.outputs, ctx, tgt, inst_node=std[1])
            n = self.flush(s.line)
            self.emit(STMT, fn, None, None, 0 if n else s.line)
            return
        spec = compile_user_call(tgt, s.inputs, s.outputs, ctx, tgt, pos=s.pos)
        fc = ctx.reg.fcs.get(tgt.name.upper()) if isinstance(tgt, (st.Name, st.GName)) else None
        if fc is not None and spec.block is fc.block and fc.ret is not None and ctx.dialect == 'siemens' and \
                not any(str(o[0]).upper() in ('RET_VAL', fc.name.upper()) for o in s.outputs):
            ctx.error(_tr('函数 {name} 有返回值，要把结果赋给变量，例如 #x := "{name}"(…);', name=fc.name), tgt)
        n = self.flush(s.line)
        self.emit(CALL, spec, None, None, 0 if n else s.line)

    def _case_const(self, n):
        if isinstance(n, st.Num):
            return n.value
        s = self.ctx.lookup(n.name, n)
        if not s.constant or not is_int(s.type):
            self.ctx.error(_tr('CASE 标签 {name} 必须是整数常量', name=n.name), n)
        return s.init

    def link_gotos(self):
        for pc, label, node in self.gotos:
            if label not in self.labels:
                self.ctx.errors.append({'line': node.line, 'col': node.col, 'msg': _tr('没有标号 {name}', name=label)})
                continue
            self.code[pc][2] = self.labels[label]


def finalize(code):
    return tuple(tuple(i) for i in code)


# ---------------------------------------------------------------- 执行
def _leave(m, stack, cur):
    blk, pc, inst, tmp, ld, rungs, edge = stack.pop()
    ci, ct = m.inst, m.tmp
    m.lt[cur.name] = ct
    m.inst, m.tmp, m.ld, m.rungs, m.edge = inst, tmp, ld, rungs, edge
    blk.code[pc - 1][1].leave(m, ci, ct)
    return blk, pc


def run_frames(blk, m, pc, bps, stmt_mode=False, skip_first=False, stack=None):
    """从块 blk 的 pc 开始执行（可以带一个调用帧栈继续）。遇到断点（或单步模式下的下一条语句）返回 ('halt', (块, pc, 栈))；
    执行完返回 ('done', None)。bps：{块名: {行号}}。"""
    stack = [] if stack is None else stack
    code = blk.code
    n = len(code)
    bpl = bps.get(blk.name, _NOBP) if bps else _NOBP
    count = 0
    skip = skip_first
    line = 0
    try:
        while True:
            if pc >= n:
                if not stack:
                    return 'done', None
                blk, pc = _leave(m, stack, blk)
                code = blk.code
                n = len(code)
                bpl = bps.get(blk.name, _NOBP) if bps else _NOBP
                continue
            op, a, b, c, line = code[pc]
            if line:
                if not skip and (stmt_mode or line in bpl):
                    return 'halt', (blk, pc, stack)
                skip = False
            count += 1
            if count > WATCHDOG:
                raise PlcError(_tr('看门狗超时：一次扫描执行了超过 {WATCHDOG} 条指令，可能是死循环', WATCHDOG=WATCHDOG))
            if op == STMT:
                a(m)
                pc += 1
            elif op == JF:
                pc = pc + 1 if a(m) else b
            elif op == J:
                pc = b
            elif op == CASE:
                v = a(m)
                for lo, hi, tgt in b:
                    if lo <= v <= hi:
                        pc = tgt
                        break
                else:
                    pc = c
            elif op == CALL:
                if a.en is not None and not a.en(m):
                    if a.skip is not None:
                        a.skip(m)
                    pc += 1
                    continue
                if len(stack) >= MAX_DEPTH:
                    raise PlcError(_tr('块调用嵌套超过 {n} 层', n=MAX_DEPTH))
                inst, tmp = a.enter(m)
                stack.append((blk, pc + 1, m.inst, m.tmp, m.ld, m.rungs, m.edge))
                callee = a.block
                m.inst, m.tmp = inst, tmp
                if callee.ld:
                    m.ld, m.rungs, m.edge = callee.ldstate(m, inst)
                blk = callee
                code = blk.code
                n = len(code)
                pc = 0
                bpl = bps.get(blk.name, _NOBP) if bps else _NOBP
            else:
                if not stack:
                    return 'done', None
                blk, pc = _leave(m, stack, blk)
                code = blk.code
                n = len(code)
                bpl = bps.get(blk.name, _NOBP) if bps else _NOBP
    except PlcError as e:
        e.line = e.line or line
        if e.block is None:
            e.block = blk.name
        raise
    except RecursionError:
        raise PlcError(_tr('表达式嵌套太深'), line, blk.name)
    except (TypeError, ValueError, OverflowError, KeyError, AttributeError, IndexError, struct.error) as e:
        raise PlcError(_tr('运行错误：{e}', e=e), line, blk.name)


class _Anon:
    """execute() 的兼容外壳：没有块对象时的匿名块（6.0 调用方式）。"""
    __slots__ = ('name', 'code', 'ld', 'kind')

    def __init__(self, code):
        self.name, self.code, self.ld, self.kind = '', code, False, 'OB'


def execute(code, m, pc, bps, stmt_mode=False, skip_first=False):
    """6.0 接口：从 pc 开始执行一段指令表；遇到断点返回 ('halt', pc)，执行完返回 ('done', 0)。bps：行号集合。"""
    blk = _Anon(code)
    r, st_ = run_frames(blk, m, pc, {'': set(bps or ())}, stmt_mode, skip_first)
    if r == 'halt':
        return 'halt', st_[1]
    return 'done', 0
