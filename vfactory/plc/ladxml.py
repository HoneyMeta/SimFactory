"""梯形图块 → 西门子编程软件的块文件（SimaticML XML，V21 的格式），给"梯形图答案导出到西门子编程软件"（7.1）用。

export_files(project, io) 和 SCL 导出（sclio.export_files）出同一个包，只是能转的梯形图块写成 XML：
    Sources/2_FB_FC/<序号>_<名>.xml   Sources/4_OB/<名>.xml
名字规划（OB 的静态变量搬到 <OB>_Data、实例数据块、沿存储位、计数器 .QU / .QD）和 SCL 导出共用一套（sclio._Ctx / _Blk），
数据类型和数据块照旧是 SCL 源文件（.udt / .db）。

支持的元素：常开 / 常闭触点、上升 / 下降沿触点、线圈 / 取反线圈 / 置位 / 复位线圈、比较、MOVE、算术、转换、NORM_X / SCALE_X、
定时器和计数器盒子（TON TOF TP TONR CTU CTD CTUD）、调用用户 FB / FC；串联、并联（分支用 O 汇合）。
循环中断 OB 带周期（CyclicTime）。
块里有别的元素（SR / RS、FUNC、跳转、PID_Compact 盒子）或操作数是表达式 → 这个块照旧写 SCL，README 里写明。
PID_Compact 盒子在块文件里的写法还没确认，所以含它的块留 SCL。
"""
import io as _io
import json
import re
import zipfile
from xml.sax.saxutils import escape

from ..i18n import _tr
from . import project as P
from . import sclio as S
from . import st
from .ld import iter_elements, norm_t

ENGINEERING = 'V21'
NS_IF = 'http://www.siemens.com/automation/Openness/SW/Interface/v5'
NS_FLG = 'http://www.siemens.com/automation/Openness/SW/NetworkSource/FlgNet/v5'
CULTURE = 'zh-CN'
CMP_PART = {'=': 'Eq', '<>': 'Ne', '>': 'Gt', '>=': 'Ge', '<': 'Lt', '<=': 'Le'}
CMP_OP = {'GT': '>', 'GE': '>=', 'EQ': '=', 'NE': '<>', 'LT': '<', 'LE': '<=', '==': '=', '!=': '<>'}
MATH_PART = {'ADD': 'Add', 'SUB': 'Sub', 'MUL': 'Mul', 'DIV': 'Div', 'MOD': 'Mod', '+': 'Add', '-': 'Sub', '*': 'Mul', '/': 'Div'}
CARD_PARTS = {'Add', 'Mul'}
SECTION = {'VAR_INPUT': 'Input', 'VAR_OUTPUT': 'Output', 'VAR_IN_OUT': 'InOut', 'VAR': 'Static', 'VAR_TEMP': 'Temp', 'VAR_CONSTANT': 'Constant'}
SECT_ORDER = {'OB': ('Input', 'Temp', 'Constant'), 'FB': ('Input', 'Output', 'InOut', 'Static', 'Temp', 'Constant'),
              'FC': ('Input', 'Output', 'InOut', 'Temp', 'Constant', 'Return')}
FB_BOX = {'TON': 'time_type', 'TOF': 'time_type', 'TP': 'time_type', 'TONR': 'time_type', 'CTU': 'value_type', 'CTD': 'value_type', 'CTUD': 'value_type'}
SYS_TYPES = set(S.TIA_FB.values()) | set(S.SYS_INST.values())
SUPPORTED = {'NO', 'NC', 'P', 'N', 'COIL', 'NCOIL', 'SET', 'RESET', 'CMP', 'MATH', 'MOVE', 'CONV', 'NORM_X', 'SCALE_X', 'FB', 'CALL'}
OB_TYPE = {1: 'ProgramCycle', 100: 'Startup'}
OB_INPUTS = {'ProgramCycle': (('Initial_Call', 'Bool'), ('Remanence', 'Bool')),         # 组织块启动信息（S7-1500）
             'Startup': (('LostRetentive', 'Bool'), ('LostRTC', 'Bool')),
             'CyclicInterrupt': (('Initial_Call', 'Bool'), ('Event_Count', 'Int'))}


TIME_TYPES = {'Time', 'LTime'}
INT_WIDTH = {'SInt': 8, 'USInt': 8, 'Int': 16, 'UInt': 16, 'DInt': 32, 'UDInt': 32, 'LInt': 64, 'ULInt': 64}
BIT_WIDTH = {'Byte': 8, 'Word': 16, 'DWord': 32, 'LWord': 64}


class Unsupported(Exception):
    pass


def _a(v):
    return escape(str(v), {'"': '&quot;'})


def _text_xml(ids, comp, text, ind):
    """MultilingualText（块 / 程序段的标题、注释）。"""
    i, j = ids.next(), ids.next()
    return (f'{ind}<MultilingualText ID="{i}" CompositionName="{comp}">\n{ind}  <ObjectList>\n'
            f'{ind}    <MultilingualTextItem ID="{j}" CompositionName="Items">\n{ind}      <AttributeList>\n'
            f'{ind}        <Culture>{CULTURE}</Culture>\n{ind}        <Text>{escape(str(text or ""))}</Text>\n'
            f'{ind}      </AttributeList>\n{ind}    </MultilingualTextItem>\n{ind}  </ObjectList>\n{ind}</MultilingualText>\n')


class _Ids:
    """文档里的 ID（十六进制，文档内唯一）。"""

    def __init__(self):
        self.n = 0

    def next(self):
        s = format(self.n, 'X')
        self.n += 1
        return s


# ---------------------------------------------------------------- 操作数
_REF_TOK = re.compile(r'\s*(?:(#)?"((?:[^"]|"")*)"|(#)?([A-Za-z_]\w*)|(\.)|(\[)|(\])|(,))')


def parse_ref(text):
    """SCL 写法的变量引用（#x、"DB".a.b、#arr[#i]、"T1".ET）→ (作用域, [(名, [下标引用 …])])；不是简单引用 → None。"""
    text = str(text).strip()
    if not text or text.startswith('%'):
        return None
    pos, comps, scope = 0, [], None
    depth_stack = []
    while pos < len(text):
        m = _REF_TOK.match(text, pos)
        if not m:
            return None
        pos = m.end()
        if m.group(2) is not None or m.group(4) is not None:
            local = bool(m.group(1) or m.group(3))
            name = m.group(2).replace('""', '"') if m.group(2) is not None else m.group(4)
            if scope is None:
                scope = 'LocalVariable' if local else 'GlobalVariable' if m.group(2) is not None else None
                if scope is None:
                    return None
            elif local:
                return None
            comps.append([name, []])
        elif m.group(5):
            continue
        elif m.group(6):
            # 下标：只支持常量和简单变量
            close = text.find(']', pos)
            if close < 0 or not comps:
                return None
            inner = [x.strip() for x in text[pos:close].split(',')]
            for x in inner:
                if re.fullmatch(r'-?\d+', x):
                    comps[-1][1].append(('LiteralConstant', x))
                else:
                    r = parse_ref(x)
                    if r is None:
                        return None
                    comps[-1][1].append(r)
            pos = close + 1
        else:
            return None
    del depth_stack
    return (scope, comps) if scope and comps else None


def _const_of(node):
    """常量节点 → (值的文字, 类型) 或 None。"""
    neg = False
    if isinstance(node, st.Unary) and node.op == '-' and isinstance(node.e, st.Num):
        neg, node = True, node.e
    if not isinstance(node, st.Num):
        return None
    k = node.kind
    v = node.value
    if k == 'BOOL':
        return ('TRUE' if v else 'FALSE'), 'Bool'
    if k == 'REAL':
        s = repr(float(v))
        return ('-' if neg else '') + s, 'Real'
    if k == 'INT':
        return ('-' if neg else '') + str(int(v)), None
    if k == 'TIME':
        ms = int(v)
        return ('-' if neg else '') + _time_text(ms), 'Time'
    return None


def _time_text(ms):
    out, rest = 'T#', ms
    for unit, n in (('D', 86400000), ('H', 3600000), ('M', 60000), ('S', 1000)):
        if rest >= n:
            out += f'{rest // n}{unit}'
            rest %= n
    if rest or out == 'T#':
        out += f'{rest}MS'
    return out


# ---------------------------------------------------------------- 一个程序段
class _Net:
    def __init__(self, lb):
        self.lb = lb
        self.k = lb.k
        self.uid = 20
        self.parts = []
        self.wires = []            # [源 xml, [目标 xml …]]
        self.by_src = {}
        self.joins = {}            # 并联分支的汇合点（O），后面真有元素接上时才建

    def new_uid(self):
        self.uid += 1
        return self.uid

    # -------------------------------------------------- 连线
    @staticmethod
    def src_xml(pin):
        if pin is None:
            return '<Powerrail />'
        return f'<NameCon UId="{pin[0]}" Name="{pin[1]}" />'

    def join(self, pin):
        """并联分支 ('PAR', (各分支出口…)) → 建 O 汇合点。梯级末尾的并联线圈不汇合（编程软件：不符合 LAD 规则）。"""
        if not pin or pin[0] != 'PAR':
            return pin
        if pin not in self.joins:
            outs = [self.join(o) for o in pin[1]]
            u = self.new_uid()
            self.parts.append(f'<Part Name="O" UId="{u}"><TemplateValue Name="Card" Type="Cardinality">{len(outs)}</TemplateValue></Part>')
            for j, o in enumerate(outs):
                self.flow(o, u, f'in{j + 1}')
            self.joins[pin] = (u, 'out')
        return self.joins[pin]

    def flow(self, pin, uid, name):
        pin = self.join(pin)
        key = pin or ('rail',)
        if key not in self.by_src:
            self.by_src[key] = len(self.wires)
            self.wires.append([self.src_xml(pin), []])
        self.wires[self.by_src[key]][1].append(f'<NameCon UId="{uid}" Name="{name}" />')

    def operand_in(self, text, uid, pin, typ=None):
        a = self.access(text, typ)
        self.wires.append([f'<IdentCon UId="{a}" />', [f'<NameCon UId="{uid}" Name="{pin}" />']])

    def operand_out(self, text, uid, pin):
        a = self.access(text, None, write=True)
        self.wires.append([f'<NameCon UId="{uid}" Name="{pin}" />', [f'<IdentCon UId="{a}" />']])

    def open_in(self, uid, pin):
        """没接的输入引脚：编程软件导出时写成 OpenCon（功能块输入不接 = 用背景里的值）。"""
        self.wires.append([f'<OpenCon UId="{self.new_uid()}" />', [f'<NameCon UId="{uid}" Name="{pin}" />']])

    def open_out(self, uid, pin):
        """没接的输出引脚：导入时每个输出都要有连线，不用的接 OpenCon。"""
        self.wires.append([f'<NameCon UId="{uid}" Name="{pin}" />', [f'<OpenCon UId="{self.new_uid()}" />']])

    # -------------------------------------------------- 访问（变量、常量）
    def access(self, text, typ=None, write=False):
        if text is None or str(text).strip() == '':
            raise Unsupported(_tr('缺少操作数'))
        node = self.k.parse(text)
        c = _const_of(node)
        u = self.new_uid()
        if c is not None:
            if write:
                raise Unsupported(_tr('输出接了常量：{t}', t=text))
            val, ctype = c
            ctype = ctype or typ or 'Int'
            if ctype == 'Time' or val.startswith(('T#', '-T#')):
                self.parts.append(f'<Access Scope="TypedConstant" UId="{u}"><Constant><ConstantValue>{escape(val)}</ConstantValue></Constant></Access>')
            else:
                self.parts.append(f'<Access Scope="LiteralConstant" UId="{u}"><Constant><ConstantType>{ctype}</ConstantType>'
                                  f'<ConstantValue>{escape(val)}</ConstantValue></Constant></Access>')
            return u
        if not isinstance(node, (st.Name, st.LName, st.GName, st.Member, st.Index)):
            raise Unsupported(_tr('梯形图操作数只能是变量或常量：{t}', t=text))
        rendered = self.k.ctr_fix([self.k.E(node)])[0]
        ref = parse_ref(rendered)
        if ref is None:
            raise Unsupported(_tr('这个操作数转不了：{t}', t=rendered))
        self.parts.append(f'<Access Scope="{ref[0]}" UId="{u}">{self.symbol_xml(ref[1])}</Access>')
        return u

    def symbol_xml(self, comps):
        out = '<Symbol>'
        for name, idx in comps:
            if idx:
                out += f'<Component Name="{_a(name)}" AccessModifier="Array">'
                for x in idx:
                    if x[0] == 'LiteralConstant':
                        out += f'<Access Scope="LiteralConstant"><Constant><ConstantType>DInt</ConstantType><ConstantValue>{x[1]}</ConstantValue></Constant></Access>'
                    else:
                        out += f'<Access Scope="{x[0]}">{self.symbol_xml(x[1])}</Access>'
                out += '</Component>'
            else:
                out += f'<Component Name="{_a(name)}" />'
        return out + '</Symbol>'

    def inst_xml(self, text):
        node = self.k.parse(text)
        rendered = self.k.E(node)
        ref = parse_ref(rendered)
        if ref is None or any(ix for _, ix in ref[1]):
            raise Unsupported(_tr('实例名转不了：{t}', t=rendered))
        u = self.new_uid()
        return f'<Instance Scope="{ref[0]}" UId="{u}">' + ''.join(f'<Component Name="{_a(n)}" />' for n, _ in ref[1]) + '</Instance>'

    # -------------------------------------------------- 梯级
    def rung(self, r):
        els = list(r.get('elements') or [])
        self.ser(els, None)

    def ser(self, els, pin):
        for x in els:
            if isinstance(x, (dict, list)):
                pin = self.node(x, pin)
        return pin

    def node(self, x, pin):
        if isinstance(x, list):
            return self.ser(x, pin)
        if 'par' in x:
            return self.par(x['par'] if isinstance(x['par'], list) else [], pin)
        if 'ser' in x:
            return self.ser(x['ser'] if isinstance(x['ser'], list) else [], pin)
        return self.el(x, pin)

    def par(self, branches, pin):
        bs = [b if isinstance(b, list) else [b] for b in branches]
        if not bs:
            return pin
        outs = [self.ser(b, pin) for b in bs]
        if len(outs) == 1:
            return outs[0]
        return ('PAR', tuple(outs))

    def el(self, el, pin):
        t = norm_t(el.get('t'))
        if t not in SUPPORTED:
            raise Unsupported(_tr('梯形图元素 {t} 不能导出成梯形图', t=t))
        if t in ('NO', 'NC'):
            u = self.new_uid()
            self.parts.append(f'<Part Name="Contact" UId="{u}"' + ('><Negated Name="operand" /></Part>' if t == 'NC' else ' />'))
            self.flow(pin, u, 'in')
            self.operand_in(el.get('var'), u, 'operand', 'Bool')
            return (u, 'out')
        if t in ('P', 'N'):
            mem = el.get('mem') if el.get('mem') and str(el['mem']).strip() else None
            mem_text = mem if mem else self.k.E(self.k.edge_bit())
            u = self.new_uid()
            self.parts.append(f'<Part Name="{"PContact" if t == "P" else "NContact"}" UId="{u}" />')
            self.flow(pin, u, 'pre')                    # 沿触点的能流输入叫 pre，操作数 operand，沿存储位 bit
            self.operand_in(el.get('var'), u, 'operand', 'Bool')
            if mem:
                self.operand_in(mem, u, 'bit', 'Bool')
            else:
                a = self.new_uid()
                ref = parse_ref(mem_text)
                self.parts.append(f'<Access Scope="{ref[0]}" UId="{a}">{self.symbol_xml(ref[1])}</Access>')
                self.wires.append([f'<IdentCon UId="{a}" />', [f'<NameCon UId="{u}" Name="bit" />']])
            return (u, 'out')
        if t in ('COIL', 'NCOIL', 'SET', 'RESET'):
            u = self.new_uid()
            name = {'COIL': 'Coil', 'NCOIL': 'Coil', 'SET': 'SCoil', 'RESET': 'RCoil'}[t]
            self.parts.append(f'<Part Name="{name}" UId="{u}"' + ('><Negated Name="operand" /></Part>' if t == 'NCOIL' else ' />'))
            self.flow(pin, u, 'in')
            self.operand_in(el.get('var'), u, 'operand', 'Bool')
            return (u, 'out')
        if t == 'CMP':
            op = CMP_OP.get(str(el.get('op') or '').upper(), str(el.get('op') or ''))
            if op not in CMP_PART:
                raise Unsupported(_tr('比较运算 {op} 不认识', op=op))
            typ = self.lb.otype(el.get('a')) or self.lb.otype(el.get('b')) or 'Int'
            u = self.new_uid()
            self.parts.append(f'<Part Name="{CMP_PART[op]}" UId="{u}"><TemplateValue Name="SrcType" Type="Type">{typ}</TemplateValue></Part>')
            self.flow(pin, u, 'pre')
            self.operand_in(el.get('a'), u, 'in1', typ)
            self.operand_in(el.get('b'), u, 'in2', typ)
            return (u, 'out')
        if t == 'FB':
            typ = str(el.get('fb') or '').upper()
            typ = st.TYPE_ALIAS.get(typ, typ)
            d = self.k.cx.defs.get(typ)
            if typ == 'PID_COMPACT':
                raise Unsupported(_tr('PID_Compact 盒子还不能写成梯形图块文件（编程软件导入的写法没有确认），这个块写 SCL'))
            if typ not in FB_BOX or not d:
                raise Unsupported(_tr('功能块 {fb} 不能导出成梯形图', fb=typ))
            u = self.new_uid()
            tv = 'Time' if FB_BOX[typ] == 'time_type' else 'Int'
            self.parts.append(f'<Part Name="{typ}" Version="1.0" UId="{u}">{self.inst_xml(el.get("inst"))}'
                              f'<TemplateValue Name="{FB_BOX[typ]}" Type="Type">{tv}</TemplateValue></Part>')
            self.flow(pin, u, d['pin'])
            ins = {str(k).upper(): v for k, v in (el.get('in') or {}).items() if v is not None and str(v).strip() != ''}
            for k, ty in d['in'].items():
                if k == d['pin']:
                    continue
                if k in ins:
                    self.operand_in(ins[k], u, k, self.k.cx.tia_type(ty))
                else:
                    self.open_in(u, k)
            outs = {str(k).upper(): v for k, v in (el.get('out') or {}).items() if v is not None and str(v).strip() != ''}
            for k in d['out']:                                  # 盒子引脚名 = 指令参数名（CTU 的是 Q，背景里的成员才叫 QU）
                if k in outs:
                    self.operand_out(outs[k], u, k)
                elif k != d['pout']:
                    self.open_out(u, k)
            return (u, d['pout'])
        if t == 'CALL':
            return self.call(el, pin)
        # 盒子：EN 接能流，ENO 往后送
        u = self.new_uid()
        if t == 'MOVE':
            self.parts.append(f'<Part Name="Move" UId="{u}" DisabledENO="true"><TemplateValue Name="Card" Type="Cardinality">1</TemplateValue></Part>')
            self.flow(pin, u, 'en')
            self.operand_in(el.get('in'), u, 'in', self.lb.otype(el.get('out')))
            self.operand_out(el.get('out'), u, 'out1')
            return (u, 'eno')
        if t == 'MATH':
            part = MATH_PART.get(str(el.get('op') or '').upper())
            if not part:
                raise Unsupported(_tr('运算 {op} 不认识', op=el.get('op')))
            typ = self.lb.otype(el.get('out')) or self.lb.otype(el.get('a')) or self.lb.otype(el.get('b')) or 'Int'
            card = '<TemplateValue Name="Card" Type="Cardinality">2</TemplateValue>' if part in CARD_PARTS else ''
            self.parts.append(f'<Part Name="{part}" UId="{u}" DisabledENO="true">{card}<TemplateValue Name="SrcType" Type="Type">{typ}</TemplateValue></Part>')
            self.flow(pin, u, 'en')
            self.operand_in(el.get('a'), u, 'in1', typ)
            self.operand_in(el.get('b'), u, 'in2', typ)
            self.operand_out(el.get('out'), u, 'out')
            return (u, 'eno')
        if t == 'CONV':
            src = S.TIA_ELEM.get(str(el.get('from') or '').strip().upper()) or self.lb.otype(el.get('in')) or 'Int'
            dst = S.TIA_ELEM.get(str(el.get('to') or '').strip().upper()) or self.lb.otype(el.get('out')) or 'Real'
            # CONVERT 不接受 Time 和 Word 类的位字符串。Time ↔ 整数用 T_CONV（版本 1.2，引脚 IN / OUT 大写）；
            # 位字符串 ↔ 同宽度的整数用 MOVE（隐式转换，位模式不变）；别的组合整块写 SCL
            if src in TIME_TYPES or dst in TIME_TYPES:
                if not (src in TIME_TYPES or src in INT_WIDTH) or not (dst in TIME_TYPES or dst in INT_WIDTH):
                    raise Unsupported(_tr('转换 {a} → {b} 在梯形图里没有对应的指令', a=src, b=dst))
                self.parts.append(f'<Part Name="T_CONV" Version="1.2" UId="{u}"><TemplateValue Name="src_type" Type="Type">{src}</TemplateValue>'
                                  f'<TemplateValue Name="dest_type" Type="Type">{dst}</TemplateValue></Part>')
                self.flow(pin, u, 'en')
                self.operand_in(el.get('in'), u, 'IN', src)
                self.operand_out(el.get('out'), u, 'OUT')
                return (u, 'eno')
            if src in BIT_WIDTH or dst in BIT_WIDTH:
                if (BIT_WIDTH.get(src) or INT_WIDTH.get(src)) != (BIT_WIDTH.get(dst) or INT_WIDTH.get(dst)):
                    raise Unsupported(_tr('转换 {a} → {b} 在梯形图里没有对应的指令', a=src, b=dst))
                self.parts.append(f'<Part Name="Move" UId="{u}" DisabledENO="true"><TemplateValue Name="Card" Type="Cardinality">1</TemplateValue></Part>')
                self.flow(pin, u, 'en')
                self.operand_in(el.get('in'), u, 'in', src)
                self.operand_out(el.get('out'), u, 'out1')
                return (u, 'eno')
            self.parts.append(f'<Part Name="Convert" UId="{u}" DisabledENO="true"><TemplateValue Name="SrcType" Type="Type">{src}</TemplateValue>'
                              f'<TemplateValue Name="DestType" Type="Type">{dst}</TemplateValue></Part>')
            self.flow(pin, u, 'en')
            self.operand_in(el.get('in'), u, 'in', src)
            self.operand_out(el.get('out'), u, 'out')
            return (u, 'eno')
        # NORM_X / SCALE_X：XML 里叫 Normalize / Scale_X，SrcType = VALUE 的类型，DestType = OUT 的类型；
        # NORM_X 的 MIN / MAX 和 VALUE 同类型，SCALE_X 的 MIN / MAX 和 OUT 同类型
        if t == 'NORM_X':
            vt = self.lb.otype(el.get('value')) or self.lb.otype(el.get('min')) or self.lb.otype(el.get('max')) or 'Int'
            dt = self.lb.otype(el.get('out')) or 'Real'
            mt = vt
        else:
            vt = self.lb.otype(el.get('value')) or 'Real'
            dt = self.lb.otype(el.get('out')) or self.lb.otype(el.get('min')) or self.lb.otype(el.get('max')) or 'Int'
            mt = dt
        part = 'Normalize' if t == 'NORM_X' else 'Scale_X'
        self.parts.append(f'<Part Name="{part}" UId="{u}" DisabledENO="true"><TemplateValue Name="SrcType" Type="Type">{vt}</TemplateValue>'
                          f'<TemplateValue Name="DestType" Type="Type">{dt}</TemplateValue></Part>')
        self.flow(pin, u, 'en')
        self.operand_in(el.get('min'), u, 'min', mt)
        self.operand_in(el.get('value'), u, 'value', vt)
        self.operand_in(el.get('max'), u, 'max', mt)
        self.operand_out(el.get('out'), u, 'out')
        return (u, 'eno')

    def call(self, el, pin):
        cx = self.k.cx
        bname = str(el.get('block') or '').strip().strip('"')
        b = cx.blocks.get(bname.upper())
        if b is None:
            raise Unsupported(_tr('调用的块 {b} 不在项目里', b=bname))
        kind = str(b.get('kind') or '').upper()
        bname = str(b.get('name')).strip()
        rows = [r for r in b.get('vars') or [] if isinstance(r, dict) and r.get('name')]
        if b.get('lang') and P.internal_lang(b.get('lang')) == 'ST' and isinstance(b.get('source'), str):
            try:
                rows = rows + S.split_scl(b['source'])[0]
            except st.StError:
                pass
        params = []
        for r in rows:
            sec = SECTION.get(S._sec(r))
            if sec in ('Input', 'Output', 'InOut'):
                params.append((str(r['name']), sec, cx.tia_type(r.get('type') or 'Bool')))
        ret = None
        if kind == 'FC':
            rt = b.get('ret')
            if not rt and isinstance(b.get('source'), str):
                try:
                    rt = S.split_scl(b['source'])[2]
                except st.StError:
                    rt = None
            if rt and str(rt).strip().upper() != 'VOID':
                ret = cx.tia_type(rt)
        u = self.new_uid()
        inst = ''
        if kind == 'FB':
            inst = self.inst_xml(el.get('inst'))
        ps = ''.join(f'<Parameter Name="{_a(n)}" Section="{s}" Type="{_a(t)}" />' for n, s, t in params)
        if ret:
            ps += f'<Parameter Name="Ret_Val" Section="Return" Type="{_a(ret)}" />'
        self.parts.append(f'<Call UId="{u}"><CallInfo Name="{_a(bname)}" BlockType="{kind}">{inst}{ps}</CallInfo></Call>')
        self.flow(pin, u, 'en')
        types = {n.upper(): (n, s, t) for n, s, t in params}
        done = set()
        for key in ('in', 'inout'):
            for k, v in (el.get(key) or {}).items():
                if v is None or str(v).strip() == '':
                    continue
                n, s, t = types.get(str(k).upper(), (str(k), '', None))
                self.operand_in(v, u, n, t)
                done.add(n.upper())
        for k, v in (el.get('out') or {}).items():
            if v is None or str(v).strip() == '':
                continue
            if str(k).upper() == 'RET_VAL':
                self.operand_out(v, u, 'Ret_Val')
                done.add('RET_VAL')
            else:
                n = types.get(str(k).upper(), (str(k),))[0]
                self.operand_out(v, u, n)
                done.add(n.upper())
        for n, s, t in params:                                  # 没接的参数
            if n.upper() not in done:
                (self.open_out if s == 'Output' else self.open_in)(u, n)
        if ret and 'RET_VAL' not in done:
            self.open_out(u, 'Ret_Val')
        return (u, 'eno')

    def xml(self, ind):
        out = [f'{ind}<NetworkSource><FlgNet xmlns="{NS_FLG}">', f'{ind}  <Parts>']
        # ENO 往后接了（盒子串联）就不能关掉 ENO
        eno_used = {f'UId="{k[0]}" DisabledENO="true"' for k in self.by_src if len(k) == 2 and k[1] == 'eno'}
        for p in self.parts:
            for x in eno_used:
                if x in p:
                    p = p.replace(x, x.split(' ')[0])
            out.append(f'{ind}    {p}')
        out.append(f'{ind}  </Parts>')
        if self.wires:
            out.append(f'{ind}  <Wires>')
            for src, dests in self.wires:
                w = self.new_uid()
                out.append(f'{ind}    <Wire UId="{w}">{src}{"".join(dests)}</Wire>')
            out.append(f'{ind}  </Wires>')
        out.append(f'{ind}</FlgNet></NetworkSource>')
        return '\n'.join(out) + '\n'


# ---------------------------------------------------------------- 一个块
class _LadBlk:
    def __init__(self, k):
        self.k = k
        self.cx = k.cx
        self._types = None

    # -------------------------------------------------- 类型（比较、算术盒子要写数据类型）
    def _row_type(self, rows, name):
        for r in rows:
            if str(r.get('name') or '').upper() == name.upper():
                return r.get('type')
        return None

    def raw_type(self, node):
        """语法树节点 → 本软件的类型文本（大写，'TON'、'INT'、'"Motor"'、('DB', 数据块)）或 None。"""
        cx, k = self.cx, self.k
        if isinstance(node, (st.Name, st.LName, st.GName)):
            n = node.name
            if not isinstance(node, st.GName):
                t = self._row_type(k.rows + k.temps + k.extra_statics, n)
                if t:
                    return t
            for r in cx.io:
                if str(r['name']).upper() == n.upper():
                    return S._io_type(r)
            for t in cx.p.get('tags') or []:
                if isinstance(t, dict) and S._tname(t.get('name')).upper() == n.upper():
                    return t.get('type') or 'BOOL'
            for d in cx.p.get('dbs') or []:
                if isinstance(d, dict) and S._tname(d.get('name')).upper() == n.upper():
                    return ('DB', d)
            return None
        if isinstance(node, st.Member):
            bt = self.raw_type(node.base)
            f = str(node.field)
            if isinstance(bt, tuple):
                d = bt[1]
                if str(d.get('kind') or '').lower() == 'instance':
                    return self._member_of_type(d.get('of'), f)
                return self._row_type(d.get('vars') or [], f)
            return self._member_of_type(bt, f)
        if isinstance(node, st.Index):
            bt = self.raw_type(node.base)
            m = re.match(r'(?is)^\s*ARRAY\s*\[.*?\]\s*OF\s+(.+)$', str(bt or ''))
            return m.group(1).strip() if m else None
        return None

    def _member_of_type(self, tt, field):
        if not tt or isinstance(tt, tuple):
            return None
        up = S._tname(tt).upper()
        up = st.TYPE_ALIAS.get(up, up)
        d = self.cx.defs.get(up)
        if d:
            fu = field.upper()
            if fu in ('QU', 'QD'):
                return 'BOOL'
            return (d.get('in') or {}).get(fu) or (d.get('out') or {}).get(fu)
        b = self.cx.blocks.get(up)
        if b is not None:
            return self._row_type(b.get('vars') or [], field)
        for u in self.cx.p.get('udts') or []:
            if isinstance(u, dict) and S._tname(u.get('name')).upper() == up:
                return self._row_type(u.get('members') or [], field)
        return None

    def otype(self, text):
        """操作数 → TIA 的数据类型名（'Int'、'Real'、'Time'…）；常量整数和不知道的 → None。"""
        if text is None or str(text).strip() == '':
            return None
        try:
            node = self.k.parse(text)
        except st.StError:
            return None
        c = _const_of(node)
        if c is not None:
            return c[1]
        t = self.raw_type(node)
        if not t or isinstance(t, tuple):
            return None
        up = st.TYPE_ALIAS.get(S._tname(t).upper(), S._tname(t).upper())
        if up in S.TIA_ELEM:
            return S.TIA_ELEM[up]
        return None

    # -------------------------------------------------- 接口
    def member_xml(self, r, ind):
        typ = self.cx.tia_type(r.get('type') or 'Bool')
        attrs = f'Name="{_a(r["name"])}" Datatype="{_a(typ)}"'
        if typ in SYS_TYPES:
            attrs += ' Version="1.0"'
        if r.get('retain') and S._sec(r) == 'VAR':
            attrs += ' Remanence="Retentive"'
        kids = ''
        cm = ' '.join(str(r.get('comment') or '').split())
        if cm:
            kids += f'<Comment><MultiLanguageText Lang="{CULTURE}">{escape(cm)}</MultiLanguageText></Comment>'
        init = S._init_out(r.get('init'), r.get('type'))
        if init is not None and not str(typ).upper().startswith(('ARRAY', 'STRUCT')):
            kids += f'<StartValue>{escape(str(init))}</StartValue>'
        return f'{ind}<Member {attrs}' + (f'>{kids}</Member>' if kids else ' />')

    def interface_xml(self, ind):
        k = self.k
        secs = {s: [] for s in SECT_ORDER[k.kind]}
        for r in k.decl_rows():
            s = S._sec(r)
            if k.kind == 'FC' and s == 'VAR':
                s = 'VAR_TEMP'
            name = SECTION.get(s)
            if name not in secs:
                continue
            secs[name].append(r)
        out = [f'{ind}<Interface><Sections xmlns="{NS_IF}">']
        sysm = OB_INPUTS.get(self.ob_type(), ()) if k.kind == 'OB' else ()
        for name, rows in secs.items():
            if name == 'Input' and sysm:
                # 组织块的启动信息（编程软件新建 OB 时自带，只读）
                mine = {str(r.get('name') or '').upper() for r in rows}
                out.append(f'{ind}  <Section Name="Input">')
                out += [f'{ind}    <Member Name="{m}" Datatype="{t}" Accessibility="Public" Informative="true" />' for m, t in sysm if m.upper() not in mine]
                out += [self.member_xml(r, ind + '    ') for r in rows]
                out.append(f'{ind}  </Section>')
            elif name == 'Return':
                rt = self.cx.tia_type(k.ret) if k.ret and str(k.ret).strip().upper() != 'VOID' else 'Void'
                out.append(f'{ind}  <Section Name="Return"><Member Name="Ret_Val" Datatype="{_a(rt)}" /></Section>')
            elif rows:
                out.append(f'{ind}  <Section Name="{name}">')
                out += [self.member_xml(r, ind + '    ') for r in rows]
                out.append(f'{ind}  </Section>')
            else:
                out.append(f'{ind}  <Section Name="{name}" />')
        out.append(f'{ind}</Sections></Interface>')
        return '\n'.join(out) + '\n'

    def ob_type(self):
        n = self.k.number or 1
        return OB_TYPE.get(n) or ('CyclicInterrupt' if n in P.CYCLIC_OBS else 'ProgramCycle')

    # -------------------------------------------------- 整个文档
    def xml(self):
        k = self.k
        ids = _Ids()
        tag = {'OB': 'SW.Blocks.OB', 'FB': 'SW.Blocks.FB', 'FC': 'SW.Blocks.FC'}[k.kind]
        nets = []
        for r in k.ld.get('rungs') or []:
            if not isinstance(r, dict):
                continue
            if r.get('label'):
                raise Unsupported(_tr('跳转标号不能导出成梯形图'))
            n = _Net(self)
            n.rung(r)
            nets.append((r, n))
        doc_id = ids.next()
        head = ['<?xml version="1.0" encoding="utf-8"?>', '<Document>', f'  <Engineering version="{ENGINEERING}" />', f'  <{tag} ID="{doc_id}">',
                '    <AttributeList>']
        attrs = []
        if k.kind != 'OB':
            attrs.append('      <AutoNumber>true</AutoNumber>')
        elif self.ob_type() == 'CyclicInterrupt':                      # 循环中断：编号和周期（微秒）照项目里的写
            attrs.append('      <AutoNumber>false</AutoNumber>')
            cyc = k.b.get('cycle_ms')
            if cyc:
                attrs.append(f'      <CyclicTime>{int(round(float(cyc) * 1000))}</CyclicTime>')
        attrs.append(self.interface_xml('      ').rstrip('\n'))
        attrs.append('      <MemoryLayout>Optimized</MemoryLayout>')
        attrs.append(f'      <Name>{escape(k.name)}</Name>')
        attrs.append('      <Namespace />')                              # V20 起有软件命名空间，默认命名空间写空
        if k.kind == 'OB':
            attrs.append(f'      <Number>{k.number or 1}</Number>')
        attrs.append('      <ProgrammingLanguage>LAD</ProgrammingLanguage>')
        if k.kind == 'OB':
            attrs.append(f'      <SecondaryType>{self.ob_type()}</SecondaryType>')
        body = head + attrs + ['    </AttributeList>', '    <ObjectList>']
        text = ''
        cm = str(k.b.get('comment') or '').strip()
        if cm:
            text += _text_xml(ids, 'Comment', cm, '      ')
        for r, n in nets:
            cu = ids.next()
            text += f'      <SW.Blocks.CompileUnit ID="{cu}" CompositionName="CompileUnits">\n        <AttributeList>\n'
            text += n.xml('          ')
            text += '          <ProgrammingLanguage>LAD</ProgrammingLanguage>\n        </AttributeList>\n        <ObjectList>\n'
            text += _text_xml(ids, 'Comment', r.get('comment') or '', '          ')
            text += _text_xml(ids, 'Title', r.get('title') or '', '          ')
            text += '        </ObjectList>\n      </SW.Blocks.CompileUnit>\n'
        text += _text_xml(ids, 'Title', k.b.get('title') or '', '      ')
        return '\n'.join(body) + '\n' + text + f'    </ObjectList>\n  </{tag}>\n</Document>\n'


def block_xml(k):
    """一个已经 plan() 过的梯形图块（sclio._Blk）→ XML 文字；转不了 → Unsupported。"""
    if k.ld is None:
        raise Unsupported(_tr('不是梯形图块'))
    for el in iter_elements([r.get('elements') or [] for r in k.ld.get('rungs') or [] if isinstance(r, dict)]):
        t = norm_t(el.get('t'))
        if t not in SUPPORTED:
            raise Unsupported(_tr('梯形图元素 {t} 不能导出成梯形图', t=t))
    return _LadBlk(k).xml()


def export_files(project, io=None, name=None):
    """SCL 导出包，能转的梯形图块换成 XML（Sources/2_FB_FC/NN_名.xml、Sources/4_OB/名.xml）。返回 (文件, 提示)。"""
    files = S.export_files(project, io, name)
    base_notes = list(json.loads(files[S.MANIFEST].decode('utf-8')).get('notes') or [])
    proj = P.normalize(project if P.is_project(project) else P.from_program(project or {}))
    io = [r for r in io or [] if isinstance(r, dict) and r.get('name')]
    cx = S._Ctx(proj, io)
    ks = [S._Blk(cx, b) for b in P.blocks_of(proj) if str(b.get('kind') or '').upper() in S.UNIT_HDR]
    for k in ks:
        k.plan()
    # 不先走 SCL 那一遍：沿存储位按同样的顺序（梯级、元素从左到右）编号，和 SCL 包里的 _Data / VF_Edges 数据块对得上
    notes = []
    swapped = {}
    by_name = {}
    for p in files:
        if p.startswith('Sources/') and p.endswith('.scl'):
            by_name[p.rsplit('/', 1)[1][:-4].split('_', 1)[-1] if p.startswith('Sources/2_FB_FC/') else p.rsplit('/', 1)[1][:-4]] = p
    for k in ks:
        if k.ld is None:
            continue
        path = by_name.get(k.name)
        if not path:
            continue
        try:
            xml = block_xml(k)
        except (Unsupported, st.StError, KeyError, TypeError, ValueError) as e:
            notes.append(_tr('块 {name} 还是 SCL（{msg}）', name=k.name, msg=getattr(e, 'msg', None) or str(e)))
            continue
        del files[path]
        files[path[:-4] + '.xml'] = xml.encode('utf-8')
        swapped[path] = path[:-4] + '.xml'
    if swapped:                 # 清单写 XML 的路径和哈希：这个 zip 导回本软件时，没改过的 XML 块按清单原样还原
        man = json.loads(files[S.MANIFEST].decode('utf-8'))
        for e in man.get('files') or []:
            new = swapped.get(e.get('path'))
            if new:
                e['path'], e['sha'], e['format'] = new, S.text_sha(files[new].decode('utf-8')), 'simaticml'
        man['notes'] = list(man.get('notes') or []) + notes
        files[S.MANIFEST] = json.dumps(man, ensure_ascii=False, indent=1).encode('utf-8')
    base = files['README.txt'].decode('utf-8-sig')
    cyc = [k for k in ks if k.kind == 'OB' and k.number in P.CYCLIC_OBS]
    xml_cyc = [k for k in cyc if f'Sources/4_OB/{k.name}.scl' in swapped]
    if xml_cyc:                 # 块文件里的循环中断 OB 自带编号和周期：不能再叫老师先手动建（同名 OB 已经有了，导入会冲突）
        base = S._readme(name or (proj.get('legacy') or {}).get('name') or 'PLC', files, base_notes,
                         [(k.name, k.number, int(k.b.get('cycle_ms') or 100)) for k in cyc if k not in xml_cyc])
    files['README.txt'] = _readme(base, sorted(swapped.values()), notes, [k.name for k in xml_cyc]).encode('utf-8-sig')
    return files, notes


def _readme(base, xml_paths, notes, xml_cyclic=()):
    """SCL 包的 README 前面加一段：哪些块是梯形图块文件（.xml）、怎么导入。"""
    L = [_tr('梯形图版：梯形图块写成西门子编程软件的块文件（SimaticML，V21 格式，.xml），其余照旧是 SCL 源文件。'), '']
    if xml_paths:
        L += [_tr('梯形图块文件：')] + ['  ' + p for p in xml_paths] + ['']
        if xml_cyclic:
            L += [_tr('循环中断 OB 的块文件自带编号和循环时间，不用先手动建：{names}', names=_tr('、').join(xml_cyclic)), '']
        L += [_tr('导入梯形图块文件：'),
              '  1. ' + _tr('先照下面 SCL 包的步骤导入变量表、数据类型（1_UDT），按序号处理 2_FB_FC：.scl 从源生成，.xml 按第 2 步导入。'),
              '  2. ' + _tr('.xml 文件用“版本控制接口”导入：项目树 → 版本控制接口 → 新增工作区，双击打开，点“组态工作区”，'
                            '工作区路径选解压出来的 Sources 文件夹（它会在里面建一个 .vci 文件夹，不用管）；'
                            '在工作区里选中 .xml 文件，拖到编辑器中间“项目”栏里的“程序块”上（拖到左边的项目树上没有反应）。'
                            'Main 和新项目自带的 Main [OB1] 重名：选“覆盖项目中的对象”。'),
              '  3. ' + _tr('再从源生成 3_DB 的数据块和 4_OB 里的 .scl，导入 4_OB 里的 .xml，最后编译。'), '']
    else:
        L += [_tr('这个项目没有能写成块文件的梯形图块，内容和 SCL 包一样。'), '']
    if notes:
        L += [_tr('留在 SCL 的梯形图块：')] + ['  - ' + x for x in notes] + ['']
    # 西门子编程软件里梯形图块的“从块生成源”是灰的，切换编程语言也只有 LAD / FBD / STL
    L += [_tr('导回本软件：直接导入这个 zip；没改过的 .xml 原样还原。改过的 .xml 读不进来，西门子编程软件也不能把梯形图块生成 SCL 源文件：'
              '在那边改过的梯形图，要在本软件里照着改一遍。'), '',
          '-' * 60, '']
    base = base.replace(_tr('梯形图块导出成 SCL（西门子编程软件不能从文本导入梯形图）；临时变量 vfP<n> 存能流，vfEdge<n> 是沿存储位。'),
                        _tr('不能写成块文件的梯形图块导出成 SCL；临时变量 vfP<n> 存能流，vfEdge<n> 是沿存储位。'))
    return '\r\n'.join(L) + '\r\n' + base


def export_zip(project, io=None, name=None):
    """梯形图版导出包（zip bytes）。"""
    files, _notes = export_files(project, io, name)
    buf = _io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for p, data in files.items():
            z.writestr(p, data)
    return buf.getvalue()
