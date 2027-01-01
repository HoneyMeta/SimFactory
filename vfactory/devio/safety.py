"""安全闸（写到实体设备之前的最后一道软件检查）。

前提：SimFactory 不是安全系统。急停、安全门、限位必须是硬线或实体 PLC 里的逻辑（推荐的接法是实体 PLC 里放我们给的"直通程序"：
命令来自 DB，输出 = 命令 AND 心跳正常 AND 未急停 AND 联锁满足）。这里只是多几道闸：

  默认只读      连接 access=ro 一律拒绝；rw 还要求点表里这个点标了 w
  写许可        老师（或管理员）对"工厂 × 连接 × 点集合"发许可，带到期时间；到期、撤销、连接重连（epoch 变了）、程序改过（program_hash）即失效；
                设备停机、心跳写不进去时也失效，恢复之前不给新的许可
  影子写        有连接、没许可：不下发，记为影子写（界面显示"本来会写 Y1 = 1"），学生可以先看程序对真实传感器的反应
  限幅限速      limits：min / max（拒绝）、max_per_s（每秒最多写几次）、min_dwell_ms（两次变化之间最短间隔）
  联锁          模板 interlocks: [{write: 点, allow_if: 表达式}]，表达式里可以用同一设备的点名、and / or / not / 比较
  急停          role: estop 的点为真（或读不到）时，所有 risk: motion 的写入被拒，并立刻写安全值
  一键停写      stop_all：全部连接写安全值、撤销全部许可，要重新授权才能再写
  看门狗        主程序侧：工厂暂停、PLC 离开 RUN、仿真循环卡顿 → 安全值（实训台侧、适配器侧的看门狗见 hub / adapter）
  审计          每次实写一行：时间、账号、工厂、设备块、连接、点、旧值、新值、结果、来源（plc / force / manual / protocol / test）
"""
from __future__ import annotations

import ast
import json
import os
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from ..i18n import _tr


@dataclass
class Permit:
    conn: str
    points: set | None                    # None = 这条连接全部可写点
    until: float
    by: str
    user: str = ''                        # 给谁（空 = 这台工厂里的任何写者）
    epoch: int = 0
    program_hash: str = ''
    granted: float = field(default_factory=time.time)
    note: str = ''

    def valid(self, conn, now=None):
        now = now or time.time()
        if now >= self.until:
            return False, _tr('写许可已到期')
        if conn.epoch != self.epoch:
            return False, _tr('连接重连过，写许可失效（需要重新授权）')
        b = getattr(conn, 'blocked', '')
        if b:
            return False, b
        return True, ''

    def view(self):
        return {'conn': self.conn, 'points': sorted(self.points) if self.points is not None else None, 'until': self.until, 'by': self.by,
                'user': self.user, 'left_s': max(0, round(self.until - time.time())), 'program_hash': self.program_hash, 'granted': self.granted,
                'note': self.note}


# ---------------------------------------------------------------- 联锁表达式（只允许点名、常量、and/or/not、比较、+-*/）
_OK_NODES = (ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.USub, ast.Compare, ast.Eq, ast.NotEq, ast.Lt, ast.LtE,
             ast.Gt, ast.GtE, ast.Name, ast.Load, ast.Constant, ast.BinOp, ast.Add, ast.Sub, ast.Mult, ast.Div)


def compile_expr(src: str):
    s = str(src or '').strip().replace('&&', ' and ').replace('||', ' or ')
    s = ''.join(' not ' if ch == '!' and (i + 1 >= len(s) or s[i + 1] != '=') else ch for i, ch in enumerate(s))
    s = re.sub(r'true', 'True', re.sub(r'false', 'False', s))       # 只换整词：点名里带 true / false 的不动
    tree = ast.parse(s, mode='eval')
    for n in ast.walk(tree):
        if not isinstance(n, _OK_NODES):
            raise ValueError(_tr('联锁表达式里不能用 {k}', k=type(n).__name__))
    return compile(tree, '<interlock>', 'eval')


def eval_expr(code, values: dict):
    return eval(code, {'__builtins__': {}, 'True': True, 'False': False}, dict(values))     # noqa: S307 节点已白名单


# ---------------------------------------------------------------- 审计
_AUDIT_LOCK = threading.Lock()


def audit_dir():
    from .. import paths
    return paths.data('devio')


def write_audit(rec: dict):
    try:
        d = audit_dir()
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, 'audit-' + time.strftime('%Y%m%d') + '.jsonl')
        with _AUDIT_LOCK, open(p, 'a', encoding='utf-8') as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + '\n')
    except Exception:                                # noqa: BLE001 审计写盘失败不能挡住安全态
        pass


class Gate:
    def __init__(self, pio):
        self.pio = pio
        self.permits: dict = {}                       # conn → Permit
        self.stopped: dict = {}                       # conn → (epoch, 原因)：一键停写后，要重新授权
        self.shadow = deque(maxlen=300)
        self.audit = deque(maxlen=2000)
        self._hist: dict = {}                         # (conn, 点) → deque(写入时刻)
        self._last_change: dict = {}
        self._il_cache: dict = {}
        self._estop_on: dict = {}

    # ---- 许可
    def grant(self, conn, points=None, minutes=20.0, by='', user='', program_hash='', note=''):
        minutes = max(0.5, min(480.0, float(minutes or 20)))
        if conn.access != 'rw':
            raise PermissionError(_tr('连接 {c} 是只读的，先由管理员改成可写（rw）', c=conn.id))
        if getattr(conn, 'blocked', ''):
            raise PermissionError(_tr('现在不能给写许可：{e}', e=conn.blocked))
        pts = None
        if points:
            pts = {str(p) for p in points}
            bad = [p for p in pts if p not in conn.tags or not conn.tags[p].writable]
            if bad:
                raise ValueError(_tr('这些点不能写：{b}', b=_tr('、').join(sorted(bad))))
        p = Permit(conn.id, pts, time.time() + minutes * 60, by, user, conn.epoch, program_hash, note=note)
        self.permits[conn.id] = p
        self.stopped.pop(conn.id, None)
        self.record({'event': 'permit', 'conn': conn.id, 'by': by, 'user': user, 'minutes': minutes, 'points': sorted(pts) if pts else None})
        return p

    def revoke(self, conn_id=None, by='', reason=''):
        ids = [conn_id] if conn_id else list(self.permits)
        for cid in ids:
            if self.permits.pop(cid, None) is not None:
                self.record({'event': 'revoke', 'conn': cid, 'by': by, 'reason': reason})
                c = self.pio.site.get(cid)
                if c is not None:
                    c.safe_state(reason or _tr('撤销写许可'))

    def permit_for(self, conn, name, user=''):
        p = self.permits.get(conn.id)
        if p is None:
            return None, _tr('没有写许可')
        ok, why = p.valid(conn)
        if not ok:
            self.permits.pop(conn.id, None)
            conn.safe_state(why)
            return None, why
        if p.points is not None and name not in p.points:
            return None, _tr('写许可不含 {n}', n=name)
        if p.user and user and p.user != user:
            return None, _tr('写许可是给 {u} 的', u=p.user)
        if p.program_hash:
            cur = self.pio.program_hash(conn)
            if cur and cur != p.program_hash:
                self.permits.pop(conn.id, None)
                conn.safe_state(_tr('程序改过了'))
                return None, _tr('程序改过了，写许可失效（需要重新授权）')
        return p, ''

    # ---- 检查
    def estop_active(self, conn) -> bool:
        """role estop：为真 = 急停；role estop_nc：常闭触点，为假 = 急停（实训台和大多数现场的接法）。读不到一律当急停。"""
        for t in conn.tags.values():
            if t.role in ('estop', 'estop_nc'):
                tv = conn.read(t.name)
                if tv.q in ('bad', 'stale') or (bool(tv.v) if t.role == 'estop' else not tv.v):
                    return True
        return False

    def interlocks(self, conn, block_tpl=None):
        tpl = conn.template or {}
        out = self._il_cache.get(conn.id)
        if out is None:
            out = {}
            for il in tpl.get('interlocks') or []:
                try:
                    out.setdefault(il['write'], []).append((il.get('allow_if') or 'True', compile_expr(il.get('allow_if') or 'True')))
                except (SyntaxError, ValueError) as e:
                    out.setdefault(il['write'], []).append((il.get('allow_if'), None, str(e)))
            self._il_cache[conn.id] = out
        return out

    def check(self, conn, name, value, source='plc', user=''):
        """→ ('allow' | 'shadow' | 'deny', 原因)。value 是工程值。"""
        td = conn.tags.get(name)
        if td is None:
            return 'deny', _tr('没有点位 {n}', n=name)
        if not td.writable:
            return 'deny', _tr('{n} 是只读点', n=name)
        if conn.access != 'rw':
            return 'shadow' if source == 'plc' else 'deny', _tr('连接 {c} 是只读的', c=conn.id)
        st = self.stopped.get(conn.id)
        if st is not None:
            return 'shadow' if source == 'plc' else 'deny', _tr('已一键停写（{r}），要重新授权', r=st[1])
        off = (td.dtype == 'BOOL' and not value) or (td.safe is not None and value == td.safe)     # 关断 / 写安全值永远允许
        if td.risk == 'motion' and not off and self.estop_active(conn):
            return 'deny', _tr('急停中（或急停信号读不到），会动的输出一律不写')
        lim = td.limits or {}
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if lim.get('min') is not None and value < float(lim['min']) or lim.get('max') is not None and value > float(lim['max']):
                return 'deny', _tr('{n} = {v} 超出允许范围 {lo}–{hi}', n=name, v=value, lo=lim.get('min', '-'), hi=lim.get('max', '-'))
        ils = self.interlocks(conn).get(name)
        if ils:
            vals = {t: conn.read(t).v for t in conn.tags}
            for item in ils:
                if len(item) == 3:
                    return 'deny', _tr('联锁表达式写错了：{e}', e=item[2])
                src, code = item
                try:
                    if not eval_expr(code, vals):
                        if not (td.dtype == 'BOOL' and not value):   # 置 0 / 关断永远允许
                            return 'deny', _tr('联锁不满足：{s}', s=src)
                except Exception as e:               # noqa: BLE001 读不到的点当作不满足
                    if not (td.dtype == 'BOOL' and not value):
                        return 'deny', _tr('联锁算不出来（{e}）：{s}', e=e, s=src)
        p, why = self.permit_for(conn, name, user)
        if p is None:
            return 'shadow', why
        now = time.time()
        key = (conn.id, name)
        if lim.get('max_per_s'):
            h = self._hist.setdefault(key, deque(maxlen=64))
            while h and now - h[0] > 1.0:
                h.popleft()
            if len(h) >= float(lim['max_per_s']):
                return 'deny', _tr('{n} 写得太频繁（每秒最多 {k} 次）', n=name, k=lim['max_per_s'])
        if lim.get('min_dwell_ms'):
            lc = self._last_change.get(key)
            if lc is not None and (now - lc) * 1000 < float(lim['min_dwell_ms']):
                return 'deny', _tr('{n} 两次动作间隔太短（至少 {k} ms）', n=name, k=lim['min_dwell_ms'])
        return 'allow', ''

    def note_written(self, conn, name):
        now = time.time()
        key = (conn.id, name)
        self._hist.setdefault(key, deque(maxlen=64)).append(now)
        self._last_change[key] = now

    # ---- 事件
    def record(self, rec: dict):
        rec = {'t': round(time.time(), 3), 'pid': self.pio.pid, **rec}
        self.audit.append(rec)
        if rec.get('event') != 'shadow':
            write_audit(rec)

    def stop_all(self, by='', reason=''):
        reason = reason or _tr('一键停写')
        for cid in list(self.pio.claimed()):
            c = self.pio.site.get(cid)
            if c is None:
                continue
            self.permits.pop(cid, None)
            self.stopped[cid] = (c.epoch, reason)
            c.safe_state(reason)
        self.record({'event': 'stop_all', 'by': by, 'reason': reason})

    def watch(self):
        """每个泵周期调一次：急停边沿 → 安全值；设备停机、心跳写不进去 → 收回写许可（恢复后要重新授权，不会自己接着动）。"""
        for cid in self.pio.claimed():
            c = self.pio.site.get(cid)
            if c is None:
                continue
            if cid in self.permits and getattr(c, 'blocked', ''):
                self.revoke(cid, reason=c.blocked)
            on = self.estop_active(c) if any(t.role in ('estop', 'estop_nc') for t in c.tags.values()) else False
            if on and not self._estop_on.get(cid):
                c.safe_state(_tr('急停'), risk='motion')
                self.record({'event': 'estop', 'conn': cid})
            self._estop_on[cid] = on

    def view(self):
        return {'permits': {k: v.view() for k, v in self.permits.items() if v.until > time.time()},
                'stopped': {k: v[1] for k, v in self.stopped.items()}, 'shadow': list(self.shadow)[-100:], 'estop': dict(self._estop_on)}
