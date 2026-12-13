"""顺控（SFC）→ 梯形图（置位复位法，7.0 K.3）。说明见 docs/plc-projects.md。

顺控模型（前端 vue-flow 编辑器存的就是它）：
    {"format": "vf-sfc", "version": 1, "name": "Seq", "title": "", "prefix": "Step_",
     "steps": [{"id": "S0", "name": "等待", "initial": true, "time": "T#2s", "actions": [{"q": "N" | "S" | "R", "var": "Lamp"}],
                "comment": "", "pos": {"x": 0, "y": 0}}],
     "transitions": [{"id": "T1", "from": ["S0"], "to": ["S1", "S2"], "cond": "Start AND NOT Stop", "comment": "", "pos": {...}}]}
  - 步的编号是标识符；步位变量叫 前缀 + 编号（Step_S0）。初始步只有一个。
  - 转换：from 多于一步 = 并行汇合（前级步全部活动才转换），to 多于一步 = 并行分支（同时置位）。
  - 条件是 SCL 布尔表达式；S1.X = 步 S1 活动，S1.T = 步 S1 已经活动了多久（TIME，可以写 S1.T >= T#2s）。
  - 动作：N 步活动时输出为 1（所有 N 动作集中到最后，每个输出一个线圈，各步并联驱动）；S 置位；R 复位。同一个输出不能既用 N 又用 S/R。
  - time：步的计时器预设值（不写时 S1.T 用最长时间计时）。

生成（每个转换一个程序段，按步的先后倒序排列，后面的步先判断，一个扫描周期最多走一步）：
  1. 初始化：有 OB100 时在 OB100 里置位初始步；西门子写法开了系统存储器时用首次扫描位；都没有时用块自己的"已初始化"位。
  2. 步计时器（用到 S1.T 或写了 time 的步）。
  3. 每个转换一段：前级步常开触点串联（汇合 = 全部前级步）+ 条件 → 置位后续步（分支 = 全部后续步）、复位前级步。
     回到前面的转换（循环）另外置位"刚进入"位，那一步出去的转换要求它为 0，扫描结束前清掉：循环处也不会一个周期连走两步。
  4. 输出：N 动作每个输出一个线圈，各步并联；正反转一对输出自动串对方的常闭触点（互锁）。然后是 S、R 动作。
mode：fb（默认）生成 LAD 功能块 + 背景数据块，OB1 里调用它；用到的 I/O 做成块参数（块里不直接用全局 I/O）。
      ob1：直接生成到 OB1 的梯形图里（步位是 OB1 的变量，6.0 程序还是 6.0 形状）。
"""
import copy
import re

from ..i18n import _tr
from . import project as P
from . import st
from .scltext import expr as sexpr

FORMAT = 'vf-sfc'
IDENT = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
MAX_TIME = 'T#24D20H31M23S647MS'
QUALS = ('N', 'S', 'R')
INIT_FLAG = 'SFC_Init'


def blank(name='Seq'):
    return {'format': FORMAT, 'version': 1, 'name': name, 'title': '', 'prefix': 'Step_',
            'steps': [{'id': 'S0', 'name': _tr('初始步'), 'initial': True, 'actions': []}], 'transitions': []}


def normalize(model):
    m = copy.deepcopy(model or {})
    m['format'], m['version'] = FORMAT, 1
    m['name'] = str(m.get('name') or 'Seq').strip().strip('"')
    m['prefix'] = str(m.get('prefix') if m.get('prefix') is not None else 'Step_').strip()
    m['steps'] = [s for s in m.get('steps') or [] if isinstance(s, dict)]
    m['transitions'] = [t for t in m.get('transitions') or [] if isinstance(t, dict)]
    for s in m['steps']:
        s['id'] = str(s.get('id') or '').strip()
        s['initial'] = bool(s.get('initial'))
        s['actions'] = [a for a in s.get('actions') or [] if isinstance(a, dict)]
        for a in s['actions']:
            a['q'] = str(a.get('q') or 'N').strip().upper()
            a['var'] = str(a.get('var') or '').strip()
    for t in m['transitions']:
        t['id'] = str(t.get('id') or '').strip()
        for k in ('from', 'to'):
            v = t.get(k)
            t[k] = [str(x).strip() for x in (v if isinstance(v, list) else [v] if v not in (None, '') else [])]
        t['cond'] = str(t.get('cond') if t.get('cond') is not None else '').strip()
    return m


def _cond_ast(text):
    return st.parse_expr(text)


def check(model):
    """模型检查 → (规整后的模型, 错误 [{msg, step?|transition?}], 步的先后 {步: 序号})。"""
    m = normalize(model)
    errs = []
    if not IDENT.match(m['name']):
        errs.append({'msg': _tr('顺控块名“{name}”不合法（字母开头，只能有字母、数字、下划线）', name=m['name'])})
    if m['prefix'] and not IDENT.match(m['prefix']):
        errs.append({'msg': _tr('步位变量的前缀“{p}”不合法', p=m['prefix'])})
    steps = {}
    if not m['steps']:
        errs.append({'msg': _tr('顺控至少要有一步')})
    for s in m['steps']:
        sid = s['id']
        if not IDENT.match(sid):
            errs.append({'msg': _tr('步的编号“{id}”不合法（字母开头，只能有字母、数字、下划线）', id=sid), 'step': sid})
            continue
        if sid.upper() in steps:
            errs.append({'msg': _tr('步的编号 {id} 重复了', id=sid), 'step': sid})
            continue
        steps[sid.upper()] = s
        if s.get('time') not in (None, ''):
            try:
                st.parse_time(str(s['time']))
                if not re.match(r'(?i)^\s*(T|TIME)#', str(s['time'])):
                    raise ValueError
            except Exception:                            # noqa: BLE001
                errs.append({'msg': _tr('步 {id} 的时间“{t}”写法不对（例如 T#2s）', id=sid, t=s['time']), 'step': sid})
        for a in s['actions']:
            if a['q'] not in QUALS:
                errs.append({'msg': _tr('步 {id} 的动作 {var}：限定符只能是 N、S、R', id=sid, var=a['var']), 'step': sid})
            try:
                e = st.parse_expr(a['var'])
                if not isinstance(e, (st.Name, st.GName, st.LName, st.Addr, st.Member, st.Index)):
                    raise st.StError('', 0, 0)
            except st.StError:
                errs.append({'msg': _tr('步 {id} 的动作变量“{var}”写法不对', id=sid, var=a['var']), 'step': sid})
    inits = [s for s in m['steps'] if s['initial']]
    if m['steps'] and len(inits) != 1:
        errs.append({'msg': _tr('要有一个初始步') if not inits else _tr('只能有一个初始步（现在有 {n} 个）', n=len(inits))})
    # N 和 S/R 不能混用
    kinds = {}
    for s in m['steps']:
        for a in s['actions']:
            kinds.setdefault(_vkey(a['var']), set()).add('N' if a['q'] == 'N' else 'SR')
    for s in m['steps']:
        for a in s['actions']:
            if kinds.get(_vkey(a['var'])) == {'N', 'SR'}:
                errs.append({'msg': _tr('{var} 既用 N 动作又用 S / R 动作：同一个输出只能用一种方式驱动', var=a['var']), 'step': s['id']})
                kinds[_vkey(a['var'])] = set()
    tids = set()
    for t in m['transitions']:
        tid = t['id']
        if not tid:
            errs.append({'msg': _tr('转换要有编号'), 'transition': tid})
        elif tid.upper() in tids:
            errs.append({'msg': _tr('转换编号 {id} 重复了', id=tid), 'transition': tid})
        tids.add(tid.upper())
        for k, what in (('from', _tr('起始步')), ('to', _tr('目标步'))):
            if not t[k]:
                errs.append({'msg': _tr('转换 {id} 没有{what}', id=tid, what=what), 'transition': tid})
            for x in t[k]:
                if x.upper() not in steps:
                    errs.append({'msg': _tr('转换 {id}：{what} {s} 不存在', id=tid, what=what, s=x), 'transition': tid})
        both = {x.upper() for x in t['from']} & {x.upper() for x in t['to']}
        if both:
            errs.append({'msg': _tr('转换 {id}：起始步和目标步不能是同一步（{s}）', id=tid, s=', '.join(sorted(both))), 'transition': tid})
        if not t['cond']:
            errs.append({'msg': _tr('转换 {id} 没有写条件（一直成立请写 TRUE）', id=tid), 'transition': tid})
        else:
            try:
                e = _cond_ast(t['cond'])
                if isinstance(e, st.Num) and e.kind == 'BOOL' and not e.value:
                    errs.append({'msg': _tr('转换 {id} 的条件恒为 FALSE，永远不会转换', id=tid), 'transition': tid})
            except st.StError as ex:
                errs.append({'msg': _tr('转换 {id} 的条件写法不对：{msg}', id=tid, msg=ex.msg), 'transition': tid})
    rank = _ranks(m, steps)
    for s in m['steps']:
        if s['id'].upper() in steps and s['id'].upper() not in rank and inits:
            errs.append({'msg': _tr('步 {id} 从初始步走不到', id=s['id']), 'step': s['id']})
    return m, errs, rank


def _vkey(v):
    try:
        e = st.parse_expr(v)
    except st.StError:
        return str(v).upper()
    from .lint import key_of
    return key_of(e) or str(v).upper()


def _ranks(m, steps):
    """步的先后：初始步 0，转换的后续步 = 前级步最大序号 + 1（广度优先，汇合要等前级步都排好）。"""
    rank = {}
    for s in m['steps']:
        if s['initial'] and s['id'].upper() in steps:
            rank[s['id'].upper()] = 0
    changed = True
    while changed:
        changed = False
        best = {}
        for t in m['transitions']:
            fr = [x.upper() for x in t['from']]
            if not fr or not all(x in rank for x in fr):
                continue
            r = max(rank[x] for x in fr) + 1
            for x in t['to']:
                u = x.upper()
                if u in steps and u not in rank:
                    best[u] = min(best.get(u, r), r)
        for u, r in best.items():
            rank[u] = r
            changed = True
    return rank


# ---------------------------------------------------------------- 条件 → 触点
_INV = {'=': '<>', '<>': '=', '<': '>=', '>=': '<', '>': '<=', '<=': '>'}
_CMP = {'=', '<>', '<', '>', '<=', '>='}


class _Names:
    """生成梯形图时名字怎么写：参数、步位用块里的名字；S1.X / S1.T 换成步位 / 步计时器。"""
    def __init__(self, gen):
        self.g = gen

    def node(self, e):
        """S1.X → 步位名；S1.T → 计时器.ET；其它原样（返回新节点）。"""
        if isinstance(e, st.Member) and isinstance(e.base, (st.Name, st.GName)) and str(e.field).upper() in ('X', 'T'):
            sid = self.g.step_of.get(str(e.base.name).upper())
            if sid is not None and not (isinstance(e.base, st.GName)):
                if str(e.field).upper() == 'X':
                    return st.Name(self.g.bit(sid))
                self.g.timed.add(sid.upper())
                return st.Member(st.Name(self.g.timer(sid)), 'ET')
        for f in getattr(e, 'fields', ()):
            v = getattr(e, f, None)
            if isinstance(v, st.Node):
                setattr(e, f, self.node(v))
            elif isinstance(v, list):
                setattr(e, f, [self.node(x) if isinstance(x, st.Node) else (tuple(self.node(y) if isinstance(y, st.Node) else y for y in x)
                                                                            if isinstance(x, tuple) else x) for x in v])
        return e

    def text(self, e):
        def nm(x):
            if isinstance(x, st.LName):
                return '#' + x.name
            up = str(x.name).upper()
            if up in self.g.params:
                return self.g.params[up]['name']
            if isinstance(x, st.GName):
                return '"' + x.name + '"'
            return x.name
        return sexpr(e, nm)


def _contacts(e, names, neg=False):
    """布尔表达式 → 串联的元件列表（与 = 串联，或 = 并联，取反往里推到触点 / 比较）。"""
    if isinstance(e, st.Unary) and e.op == 'NOT':
        return _contacts(e.e, names, not neg)
    if isinstance(e, st.Num) and e.kind == 'BOOL':
        return [] if bool(e.value) != neg else [{'t': 'NC', 'var': 'TRUE'}]
    if isinstance(e, st.Bin):
        op = e.op
        if op in ('AND', 'OR'):
            series = (op == 'AND') != neg
            a, b = _contacts(e.a, names, neg), _contacts(e.b, names, neg)
            if series:
                return a + b
            branches = []
            for x, part in ((e.a, a), (e.b, b)):
                if isinstance(x, st.Bin) and x.op == ('OR' if not neg else 'AND') and len(part) == 1 and 'par' in part[0]:
                    branches += part[0]['par']
                else:
                    branches.append(part)
            return [{'par': branches}]
        if op == 'XOR':
            na, nb = st.Unary('NOT', e.a), st.Unary('NOT', e.b)
            x = st.Bin('OR', st.Bin('AND', e.a, nb), st.Bin('AND', na, e.b)) if not neg else st.Bin('OR', st.Bin('AND', e.a, e.b), st.Bin('AND', na, nb))
            return _contacts(x, names)
        if op in _CMP:
            return [{'t': 'CMP', 'op': _INV[op] if neg else op, 'a': names.text(e.a), 'b': names.text(e.b)}]
    return [{'t': 'NC' if neg else 'NO', 'var': names.text(e)}]


# ---------------------------------------------------------------- 生成
class _Gen:
    def __init__(self, m, rank, project, io, mode):
        self.m, self.rank, self.mode = m, rank, mode
        self.p = project
        self.io = [e for e in io or [] if isinstance(e, dict) and e.get('name')]
        self.step_of = {s['id'].upper(): s['id'] for s in m['steps']}
        self.timed = {s['id'].upper() for s in m['steps'] if s.get('time') not in (None, '')}
        self.params = {}               # 大写名 → {name, section, type}（fb 模式：用到的 I/O 做成块参数）
        self.errors, self.warnings = [], []
        self.db = m['name'] + '_DB'
        self.back = set()              # 回到前面的转换的目标步（大写）

    def bit(self, sid):
        return self.m['prefix'] + self.step_of.get(str(sid).upper(), sid)

    def timer(self, sid):
        return self.bit(sid) + '_T'

    def newbit(self, sid):
        return self.bit(sid) + '_New'

    # -- I/O
    def io_kind(self, name):
        """名字是不是 I/O：→ ('in' | 'out', 类型) 或 None。"""
        up = str(name).upper()
        for e in self.io:
            if str(e['name']).upper() == up:
                return e.get('dir'), (e.get('type') or 'BOOL').upper()
        for t in self.p.get('tags') or []:
            if isinstance(t, dict) and str(t.get('name') or '').upper() == up:
                na = st.norm_addr(str(t.get('addr') or '')) if t.get('addr') else None
                if na and na[1] in ('I', 'Q'):
                    return ('in' if na[1] == 'I' else 'out'), str(t.get('type') or 'BOOL').upper()
        return None

    def names_in(self, e):
        out = []

        def walk(x):
            if isinstance(x, (st.Name, st.GName)):
                out.append(x.name)
                return
            if isinstance(x, st.Member):
                walk(x.base)
                return
            for f in getattr(x, 'fields', ()):
                v = getattr(x, f, None)
                if isinstance(v, st.Node):
                    walk(v)
                elif isinstance(v, (list, tuple)):
                    for y in v:
                        if isinstance(y, st.Node):
                            walk(y)
                        elif isinstance(y, tuple):
                            for z in y:
                                if isinstance(z, st.Node):
                                    walk(z)
        walk(e)
        return out

    def plan_params(self, conds, targets, extra_reads):
        """fb 模式：条件里读的 I/O → VAR_INPUT；动作写的 I/O 输出 → VAR_OUTPUT。"""
        if self.mode != 'fb':
            return
        for nm in targets:
            k = self.io_kind(nm)
            if k and k[0] == 'out':
                self.params.setdefault(nm.upper(), {'name': nm, 'section': 'VAR_OUTPUT', 'type': k[1]})
        for e in conds:
            for nm in self.names_in(e):
                k = self.io_kind(nm)
                if k and nm.upper() not in self.params:
                    self.params[nm.upper()] = {'name': nm, 'section': 'VAR_INPUT', 'type': k[1]}
        for nm in extra_reads:
            k = self.io_kind(nm)
            if k and nm.upper() not in self.params:
                self.params[nm.upper()] = {'name': nm, 'section': 'VAR_INPUT', 'type': k[1]}

    # -- 主过程
    def build(self):
        m = self.m
        names = _Names(self)
        conds = {}
        for t in m['transitions']:
            conds[t['id']] = names.node(_cond_ast(t['cond']))
        # 动作目标
        n_of, s_of, r_of, order = {}, {}, {}, []
        for s in m['steps']:
            for a in s['actions']:
                e = st.parse_expr(a['var'])
                tgt = {'N': n_of, 'S': s_of, 'R': r_of}[a['q']]
                k = _vkey(a['var'])
                if k not in tgt:
                    tgt[k] = {'text': a['var'], 'node': e, 'steps': []}
                    order.append((a['q'], k))
                if s['id'] not in tgt[k]['steps']:
                    tgt[k]['steps'].append(s['id'])
        tgt_names = [x['node'].name for d in (n_of, s_of, r_of) for x in d.values() if isinstance(x['node'], (st.Name, st.GName))]
        # 正反转互锁：一对输出里有一个是 N / S 动作目标
        pairs = self._pairs(set(n_of) | set(s_of))
        self.plan_params(list(conds.values()), tgt_names, list(pairs.values()))
        # 名字冲突
        self._collisions()
        if self.errors:
            return None
        back = self._back_edges()
        rungs = []
        ob100 = self._ob100()
        # 1 初始化
        init = [s for s in m['steps'] if s['initial']][0]
        statics = []
        if ob100 is None:
            dev = self.p.get('device') or {}
            sm = dev.get('sysmem') or {}
            if self.p.get('dialect') == 'siemens' and sm.get('enable'):
                fs = '%M{}.0'.format(int(sm.get('byte') or 0))
                rungs.append(self._rung(_tr('初始化：首次扫描置位初始步 {s}', s=init['id']), [{'t': 'NO', 'var': fs}, {'t': 'SET', 'var': self.bit(init['id'])}]))
            else:
                statics.append({'name': INIT_FLAG, 'type': 'BOOL', 'comment': _tr('顺控已初始化')})
                rungs.append(self._rung(_tr('初始化：第一次扫描置位初始步 {s}', s=init['id']),
                                        [{'t': 'NC', 'var': INIT_FLAG}, {'par': [[{'t': 'SET', 'var': self.bit(init['id'])}], [{'t': 'SET', 'var': INIT_FLAG}]]}]))
        # 2 步计时器
        for s in m['steps']:
            if s['id'].upper() in self.timed:
                pt = str(s.get('time') or MAX_TIME)
                rungs.append(self._rung(_tr('步 {s} 计时', s=s['id']),
                                        [{'t': 'NO', 'var': self.bit(s['id'])}, {'t': 'FB', 'fb': 'TON', 'inst': self.timer(s['id']), 'in': {'PT': pt}}]))
        # 3 转换（倒序）
        trs = sorted(enumerate(m['transitions']), key=lambda x: (-max(self.rank.get(f.upper(), 0) for f in x[1]['from']), x[0]))
        tmap = {}
        for _i, t in trs:
            els = [{'t': 'NO', 'var': self.bit(f)} for f in t['from']]
            els += [{'t': 'NC', 'var': self.newbit(f)} for f in t['from'] if f.upper() in back]
            els += _contacts(conds[t['id']], names)
            outs = [[{'t': 'SET', 'var': self.bit(x)}] for x in t['to']]
            outs += [[{'t': 'SET', 'var': self.newbit(x)}] for x in t['to'] if x.upper() in back and t['id'] in self.back_trs]
            outs += [[{'t': 'RESET', 'var': self.bit(f)}] for f in t['from']]
            els.append({'par': outs} if len(outs) > 1 else outs[0][0])
            tmap[t['id']] = len(rungs)
            rungs.append(self._rung(_tr('转换 {t}：{a} → {b}', t=t['id'], a=', '.join(t['from']), b=', '.join(t['to'])), els, comment=t.get('comment') or ''))
        if back:
            rungs.append(self._rung(_tr('清除"刚进入"标志（循环处一个周期只走一步）'),
                                    [{'par': [[{'t': 'RESET', 'var': self.newbit(x)}] for x in sorted(back, key=lambda u: self.rank.get(u, 0))]}]
                                    if len(back) > 1 else [{'t': 'RESET', 'var': self.newbit(sorted(back)[0])}]))
        # 4 输出
        omap = {}
        for q, k in order:
            d = {'N': n_of, 'S': s_of, 'R': r_of}[q][k]
            steps_ = [[{'t': 'NO', 'var': self.bit(x)}] for x in d['steps']]
            head = [{'par': steps_}] if len(steps_) > 1 else steps_[0]
            il = []
            if q in ('N', 'S') and k in pairs:
                il = [{'t': 'NC', 'var': self._param_text(pairs[k])}]
            coil = {'t': {'N': 'COIL', 'S': 'SET', 'R': 'RESET'}[q], 'var': self._target_text(d['node'], d['text'])}
            omap.setdefault(k, []).append(len(rungs))
            title = {'N': _tr('输出 {v}', v=d['text']), 'S': _tr('置位 {v}', v=d['text']), 'R': _tr('复位 {v}', v=d['text'])}[q]
            rungs.append(self._rung(title, head + il + [coil]))
        self.rungs, self.tmap, self.statics, self.ob100_blk = rungs, tmap, statics, ob100
        return rungs

    def _param_text(self, k):
        up = str(k).upper()
        return self.params[up]['name'] if up in self.params else k

    def _target_text(self, node, text):
        if isinstance(node, (st.Name, st.GName)) and str(node.name).upper() in self.params:
            return self.params[str(node.name).upper()]['name']
        return text

    def _pairs(self, keys):
        """动作目标里的正反转输出 → {目标键: 对方名}。"""
        from .lint import output_pairs
        outs = {}
        for e in self.io:
            if e.get('dir') == 'out' and (e.get('type') or 'BOOL').upper() == 'BOOL':
                outs[str(e['name']).upper()] = (e['name'], e)
        for t in self.p.get('tags') or []:
            if isinstance(t, dict) and t.get('name'):
                na = st.norm_addr(str(t.get('addr') or '')) if t.get('addr') else None
                if na and na[1] == 'Q' and str(t.get('type') or 'BOOL').upper() == 'BOOL':
                    outs.setdefault(str(t['name']).upper(), (t['name'], None))
        out = {}
        for a, b in output_pairs(outs):
            if a in keys:
                out[a] = outs[b][0]
            if b in keys:
                out[b] = outs[a][0]
        return out

    def _back_edges(self):
        back = set()
        self.back_trs = set()
        for t in self.m['transitions']:
            r = max(self.rank.get(f.upper(), 0) for f in t['from'])
            for x in t['to']:
                if self.rank.get(x.upper(), 0) <= r:
                    back.add(x.upper())
                    self.back_trs.add(t['id'])
        return back

    def _ob100(self):
        for b in self.p.get('blocks') or []:
            if isinstance(b, dict) and str(b.get('kind') or '').upper() == 'OB' and P._num(b.get('number')) == 100:
                return b
        return None

    def _rung(self, title, els, comment=''):
        return {'title': title, 'comment': comment, 'elements': els}

    def local_names(self):
        out = {}
        for s in self.m['steps']:
            out[self.bit(s['id']).upper()] = _tr('步 {s} 的步位', s=s['id'])
            if s['id'].upper() in self.timed:
                out[self.timer(s['id']).upper()] = _tr('步 {s} 的计时器', s=s['id'])
            out[self.newbit(s['id']).upper()] = _tr('步 {s} 的"刚进入"位', s=s['id'])
        out[INIT_FLAG.upper()] = _tr('顺控已初始化')
        return out

    def _collisions(self):
        mine = self.local_names()
        glob = {}
        for e in self.io:
            glob[str(e['name']).upper()] = _tr('I/O 表')
        for t in self.p.get('tags') or []:
            if isinstance(t, dict) and t.get('name'):
                glob[str(t['name']).upper()] = _tr('变量表')
        ob1 = P.ob1(self.p)
        gen_vars = set(x.upper() for x in ((ob1 or {}).get('sfc') or {}).get('vars') or []) if self.mode == 'ob1' else set()
        for v in (ob1 or {}).get('vars') or []:
            if isinstance(v, dict) and v.get('name') and str(v['name']).upper() not in gen_vars:
                glob.setdefault(str(v['name']).upper(), _tr('OB1 的变量'))
        for b in self.p.get('blocks') or []:
            if isinstance(b, dict) and b.get('name') and not (self.mode == 'fb' and str(b['name']).upper() == self.m['name'].upper()
                                                              and str(b.get('kind') or '').upper() == 'FB' and isinstance(b.get('sfc'), dict)):
                glob.setdefault(str(b['name']).upper(), _tr('程序块'))
        for d in self.p.get('dbs') or []:
            if isinstance(d, dict) and d.get('name') and not (self.mode == 'fb' and str(d['name']).upper() == self.db.upper()
                                                              and str(d.get('of') or '').strip('"').upper() == self.m['name'].upper()):
                glob.setdefault(str(d['name']).upper(), _tr('数据块'))
        for up, what in mine.items():
            if up in glob:
                self.errors.append({'msg': _tr('名字 {name} 已经在用了（{where}），换一个步编号或前缀', name=up, where=glob[up])})
        if self.mode == 'fb':
            for n in (self.m['name'], self.db):
                if n.upper() in glob:
                    self.errors.append({'msg': _tr('名字 {name} 已经在用了（{where}），换一个顺控块名', name=n, where=glob[n.upper()])})
            for up, p in self.params.items():
                if up in mine:
                    self.errors.append({'msg': _tr('名字 {name} 已经在用了（{where}），换一个步编号或前缀', name=p['name'], where=_tr('I/O 表'))})


def _free(nums, start=1):
    n = start
    while n in nums:
        n += 1
    return n


def convert(model, project=None, io=None, mode='fb'):
    """顺控 → 项目（不改传进来的项目）。→ {ok, errors, warnings, project, block, instance, map}。
    ok = 模型没问题且生成的程序能编译；errors 是模型错误或编译错误（编译错误带 block / rung）。"""
    from .program import compile_program
    mode = 'ob1' if str(mode or '').lower() == 'ob1' else 'fb'
    m, errs, rank = check(model)
    proj = P.normalize(project if P.is_project(project) else P.from_program(project) if isinstance(project, dict) and project else P.blank_project('iec', 'LAD'))
    out = {'ok': False, 'errors': errs, 'warnings': [], 'project': proj, 'block': None, 'instance': None, 'map': None, 'mode': mode}
    if errs:
        return out
    g = _Gen(m, rank, proj, io, mode)
    rungs = g.build()
    if rungs is None:
        out['errors'] = g.errors
        return out
    ob1 = P.ob1(proj)
    if ob1 is None:
        ob1 = {'name': 'Main', 'kind': 'OB', 'number': 1, 'lang': 'LAD', 'vars': [], 'source': {'rungs': []}}
        proj['blocks'].insert(0, ob1)
    statics = [{'name': g.bit(s['id']), 'type': 'BOOL', 'comment': _tr('步 {s}：{n}', s=s['id'], n=s['name']) if s.get('name') else _tr('步 {s}', s=s['id'])}
               for s in m['steps']]
    statics += [{'name': g.newbit(s['id']), 'type': 'BOOL', 'comment': _tr('步 {s} 刚进入（循环处防连跳）', s=s['id'])}
                for s in m['steps'] if s['id'].upper() in g._back_edges()]
    statics += [{'name': g.timer(s['id']), 'type': 'TON', 'comment': _tr('步 {s} 的计时器', s=s['id'])} for s in m['steps'] if s['id'].upper() in g.timed]
    statics += g.statics
    saved = copy.deepcopy(m)
    if mode == 'fb':
        fb = next((b for b in proj['blocks'] if str(b.get('name') or '').upper() == m['name'].upper()), None)
        num = P._num(fb.get('number')) if fb else _free({P._num(b.get('number')) for b in proj['blocks'] if str(b.get('kind')).upper() == 'FB'})
        params = [{'name': p['name'], 'type': p['type'], 'section': p['section']} for p in g.params.values()]
        params.sort(key=lambda v: (0 if v['section'] == 'VAR_INPUT' else 1))
        blk = {'name': m['name'], 'kind': 'FB', 'number': num, 'lang': 'LAD', 'title': m.get('title') or _tr('顺控 {name}', name=m['name']), 'comment': '',
               'vars': params + [dict(v, section='VAR') for v in statics], 'source': {'rungs': rungs}, 'sfc': saved}
        if fb is not None:
            proj['blocks'][proj['blocks'].index(fb)] = blk
        else:
            proj['blocks'].append(blk)
        db = next((d for d in proj['dbs'] if str(d.get('name') or '').upper() == g.db.upper()), None)
        dnum = P._num(db.get('number')) if db else _free({P._num(d.get('number')) for d in proj['dbs']})
        newdb = {'name': g.db, 'number': dnum, 'kind': 'instance', 'of': m['name']}
        if db is not None:
            proj['dbs'][proj['dbs'].index(db)] = newdb
        else:
            proj['dbs'].append(newdb)
        ins = {p['name']: '"' + p['name'] + '"' for p in g.params.values() if p['section'] == 'VAR_INPUT'}
        outs = {p['name']: '"' + p['name'] + '"' for p in g.params.values() if p['section'] == 'VAR_OUTPUT'}
        _call_in_ob1(ob1, m['name'], g.db, ins, outs)
        if g.ob100_blk is not None:
            init = [s for s in m['steps'] if s['initial']][0]
            _init_in_ob100(g.ob100_blk, m['name'], f'"{g.db}".{g.bit(init["id"])}')
        out['block'], out['instance'] = m['name'], g.db
        path = lambda v: f'"{g.db}".{v}'                         # noqa: E731
    else:
        lang = P.LANGS.get(str(ob1.get('lang') or 'LAD').upper(), 'LAD')
        src = ob1.get('source')
        if lang != 'LAD':
            if isinstance(src, str) and src.strip():
                out['errors'] = [{'msg': _tr('主程序（OB1）是 SCL，顺控只能生成到功能块里（mode = fb）')}]
                return out
            ob1['lang'], ob1['source'] = 'LAD', {'rungs': []}
        if not isinstance(ob1.get('source'), dict):
            ob1['source'] = {'rungs': []}
        old = (ob1.get('sfc') or {}) if isinstance(ob1.get('sfc'), dict) else {}
        oldv = {x.upper() for x in old.get('vars') or []}
        keep = [r for r in ob1['source'].get('rungs') or [] if not (isinstance(r, dict) and r.get('sfc') == m['name'])]
        keep = [r for r in keep if not (isinstance(r, dict) and not r.get('elements') and not r.get('title') and not r.get('comment'))]
        for r in rungs:
            r['sfc'] = m['name']
        ob1['source'] = dict(ob1['source'], rungs=keep + rungs)
        ob1['vars'] = [v for v in ob1.get('vars') or [] if not (isinstance(v, dict) and str(v.get('name') or '').upper() in oldv)] + statics
        saved['vars'] = [v['name'] for v in statics]
        ob1['sfc'] = saved
        if g.ob100_blk is not None:
            init = [s for s in m['steps'] if s['initial']][0]
            _init_in_ob100(g.ob100_blk, m['name'], g.bit(init['id']))
        out['block'] = ob1.get('name') or 'Main'
        path = lambda v: v                                          # noqa: E731
    out['map'] = {'steps': {s['id']: {'var': g.bit(s['id']), 'path': path(g.bit(s['id'])),
                                      **({'timer': path(g.timer(s['id']))} if s['id'].upper() in g.timed else {})} for s in m['steps']},
                  'transitions': {tid: {'rung': r + (_offset(ob1, m['name']) if mode == 'ob1' else 0)} for tid, r in g.tmap.items()},
                  'params': list(g.params.values())}
    target = proj
    if P.is_legacy(proj):
        target = P.to_program(proj)
    c = compile_program(target, io or [])
    out['compile'] = {'ok': c.ok, 'errors': c.errors, 'warnings': c.warnings}
    out['project'] = c.project if (c.ok and getattr(c, 'project', None) is not None) else proj
    if c.ok and P.is_legacy(proj) and c.program is not None:
        out['project'] = P.replace_ob1(proj, c.program)
    out['errors'] = list(c.errors)
    out['ok'] = c.ok
    return out


def _offset(ob1, name):
    rs = (ob1.get('source') or {}).get('rungs') or []
    for i, r in enumerate(rs):
        if isinstance(r, dict) and r.get('sfc') == name:
            return i
    return 0


def _call_in_ob1(ob1, name, db, ins, outs):
    """OB1 里调用顺控 FB（已经有就更新参数）。"""
    lang = P.LANGS.get(str(ob1.get('lang') or 'LAD').upper(), 'LAD')
    if lang == 'LAD':
        src = ob1.get('source') if isinstance(ob1.get('source'), dict) else {'rungs': []}
        rungs = [r for r in src.get('rungs') or [] if isinstance(r, dict)]
        from .ld import iter_elements
        for r in rungs:
            for el in iter_elements(r.get('elements', [])):
                if str(el.get('t') or '').upper() == 'CALL' and str(el.get('inst') or '').strip('"').upper() == db.upper():
                    el['block'], el['in'], el['out'] = name, ins, outs
                    ob1['source'] = dict(src, rungs=rungs)
                    return
        rungs = [r for r in rungs if r.get('elements') or r.get('title') or r.get('comment')]
        rungs.append({'title': _tr('调用顺控 {name}', name=name), 'comment': '', 'elements': [{'t': 'CALL', 'block': name, 'inst': db, 'in': ins, 'out': outs}],
                      'sfc': name})
        ob1['source'] = dict(src, rungs=rungs)
        return
    parts = [f'{k} := {v}' for k, v in ins.items()] + [f'{k} => {v}' for k, v in outs.items()]
    code = f'REGION SFC {name}\n    "{db}"({", ".join(parts)});\nEND_REGION'
    ob1['source'] = _put_region(ob1.get('source') if isinstance(ob1.get('source'), str) else '', f'SFC {name}', code)


def _init_in_ob100(ob, name, bit):
    lang = P.LANGS.get(str(ob.get('lang') or 'LAD').upper(), 'LAD')
    if lang == 'LAD':
        src = ob.get('source') if isinstance(ob.get('source'), dict) else {'rungs': []}
        rungs = [r for r in src.get('rungs') or [] if isinstance(r, dict) and r.get('sfc') != name and (r.get('elements') or r.get('title') or r.get('comment'))]
        rungs.append({'title': _tr('顺控 {name}：置位初始步', name=name), 'comment': '', 'elements': [{'t': 'SET', 'var': bit}], 'sfc': name})
        ob['source'] = dict(src, rungs=rungs)
        return
    code = f'REGION SFC {name} init\n    {bit} := TRUE;\nEND_REGION'
    ob['source'] = _put_region(ob.get('source') if isinstance(ob.get('source'), str) else '', f'SFC {name} init', code)


def _put_region(src, title, code):
    """SCL 源程序里换掉（没有就加上）标题为 title 的 REGION。"""
    rx = re.compile(r'(?ms)^[ \t]*REGION[ \t]+' + re.escape(title) + r'[ \t]*\r?\n.*?^[ \t]*END_REGION[ \t]*;?[ \t]*$')
    if rx.search(src):
        return rx.sub(lambda _m: code, src, count=1)
    ends = list(re.finditer(r'(?im)^[ \t]*END_(ORGANIZATION_BLOCK|PROGRAM)\b', src))
    if ends:
        i = ends[-1].start()
        return src[:i] + code + '\n' + src[i:]
    return (src.rstrip('\n') + '\n' if src.strip() else '') + code + '\n'
