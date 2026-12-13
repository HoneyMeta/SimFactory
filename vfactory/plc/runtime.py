"""软 PLC 运行时：扫描引擎、运行/停止/单步、断点、强制、在线监视、在线下载（保留变量值）。

    plc = PlcRuntime(program, scan_ms=20, io=cell['io'])      # program：6.0 程序或 7.0 项目
    outputs = plc.scan(inputs, dt)      # inputs/outputs 都按 I/O 名：{'S1': True, …} → {'P1_EXT': False, …}

一次 scan = 读输入映像 → 执行 OB（启动 OB100、到期的循环中断 OB3x、主程序 OB1）→ 写输出映像，PLC 时钟前进 dt 秒
（定时器按这个时钟走，和仿真时间同步）。
状态：RUN 运行、STOP 停止（输出全部为 0）、HALT 暂停（断点/单步，输出保持）、ERROR 运行错误（输出为 0，需要停止或复位后再运行）。
7.0：多个块（调用帧栈、断点按 (块, 行)）、诊断缓冲区、系统存储器/时钟存储器字节、西门子写法的暖启动和强制规则。
"""
from ..i18n import _tr
import copy
import time
from collections import deque

from . import addr as _addr
from . import st as _st
from .compiler import (PlcError, CompileError, compile_expr, compile_target, run_frames, same_type, tname, wrapper, zero, is_array, is_struct,
                       is_ufb, MAX_DEPTH)
from .fb import FB_DEFS, FBInst, defs_of, member_key
from .program import Compiled, compile_program, program_hash
from .st import fmt_time, norm_addr

STATE_CN = {'RUN': '运行', 'STOP': '停止', 'HALT': '暂停', 'ERROR': '错误'}
DIAG_MAX = 50


def _json_val(v, t=None):
    if isinstance(v, FBInst):
        return {k: _json_val(x) for k, x in v.public().items()}
    if isinstance(v, list):
        return [_json_val(x) for x in v]
    if isinstance(v, dict):
        return {k: _json_val(x) for k, x in v.items()}
    return v


class PlcRuntime:
    def __init__(self, program=None, scan_ms=20, io=None, autorun=True):
        self.scan_ms = float(scan_ms or 20)
        self.io = list(io or [])
        self.state = 'STOP'
        self.error = None                 # {'msg', 'line', 'rung', 'block'?}
        self.prog: Compiled | None = None
        self.mem = None
        self.forces = {}                  # 存储键 → 强制值
        self.bps = set()                  # OB1 的断点：ST 行号 / LD 梯级号+1
        self.bpx = {}                     # 其它块的断点：块名 → {行号}
        self.halt_pc = None               # 暂停在扫描中间的位置（None = 在扫描边界）
        self._halt = None                 # 暂停现场：{plan, pi, block, pc, stack, now}
        self.halt_reason = ''
        self.last_inputs = {}
        self.outputs = {}
        self.scan_count = 0
        self.t_last = self.t_max = self.t_sum = 0.0
        self.t_win = deque(maxlen=200)
        self.downloads = 0
        self.last_compile = None
        self.over = 0                     # 扫描用时超过扫描周期的次数
        self.tracer = None                # I/O 时序记录（逻辑分析仪），没下载程序时也记（看输入）
        self.tclock_us = 0                # 时序记录用的时钟（每次 scan 前进 dt，暂停/停止时也走）
        self.diag = deque(maxlen=DIAG_MAX)  # 诊断缓冲区：{id, t_ms, at, kind, text, block?, line?}
        self.diag_seq = 0
        self.first_scan = True            # 下一个扫描是 STOP→RUN 后的第一个扫描
        self._startup = True              # 下一个扫描先执行启动 OB（OB100）
        self._due = {}                    # 循环中断 OB → 下次到期时间（微秒）
        if program is not None:
            r = self.load(program, cold=True)
            if r['ok'] and autorun:
                self.state = 'RUN'
        self._zero_outputs()

    # ---------------------------------------------------------- 复制与序列化
    # 编译结果里是 Python 闭包：deepcopy 时直接共享（无状态，快），pickle（推演/快照）时只存程序源，恢复时重新编译。
    # 变量值、定时器/计数器、沿记忆、强制、断点、运行状态、扫描统计、时序记录、诊断缓冲区都在内存对象里，原样保留。
    _SHARED = ('prog', '_io_keys_for', '_pacc')

    def __deepcopy__(self, memo):
        new = self.__class__.__new__(self.__class__)
        memo[id(self)] = new
        for k, v in self.__dict__.items():
            setattr(new, k, v if k in self._SHARED else copy.deepcopy(v, memo))
        return new

    def __getstate__(self):
        d = dict(self.__dict__)
        prog = d.pop('prog', None)
        d.pop('_io_keys', None)
        d.pop('_io_keys_for', None)
        d.pop('_trace_names', None)
        d.pop('_pacc', None)
        if prog is None:
            d['_prog_src'] = None
        else:
            d['_prog_src'] = copy.deepcopy(prog.program if prog.legacy else prog.project)
        return d

    def __setstate__(self, d):
        src = d.pop('_prog_src', None)
        d.setdefault('bpx', {})
        d.setdefault('_halt', None)
        d.setdefault('diag', deque(maxlen=DIAG_MAX))
        d.setdefault('diag_seq', 0)
        d.setdefault('first_scan', False)
        d.setdefault('_startup', False)
        d.setdefault('_due', {})
        self.__dict__.update(d)
        self.prog = None
        if src is not None:
            c = compile_program(src, self.io)
            if c.ok:
                self.prog = c
            else:                                  # 理论上不会发生（同一份程序编译过）；万一不行就停机，不让恢复失败
                self.state, self.halt_pc, self._halt = 'STOP', None, None
        h = self._halt
        if self.prog is None or (h is None and self.halt_pc is not None):
            self.halt_pc, self._halt = None, None
        elif h is not None:
            b = self.prog.block(h['block'])
            if b is None or h['pc'] >= len(b.code) or any(self.prog.block(f[0]) is None for f in h['stack']):
                self.halt_pc, self._halt = None, None

    @property
    def program(self):
        """当前下载在 PLC 里的程序（6.0 视图：OB1，LD 已补齐元素 id）；没有返回 None。"""
        return copy.deepcopy(self.prog.program) if self.prog else None

    @property
    def project(self):
        """当前下载在 PLC 里的项目（7.0）；6.0 程序给出只有 OB1 的项目。"""
        return copy.deepcopy(self.prog.project) if self.prog else None

    @property
    def dialect(self):
        return self.prog.dialect if self.prog else 'iec'

    # ---------------------------------------------------------- 诊断缓冲区
    def diag_add(self, kind, text, block=None, line=None):
        self.diag_seq += 1
        ev = {'id': self.diag_seq, 't_ms': (self.mem.now // 1000) if self.mem is not None else 0, 'at': time.strftime('%Y-%m-%d %H:%M:%S'),
              'kind': kind, 'text': text}
        if block:
            ev['block'] = block
        if line:
            ev['line'] = line
        self.diag.append(ev)
        return ev

    def diag_events(self, since=0):
        return [dict(e) for e in self.diag if e['id'] > int(since or 0)]

    # ---------------------------------------------------------- 下载
    def load(self, program, cold=False, io=None, compiled=None):
        """编译并下载（6.0 程序或 7.0 项目）。编译失败时运行中的程序不变。cold=False 时保留同名同类型变量的值（在线修改）。
        compiled：调用方已经编译好的结果（下载前先做硬件检查时用，免得编译两遍）。"""
        if io is not None:
            self.io = list(io)
        c = compiled if compiled is not None else compile_program(program, self.io)
        res = c.result()
        self.last_compile = res
        if not c.ok:
            return res
        old_prog, old_mem = self.prog, self.mem
        mem = c.new_memory()
        kept = []
        if old_prog and old_mem is not None and not cold:
            kept = _carry_memory(old_prog, old_mem, c, mem, only_retain=False)
            mem.now = old_mem.now
            mem.edge.update(old_mem.root[2] if hasattr(old_mem, 'root') else old_mem.edge)
        self.prog, self.mem = c, mem
        self.__dict__.pop('_pacc', None)
        self.halt_pc, self._halt = None, None
        if self.state == 'ERROR':
            self.state = 'STOP'
            self.error = None
        elif self.state == 'HALT':
            self.state = 'RUN'
        self.forces = {k: v for k, v in self.forces.items() if self._key_ok(k)}
        self.bpx = {b: s for b, s in self.bpx.items() if c.block(b) is not None and c.block(b) is not c.main}
        self.downloads += 1
        if cold or not old_prog:
            self._startup, self.first_scan, self._due = True, True, {}
        res['kept'] = kept
        res['cold'] = bool(cold or not old_prog)
        self.diag_add('info', _tr('下载程序（{how}）', how=_tr('冷启动') if res['cold'] else _tr('保留变量值')))
        return res

    def _key_ok(self, key):
        p = self.prog
        if p is None:
            return False
        if isinstance(key, str) and key.startswith('@'):
            return self._path(key[1:]) is not None
        return key in p.keymap or key in p.used_addrs or (key in {s.key for s in p.syms})

    def reset(self, cold=True):
        """复位：cold 冷复位（全部回到初值）；warm 暖复位（保持型 RETAIN 变量保留）。"""
        if not self.prog:
            return
        mem = self.prog.new_memory()
        if not cold and self.mem is not None:
            _carry_memory(self.prog, self.mem, self.prog, mem, only_retain=True)
        self.mem = mem
        self.halt_pc, self._halt = None, None
        self.error = None
        self._startup, self.first_scan, self._due = True, True, {}
        if self.state in ('ERROR', 'HALT'):
            self.state = 'STOP'
        self._zero_outputs()

    def mres(self):
        """存储器复位（MRES）：停机，全部存储区（包括保持型）回到初值。"""
        self.stop()
        self.reset(cold=True)
        self.diag_add('mode', _tr('存储器复位（MRES）'))
        return ''

    # ---------------------------------------------------------- 扫描
    def scan(self, inputs=None, dt=None):
        """一个扫描周期。dt 秒（默认 scan_ms）。返回输出（按 I/O 名）。"""
        if inputs:
            self.last_inputs = dict(inputs)
        dt = self.scan_ms / 1000 if dt is None else dt
        if self.state == 'RUN' and self.prog:
            self._cycle(dt)
        elif self.state in ('STOP', 'ERROR'):
            if self.mem is not None:
                self.mem.now += int(round(dt * 1e6))
                self._read_inputs()
        self.tclock_us += int(round(dt * 1e6))
        self._trace()
        return dict(self.outputs)

    def _trace(self):
        tn = self.__dict__.get('_trace_names')
        if tn is None or tn[0] is not self.io or tn[1] != len(self.io):   # I/O 表没换就不用每次扫描重算名字（4.3 性能）
            tn = self._trace_names = (self.io, len(self.io), [e.get('name') for e in self.io if e.get('name')])
        names = tn[2]
        if self.tracer is None or self.tracer.names != names:
            from .trace import Tracer
            self.tracer = Tracer(names)
        m, p = self.mem, self.prog
        if p is None or m is None:              # 还没有程序：输入照样记（看按钮、传感器）
            self.tracer.record(self.tclock_us // 1000, tuple(self.last_inputs.get(e.get('name')) if e.get('dir') != 'out' else self.outputs.get(e.get('name'))
                                                            for e in self.io if e.get('name')))
            return
        if getattr(self, '_io_keys_for', None) is not p:
            keys = []
            for e in self.io:
                if not e.get('name'):
                    continue
                r = self.resolve(e.get('name'))
                keys.append((e.get('name'), e.get('dir') == 'out', self._getter(r[0]) if r else None))
            self._io_keys = keys
            self._io_keys_for = p
        og = self.outputs.get
        self.tracer.record(self.tclock_us // 1000, tuple([og(n) if out else (g(m) if g else None) for n, out, g in self._io_keys]))

    def cycle(self, inputs, dt):
        """按扫描周期累计：dt 可以比扫描周期大（会执行多次）或小（攒够一个周期才执行）。返回输出。"""
        self._acc = min(getattr(self, '_acc', 0.0) + dt, 1.0)
        per = self.scan_ms / 1000
        if inputs:
            self.last_inputs = dict(inputs)
        while self._acc + 1e-9 >= per:
            self.scan(None, per)
            self._acc -= per
        return dict(self.outputs)

    def _read_inputs(self):
        m, f = self.mem, self.forces
        prog = self.prog
        inp = self.last_inputs
        for name, key, w, sset in prog.in_map:
            if sset is None:
                continue
            if key in f:
                sset(m, f[key])
            elif name in inp:
                try:
                    sset(m, w(inp[name]))
                except (TypeError, ValueError, OverflowError):
                    pass
        if not prog.in_map and inp:
            idx = {s.name.upper(): s for s in prog.syms}
            for name, val in inp.items():
                s = idx.get(str(name).upper())
                key = s.key if s else (norm_addr(name) or [None])[0]
                if not key:
                    continue
                a = prog.acc(key)
                if a is None or a[1] is None or not isinstance(a[2], str) or a[2] in prog.reg.defs:
                    continue
                if s is None and key not in prog.used_addrs:
                    continue
                try:
                    a[1](m, wrapper(a[2])(val))
                except (TypeError, ValueError, OverflowError):
                    pass
        for key, val in f.items():
            if isinstance(key, str) and key.startswith('%I'):
                prog.put(m, key, val)

    def _apply_forces(self):
        if self.dialect == 'siemens':          # 西门子：只强制外设输入/输出（输入在读输入时，输出在写输出时）
            return
        for key in list(self.forces):
            self._poke(key, self.forces[key])

    def _write_outputs(self):
        m, p = self.mem, self.prog
        out = {}
        for name, key, t, g in p.out_map:
            try:
                out[name] = g(m)
            except (KeyError, AttributeError, IndexError):
                out[name] = zero(t)
        for a, t in p.used_addrs.items():
            if a.startswith('%Q') and a not in out:
                out[a] = p.get(m, a)
        if self.dialect == 'siemens' and self.forces:
            for name, key, t, g in p.out_map:
                if key in self.forces:
                    out[name] = self.forces[key]
            for a in list(out):
                if a in self.forces:
                    out[a] = self.forces[a]
        self.outputs = out

    def _zero_outputs(self):
        if not self.prog:
            self.outputs = {}
            return
        self.outputs = {name: zero(t) for name, key, t, *_ in self.prog.out_map}
        for a, t in self.prog.used_addrs.items():
            if a.startswith('%Q'):
                self.outputs.setdefault(a, zero(t))

    def _sysmem(self):
        """系统存储器字节（首次扫描、诊断状态变化、常 1、常 0）和时钟存储器字节（10 Hz … 0.5 Hz）。"""
        dev = self.prog.device
        if not dev:
            return
        m = self.mem
        sm = dev.get('sysmem') or {}
        if sm.get('enable'):
            b = int(sm.get('byte') or 0)
            if 0 <= b < len(m.M):
                ds = self.diag_seq != getattr(self, '_diag_seen', self.diag_seq)
                self._diag_seen = self.diag_seq
                m.M[b] = (1 if self.first_scan else 0) | (2 if ds else 0) | 4
        cm = dev.get('clockmem') or {}
        if cm.get('enable'):
            b = int(cm.get('byte') or 0)
            if 0 <= b < len(m.M):
                ms = m.now // 1000
                v = 0
                for bit, per in enumerate((100, 200, 400, 500, 800, 1000, 1600, 2000)):
                    if ms % per >= per // 2:
                        v |= 1 << bit
                m.M[b] = v

    def _plan(self):
        """这次扫描要执行的 OB：[(块名, 到期时间微秒 或 None)]。"""
        p, m = self.prog, self.mem
        plan = []
        if self._startup:
            plan += [(b.name, None) for b in p.startup]
            self._startup = False
        for blk, per in p.cyclic:
            nd = self._due.get(blk.name)
            if nd is None:
                nd = m.now
            k = 0
            while nd <= m.now and k < 20:
                plan.append((blk.name, nd))
                nd += per
                k += 1
            if nd <= m.now:                        # 积压太多：丢掉，记一条诊断（真 PLC 会报时间错误）
                self.diag_add('error', _tr('循环中断 {name} 积压，跳过了部分周期（扫描周期比中断周期长太多）', name=blk.name), blk.name)
                nd = m.now + per
            self._due[blk.name] = nd
        plan.append((p.main.name, None))
        return plan

    def _bps_map(self):
        p = self.prog
        d = {b: s for b, s in self.bpx.items() if s}
        if self.bps:
            d[p.main.name] = self.bps
        return d

    def _enter_ob(self, ob):
        m = self.mem
        m.inst = None
        m.tmp = ob.new_tmp()
        if ob is self.prog.main:
            m.ld, m.rungs, m.edge = m.root
        elif ob.ld:
            m.ld, m.rungs, m.edge = ob.ldstate(m, None)

    def _run_plan(self, stmt_mode, ignore_bps, resume):
        """执行（或从暂停处继续执行）这次扫描的 OB。返回 None = 完成，否则 (块, pc) 暂停位置。"""
        p, m = self.prog, self.mem
        bps = {} if ignore_bps else self._bps_map()
        if resume:
            h = self._halt
            plan, pi = h['plan'], h['pi']
            blk = p.block(h['block'])
            pc = h['pc']
            stack = [(p.block(n), rp, inst, tmp, ld, rungs, edge) for n, rp, inst, tmp, ld, rungs, edge in h['stack']]
            saved_now = h['now']
        else:
            plan, pi = self._plan(), 0
        while pi < len(plan):
            name, due = plan[pi]
            ob = p.block(name)
            if not resume:
                saved_now = m.now
                if due is not None:
                    m.now = due
                self._enter_ob(ob)
                blk, pc, stack = ob, 0, []
            try:
                r, st_ = run_frames(blk, m, pc, bps, stmt_mode, skip_first=resume, stack=stack)
            finally:
                if m.events:
                    for msg, b, ln in m.events:
                        self.diag_add('error', msg, b or None, ln or None)
                    m.events.clear()
            resume = False
            if r == 'halt':
                hb, hpc, hstack = st_
                self._halt = {'plan': plan, 'pi': pi, 'block': hb.name, 'pc': hpc, 'now': saved_now,
                              'stack': [(b.name, rp, inst, tmp, ld, rungs, edge) for b, rp, inst, tmp, ld, rungs, edge in hstack]}
                return hb, hpc
            m.now = saved_now
            m.inst, m.ld, m.rungs, m.edge = None, *m.root
            pi += 1
        self._halt = None
        return None

    def _cycle(self, dt, stmt_mode=False, ignore_bps=False):
        """执行（或继续执行）一个扫描周期。返回 True = 扫描完成，False = 停在断点/单步。"""
        m = self.mem
        t0 = time.perf_counter()
        resume = self.halt_pc is not None and self._halt is not None
        if not resume:
            m.now += int(round(dt * 1e6))
            self._read_inputs()
            self._apply_forces()
            self._sysmem()
        try:
            hit = self._run_plan(stmt_mode, ignore_bps, resume)
        except PlcError as e:
            p = self.prog
            blk = p.block(e.block) if e.block else p.main
            blk = blk or p.main
            self.state = 'ERROR'
            self.error = {'msg': e.msg, 'line': e.line if blk.lang == 'ST' else 0,
                          'rung': (e.line - 1) if blk.lang == 'LD' and e.line else None}
            if blk is not p.main:
                self.error['block'] = blk.name
            self.halt_pc, self._halt = None, None
            m.inst, m.ld, m.rungs, m.edge = None, *m.root
            self._zero_outputs()
            self.diag_add('error', _tr('运行错误，PLC 停机：{msg}', msg=e.msg), blk.name, e.line or None)
            return True
        el = (time.perf_counter() - t0) * 1000
        self._t_part = getattr(self, '_t_part', 0.0) + el
        if hit is not None:
            blk, pc = hit
            self.halt_pc = pc
            self.halt_reason = 'step' if stmt_mode else 'breakpoint'
            self._halt_line = blk.code[pc][4]
            self._halt_block = blk.name
            self.state = 'HALT'
            return False
        self.halt_pc = None
        self.first_scan = False
        self._apply_forces()
        self._write_outputs()
        t = self._t_part
        self._t_part = 0.0
        self.scan_count += 1
        if t > self.scan_ms:
            self.over += 1
        self.t_last = t
        self.t_max = max(self.t_max, t)
        self.t_win.append(t)
        return True

    # ---------------------------------------------------------- 控制
    def run(self):
        if not self.prog or not self.prog.ok:
            return _tr('没有可运行的程序，请先编译下载')
        if self.state == 'ERROR':
            self.error = None
            self.halt_pc, self._halt = None, None
        if self.halt_pc is not None:
            self.state = 'RUN'
            done = self._cycle(0)
            if not done:
                return ''
        elif self.state in ('STOP', 'ERROR'):
            self._to_run()
        self.state = 'RUN' if self.state != 'ERROR' else 'ERROR'
        return ''

    def _to_run(self):
        """STOP → RUN：启动 OB 先执行；西门子写法暖启动（非保持数据回到起始值）。"""
        if self.prog.dialect == 'siemens' and self.mem is not None:
            mem = self.prog.new_memory()
            _carry_memory(self.prog, self.mem, self.prog, mem, only_retain=True)
            mem.now = self.mem.now
            self.mem = mem
        self._startup, self.first_scan, self._due = True, True, {}
        self.diag_add('mode', _tr('STOP → RUN（{how}）', how=_tr('暖启动') if self.prog.dialect == 'siemens' else _tr('保持数据')))

    def stop(self):
        if self.state in ('RUN', 'HALT') and self.prog is not None:
            self.diag_add('mode', _tr('RUN → STOP'))
        self.state = 'STOP'
        self.halt_pc, self._halt = None, None
        if self.mem is not None and self.prog is not None:
            self.mem.inst, self.mem.ld, self.mem.rungs, self.mem.edge = None, *self.mem.root
        self._zero_outputs()
        return ''

    def step(self, kind='scan'):
        """单步：scan 执行一个完整扫描周期后暂停；stmt 执行到下一条语句（LD：下一个梯级；会进入被调用的块）。"""
        if not self.prog or not self.prog.ok:
            return _tr('没有可运行的程序，请先编译下载')
        if self.state == 'ERROR':
            return _tr('程序处于错误状态，请先停止或复位')
        dt = self.scan_ms / 1000
        if self.state == 'STOP' and self.halt_pc is None and self.prog.dialect == 'siemens':
            self._to_run()
        if kind == 'stmt':
            done = self._cycle(dt, stmt_mode=True)
            if done and self.state != 'ERROR':
                self.state = 'HALT'
                self.halt_reason = 'scan_end'
                self._halt_line = 0
                self._halt_block = self.prog.main.name
        else:
            self._cycle(dt, ignore_bps=True)
            if self.state != 'ERROR':
                self.state = 'HALT'
                self.halt_reason = 'scan_end'
                self._halt_line = 0
                self._halt_block = self.prog.main.name
        return ''

    def set_breakpoint(self, line, on=True, block=None):
        """line：ST 行号，或 LD 梯级序号+1；block：块名（None = OB1）。设在不能停的行上时自动挪到下一条语句。返回实际行号。"""
        line = int(line)
        p = self.prog
        blk = p.block(block) if p else None
        if block and p and blk is None:
            return None
        if blk is None or blk is p.main:
            target, lines = self.bps, (p.lines if p else [])
        else:
            target, lines = self.bpx.setdefault(blk.name, set()), blk.lines
        if on:
            if p and lines and line not in lines:
                nxt = [x for x in lines if x >= line]
                if not nxt:
                    return None
                line = nxt[0]
            if p and blk is not None and blk is not p.main and not lines:
                return None
            target.add(line)
        else:
            target.discard(line)
        return line

    def breakpoints(self):
        """[{block, line}]（全部块）。"""
        p = self.prog
        main = p.main.name if p and p.main else 'Main'
        out = [{'block': main, 'line': x} for x in sorted(self.bps)]
        for b, s in sorted(self.bpx.items()):
            out += [{'block': b, 'line': x} for x in sorted(s)]
        return out

    def clear_breakpoints(self):
        self.bps.clear()
        self.bpx.clear()

    # ---------------------------------------------------------- 变量访问
    def _path(self, text):
        """任意路径（"Data".count、Motor1_DB.Run、Line_DB.Motors[1].T1.ET、%DB2.DBW0、w.3）→ (读, 写或 None, 类型)。"""
        cache = self.__dict__.setdefault('_pacc', {})
        if text in cache:
            return cache[text]
        p = self.prog
        r = None
        if p is not None and p.ctx is not None:
            try:
                node = _st.parse_expr(text)
            except _st.StError:
                node = None
            if node is not None and not isinstance(node, (_st.LName,)):
                ctx = p.ctx
                ctx.noref = True
                ctx.precalls = []
                try:
                    g, t = compile_expr(node, ctx)
                    if ctx.precalls:
                        raise CompileError('call')
                    try:
                        sset, _tt = compile_target(node, ctx)
                    except CompileError:
                        sset = None
                    w = wrapper(t) if isinstance(t, str) else None
                    r = (g, sset, t, w)
                except CompileError:
                    r = None
                finally:
                    ctx.noref = False
                    ctx.precalls = []
                    ctx.warnings.clear()
        cache[text] = r
        return r

    def resolve(self, name):
        """名称/地址/实例.字段/路径 → (存储键, 类型, 显示名)。不认识返回 None。"""
        p = self.prog
        if not p:
            return None
        name = str(name).strip()
        pa = _addr.parse(name)
        if pa is None and not any(s.name.upper() == name.upper() for s in p.syms):
            pa = _addr.parse(name, bare=True)
        if pa is not None:
            a = pa.norm
            for s in p.syms:
                if s.key == a:
                    return a, s.type, s.name
            if a in p.used_addrs or (self.mem is not None and p.acc(a) is not None):
                return a, p.used_addrs.get(a) or (p.acc(a) or (None, None, 'INT'))[2], a
            return None
        up = name.upper()
        if '.' in up and not any(ch in name for ch in '"[#%'):
            base, fld = up.split('.', 1)
            for s in p.syms:
                if s.name.upper() == base and isinstance(s.type, str) and s.type in p.reg.defs and s.where == 'G':
                    d = p.reg.defs[s.type]
                    k = member_key(d, fld)
                    t = d['in'].get(k) or d['out'].get(k) or (d.get('stat') or {}).get(k)
                    if t:
                        return f'{s.key}.{k}', t, f'{s.name}.{fld}'
                    return None
        else:
            for s in p.syms:
                if s.name.upper() == up.strip('"'):
                    return s.key, s.type, s.name
        r = self._path(name)
        if r is not None:
            return '@' + name, r[2], name
        return None

    def _getter(self, key):
        p = self.prog
        if isinstance(key, str) and key.startswith('@'):
            r = self._path(key[1:])
            return r[0] if r else None
        if isinstance(key, str) and '.' in key and not key.startswith('%'):
            k, fld = key.split('.', 1)
            return lambda m, k=k, f=fld: m.v[k].f[f]
        a = p.acc(key)
        return a[0] if a else None

    def _value(self, key):
        g = self._getter(key)
        if g is None:
            return None
        try:
            return g(self.mem)
        except (KeyError, IndexError, AttributeError, TypeError, PlcError):
            return None

    def force(self, name, value):
        """强制（value=None 取消）。输入强制在读输入时生效，其他变量在扫描开始和结束时覆盖程序的结果。
        西门子写法：只能强制外设输入/输出（I0.0:P、Q0.1:P 或 I/O 表里的名字）；位存储器、数据块用“修改”（写入）。"""
        r = self.resolve(name)
        if not r:
            return _tr('没有变量 {name}', name=name)
        key, t, _ = r
        if (isinstance(t, str) and self.prog and t in self.prog.reg.defs) or isinstance(t, tuple) or t in FB_DEFS:
            return _tr('功能块实例和数组不能整体强制')
        if isinstance(key, str) and '.' in key and not key.startswith('%') and not key.startswith('@') and value is not None:
            return _tr('功能块的输入输出每次调用都会被功能块重新计算，不能强制；请强制接到它上面的变量，或用“写入”改一次')
        if value is not None and self.dialect == 'siemens' and not (isinstance(key, str) and key[:2] in ('%I', '%Q')):
            return _tr('西门子 PLC 只能强制外设输入/输出（例如 I0.0:P、Q0.1:P）；位存储器和数据块请用“修改”（写入一次）')
        if value is None:
            self.forces.pop(key, None)
            return ''
        try:
            v = _coerce(t, value)
        except (TypeError, ValueError):
            return _tr('值 {value} 不是 {tname}', value=value, tname=tname(t))
        if isinstance(key, str) and key.startswith('@'):
            pr = self._path(key[1:])
            if pr is None or pr[1] is None:
                return _tr('{name} 不能强制（只读）', name=name)
        self.forces[key] = v
        if self.dialect != 'siemens' or key.startswith('%I'):
            self._poke(key, v)
        if self.state != 'RUN' and self.prog:
            # 停止/暂停时也让输出映像立刻反映强制（I/O 监视表里能看到）
            if self.state != 'STOP':
                self._write_outputs()
        return ''

    def unforce_all(self):
        self.forces.clear()

    def write(self, name, value):
        """写一次（不强制，程序可以再改它）。HMI 按钮、在线修改变量值用。"""
        r = self.resolve(name)
        if not r:
            return _tr('没有变量 {name}', name=name)
        key, t, _ = r
        if (isinstance(t, str) and self.prog and t in self.prog.reg.defs) or isinstance(t, tuple) or t in FB_DEFS:
            return _tr('功能块实例和数组不能整体写入')
        try:
            v = _coerce(t, value)
        except (TypeError, ValueError):
            return _tr('值 {value} 不是 {tname}', value=value, tname=tname(t))
        if isinstance(key, str) and key.startswith('@'):
            pr = self._path(key[1:])
            if pr is None or pr[1] is None:
                return _tr('{name} 不能写入（只读）', name=name)
        self._poke(key, v)
        return ''

    def _poke(self, key, v):
        m = self.mem
        if m is None:
            return
        if isinstance(key, str) and key.startswith('@'):
            r = self._path(key[1:])
            if r is not None and r[1] is not None:
                try:
                    r[1](m, v)
                except (KeyError, IndexError, AttributeError, TypeError, PlcError):
                    pass
            return
        if isinstance(key, str) and '.' in key and not key.startswith('%'):
            k, fld = key.split('.', 1)
            inst = m.v.get(k)
            if isinstance(inst, FBInst):
                inst.f[fld] = v
        else:
            self.prog.put(m, key, v)

    def value(self, name):
        r = self.resolve(name)
        if not r:
            return None
        return self._value(r[0])

    # ---------------------------------------------------------- 在线监视
    def stats(self):
        w = list(self.t_win)
        recent = sum(1 for x in w if x > self.scan_ms)
        return {'count': self.scan_count, 'last_ms': round(self.t_last, 4), 'avg_ms': round(sum(w) / len(w), 4) if w else 0,
                'max_ms': round(self.t_max, 4), 'cycle_ms': self.scan_ms, 'over': self.over, 'over_recent': recent,
                'over_pct': round(recent / len(w) * 100, 1) if w else 0}

    def reset_stats(self):
        self.t_max, self.over = 0.0, 0
        self.t_win.clear()

    def _halt_where(self):
        """暂停位置所在块（BlockC）和行号。"""
        p = self.prog
        ln = getattr(self, '_halt_line', 0)
        blk = p.block(getattr(self, '_halt_block', None)) if p else None
        return (blk or (p.main if p else None)), ln

    def halt_info(self):
        """暂停位置：{'line': ST 行号} 或 {'rung': LD 梯级序号（从 0 起）}（+ 'block'：不在 OB1 时），没暂停返回 None。"""
        if self.state != 'HALT':
            return None
        blk, ln = self._halt_where()
        if blk is not None and blk.lang == 'LD':
            d = {'rung': ln - 1 if ln else None, 'reason': self.halt_reason, 'mid_scan': self.halt_pc is not None}
        else:
            d = {'line': ln or None, 'reason': self.halt_reason, 'mid_scan': self.halt_pc is not None}
        if blk is not None and self.prog and blk is not self.prog.main:
            d['block'] = blk.name
        return d

    def label(self):
        """给三维标签、状态栏用的一句话：运行 / 停止 / 断点暂停（第 5 行）/ 单步暂停（梯级 2）/ 错误。"""
        if self.state == 'HALT':
            h = self.halt_info() or {}
            where = _tr('第 {line} 行', line=h['line']) if h.get('line') else _tr('梯级 {v}', v=h['rung'] + 1) if h.get('rung') is not None else _tr('周期结束')
            if h.get('block'):
                where = f'{h["block"]} ' + where
            return (_tr('断点暂停') if h.get('reason') == 'breakpoint' else _tr('单步暂停')) + _tr('（{where}）', where=where)
        if self.state == 'ERROR':
            return _tr('错误：') + ((self.error or {}).get('msg') or '')
        return STATE_CN.get(self.state, self.state)

    def _stack_info(self):
        h = self._halt
        if self.state != 'HALT' or not h:
            return None
        p = self.prog
        out = []
        for name, rp, inst, tmp, *_ in h['stack']:
            b = p.block(name)
            ln = b.code[rp - 1][4] if b and 0 < rp <= len(b.code) else 0
            out.append({'block': name, 'line': ln})
        blk, ln = self._halt_where()
        out.append({'block': blk.name if blk else '', 'line': ln})
        # 实例路径：调用帧里的实例对象 → 名字
        if p is not None:
            paths = _instance_index(p, self.mem)
            insts = [f[2] for f in h['stack']] + [self.mem.inst]
            for i, inst in enumerate(insts):
                if inst is not None and id(inst) in paths:
                    out[i]['instance'] = paths[id(inst)]
        return out

    def online(self, ld=True, block=None, instance=None, watch=None):
        p = self.prog
        out = {'state': self.state, 'state_cn': STATE_CN[self.state], 'error': self.error, 'scan': self.stats(),
               'hash': p.hash if p else None, 'lang': p.lang if p else None, 'bps': sorted(self.bps), 'downloads': self.downloads,
               'clock_ms': (self.mem.now // 1000) if self.mem else 0}
        if self.state == 'HALT':
            hblk, ln = self._halt_where()
            if p and hblk is not None and hblk is not p.main:
                out['halt'] = {'reason': self.halt_reason, 'line': ln if hblk.lang == 'ST' else 0,
                               'rung': (ln - 1) if hblk.lang == 'LD' and ln else None, 'mid_scan': self.halt_pc is not None, 'block': hblk.name}
            else:
                out['halt'] = {'reason': self.halt_reason, 'line': ln if p and p.lang == 'ST' else 0,
                               'rung': (ln - 1) if p and p.lang == 'LD' and ln else None, 'mid_scan': self.halt_pc is not None}
            stk = self._stack_info()
            if stk and len(stk) > 1:
                out['halt']['stack'] = stk
        out['bps_all'] = self.breakpoints()
        out['dialect'] = p.dialect if p else 'iec'
        out['cpu'] = {'state': self.state, 'first_scan': bool(self.first_scan)}
        out['diag_seq'] = self.diag_seq
        if not p or self.mem is None:
            out.update(vars={}, types={}, forced={}, io=[], ld={}, rungs=[])
            return out
        m = self.mem
        vals, types = {}, {}
        for s in p.syms:
            vals[s.name] = _json_val(p.get(m, s.key))
            types[s.name] = tname(s.type)
        for a, t in p.used_addrs.items():
            if not any(s.key == a for s in p.syms):
                vals[a] = p.get(m, a)
                types[a] = tname(t)
        forced = {}
        for key, v in self.forces.items():
            nm = next((s.name for s in p.syms if s.key == key), None)
            if nm is None and isinstance(key, str) and key.startswith('@'):
                nm = key[1:]
            elif nm is None and '.' in key:
                k, fld = key.split('.', 1)
                nm = next((f'{s.name}.{fld}' for s in p.syms if s.key == k), key)
            forced[nm or key] = v
        io = []
        for ent in self.io:
            r = self.resolve(ent.get('name', ''))
            key = r[0] if r else None
            if ent.get('dir') == 'out':          # 输出显示真正送到现场的值（停止时为 0）
                val = self.outputs.get(ent.get('name'), self._value(key) if key else None)
            else:
                val = self._value(key) if key else None
            io.append({'name': ent.get('name'), 'addr': ent.get('addr'), 'dir': ent.get('dir'), 'type': ent.get('type') or 'BOOL',
                       'value': val, 'forced': key in self.forces if key else False,
                       'comment': ent.get('comment') or ent.get('desc') or ''})
        out.update(vars=vals, types=types, forced=forced, io=io)
        if ld and p.lang == 'LD':
            rld, rrungs, _e = m.root
            out['ld'] = {k: [bool(a), bool(b), bool(c)] for k, (a, b, c) in rld.items()}
            out['rungs'] = [bool(x) for x in rrungs]
        if block:
            out.update(self._block_view(block, instance, ld))
        if watch:
            names = [x for x in (watch.split(',') if isinstance(watch, str) else watch) if str(x).strip()]
            out['watch'] = {str(n): _json_val(self.value(n)) for n in names[:200]}
        return out

    def _inst_at(self, path):
        r = self._path(path)
        if r is None:
            return None
        try:
            v = r[0](self.mem)
        except (KeyError, IndexError, AttributeError, TypeError, PlcError):
            return None
        return v if isinstance(v, FBInst) else None

    def _block_view(self, block, instance, ld):
        """在线监视某个块：接口变量的值（FB：某个实例；FC / OB：暂停在里面时的现场，否则最近一次调用）和梯形图状态。"""
        p, m = self.prog, self.mem
        blk = p.block(block)
        if blk is None:
            return {'block': block, 'block_error': _tr('没有块 {name}', name=block)}
        res = {'block': blk.name}
        h = self._halt if self.state == 'HALT' else None
        here = h is not None and h['block'].upper() == blk.name.upper()
        inst = tmp = None
        if blk.kind == 'FB':
            lst = p.instance_paths().get(blk.fb.name, [])
            res['instances'] = lst
            if instance:
                inst = self._inst_at(instance)
                res['instance'] = instance
            elif here:
                inst = m.inst
                res['instance'] = _instance_index(p, m).get(id(inst))
            elif lst:
                inst = self._inst_at(lst[0])
                res['instance'] = lst[0]
        if here and (blk.kind != 'FB' or inst is m.inst):
            tmp = m.tmp
        if tmp is None:
            tmp = m.lt.get(blk.name)
        loc, ltypes = {}, {}
        for s in blk.syms:
            ltypes[s.name] = tname(s.type)
            w = s.where
            if w == 'I':
                v = inst.f.get(s.key) if inst is not None else None
            elif w == 'T':
                v = (tmp or {}).get(s.key)
            elif w == 'C':
                v = s.init
            elif w == 'G':
                v = m.v.get(s.key)
            else:
                v = None
            loc[s.name] = _json_val(v)
        res['locals'] = loc
        res['local_types'] = ltypes
        if ld and blk.lang == 'LD':
            if blk is p.main:
                st_ = m.root
            elif blk.kind == 'FB':
                st_ = inst.__dict__.get('_lds') if inst is not None else None
            else:
                st_ = m.bst.get(blk.name)
            if st_:
                res['ld'] = {k: [bool(a), bool(b), bool(c)] for k, (a, b, c) in st_[0].items()}
                res['rungs'] = [bool(x) for x in st_[1]]
            else:
                res['ld'], res['rungs'] = {}, [False] * blk.rungs
        return res

    # ---------------------------------------------------------- 状态信息
    def info(self):
        p = self.prog
        return {'state': self.state, 'label': self.label(), 'halt': self.halt_info(), 'bps': sorted(self.bps), 'hash': p.hash if p else None,
                'lang': p.lang if p else None, 'scan_ms': self.scan_ms, 'error': self.error, 'scan': self.stats()}


def _instance_index(p, m):
    """id(实例对象) → 实例路径（在线监视显示调用环境用）。"""
    out = {}
    for fb, paths in p.instance_paths().items():
        for path in paths:
            r = _resolve_obj(p, m, path)
            if r is not None:
                out.setdefault(id(r), path)
    return out


def _resolve_obj(p, m, path):
    try:
        node = _st.parse_expr(path)
    except _st.StError:
        return None
    try:
        return _walk(p, m, node)
    except (KeyError, IndexError, AttributeError, TypeError):
        return None


def _walk(p, m, node):
    if isinstance(node, (_st.Name, _st.GName)):
        s = p.keymap.get(node.name.upper())
        if s is None:
            s = next((x for x in p.syms if x.name.upper() == node.name.upper()), None)
        return m.v[s.key]
    if isinstance(node, _st.Member):
        b = _walk(p, m, node.base)
        if isinstance(b, FBInst):
            for k in b.f:
                if k.upper() == node.field.upper():
                    return b.f[k]
        if isinstance(b, dict):
            for k in b:
                if k.upper() == node.field.upper():
                    return b[k]
        raise KeyError(node.field)
    if isinstance(node, _st.Index):
        b = _walk(p, m, node.base)
        t = _type_of_path(p, node.base)
        lo = t[1] if is_array(t) else 0
        return b[int(node.index.value) - lo]
    raise KeyError('?')


def _type_of_path(p, node):
    if isinstance(node, (_st.Name, _st.GName)):
        s = next((x for x in p.syms if x.name.upper() == node.name.upper()), None)
        return s.type if s else None
    if isinstance(node, _st.Member):
        bt = _type_of_path(p, node.base)
        if is_ufb(bt):
            mm = p.reg.fbs[bt[1].upper()].member(node.field)
            return mm[1] if mm else None
        if is_struct(bt):
            mm = next((x for x in bt[2] if x[0] == node.field.upper()), None)
            return mm[2] if mm else None
        return None
    if isinstance(node, _st.Index):
        bt = _type_of_path(p, node.base)
        return bt[3] if is_array(bt) else None
    return None


def _carry_value(ov, ot, nt, oreg, nreg):
    """在线下载 / 暖启动：旧值能不能搬到新类型上。能 → (True, 新值)。"""
    if isinstance(nt, str) and isinstance(ot, str):
        if nt != ot:
            return False, None
        if isinstance(ov, FBInst):
            nv = zero(nt, nreg)
            if isinstance(nv, FBInst) and set(nv.f) != set(ov.f):      # SR / RS 换了方言：管脚不一样
                return False, None
            return True, copy.deepcopy(ov)
        return True, copy.deepcopy(ov)
    if is_array(nt) and is_array(ot):
        if (nt[1], nt[2]) != (ot[1], ot[2]) or not isinstance(ov, list):
            return False, None
        out = []
        for x in ov:
            ok, v = _carry_value(x, ot[3], nt[3], oreg, nreg)
            if not ok:
                return False, None
            out.append(v)
        return True, out
    if is_struct(nt) and is_struct(ot):
        if not isinstance(ov, dict):
            return False, None
        nv = zero(nt, nreg)
        oldm = {x[0]: x for x in ot[2]}
        for up, dn, mt, _i in nt[2]:
            o = oldm.get(up)
            if o is None or o[1] not in ov:
                continue
            ok, v = _carry_value(ov[o[1]], o[2], mt, oreg, nreg)
            if ok:
                nv[dn] = v
        return True, nv
    if is_ufb(nt) and is_ufb(ot) and nt[1].upper() == ot[1].upper() and isinstance(ov, FBInst):
        nu, ou = nreg.fbs.get(nt[1].upper()), oreg.fbs.get(ot[1].upper())
        if nu is None or ou is None:
            return False, None
        nv = nu.new_instance(nreg)
        for up, (dn, mt, sec, _i) in nu.members.items():
            om = ou.members.get(up)
            if om is None or om[0] not in ov.f:
                continue
            ok, v = _carry_value(ov.f[om[0]], om[1], mt, oreg, nreg)
            if ok:
                nv.f[dn] = v
        if nu.block.hash == ou.block.hash and '_lds' in ov.__dict__:
            nv.__dict__['_lds'] = copy.deepcopy(ov.__dict__['_lds'])
        return True, nv
    return False, None


def _carry_memory(op, om, np_, nm, only_retain):
    """把旧内存里的值搬到新内存（在线下载保留同名同类型变量；暖复位 / 暖启动只保留保持型）。返回保留下来的变量名。"""
    kept = []
    if not only_retain:
        for k in ('I', 'Q', 'M'):
            getattr(nm, k)[:] = getattr(om, k)
    else:
        nm.I[:] = om.I
        dev = np_.device or {}
        try:
            rb = int(dev.get('retain_mb') or 0)
        except (TypeError, ValueError):
            rb = 0
        if rb > 0:
            nm.M[:rb] = om.M[:rb]
    old = {s.name.upper(): s for s in op.syms}
    old_static = {s.key: s for s in op.statics}
    for s in list(np_.syms) + list(np_.statics):
        o = old.get(s.name.upper()) if s in np_.syms else old_static.get(s.key)
        if o is None or s.constant:
            continue
        if only_retain and not s.retain and s.key not in np_.retain_members:
            continue
        if tname(o.type) != tname(s.type) and not same_type(o.type, s.type):
            continue
        ow, nw = o.where, s.where
        try:
            if ow == 'DBI' or nw == 'DBI':
                if ow == nw == 'DBI' and same_type(o.type, s.type):
                    nb, ob = nm.img.declare_db(s.db[0]), om.A.get((0x84, o.db[0]))
                    if ob is not None and len(ob) == len(nb):
                        nb[:] = ob
                        kept.append(s.name)
                continue
            ov = op.get(om, o.key)
            if ov is None and o.key not in om.v and ow != 'IMG':
                continue
            if only_retain and not s.retain and isinstance(ov, dict):
                nv = np_.get(nm, s.key)
                for mn in np_.retain_members.get(s.key, []):
                    if mn in ov and isinstance(nv, dict) and mn in nv:
                        nv[mn] = copy.deepcopy(ov[mn])
                continue
            ok, v = _carry_value(ov, o.type, s.type, op.reg, np_.reg)
            if not ok:
                continue
            if nw == 'G':
                nm.v[s.key] = v
            else:
                np_.put(nm, s.key, v)
            kept.append(s.name)
        except (KeyError, IndexError, AttributeError, TypeError, ValueError):
            continue
    return kept


def _addr_t(a):
    na = norm_addr(a)
    return {'X': 'BOOL', 'B': 'BYTE', 'W': 'INT', 'D': 'DINT', 'L': 'LINT'}[na[2]] if na else 'INT'


def _coerce(t, value):
    if t == 'BOOL':
        if isinstance(value, str):
            v = value.strip().upper()
            if v in ('TRUE', '1', 'ON', '真'):
                return True
            if v in ('FALSE', '0', 'OFF', '假', ''):
                return False
            raise ValueError(value)
        return bool(value)
    if t == 'TIME':
        if isinstance(value, str):
            from .st import parse_time
            ms = parse_time(value)
            if ms is None:
                return wrapper('TIME')(float(value))
            return wrapper('TIME')(ms)
        return wrapper('TIME')(value)
    if isinstance(value, str):
        value = float(value) if any(ch in value for ch in '.eE') else int(value, 0)
    if t in ('REAL', 'LREAL'):
        return float(value)
    if t == 'STRING':
        return str(value)
    return wrapper(t)(int(round(value)) if isinstance(value, float) else value)


__all__ = ['PlcRuntime', 'program_hash', 'fmt_time']
