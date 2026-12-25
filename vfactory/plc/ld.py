"""梯形图（LD / LAD）：JSON 串并联树 → 与 ST 相同的中间表示。

格式：{"rungs": [{"title": "启停", "comment": "启停自锁", "label": "L1"?, "elements": [ …串联… ]}]}
元素（"t" 字段）：
  NO / NC            常开 / 常闭触点            {"t":"NO","var":"Start"}
  P / N              上升沿 / 下降沿触点         {"t":"P","var":"Btn","mem":"%M10.0"}（mem：沿存储位，西门子写法必填）
  COIL / NCOIL       线圈 / 取反线圈             {"t":"COIL","var":"Motor"}
  SET / RESET        置位 / 复位线圈             {"t":"SET","var":"Lamp"}
  FB                 标准功能块盒子（TON/TOF/TP/TONR/CTU/CTD/CTUD/R_TRIG/F_TRIG/SR/RS/PID_Compact）
                     {"t":"FB","fb":"TON","inst":"T1","in":{"PT":"T#2s"},"out":{"ET":"Elapsed"}}
                     左侧能流接第一个布尔输入（IN / CU / CD / CLK / S1 / S），右侧送出 Q（或 Q1 / QU）
  CALL               调用用户块 {"t":"CALL","block":"Motor","inst":"Motor1_DB","in":{"Start":"x"},"out":{"Run":"y"},"inout":{}}
                     EN = 左侧能流，ENO = 右侧能流；FC 不写 inst，返回值 "out":{"RET_VAL":"y"}（7.0）
  SR / RS            触发器 {"t":"SR","var":"%M0.0","in":{"R1":"Stop"}}：能流接第一个输入，var 存状态，右侧送出 Q（7.0）
                     西门子写法：SR 复位优先（S、R1），RS 置位优先（R、S1）；IEC 写法：SR 置位优先（S1、R），RS 复位优先（S、R1）
  CMP                比较盒子 {"t":"CMP","op":">=","a":"C1.CV","b":"10"}（op：> >= = <> < <= 或 GT GE EQ NE LT LE）
  MATH               算术盒子 {"t":"MATH","op":"ADD","a":"x","b":"1","out":"x"}（ADD SUB MUL DIV MOD），有能流才执行，ENO=EN
  MOVE               传送 {"t":"MOVE","in":"10","out":"x"}
  CONV               转换 {"t":"CONV","in":"x","out":"r","from":"Int","to":"Real"}（7.0）
  NORM_X / SCALE_X   {"t":"NORM_X","min":"0","value":"raw","max":"27648","out":"r"}（7.0）
  FUNC               任意函数 {"t":"FUNC","fn":"LIMIT","in":{"MN":"0","IN":"x","MX":"10"},"out":"y"}（7.0）
  JMP / JMPN / RET   程序控制（放在梯级最右边）：有能流跳到标号 / 没能流跳到标号 / 有能流返回（7.0）
分支：{"par": [分支1, 分支2, …]}（每个分支是元素列表），串联：{"ser": [ … ]} 或直接写列表。
每个元素可带 "id"（界面高亮用，块内唯一）；没有就按位置编号 r<梯级>e<序号>，并写回元素。
操作数都是 ST 表达式（变量名、#局部变量、"全局变量"、地址 %IX0.0、T1.ET、常量、x + 1 …）。

普通梯级编成一条 STMT 指令（行号 = 梯级序号 + 1）；有 CALL 盒子或跳转的梯级拆成多条指令，能流存在临时寄存器里（第一条带行号）。
"""
import re

from ..i18n import _tr
from . import st
from .compiler import (CALL, J, JF, RET, STMT, CompileError, check_assign, compile_blk_func, compile_expr, compile_fb_call, compile_target,
                       compile_user_call, conv_fn, parse_type, tname, BLK_FUNCS, _base_expr, _root_name)

_IDENT = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
CONTACTS = {'NO', 'NC', 'P', 'N'}
COILS = {'COIL', 'NCOIL', 'SET', 'RESET'}
JUMPS = {'JMP', 'JMPN', 'RET'}
CMP_OPS = {'GT': '>', 'GE': '>=', 'EQ': '=', 'NE': '<>', 'LT': '<', 'LE': '<=', '>': '>', '>=': '>=', '=': '=', '==': '=', '<>': '<>',
           '!=': '<>', '<': '<', '<=': '<='}
MATH_OPS = {'ADD': '+', 'SUB': '-', 'MUL': '*', 'DIV': '/', 'MOD': 'MOD', '+': '+', '-': '-', '*': '*', '/': '/'}
TYPES_CN = {'NO': '常开触点', 'NC': '常闭触点', 'P': '上升沿触点', 'N': '下降沿触点', 'COIL': '线圈', 'NCOIL': '取反线圈', 'SET': '置位线圈',
            'RESET': '复位线圈', 'FB': '功能块', 'CMP': '比较', 'MATH': '运算', 'MOVE': '传送'}


ALIASES = {'CONTACT': 'NO', 'CONTACT_NO': 'NO', 'CONTACT_NC': 'NC', 'RISING': 'P', 'FALLING': 'N', 'OUT': 'COIL', 'S': 'SET', 'R': 'RESET',
           'CONVERT': 'CONV'}


def norm_t(t):
    """元素类型规整。手写 YAML 里不加引号的 NO 会被读成布尔 False，这里按常开触点处理（下降沿请写 'N' 或 FALLING）。"""
    if t is False:
        return 'NO'
    t = str(t or '').strip().upper()
    return ALIASES.get(t, t)


def iter_elements(tree):
    """遍历所有元素（dict，含 t 字段）。"""
    if isinstance(tree, list):
        for x in tree:
            yield from iter_elements(x)
    elif isinstance(tree, dict):
        if 'par' in tree:
            if isinstance(tree['par'], list):
                for b in tree['par']:
                    yield from iter_elements(b)
        elif 'ser' in tree:
            yield from iter_elements(tree['ser'])
        else:
            yield tree


def fb_instances(source):
    """梯形图里用到的功能块实例：{实例名: 类型}（编译前自动声明用）。用户 FB 的 CALL 盒子：{实例名: ('CALL', 块名)}。"""
    out = {}
    rungs = source.get('rungs') if isinstance(source, dict) else None
    for r in rungs if isinstance(rungs, list) else []:
        if not isinstance(r, dict):
            continue
        for el in iter_elements(r.get('elements', [])):
            t = norm_t(el.get('t'))
            if t == 'FB' and el.get('inst') and el.get('fb'):
                fb = str(el['fb']).upper()
                out.setdefault(str(el['inst']), st.TYPE_ALIAS.get(fb, fb))
            elif t == 'CALL' and el.get('inst') and el.get('block'):
                out.setdefault(str(el['inst']), ('CALL', str(el['block']).strip().strip('"')))
    return out


def _has(tree, kinds):
    return any(norm_t(el.get('t')) in kinds for el in iter_elements(tree))


class _LdCompiler:
    def __init__(self, ctx, ri, em=None):
        self.ctx, self.ri, self.em = ctx, ri, em
        self.n = 0
        self.outputs = 0
        self.nreg = 0

    def err(self, msg, el):
        raise CompileError(msg, 0, 0, rung=self.ri, elem=el.get('id'))

    def expr(self, text, el, what):
        if text is None or str(text).strip() == '':
            self.err(_tr('{get}缺少{what}', get=TYPES_CN.get(el.get("t"), _tr("元素")), what=what), el)
        try:
            return st.parse_expr(text)
        except st.StError as e:
            self.err(_tr('{what}“{text}”写法不对：{msg}', what=what, text=text, msg=e.msg), el)

    # ------------------------------------------------------------ 整个梯级一个闭包（6.0）
    def node(self, x):
        if isinstance(x, list):
            fs = tuple(self.node(y) for y in x)

            def ser(m, pin, fs=fs):
                for f in fs:
                    pin = f(m, pin)
                return pin
            return ser
        if not isinstance(x, dict):
            raise CompileError(_tr('梯形图结构不对：元素应该是对象或列表'), 0, 0, rung=self.ri)
        if 'par' in x:
            if not isinstance(x['par'], list):
                raise CompileError(_tr('梯形图结构不对：并联分支 par 应该是分支列表'), 0, 0, rung=self.ri)
            bs = tuple(self.node(b if isinstance(b, list) else [b]) for b in x['par'])
            if not bs:
                return lambda m, pin: pin

            def par(m, pin, bs=bs):
                out = False
                for f in bs:
                    if f(m, pin):
                        out = True
                return out
            return par
        if 'ser' in x:
            if not isinstance(x['ser'], list):
                raise CompileError(_tr('梯形图结构不对：串联 ser 应该是元件列表'), 0, 0, rung=self.ri)
            return self.node(list(x['ser']))
        return self.element(x)

    # ------------------------------------------------------------ 拆成多条指令（有 CALL 盒子）：能流放在 m.tmp 的寄存器里
    def reg(self):
        self.nreg += 1
        return ('$p', self.ri, self.nreg)

    def emit_stmt(self, fn):
        self.em.flush(0)
        self.em.emit(STMT, fn, None, None, 0)

    def lin(self, x, rin, rout):
        """发指令：m.tmp[rout] = 经过 x 之后的能流（输入 m.tmp[rin]）。"""
        if isinstance(x, dict) and 'par' in x:
            if not isinstance(x['par'], list):
                raise CompileError(_tr('梯形图结构不对：并联分支 par 应该是分支列表'), 0, 0, rung=self.ri)
            regs = []
            for b in x['par']:
                r = self.reg()
                self.lin(b if isinstance(b, list) else [b], rin, r)
                regs.append(r)
            regs = tuple(regs)

            def por(m, rs=regs, ro=rout):
                v = False
                for r in rs:
                    if m.tmp[r]:
                        v = True
                m.tmp[ro] = v
            self.emit_stmt(por)
            return
        if isinstance(x, dict) and 'ser' in x:
            if not isinstance(x['ser'], list):
                raise CompileError(_tr('梯形图结构不对：串联 ser 应该是元件列表'), 0, 0, rung=self.ri)
            return self.lin(list(x['ser']), rin, rout)
        if isinstance(x, dict):
            x = [x]
        if not isinstance(x, list):
            raise CompileError(_tr('梯形图结构不对：元素应该是对象或列表'), 0, 0, rung=self.ri)
        # 串联：不含 CALL 的连续元件合成一个闭包
        groups, cur = [], []
        for y in x:
            if isinstance(y, dict) and _has(y, {'CALL'}):
                if cur:
                    groups.append(cur)
                    cur = []
                groups.append(y)
            else:
                cur.append(y)
        if cur:
            groups.append(cur)
        if not groups:
            self.emit_stmt(lambda m, a=rin, b=rout: m.tmp.__setitem__(b, m.tmp[a]))
            return
        src = rin
        for i, g in enumerate(groups):
            dst = rout if i == len(groups) - 1 else self.reg()
            if isinstance(g, list):
                f = self.node(g)
                self.emit_stmt(lambda m, f=f, a=src, b=dst: m.tmp.__setitem__(b, bool(f(m, m.tmp[a]))))
            elif 'par' in g or 'ser' in g:
                self.lin(g, src, dst)
            else:
                self.call_el(g, src, dst)
            src = dst

    def call_el(self, el, rin, rout):
        """CALL 盒子：一条 CALL 指令（EN = m.tmp[rin]，ENO → m.tmp[rout]）+ 记录元件状态。"""
        t = norm_t(el.get('t'))
        el['t'] = t
        if not el.get('id'):
            el['id'] = f'r{self.ri}e{self.n}'
        self.n += 1
        eid = el['id']
        ctx = self.ctx
        ctx.loc = {'rung': self.ri, 'elem': eid}
        self.outputs += 1
        try:
            bname = str(el.get('block') or '').strip().strip('"')
            if not bname:
                self.err(_tr('调用盒子缺少块名（block）'), el)
            up = bname.upper()
            ins, outs = [], []
            for k, v in (el.get('in') or {}).items():
                if v is None or str(v).strip() == '':
                    continue
                ins.append((str(k).upper(), self.expr(v, el, _tr('参数 {k}', k=k))))
            for k, v in (el.get('inout') or {}).items():
                if v is None or str(v).strip() == '':
                    continue
                ins.append((str(k).upper(), self.expr(v, el, _tr('参数 {k}', k=k))))
            for k, v in (el.get('out') or {}).items():
                if v is None or str(v).strip() == '':
                    continue
                outs.append((str(k).upper(), self.expr(v, el, _tr('输出 {k}', k=k))))
            en = (lambda m, r=rin: m.tmp[r])
            if up in ctx.reg.fcs:
                target = st.GName(ctx.reg.fcs[up].name)
            elif up in ctx.reg.fbs:
                inst = str(el.get('inst') or '').strip()
                if not inst:
                    self.err(_tr('调用功能块 {name} 要写背景数据块或多重背景（inst），例如 {name}_DB', name=bname), el)
                target = self.expr(inst, el, _tr('背景'))
                if isinstance(target, st.Name) and ctx.find(target.name) is None:
                    target = st.GName(target.name)
                if not isinstance(target, (st.Name, st.LName, st.GName, st.Index, st.Member)):
                    self.err(_tr('背景“{inst}”写法不对', inst=inst), el)
            else:
                self.err(_tr('没有块 {name}（先在项目里建这个 FB / FC）', name=bname), el)
            spec = compile_user_call(target, ins, outs, ctx, None, en=en, eno_reg=rout)
            self.em.flush(0)
            self.em.emit(CALL, spec, None, None, 0)

            def rec(m, a=rin, b=rout, eid=eid):
                po = m.tmp[b]
                m.ld[eid] = (m.tmp[a], po, po)
            self.em.emit(STMT, rec, None, None, 0)
        except CompileError as e:
            if 'rung' not in e.extra:
                e.extra.update(rung=self.ri, elem=eid)
            raise

    # ------------------------------------------------------------ 元件
    def element(self, el):
        t = norm_t(el.get('t'))
        el['t'] = t
        if not el.get('id'):
            el['id'] = f'r{self.ri}e{self.n}'
        self.n += 1
        eid = el['id']
        ctx = self.ctx
        ctx.loc = {'rung': self.ri, 'elem': eid}
        try:
            return self._element(el, t, eid, ctx)
        except CompileError as e:
            if 'rung' not in e.extra:
                e.extra.update(rung=self.ri, elem=eid)
            raise

    def _bool_target(self, el, key='var', what=None):
        tgt = self.expr(el.get(key), el, what or _tr('变量'))
        sf, tt = compile_target(tgt, self.ctx)
        self.ctx.noref = True
        try:
            gf, _ = compile_expr(tgt, self.ctx)
        finally:
            self.ctx.noref = False
        if tt != 'BOOL':
            self.err(_tr('{get} 应该是布尔量，这里是 {tname}', get=el.get(key), tname=tname(tt)), el)
        return sf, gf

    def _element(self, el, t, eid, ctx):
        if t in CONTACTS:
            g, gt = compile_expr(self.expr(el.get('var'), el, _tr('变量')), ctx)
            if gt != 'BOOL':
                self.err(_tr('触点 {get} 应该是布尔量，这里是 {tname}（数值比较用“比较”盒子）', get=el.get("var"), tname=tname(gt)), el)
            if t in ('P', 'N') and (el.get('mem') or ctx.dialect == 'siemens'):
                if not el.get('mem') or not str(el.get('mem')).strip():
                    self.err(_tr('沿触点要指定沿存储位 mem（例如 %M10.0），西门子 PLC 用它记住上一次的状态'), el)
                ms, mg = self._bool_target(el, 'mem', _tr('沿存储位'))
                rising = t == 'P'

                def f(m, pin, g=g, ms=ms, mg=mg, eid=eid, rising=rising):
                    v = g(m)
                    old = mg(m)
                    c = (v and not old) if rising else (old and not v)
                    ms(m, v)
                    po = pin and c
                    m.ld[eid] = (pin, po, c)
                    return po
                return f
            if t == 'NO':
                def f(m, pin, g=g, eid=eid):
                    c = g(m)
                    po = pin and c
                    m.ld[eid] = (pin, po, c)
                    return po
            elif t == 'NC':
                def f(m, pin, g=g, eid=eid):
                    c = not g(m)
                    po = pin and c
                    m.ld[eid] = (pin, po, c)
                    return po
            elif t == 'P':
                def f(m, pin, g=g, eid=eid):
                    v = g(m)
                    c = v and not m.edge.get(eid, False)
                    m.edge[eid] = v
                    po = pin and c
                    m.ld[eid] = (pin, po, c)
                    return po
            else:
                def f(m, pin, g=g, eid=eid):
                    v = g(m)
                    c = m.edge.get(eid, False) and not v
                    m.edge[eid] = v
                    po = pin and c
                    m.ld[eid] = (pin, po, c)
                    return po
            return f
        if t in COILS:
            self.outputs += 1
            tgt = self.expr(el.get('var'), el, _tr('变量'))
            ctx.wkind = {'SET': 'S', 'RESET': 'RS'}.get(t, 'W')
            try:
                sf, tt = compile_target(tgt, ctx)
            finally:
                ctx.wkind = 'W'
            ctx.noref = True
            try:
                gf, _ = compile_expr(tgt, ctx)
            finally:
                ctx.noref = False
            if tt != 'BOOL':
                self.err(_tr('线圈 {get} 应该是布尔量，这里是 {tname}（数值赋值用“传送”或“运算”盒子）', get=el.get("var"), tname=tname(tt)), el)
            if t == 'COIL':
                def f(m, pin, sf=sf, eid=eid):
                    sf(m, pin)
                    m.ld[eid] = (pin, pin, pin)
                    return pin
            elif t == 'NCOIL':
                def f(m, pin, sf=sf, eid=eid):
                    sf(m, not pin)
                    m.ld[eid] = (pin, pin, not pin)
                    return pin
            elif t == 'SET':
                def f(m, pin, sf=sf, gf=gf, eid=eid):
                    if pin:
                        sf(m, True)
                    m.ld[eid] = (pin, pin, gf(m))
                    return pin
            else:
                def f(m, pin, sf=sf, gf=gf, eid=eid):
                    if pin:
                        sf(m, False)
                    m.ld[eid] = (pin, pin, gf(m))
                    return pin
            return f
        if t in ('SR', 'RS'):
            return self._flipflop(el, t, eid, ctx)
        if t == 'FB':
            return self._fb(el, eid, ctx)
        if t == 'CMP':
            op = CMP_OPS.get(str(el.get('op', '')).upper())
            if not op:
                self.err(_tr('比较盒子的运算符不对：{get}（可用：> >= = <> < <=）', get=el.get("op")), el)
            node = st.Bin(op, self.expr(el.get('a'), el, _tr('左边操作数')), self.expr(el.get('b'), el, _tr('右边操作数')))
            g, _ = compile_expr(node, ctx)

            def f(m, pin, g=g, eid=eid):
                c = g(m)
                po = pin and c
                m.ld[eid] = (pin, po, c)
                return po
            return f
        if t in ('MATH', 'MOVE', 'CONV', 'NORM_X', 'SCALE_X', 'FUNC'):
            self.outputs += 1
            out_node = None
            if t == 'FUNC' and str(el.get('fn') or '').upper() in BLK_FUNCS:
                return self._blk_func(el, eid, ctx)
            if t != 'FUNC' or el.get('out') not in (None, ''):
                out_node = self.expr(el.get('out'), el, _tr('输出变量'))
            sf, tt = compile_target(out_node, ctx) if out_node is not None else (None, None)
            if t == 'MATH':
                op = MATH_OPS.get(str(el.get('op', '')).upper())
                if not op:
                    self.err(_tr('运算盒子的运算符不对：{get}（可用：ADD SUB MUL DIV MOD）', get=el.get("op")), el)
                vnode = st.Bin(op, self.expr(el.get('a'), el, _tr('操作数 A')), self.expr(el.get('b'), el, _tr('操作数 B')))
            elif t == 'MOVE':
                vnode = self.expr(el.get('in'), el, _tr('输入值'))
            elif t in ('NORM_X', 'SCALE_X'):
                vnode = st.Call(t, [self.expr(el.get('min'), el, 'MIN'), self.expr(el.get('value'), el, 'VALUE'), self.expr(el.get('max'), el, 'MAX')],
                                [], [], False)
            elif t == 'FUNC':
                fn = str(el.get('fn') or '').strip().upper()
                if not fn:
                    self.err(_tr('函数盒子缺少函数名（fn）'), el)
                ins = el.get('in')
                if isinstance(ins, list):
                    vnode = st.Call(fn, [self.expr(v, el, _tr('参数')) for v in ins], [], [], False)
                else:
                    vnode = st.Call(fn, [], [(str(k).upper(), self.expr(v, el, _tr('参数 {k}', k=k))) for k, v in (ins or {}).items()], [], False)
            else:
                vnode = None
            if t == 'CONV':
                vf, vt = compile_expr(self.expr(el.get('in'), el, _tr('输入值')), ctx)
                try:
                    src_t = parse_type(el['from'], ctx) if el.get('from') else vt
                    dst_t = parse_type(el['to'], ctx) if el.get('to') else tt
                except CompileError as e:
                    self.err(e.msg, el)
                src_t = {'ANY_INT': 'DINT', 'ANY_REAL': 'REAL'}.get(src_t, src_t)
                if not isinstance(src_t, str) or not isinstance(dst_t, str):
                    self.err(_tr('转换盒子只能转换基本类型'), el)
                check_assign(src_t, vt, ctx, None, _tr('输入 '))
                check_assign(tt, dst_t, ctx, None, _tr('输出 '))
                cv = conv_fn(src_t, dst_t, ctx)
                vf = (lambda m, vf=vf, cv=cv: cv(vf(m)))
            else:
                ctx.hint = tt
                try:
                    vf, vt = compile_expr(vnode, ctx)
                finally:
                    ctx.hint = None
                if sf is not None:
                    check_assign(tt, vt, ctx, None)
            if sf is None:
                def f(m, pin, vf=vf, eid=eid):
                    if pin:
                        vf(m)
                    m.ld[eid] = (pin, pin, pin)
                    return pin
                return f

            def f(m, pin, vf=vf, sf=sf, eid=eid):
                if pin:
                    sf(m, vf(m))
                m.ld[eid] = (pin, pin, pin)
                return pin
            return f
        if t in JUMPS:
            self.err(_tr('{t} 要放在梯级最右边（线圈的位置）', t=t), el)
        if t == 'CALL':
            self.err(_tr('内部错误：CALL 盒子没有拆开'), el)
        self.err(_tr('不认识的梯形图元素类型：{get}', get=el.get("t")), el)

    def _flipflop(self, el, t, eid, ctx):
        """SR / RS 触发器（带存储位 var）。"""
        self.outputs += 1
        siemens = ctx.dialect == 'siemens'
        ins = {str(k).upper(): v for k, v in (el.get('in') or {}).items() if v is not None and str(v).strip() != ''}
        # 第二个输入（不接能流的那个）
        if t == 'SR':
            names = ('R1', 'R') if siemens else ('R', 'R1')
        else:
            names = ('S1', 'S') if siemens else ('R1', 'S1')
        other = next((ins[k] for k in names if k in ins), None)
        if other is None:
            self.err(_tr('{t} 触发器缺少输入 {pin}', t=t, pin=names[0]), el)
        g2, t2 = compile_expr(self.expr(other, el, names[0]), ctx)
        if t2 != 'BOOL':
            self.err(_tr('{pin} 应该是布尔量', pin=names[0]), el)
        ctx.wkind = 'S'
        try:
            sf, gf = self._bool_target(el, 'var', _tr('存储位'))
        finally:
            ctx.wkind = 'W'
        if t == 'SR' and siemens or t == 'RS' and not siemens:
            # 复位优先：西门子 SR（能流 = S，R1 复位）；IEC RS（能流 = S，R1 复位）
            def f(m, pin, g2=g2, sf=sf, gf=gf, eid=eid):
                if g2(m):
                    sf(m, False)
                elif pin:
                    sf(m, True)
                q = gf(m)
                m.ld[eid] = (pin, q, q)
                return q
        elif t == 'RS':
            # 西门子 RS 置位优先：能流 = R（复位），S1 置位
            def f(m, pin, g2=g2, sf=sf, gf=gf, eid=eid):
                if g2(m):
                    sf(m, True)
                elif pin:
                    sf(m, False)
                q = gf(m)
                m.ld[eid] = (pin, q, q)
                return q
        else:
            # IEC SR 置位优先：能流 = S1（置位），R 复位
            def f(m, pin, g2=g2, sf=sf, gf=gf, eid=eid):
                if pin:
                    sf(m, True)
                elif g2(m):
                    sf(m, False)
                q = gf(m)
                m.ld[eid] = (pin, q, q)
                return q
        return f

    def _fb(self, el, eid, ctx):
        self.outputs += 1
        typ = str(el.get('fb', '')).upper()
        typ = st.TYPE_ALIAS.get(typ, typ)
        defs = ctx.reg.defs
        if typ not in defs:
            if typ in ctx.reg.fbs or typ in ctx.reg.fcs:
                self.err(_tr('{get} 是用户块，用“调用”盒子（CALL）', get=el.get("fb")), el)
            self.err(_tr('不认识的功能块 {get}（可用：{join}）', get=el.get("fb"), join=_tr('、').join(defs)), el)
        inst = str(el.get('inst') or '').strip()
        if not inst:
            self.err(_tr('{typ} 功能块缺少实例名（例如 T1）', typ=typ), el)
        d = defs[typ]
        pin_name, pout_name = d['pin'], d['pout']
        en = pin_name == 'EN'               # EN / ENO 盒子（PID_Compact）：有能流才调用，ENO = EN
        ins = [] if en else [(pin_name, ((lambda m: m.p), 'BOOL'))]
        for k, v in (el.get('in') or {}).items():
            k = str(k).upper()
            if k == pin_name or v is None or str(v).strip() == '':
                continue
            ins.append((k, self.expr(v, el, _tr('参数 {k}', k=k))))
        outs = []
        for k, v in (el.get('out') or {}).items():
            if v is None or str(v).strip() == '':
                continue
            outs.append((str(k).upper(), self.expr(v, el, _tr('输出 {k}', k=k))))
        simple = bool(_IDENT.match(inst))
        if simple:
            s = ctx.lookup(inst)
            if s.type != typ:
                self.err(_tr('{inst} 的类型是 {tname}，不是 {typ}', inst=inst, tname=tname(s.type), typ=typ), el)
            call = compile_fb_call(inst, ins, outs, ctx, None)
            if s.where == 'G':
                key = s.key

                def f(m, pin, call=call, key=key, po_=pout_name, eid=eid, en=en):
                    if en:
                        if pin:
                            call(m)
                        m.ld[eid] = (pin, pin, pin)
                        return pin
                    m.p = pin
                    call(m)
                    po = bool(m.v[key].f[po_])
                    m.ld[eid] = (pin, po, po)
                    return po
                return f
            ig = _base_expr(st.Name(inst), ctx)[0]
        else:
            node = self.expr(inst, el, _tr('实例'))
            ig, it = _base_expr(node, ctx)
            if it != typ:
                self.err(_tr('{inst} 的类型是 {tname}，不是 {typ}', inst=inst, tname=tname(it), typ=typ), el)
            call = compile_fb_call(None, ins, outs, ctx, None, inst_node=node)

        def f2(m, pin, call=call, ig=ig, po_=pout_name, eid=eid, en=en):
            if en:
                if pin:
                    call(m)
                m.ld[eid] = (pin, pin, pin)
                return pin
            m.p = pin
            call(m)
            po = bool(ig(m).f[po_])
            m.ld[eid] = (pin, po, po)
            return po
        return f2

    def _blk_func(self, el, eid, ctx):
        fn = str(el.get('fn')).upper()
        ins = [(str(k).upper(), self.expr(v, el, _tr('参数 {k}', k=k))) for k, v in (el.get('in') or {}).items()
               if v is not None and str(v).strip() != '']
        out = el.get('out')
        outs = []
        if isinstance(out, dict):
            outs = [(str(k).upper(), self.expr(v, el, _tr('输出 {k}', k=k))) for k, v in out.items() if v not in (None, '')]
        elif out not in (None, ''):
            outs = [('OUT', self.expr(out, el, _tr('输出变量')))]
        fnc = compile_blk_func(fn, ins, outs, ctx, None)

        def f(m, pin, fnc=fnc, eid=eid):
            if pin:
                fnc(m)
            m.ld[eid] = (pin, pin, pin)
            return pin
        return f


def compile_ld(source, ctx, em):
    """把梯级编成指令（行号 = 梯级序号 + 1）。em：compiler.Emitter。返回梯级数。"""
    rungs = source.get('rungs') if isinstance(source, dict) else None
    if not isinstance(rungs, list):
        if source:
            ctx.errors.append({'rung': 0, 'msg': _tr('梯形图格式不对：应该是 {"rungs": [梯级, …]}')})
        return 0
    labels, gotos = {}, []
    for ri, r in enumerate(rungs):
        c = _LdCompiler(ctx, ri, em)
        start = em.here()
        try:
            if not isinstance(r, dict) or not isinstance(r.get('elements') or [], list):
                raise CompileError(_tr('梯级 {v} 格式不对：应该是 {{"comment": …, "elements": [元件, …]}}', v=ri + 1), 0, 0, rung=ri)
            lab = str(r.get('label') or '').strip().upper()
            if lab:
                if lab in labels:
                    raise CompileError(_tr('标号 {name} 重复（梯级 {a} 和 {b}）', name=lab, a=labels[lab][1] + 1, b=ri + 1), 0, 0, rung=ri)
                labels[lab] = (start, ri)
            els = list(r.get('elements') or [])
            if not els:
                em.emit(STMT, (lambda m, ri=ri: _set_rung(m, ri, False)), None, None, ri + 1)
                continue
            last = els[-1] if isinstance(els[-1], dict) and 'par' not in els[-1] and 'ser' not in els[-1] else None
            jump = norm_t(last.get('t')) if last is not None else ''
            if jump in JUMPS:
                els = els[:-1]
            else:
                jump = ''
            if jump in JUMPS or _has(els, {'CALL'}):
                if _has(els, JUMPS):
                    bad = next(el for el in iter_elements(els) if norm_t(el.get('t')) in JUMPS)
                    c.n = 0
                    raise CompileError(_tr('{t} 要放在梯级最右边（线圈的位置）', t=norm_t(bad.get('t'))), 0, 0, rung=ri, elem=bad.get('id'))
                r0, r1 = c.reg(), c.reg()
                em.flush(0)
                em.emit(STMT, (lambda m, r=r0: m.tmp.__setitem__(r, True)), None, None, 0)
                c.lin(els, r0, r1)
                if jump:
                    last['t'] = jump
                    if not last.get('id'):
                        last['id'] = f'r{ri}e{c.n}'
                    c.n += 1
                    eid = last['id']
                    em.emit(STMT, (lambda m, r=r1, eid=eid: m.ld.__setitem__(eid, (m.tmp[r], m.tmp[r], m.tmp[r]))), None, None, 0)
                em.emit(STMT, (lambda m, r=r1, ri=ri: _set_rung(m, ri, m.tmp[r])), None, None, 0)
                if jump == 'RET':
                    jf = em.emit(JF, (lambda m, r=r1: m.tmp[r]), None, None, 0)
                    em.emit(RET, None, None, None, 0)
                    em.code[jf][2] = em.here()
                elif jump:
                    lab = str(last.get('label') or '').strip().upper()
                    if not lab:
                        raise CompileError(_tr('{t} 缺少跳转标号（label）', t=jump), 0, 0, rung=ri, elem=last.get('id'))
                    cond = (lambda m, r=r1: not m.tmp[r]) if jump == 'JMP' else (lambda m, r=r1: m.tmp[r])
                    gotos.append((em.emit(JF, cond, None, None, 0), lab, ri, last.get('id')))
                    c.outputs += 1
                if not c.outputs:
                    ctx.warnings.append({'rung': ri, 'msg': _tr('梯级 {v} 没有线圈或功能块，不会产生任何输出', v=ri + 1)})
                if start < len(em.code):
                    em.code[start][4] = ri + 1
                continue
            f = c.node(els)
            if not c.outputs:
                ctx.warnings.append({'rung': ri, 'msg': _tr('梯级 {v} 没有线圈或功能块，不会产生任何输出', v=ri + 1)})
            n = em.flush(ri + 1)

            def rung(m, f=f, ri=ri):
                _set_rung(m, ri, f(m, True))
            em.emit(STMT, rung, None, None, 0 if n else ri + 1)
        except CompileError as e:
            del em.code[start:]
            ctx.precalls = []
            d = {'rung': ri, 'msg': e.msg}
            if e.extra.get('elem'):
                d['elem'] = e.extra['elem']
            ctx.errors.append(d)
        finally:
            ctx.loc = {}
    for pc, lab, ri, eid in gotos:
        if lab not in labels:
            d = {'rung': ri, 'msg': _tr('没有标号 {name}（在梯级属性里给目标梯级起这个标号）', name=lab)}
            if eid:
                d['elem'] = eid
            ctx.errors.append(d)
            continue
        em.code[pc][2] = labels[lab][0]
    return len(rungs)


def _set_rung(m, ri, v):
    r = m.rungs
    if len(r) <= ri:
        r.extend([False] * (ri + 1 - len(r)))
    r[ri] = v
