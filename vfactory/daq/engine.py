"""The virtual collection gateway: reads the field devices the way a real gateway does.

Configuration (the student's work), kept as plain data:
  conns   [{id, name, proto: modbus_tcp, host, port, unit, timeout_ms} | {id, name, proto: modbus_rtu, com, baud, parity, stop, unit, timeout_ms}
          | {id, name, proto: opcua, host, port, user, password, mode: sub|poll, timeout_ms} | {id, name, proto: mqtt, host, port, user, password, client}]
  points  [{id, conn, name, area: CO|DI|HR|IR, addr, dtype, order, bit, scale, offset, unit, period_ms, node? (OPC UA), topic? + path? (MQTT)}]
  site    {device: {power, battery, module, unit, baud}}: work done at the devices (troubleshooting tasks only, see field.py)
  up      {host, port, client, user, password, topic, every_s, qos, ts, cache}: upload to a platform (see upload.py)
How it works: points of one connection with the same area and period whose addresses touch are read with one request (a block). A TCP
connection has its own line; all connections on one serial port share the bus, one request at a time, and every request takes the time
its bytes need at the baud rate. A device that does not answer costs a timeout, during which nothing else on that bus is read.
Everything runs on simulation time and is deterministic, so grading (tasks.py) can run the same configuration faster than real time.
"""
from __future__ import annotations

from collections import deque

from ..i18n import _tr
from . import codec as C
from . import field as F
from . import sessions as N
from . import upload as U

PROTOS = ('modbus_tcp', 'modbus_rtu', 'opcua', 'mqtt')
PORTS = {'modbus_tcp': 502, 'opcua': 4840, 'mqtt': 1883}
BAUDS = (1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200)
MAX_CONNS, MAX_POINTS = 16, 200
PERIODS = (100, 60000)                    # ms
OFFLINE_AFTER, RETRY_S = 3, 5.0           # timeouts in a row until a device counts as offline; then it is asked again every 5 s
FRAMES = 160


def _i(v, d, lo, hi):
    try:
        return max(lo, min(hi, int(float(v))))
    except (TypeError, ValueError, OverflowError):
        return d


def _f(v, d):
    try:
        x = float(v)
        return x if abs(x) < 1e12 and x == x else d
    except (TypeError, ValueError):
        return d


def _s(v, n=60):
    return str(v if v is not None else '').strip()[:n]


def clean(work):
    """A configuration from outside (the page, an assignment package): known keys only, numbers in range, no duplicate ids."""
    w = work if isinstance(work, dict) else {}
    conns, points, ids = [], [], set()
    for i, c in enumerate([x for x in w.get('conns') or [] if isinstance(x, dict)][:MAX_CONNS]):
        cid = _s(c.get('id'), 12) or f'C{i + 1}'
        while cid in ids:
            cid += '_'
        ids.add(cid)
        proto = c.get('proto') if c.get('proto') in PROTOS else PROTOS[0]
        o = {'id': cid, 'name': _s(c.get('name'), 40), 'proto': proto, 'unit': _i(c.get('unit'), 1, 0, 255), 'timeout_ms': _i(c.get('timeout_ms'), 1000, 50, 10000)}
        if proto in ('opcua', 'mqtt'):
            o.update(user=_s(c.get('user'), 40), password=_s(c.get('password'), 60))
        if proto == 'opcua':
            o['mode'] = 'poll' if c.get('mode') == 'poll' else 'sub'
        elif proto == 'mqtt':
            o['client'] = _s(c.get('client'), 40) or 'gateway-01'
        if proto == 'modbus_rtu':
            o.update(com=_s(c.get('com'), 12) or 'COM1', baud=_i(c.get('baud'), 9600, 300, 921600), stop=_i(c.get('stop'), 1, 1, 2),
                     parity=c.get('parity') if c.get('parity') in ('N', 'E', 'O') else 'N')
        else:
            o.update(host=_s(c.get('host'), 60), port=_i(c.get('port'), PORTS[proto], 1, 65535))
        conns.append(o)
    pids = set()
    for i, p in enumerate([x for x in w.get('points') or [] if isinstance(x, dict)][:MAX_POINTS]):
        pid = _s(p.get('id'), 12) or f'P{i + 1}'
        while pid in pids:
            pid += '_'
        pids.add(pid)
        area = p.get('area') if p.get('area') in C.AREAS else 'HR'
        dt = p.get('dtype') if p.get('dtype') in C.DTYPES else 'uint16'
        if area in C.BIT_AREAS:
            dt = 'bool'
        elif dt == 'bool':
            dt = 'uint16'
        points.append({'id': pid, 'conn': _s(p.get('conn'), 12), 'name': _s(p.get('name')), 'area': area, 'addr': _i(p.get('addr'), 0, 0, 65535),
                       'dtype': dt, 'order': p.get('order') if p.get('order') in C.ORDERS else 'ABCD', 'bit': _i(p.get('bit'), 0, 0, 15),
                       'scale': _f(p.get('scale'), 1.0), 'offset': _f(p.get('offset'), 0.0), 'unit': _s(p.get('unit'), 16),
                       'period_ms': _i(p.get('period_ms'), 1000, *PERIODS), **{k: _s(p[k], 160) for k in ('node', 'topic', 'path') if p.get(k)}})
    site = {}
    for dev, x in list(w['site'].items())[:MAX_CONNS] if isinstance(w.get('site'), dict) else []:
        got = {k: _i(v, lo, lo, hi) for k, (lo, hi) in F.SITE.items() if isinstance(x, dict) and (v := x.get(k)) is not None}
        if got:
            site[_s(dev, 12)] = got
    up = U.clean(w.get('up'))
    return {'conns': conns, 'points': points, **({'site': site} if site else {}), **({'up': up} if up else {})}


ERR = {'unreachable': '连不上：网络里没有 {host} 这个地址', 'refused': '{host} 能连上，但端口 {port} 没有打开', 'timeout': '设备没有应答（等了 {ms} ms）',
       'exc1': '设备回答：不支持这个功能码（异常码 01）', 'exc2': '设备回答：没有这个地址（异常码 02）', 'exc3': '设备回答：读取数量不对（异常码 03）',
       'crc': '收到的数据校验不对，应答是乱的', 'port_cfg': '{com} 已经按 {cfg} 打开，这个连接的串口参数和它不一样', 'nan': '这几个字节不是一个有效的数',
       'protocol': '{host}:{port} 上有设备，但它不用这种协议', 'ua_anon': '服务器不允许匿名登录，要填用户名和密码', 'ua_login': '服务器拒绝登录：用户名或密码不对',
       'ua_none': '还没有填节点标识', 'ua_node': '服务器上没有这个节点：{node}', 'ua_folder': '{node} 是文件夹，没有值，要选它下面的变量', 'ua_text': '这个节点的值是文字，不是数',
       'mq_taken': '服务器断开了连接：另一个客户端用同样的客户端 ID {client} 登录了',
       'up_net': '连不上 {host}：网络不通', 'up_lost': '和平台的连接断了（{s} s 没有回应）', 'up_client': '平台不认识这个客户端 ID：{client}',
       'mq_login': 'MQTT 服务器拒绝登录：用户名或密码不对', 'mq_path': '消息里没有 {path} 这个字段', 'mq_notnum': '{path} 的内容不是数'}


def err_text(e):
    """An error {code, …} as text in the current language."""
    if not e:
        return ''
    return _tr(ERR.get(e['code'], '{code}'), **{**{'host': '', 'port': '', 'ms': '', 'com': '', 'cfg': '', 'node': '', 'path': '', 'client': '', 's': ''}, **e})


class Point:
    __slots__ = ('d', 'value', 'x', 'raw', 'q', 'ts', 'err', 'n', 'gap', 'since')

    def __init__(self, d, now):
        self.d, self.value, self.x, self.raw, self.q, self.ts, self.err, self.n, self.gap, self.since = d, None, None, b'', 'wait', None, None, 0, None, now

    def put(self, data, now):
        d = self.d
        self.take(C.decode(data, d['dtype'], d['order'], d['bit']), data, now)

    def take(self, v, raw, now):
        """A new number (None: not a number) and what it was made from: register bytes or a text."""
        d = self.d
        self.raw, self.x = raw, v                    # x: the number before scale and offset
        if self.ts is not None:
            g = now - self.ts
            self.gap = g if self.gap is None or self.gap > 10 * g else self.gap + (g - self.gap) * 0.3      # a pause before is not an interval
        self.ts, self.n = now, self.n + 1
        if v is None:
            self.value, self.q, self.err = None, 'bad', {'code': 'nan'}
            return
        self.value, self.q, self.err = v * d['scale'] + d['offset'], 'good', None

    def bad(self, err):
        self.q, self.err = 'bad', err

    def quality(self, now):
        if self.q == 'good' and now - self.ts > max(3 * self.d['period_ms'] / 1000, 3 * (self.gap or 0), 2.0):
            return 'stale'
        return self.q


class Block:
    """Points read with one request."""

    def __init__(self, conn, area, addr, qty, period, points, due):
        self.conn, self.area, self.addr, self.qty, self.period, self.points, self.due = conn, area, addr, qty, period, points, due
        self.fc = C.AREAS.get(area)
        self.look = False                    # the range somebody is looking at (Gateway.look), no points behind it


class Conn:
    def __init__(self, d):
        self.d = d
        self.state = 'idle'                 # idle (no points) | connecting | online | error | offline
        self.err = None
        self.open = False
        self.fails = self.polls = self.errs = 0
        self.ms = None
        self.blocks: list = []
        self.sent: dict = {}                # OPC UA subscription: the last value of every point
        self.subs, self.msg = set(), 0      # MQTT: subscribed topics, number of the last message taken in
        self.kick, self.kicks = None, 0     # MQTT: when the server cuts this client off, and how often it has done so

    @property
    def proto(self):
        return self.d['proto']

    @property
    def rtu(self):
        return self.d['proto'] == 'modbus_rtu'


class Line:
    """What requests queue on: a TCP connection, or a serial port with all its connections."""

    def __init__(self, conns):
        self.conns, self.free, self.busy = conns, 0.0, 0.0
        self.cfg = None                     # serial port: the settings it was opened with


class Gateway:
    def __init__(self, field, work=None, log=True):
        self.field, self.log = field, log
        self.t = field.t
        self.frames: deque = deque(maxlen=FRAMES)
        self.seq = self.tid = 0
        self.on_sample = None               # scoring: fn(point) after every successful read
        self.look = None                    # {conn, area, addr, qty}: a range of registers read once a second to look at; not part of the configuration
        self.seen = {}                      # its last answer {data, t, err}
        self.up = U.Uplink(self)
        self.load(work)

    # ---------------- configuration ----------------
    def load(self, work):
        """Take a configuration over. Connections and points whose settings did not change keep running."""
        self.work = w = clean(work)
        self.field.site(w.get('site') or {})
        self.up.load(w.get('up'))
        old_c, old_p = getattr(self, 'conns', {}), getattr(self, 'points', {})
        strip = lambda d: {k: v for k, v in d.items() if k != 'name'}  # noqa: E731
        self.conns, self.points = {}, {}
        for d in w['conns']:
            c = old_c.get(d['id'])
            if c is not None and strip(c.d) == strip(d):
                c.d = d
                c.blocks = []
            else:
                c = Conn(d)
            self.conns[d['id']] = c
        for d in w['points']:
            p = old_p.get(d['id'])
            same = p is not None and strip(p.d) == strip(d) and self.conns.get(d['conn']) is old_c.get(d['conn'])
            if same:
                p.d = d
            else:
                p = Point(d, self.t)
            self.points[d['id']] = p
        for c in self.conns.values():
            self._blocks(c)
        if self.look and self.look['conn'] not in self.conns:
            self.look, self.seen = None, {}
        self.lines = []
        ports: dict = {}
        for c in self.conns.values():
            if c.rtu:
                ports.setdefault(c.d['com'], []).append(c)
            elif c.proto != 'mqtt':
                self.lines.append(Line([c]))
        self.lines += [Line(cs) for cs in ports.values()]
        for ln in self.lines:
            ln.free = self.t
            if ln.conns[0].rtu:
                ln.cfg = self._ser(ln.conns[0].d)

    @staticmethod
    def _ser(d):
        return d['baud'], d['parity'], d['stop']

    def _blocks(self, c):
        groups: dict = {}
        for p in self.points.values():
            if p.d['conn'] == c.d['id']:
                groups.setdefault((p.d['area'], p.d['period_ms']), []).append(p)
        c.blocks = []
        if c.proto in ('opcua', 'mqtt'):                                        # named data: one request (or none) for all points of a period
            by: dict = {} if groups else {1000 if c.proto == 'opcua' else 0: []}      # without points it connects too: to browse what is there
            for (_a, ms), ps in groups.items():
                by.setdefault(ms if c.proto == 'opcua' else 0, []).extend(ps)
            c.blocks = [Block(c, None, 0, len(ps), ms / 1000, ps, self.t) for ms, ps in sorted(by.items())]
            groups = {}
        for (area, period), ps in sorted(groups.items()):
            cap = 2000 if area in C.BIT_AREAS else 125
            ps.sort(key=lambda p: (p.d['addr'], C.regs_of(p.d['dtype'])))
            run = None
            for p in ps:
                a, n = p.d['addr'], C.regs_of(p.d['dtype'])
                if run and a <= run.addr + run.qty and max(run.addr + run.qty, a + n) - run.addr <= cap:
                    run.qty = max(run.qty, a + n - run.addr)
                    run.points.append(p)
                else:
                    run = Block(c, area, a, n, period / 1000, [p], self.t)
                    c.blocks.append(run)
        k = self.look
        if k and k['conn'] == c.d['id'] and c.proto in ('modbus_tcp', 'modbus_rtu'):
            b = Block(c, k['area'], k['addr'], k['qty'], 1.0, [], self.t)
            b.look = True
            c.blocks.append(b)
        if not c.blocks:
            c.state, c.err = 'idle', None
        elif c.state == 'idle':
            c.state = 'connecting'

    # ---------------- running ----------------
    def step(self, dt):
        """dt seconds later (the field has been stepped before)."""
        self.t = t = self.t + dt
        for c in self.conns.values():
            if c.proto == 'mqtt':
                N.step_mqtt(self, c)
        for ln in self.lines:
            ln.busy *= max(0.0, 1 - dt / 10)
            for _ in range(200):
                if ln.free > t:
                    break
                b = min((b for c in ln.conns for b in c.blocks if b.due <= t), key=lambda b: b.due, default=None)
                if b is None:
                    break
                start = max(ln.free, b.due)
                dur = self._read(ln, b)
                ln.free = start + dur
                ln.busy += dur / 10
                b.due = max(b.due + b.period, ln.free)
        self.up.step()

    def _frame(self, c, direction, data=b'', **info):
        if self.log:
            self.seq += 1
            self.frames.append({'n': self.seq, 't': round(self.t, 2), 'conn': c.d['id'], 'dir': direction, 'hex': C.hexs(data), **info})

    def watch(self, x):
        """Look at a range of registers ({conn, area, addr, qty}); None: stop."""
        old, self.look = self.look, None
        if isinstance(x, dict) and x.get('conn') in self.conns:
            area = x.get('area') if x.get('area') in C.AREAS else 'HR'
            self.look = {'conn': x['conn'], 'area': area, 'addr': _i(x.get('addr'), 0, 0, 65535), 'qty': _i(x.get('qty'), 20, 1, 125)}
        if self.look != old:
            self.seen = {}
            for cid in {k['conn'] for k in (old, self.look) if k}:
                if cid in self.conns:
                    self._blocks(self.conns[cid])

    def scan(self, cid):
        """Ask every station number on the serial port of a connection -> [{unit, state: ok | mixed}] of those that answer."""
        c = self.conns.get(cid)
        if c is None or not c.rtu:
            return []
        n: dict = {}
        for d in self.field.on_bus(c.d['com']):
            if d.power and (d.net.get('baud', 9600), d.net.get('parity', 'N'), d.net.get('stop', 1)) == self._ser(c.d):
                n[int(d.net.get('unit', 1))] = n.get(int(d.net.get('unit', 1)), 0) + 1
        return [{'unit': u, 'state': 'ok' if k == 1 else 'mixed'} for u, k in sorted(n.items())]

    def lookup(self, ok):
        """The first open connection that fits (fn(settings) -> bool)."""
        return next((c for c in self.conns.values() if (c.open or c.rtu) and c.state == 'online' and ok(c.d)), None)

    def _fail(self, c, err, b=None, hold=None):
        c.err = err
        c.errs += 1
        c.fails += 1
        c.open = False if err['code'] in ('unreachable', 'refused') else c.open
        c.state = 'offline' if c.fails >= OFFLINE_AFTER or err['code'] in ('unreachable', 'refused', 'port_cfg') else 'error'
        for x in (c.blocks if c.state == 'offline' or b is None else [b]):
            for p in x.points:
                p.bad(err)
            if x.look:
                self.seen = {**self.seen, 'err': err}
        wait = hold if hold is not None else RETRY_S if c.state == 'offline' else 0
        if wait:
            for x in c.blocks:
                x.due = max(x.due, self.t + wait)

    def _read(self, ln, b):
        """One request with its answer; -> how long the line was busy (s)."""
        c = b.conn
        d = c.d
        if c.proto == 'opcua':
            return N.read_ua(self, c, b)
        pdu = C.request_pdu(b.fc, b.addr, b.qty)
        tmo = d['timeout_ms'] / 1000
        if c.rtu:
            if self._ser(d) != ln.cfg:
                self._fail(c, {'code': 'port_cfg', 'com': d['com'], 'cfg': '{} {}8{}'.format(ln.cfg[0], ln.cfg[1], ln.cfg[2])})
                return 0.0
            bits = 1 + 8 + (d['parity'] != 'N') + d['stop']
            char = bits / d['baud']
            sent = 8 * char + 3.5 * char
            self._frame(c, 'tx', C.rtu_adu(d['unit'], pdu), fc=b.fc, addr=b.addr, qty=b.qty)
            here = [x for x in self.field.on_bus(d['com']) if x.power and (x.net.get('baud', 9600), x.net.get('parity', 'N'), x.net.get('stop', 1)) == ln.cfg
                    and int(x.net.get('unit', 1)) == d['unit']]
            if len(here) > 1:                                 # two devices with the same station number answer over each other
                c.polls += 1
                self._frame(c, 'err', code='crc')
                self._fail(c, {'code': 'crc'}, b)
                return sent + 0.05
            dev, delay = (here[0], here[0].delay) if here else (None, 0)
        else:
            if not c.open:
                up, dev = self.field.tcp(d['host'], d['port'])
                if not up or dev is None:
                    self._frame(c, 'err', code='refused' if up else 'unreachable')
                    self._fail(c, {'code': 'refused' if up else 'unreachable', 'host': d['host'] or '—', 'port': d['port']}, hold=RETRY_S)
                    return 0.05 if up else 3.0
                c.open = True
            up, dev = self.field.tcp(d['host'], d['port'])
            self.tid += 1
            self._frame(c, 'tx', C.tcp_adu(self.tid, d['unit'], pdu), fc=b.fc, addr=b.addr, qty=b.qty)
            sent, char = 0.0005, 0
            delay = dev.delay if dev is not None else 0
            if dev is not None and (dev.proto != 'modbus_tcp' or int(dev.net.get('unit', 1)) != d['unit']):
                dev = None
        c.polls += 1
        ans = dev.read(b.fc, b.addr, b.qty) if dev is not None else None
        if ans is None:
            self._frame(c, 'err', code='timeout', ms=d['timeout_ms'])
            self._fail(c, {'code': 'timeout', 'ms': d['timeout_ms']}, b)
            return sent + tmo
        ok, x = ans
        rp = C.response_pdu(b.fc, x) if ok == 'ok' else C.exception_pdu(b.fc, x)
        dur = sent + delay + ((len(rp) + 3) * char + 3.5 * char if c.rtu else 0.0005)
        self._frame(c, 'rx', C.rtu_adu(d['unit'], rp) if c.rtu else C.tcp_adu(self.tid, d['unit'], rp), fc=b.fc, ms=round(dur * 1000, 1), **({'exc': x} if ok == 'exc' else {}))
        c.ms = dur * 1000 if c.ms is None else c.ms + (dur * 1000 - c.ms) * 0.2
        c.fails, c.state = 0, 'online'
        if ok == 'exc':
            err = {'code': f'exc{x}'}
            c.errs += 1
            c.err = err
            if b.look:                                        # outside of what the device has: say so there, the connection is fine
                self.seen, c.err = {'err': err}, None
            elif len(b.points) > 1:                             # one bad address must not take its neighbours along: read them one by one
                c.blocks.remove(b)
                c.blocks += [Block(c, b.area, p.d['addr'], C.regs_of(p.d['dtype']), b.period, [p], self.t) for p in b.points]
            else:
                b.points[0].bad(err)
            return dur
        if b.look:
            self.seen = {'data': x, 't': self.t, 'err': None}
        for p in b.points:
            off = p.d['addr'] - b.addr
            if b.area in C.BIT_AREAS:
                data = bytes([0, (x[off // 8] >> (off % 8)) & 1])
                p.put(data, self.t)
            else:
                p.put(x[off * 2:(off + C.regs_of(p.d['dtype'])) * 2], self.t)
            if self.on_sample:
                self.on_sample(p)
        if not any(p.err for k in c.blocks for p in k.points):
            c.err = None
        return dur

    # ---------------- for the page ----------------
    def view(self, since=0):
        cs = {}
        for c in self.conns.values():
            ln = next((x for x in self.lines if c in x.conns), None)
            cs[c.d['id']] = {'state': c.state, 'err': err_text(c.err), 'polls': c.polls, 'errs': c.errs, 'ms': None if c.ms is None else round(c.ms, 1),
                             'load': round(min(1.0, ln.busy) * 100) if ln and c.rtu else None}
            if c.proto == 'mqtt':                                              # what is on the broker, as a client subscribed to # would see it
                cs[c.d['id']]['seen'] = {m['topic']: m['payload'] for m in self.field.last.get((c.d['host'], c.d['port']), {}).values()} if c.open else {}
        ps = {}
        for p in self.points.values():
            ps[p.d['id']] = {'v': p.value, 'x': p.x, 'q': p.quality(self.t), 'raw': p.raw if isinstance(p.raw, str) else C.hexs(p.raw), 'age': None if p.ts is None else round(self.t - p.ts, 1),
                             'gap': None if p.gap is None else round(p.gap, 2), 'err': err_text(p.err), 'n': p.n}
        fr = []
        for f in self.frames:
            if f['n'] > since:
                fr.append({**f, 'text': err_text({'host': self.conns[f['conn']].d.get('host') if f['conn'] in self.conns else '',
                                                  'port': self.conns[f['conn']].d.get('port') if f['conn'] in self.conns else '', **f})} if f.get('code') else f)
        look = None
        if self.look:
            x = self.seen.get('data')
            if x is not None and self.look['area'] in C.BIT_AREAS:
                x = bytes((x[i // 8] >> (i % 8)) & 1 for i in range(self.look['qty']))
            look = {**self.look, 'data': None if x is None else x.hex().upper(), 'err': err_text(self.seen.get('err'))}
        return {'look': look, 'up': self.up.view() if self.up.d else None, 't': round(self.t, 1), 'conns': cs, 'points': ps, 'frames': fr, 'seq': self.seq}
