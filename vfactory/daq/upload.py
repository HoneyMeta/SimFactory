"""The northbound side of the gateway: it sends the collected values to a platform over MQTT and keeps them while the network is down.

Configuration (work['up']): {host, port, client, user, password, topic, every_s, qos: 0 | 1, ts: none | s | ms, cache: number of messages kept}
Message: {"ts": 1793606400000, "values": {"ac1_press": 0.72, …}} with the values of all points that are good at that moment.

  Uplink     the gateway's side. A line that is cut is noticed only after DEAD_S (until the keep-alive runs out). QoS 0 messages sent in the
             meantime are gone; QoS 1 messages were never confirmed, so the gateway still has them. While there is no connection messages go
             into the cache (when it is full the oldest are dropped); afterwards they are sent RATE per second, oldest first.
  Platform   the other side, {label, net: {ip, port, client, user, password, topic}, every_s, hold_h?} of the task. It files values under the
             time in the message, milliseconds since 1970, or under the time of arrival if the message has none.
"""
from __future__ import annotations

import json
import math
import time
from collections import deque

from ..i18n import _tr

DEAD_S, RETRY_S = 8.0, 5.0
RATE = 8.0                                # kept messages sent per second once the line is back
MAX_CACHE = 10000                         # what fits into the memory of the gateway
ROWS = 400                                # messages the platform remembers
TS = ('none', 's', 'ms')
ID = 'UP'                                 # stands for a connection id in the message list


def _n(v, d, lo, hi):
    try:
        return max(lo, min(hi, int(float(v))))
    except (TypeError, ValueError, OverflowError):
        return d


def clean(u):
    """Upload settings from outside: known keys only, numbers in range. None: nothing set up."""
    if not isinstance(u, dict) or not u:
        return None
    s = lambda k, n: str(u.get(k) if u.get(k) is not None else '').strip()[:n]  # noqa: E731
    return {'host': s('host', 60), 'port': _n(u.get('port'), 1883, 1, 65535), 'client': s('client', 40), 'user': s('user', 40), 'password': s('password', 60),
            'topic': s('topic', 160), 'every_s': _n(u.get('every_s'), 5, 1, 3600), 'qos': 1 if str(u.get('qos')) == '1' else 0,
            'ts': u.get('ts') if u.get('ts') in TS else 'none', 'cache': _n(u.get('cache'), 0, 0, MAX_CACHE)}


class Platform:
    def __init__(self, d, epoch):
        self.d, self.net, self.epoch = d, d['net'], epoch
        self.rows: deque = deque(maxlen=ROWS)
        self.n = self.other = 0           # messages taken in; messages on topics nobody reads

    def refuses(self, u):
        """Why a login is refused: '' | 'up_client' | 'mq_login'."""
        n = self.net
        if u['client'] != n['client']:
            return 'up_client'
        return '' if (u['user'], u['password']) == (n['user'], n['password']) else 'mq_login'

    def take(self, topic, payload, now, sampled, late):
        if topic != self.net['topic']:
            self.other += 1
            return
        m = json.loads(payload)
        ts = m.get('ts')
        self.n += 1                       # t: the time it is filed under; sampled, late: for grading only, a platform cannot know that
        self.rows.append({'n': self.n, 't': now if ts is None else ts / 1000 - self.epoch, 'at': now, 'v': m['values'], 'sampled': sampled, 'late': late})

    def view(self, since=0):
        return {'n': self.n, 'other': self.other, 'rows': [{'n': r['n'], 't': round(r['t'], 2), 'at': round(r['at'], 2), 'v': r['v']} for r in self.rows if r['n'] > since][-240:]}


class Uplink:
    def __init__(self, gw):
        self.gw, self.d = gw, None
        self._new()

    def _new(self):
        self.open, self.was, self.state, self.err = False, False, 'idle', None
        self.retry = self.due = self.gw.t
        self.cut = None                   # since when the line has been cut without the gateway noticing
        self.kept: deque = deque()        # waiting to be sent, oldest first
        self.wait: list = []              # sent with QoS 1, not confirmed
        self.sent = self.lost = self.dropped = 0
        self.room = 0.0

    def load(self, u):
        old, self.d = self.d, ({'id': ID, **u} if u else None)
        if not u:
            self._new()
            return
        login = ('host', 'port', 'client', 'user', 'password')
        if old is None or any(old[k] != u[k] for k in login):
            kept = self.kept
            self._new()
            self.kept = kept
        self.state = self.state if u['host'] else 'idle'
        if self.state == 'idle' and u['host']:
            self.state = 'connecting'
        self.due = min(self.due, self.gw.t + u['every_s'])
        while len(self.kept) > u['cache']:
            self.kept.popleft()

    # ---------------- running ----------------
    def step(self):
        d, gw, t = self.d, self.gw, self.gw.t
        pl = gw.field.plat
        if not d or not d['host'] or pl is None:
            return
        if self.open and not gw.field.wan:
            self.cut = t if self.cut is None else self.cut
            if t - self.cut >= DEAD_S:                          # nobody has answered for a while: the connection is gone
                gw._frame(self, 'err', code='up_lost', s=int(DEAD_S))
                self._down({'code': 'up_lost', 's': int(DEAD_S)})
        elif self.open and self.cut is not None:                # back before anybody noticed: what was not confirmed is sent again
            self.cut = None
            again, self.wait = self.wait, []
            for m in again:
                self._send(m, late=True)
        if not self.open and t >= self.retry:
            self._connect(pl)
        if t >= self.due - 1e-9:
            self.due = max(self.due, t - 1) + d['every_s']
            self._collect(t)
        if self.open and self.kept:
            self.room = min(self.room + RATE * 0.05, RATE)
            while self.kept and self.room >= 1:
                self.room -= 1
                self._send(self.kept.popleft(), late=True)

    def _connect(self, pl):
        d, gw = self.d, self.gw
        n, code = pl.net, ''
        if not gw.field.wan:
            code = 'up_net'
        elif d['host'] != n['ip']:
            code = 'unreachable'
        elif d['port'] != int(n['port']):
            code = 'refused'
        if code:
            gw._frame(self, 'err', code=code, host=d['host'], port=d['port'])
            self._down({'code': code, 'host': d['host'], 'port': d['port']})
            return
        gw._frame(self, 'tx', op='CONNECT', sum=d['client'] or '—', body=f"client id: {d['client'] or '—'}\nuser name: {d['user'] or '—'}")
        code = pl.refuses(d)
        if code:
            gw._frame(self, 'rx', op='CONNACK', sum='2 identifier rejected' if code == 'up_client' else '5 not authorized')
            self._down({'code': code, 'client': d['client'] or '—'})
            return
        gw._frame(self, 'rx', op='CONNACK', sum='0 accepted')
        self.open = self.was = True
        self.state, self.err, self.cut = 'online', None, None

    def _down(self, err):
        self.open, self.cut, self.state, self.err = False, None, 'offline', err
        self.retry = self.gw.t + RETRY_S
        for m in reversed(self.wait):                           # unconfirmed messages are older than what is in the cache
            self.kept.appendleft(m)
        self.wait = []
        self._trim()

    def _trim(self):
        while len(self.kept) > self.d['cache']:
            self.kept.popleft()
            self.dropped += 1

    def _collect(self, t):
        """One message with everything that is good right now."""
        vals = {p.d['name']: round(p.value, 4) for p in self.gw.points.values() if p.d['name'] and p.quality(t) == 'good'}
        if not vals or not self.was:
            return
        d = self.d
        ts = {'none': {}, 's': {'ts': int(self.gw.field.epoch + t)}, 'ms': {'ts': int(round((self.gw.field.epoch + t) * 1000))}}[d['ts']]
        m = (t, json.dumps({**ts, 'values': vals}, ensure_ascii=False, separators=(',', ':')))
        if self.open and not self.kept:
            self._send(m)
        else:                                                   # while older messages are waiting the new one queues behind them
            self.kept.append(m)
            if not self.open:
                self._trim()

    def _send(self, m, late=False):
        d, gw = self.d, self.gw
        if not d['topic']:
            return
        self.sent += 1
        gw._frame(self, 'tx', op='PUBLISH', sum=f"{d['topic']} · QoS {d['qos']}", body=m[1])
        if gw.field.wan:
            gw.field.plat.take(d['topic'], m[1], gw.t, m[0], late)
        elif d['qos']:
            self.wait.append(m)
        else:
            self.lost += 1

    def view(self):
        from .engine import err_text
        return {'state': self.state, 'err': err_text(self.err), 'sent': self.sent, 'kept': len(self.kept), 'dropped': self.dropped + self.lost if self.was else 0}


# ---------------------------------------------------------------- grading
def outages(t):
    """When the line is cut during a grading run: [(from, to)]."""
    out, off = [], None
    for at, what, op in sorted(t.get('script') or [], key=lambda x: x[0]):
        if what == 'wan':
            if op == 'off':
                off = at
            elif off is not None:
                out.append((off, at))
                off = None
    return out


def judge(t, rows, gw, fld):
    """How the upload did in a grading run. rows: the graded points ([{name, ok}]) -> {link, up: how many points arrived, why_up, got, all, why_gap, hold, why_hold}."""
    pl, u = fld.plat, gw.up
    d, need = u.d or {}, float(pl.d['every_s'])
    low = lambda x: str(x or '').strip().lower()  # noqa: E731
    out = {'link': int(u.was and u.state == 'online'), 'up': 0, 'why_up': '', 'got': 0, 'all': 0, 'why_gap': '', 'hold': 0, 'why_hold': ''}
    from .engine import err_text
    why = _tr('还没有填平台的服务器地址') if not d.get('host') else err_text(u.err) if not u.was else _tr('还没有填主题') if not d.get('topic') else \
        _tr('平台没有收到数据：网关发到了别的主题') if not pl.n and pl.other else _tr('平台还没有收到数据') if not pl.n else ''
    live = [r for r in pl.rows if not r['late']]
    if not why:
        off = [r for r in live if abs(r['t'] - r['sampled']) > 1.5]
        gaps = sorted(b['sampled'] - a['sampled'] for a, b in zip(live, live[1:]))
        mid = gaps[len(gaps) // 2] if gaps else None
        if len(off) > len(live) * 0.05:
            why = _tr('平台把数据记到了 {d}：时间戳的单位和平台要求的不一样', d=time.strftime('%Y-%m-%d', time.gmtime(fld.epoch + off[-1]['t'])))
        elif mid is None or mid > need * 1.2:
            why = _tr('上传太慢：{a} s 一次，平台要求至少 {b} s 一次', a=f"{d['every_s']:g}", b=f'{need:g}')
    bad = []
    for x in rows:
        n = sum(low(x['name']) in {low(k) for k in r['v']} for r in live)
        if not why and x['ok'] and n >= max(3, len(live) * 0.8):
            out['up'] += 1
        elif not why:
            bad.append(x['name'])
    out['why_up'] = why or (_tr('平台上没有正确数据的点：{x}', x=_tr('、').join(bad[:5])) if bad else '')
    at = sorted(r['t'] for r in pl.rows if abs(r['t'] - r['sampled']) <= 1.5)
    for a, b in outages(t):                                    # how many values of the required interval are missing on the time axis of the platform
        k = int((b - a) / need + 1e-6)
        ts = [max([x for x in at if x <= a], default=a), *(x for x in at if a < x < b), min([x for x in at if x >= b], default=b)]
        out['all'] += k
        out['got'] += max(0, k - sum(max(0, math.ceil((y - x) / need - 0.25) - 1) for x, y in zip(ts, ts[1:]))) if at else 0
    if out['got'] < out['all']:
        out['why_gap'] = why or (_tr('断网期间的数据没有存下来：看缓存的设置') if not d['cache'] else
                                 _tr('补传的数据没有带时间，平台把它们都记在了恢复的那一刻') if d['ts'] == 'none' else
                                 _tr('断网开头的 {n} 条丢了：网关要过几秒才发现断网，这几秒发出去的消息没有人确认', n=u.lost) if u.lost else
                                 _tr('断网期间的数据没有补全'))
    h = float(pl.d.get('hold_h') or 0)
    has = d.get('cache', 0) * d.get('every_s', 0) / 3600
    out['hold'] = int(bool(h) and has >= h)
    out['why_hold'] = '' if out['hold'] or not h else _tr('缓存是 0 条，断网期间的数据没有地方存') if not has else _tr('缓存存满只够 {a}，要求 {b}', a=_tr('{n} 分钟', n=round(has * 60, 1 if has < 0.1 else None)) if has < 1 else _tr('{n} 小时', n=f'{has:.3g}'), b=_tr('{n} 小时', n=f'{h:g}'))
    return out
