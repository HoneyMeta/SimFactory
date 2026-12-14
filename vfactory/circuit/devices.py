"""Device models of the circuit simulator.

Every device has terminals ('COMP:TERM' nodes), drawable parts (for the schematic), contacts, and a small state machine.
The engine (engine.py) drives them in this order on every time interval h:

  emit(net)        add the elements of the current state to a network build (ac / dc / ohm)
  drive(ac, dc)    read the solved network (coil voltages, currents); constant until the next solve
  tnext()          seconds until the next discrete change under the current drive (pick-up, drop-out, fuse melt, timer...)
  adv(h)           phase 1: own dynamics only (armatures, timers, thermal state, motor speed)
  post(h)          phase 3: devices that follow other devices or the machine (speed relay, limit switches)
  sig()            switching signature: when it changes the network is solved again

Devices never read the state another device changed in the same phase, so the result does not depend on the order of the
device list. Contacts of one armature are a function of one boolean, so a changeover contact always breaks before it makes.
"""
from __future__ import annotations

import cmath
import math

from ..i18n import _tr

INF = float('inf')
A3 = cmath.exp(2j * math.pi / 3)
SQ3 = math.sqrt(3.0)

# Display names (translated where they are served: tr_obj / en.json)
TYPE_LABEL = {
    'supply3': '三相电源', 'supply_dc': '直流电源', 'switch': '电源开关', 'fuse': '熔断器', 'fr': '热继电器', 'contactor': '接触器',
    'relay': '中间继电器', 'timer': '时间继电器', 'current_relay': '欠电流继电器', 'speed_relay': '速度继电器', 'button': '按钮',
    'limit': '行程开关', 'selector': '转换开关', 'lamp': '指示灯', 'solenoid': '电磁铁', 'motor': '电动机', 'transformer': '控制变压器',
    'rectifier': '整流桥', 'resistor': '电阻', 'connector': '插接器', 'terminal': '端子排', 'plc': 'PLC', 'handle': '操作手柄',
}
# Textbook letter code -> GB/T 20939-2007 / GB/T 5094 letter code (common mapping; items marked review are to be checked)
STD_CODE = {
    'QS': ('QB', False), 'QF': ('QA', False), 'FU': ('FA', False), 'FR': ('BB', False), 'KM': ('QA', False), 'KA': ('KF', False),
    'KT': ('KF', False), 'KS': ('BS', False), 'KI': ('BE', True), 'SB': ('SF', False), 'SQ': ('BG', False), 'SA': ('SF', False),
    'HL': ('PG', False), 'EL': ('EA', False), 'M': ('MA', False), 'TC': ('TA', False), 'VC': ('TB', True), 'R': ('RA', False),
    'YA': ('MB', False), 'YC': ('MB', True), 'YB': ('MB', True), 'YV': ('MB', True), 'YH': ('MB', True), 'XP': ('XD', False),
    'XS': ('XD', False), 'X': ('XD', False), 'PLC': ('KF', True), 'GB': ('GB', False),
}


def std_code(cid, override=None):
    """Device id with the textbook letter code -> (new GB letter code id, review flag). 'KM1' -> ('QA1', False).
    override: the netlist's own 'std' field (wins)."""
    if override:
        return str(override), False
    cid = str(cid)
    head = cid.rstrip('0123456789')
    tail = cid[len(head):]
    for n in range(len(head), 0, -1):
        hit = STD_CODE.get(head[:n].upper())
        if hit and (n == len(head) or not head[n:].isalpha()):
            return hit[0] + head[n:] + tail, hit[1]
    return cid, True


def _f(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def _contact_spec(spec, default_kind='NO'):
    """'13-14:NO' | {'t': '13-14', 'kind': 'NO', ...} -> dict(name, a, b, kind, **extra)."""
    if isinstance(spec, str):
        t, _, k = spec.partition(':')
        d = {'t': t, 'kind': k or default_kind}
    else:
        d = dict(spec)
        d.setdefault('kind', default_kind)
    t = str(d['t'])
    a, _, b = t.partition('-')
    d.update(name=t, a=a, b=b, kind=str(d['kind']).upper())
    return d


def ac_y(vn, va, pf):
    """Admittance of an AC load: rated voltage vn, apparent power va, power factor pf (lagging)."""
    z = vn * vn / max(1e-6, va)
    phi = math.acos(max(0.0, min(1.0, pf)))
    return 1.0 / (z * complex(math.cos(phi), math.sin(phi)))


class Dev:
    cat = 'other'
    phase = 1
    operator = False
    defaults: dict = {}

    def __init__(self, ckt, d):
        self.ckt = ckt
        self.d = d
        self.id = str(d['id'])
        self.type = d['type']
        self.p = dict(self.defaults)
        self.p.update({k: v for k, v in (d.get('params') or {}).items() if v is not None})
        self.flt: dict = {}
        self.init()

    def init(self):
        pass

    def T(self, t):
        return f'{self.id}:{t}'

    # ---------------- topology ----------------
    def terms(self):
        out = []
        for pt in self.parts():
            for t in pt['terms']:
                if t not in out:
                    out.append(t)
        return out

    def parts(self):
        return []

    def contacts(self):
        return []

    def act(self, c):
        """Is the actuator of contact c operated?"""
        return False

    def closed(self, c):
        f = self.ckt.cf.get((self.id, c['name']))
        if f == 'no_close':
            return False
        if f == 'welded':
            return True
        return self.act(c) != (c['kind'] in ('NC', 'TNC'))

    def emit_contacts(self, net):
        for c in self.contacts():
            if self.closed(c):
                net.link(self.T(c['a']), self.T(c['b']))

    # ---------------- dynamics ----------------
    def emit(self, net):
        self.emit_contacts(net)

    def drive(self, ac, dc):
        pass

    def tnext(self):
        return INF

    def adv(self, h):
        pass

    def post(self, h):
        pass

    def sig(self):
        return None

    def value(self):
        return None

    def view(self):
        return {}

    def get(self, key):
        v = self.view()
        return v.get(key)

    def op(self, action, value=None, hold=None):
        return _tr('{id} 不能这样操作：{action}', id=self.id, action=action)

    def ops(self):
        """Operations the operating panel offers for this device."""
        return []


# ======================================================================= supplies
class Supply3(Dev):
    """Three-phase mains L1 L2 L3 N PE (TN-S: N and PE bonded to the reference node). Norton sources with a small internal resistance."""
    cat = 'supply'
    defaults = {'v': 380.0, 'f': 50.0, 'r': 0.05, 'on': True}

    def init(self):
        self.on = bool(self.p.get('on', True))

    def parts(self):
        return [{'name': 'main', 'sym': 'supply3', 'terms': ['L1', 'L2', 'L3', 'N', 'PE']}]

    def emit(self, net):
        net.link(self.T('N'), '0')
        net.link(self.T('PE'), '0')
        if not self.on:
            return
        r = max(1e-4, _f(self.p.get('r'), 0.05))
        vp = _f(self.p.get('v'), 380.0) / SQ3
        for k, (t, deg) in enumerate((('L1', 0.0), ('L2', -120.0), ('L3', 120.0))):
            if net.mode == 'ohm':
                continue
            net.y(self.T(t), '0', 1.0 / r)
            if net.mode == 'ac':
                net.isrc('0', self.T(t), cmath.rect(vp, math.radians(deg)) / r)

    def sig(self):
        return self.on

    def value(self):
        return self.on

    def view(self):
        return {'on': self.on}


class SupplyDC(Dev):
    cat = 'supply'
    defaults = {'v': 24.0, 'r': 0.2, 'on': True}

    def init(self):
        self.on = bool(self.p.get('on', True))

    def parts(self):
        return [{'name': 'main', 'sym': 'dcsrc', 'terms': ['+', '-']}]

    def emit(self, net):
        if not self.on or net.mode == 'ohm':
            return
        r = max(1e-3, _f(self.p.get('r'), 0.2))
        net.y(self.T('+'), self.T('-'), 1.0 / r)
        if net.mode == 'dc':
            net.isrc(self.T('-'), self.T('+'), _f(self.p.get('v'), 24.0) / r)

    def sig(self):
        return self.on

    def value(self):
        return self.on

    def view(self):
        return {'on': self.on}


# ======================================================================= switching and protection
class Thermal:
    """Thermal state H of an overload element: dH/dt = ((I/Ir)^2 - H)/tau heating, tau_cool when cooling; trips at H >= trip."""

    @staticmethod
    def step(H, m2, tau, tau_cool, h):
        t = tau if m2 > H else tau_cool
        return m2 + (H - m2) * math.exp(-h / max(1e-6, t))

    @staticmethod
    def time_to(H, m2, tau, trip):
        if m2 <= trip or H >= trip:
            return 0.0 if H >= trip else INF
        return -tau * math.log((m2 - trip) / (m2 - H))


class Switch(Dev):
    """QS disconnect / QF breaker (breaker=True: thermal + magnetic trip, reset by switching on again). poles 1..3.
    shunt: {vn: 110} adds a shunt trip coil C1-C2 (part 'shunt'): while it is energized (>= 70 % vn) the switch trips and cannot stay on
    (machine-tool interlocks: key switch, cabinet door switch)."""
    cat = 'protect'
    operator = True
    defaults = {'poles': 3, 'breaker': False, 'rating': 16.0, 'on': False, 'tau': 120.0, 'shunt': None}

    def init(self):
        self.on = bool(self.p.get('on'))
        self.H = 0.0
        self.i = 0.0
        self.mag_t = 0.0
        self.tripped = False
        self.vsh = 0.0

    def shunt(self):
        s = self.p.get('shunt')
        if not s:
            return None
        return s if isinstance(s, dict) else {'vn': 110.0}

    def shunt_vn(self):
        return max(1.0, _f((self.shunt() or {}).get('vn'), 110))

    def shunt_on(self):
        return self.shunt() is not None and self.vsh >= 0.7 * self.shunt_vn()

    def emit_shunt(self, net):
        if self.shunt() is None or self.flt.get('coil_open'):
            return
        vn = self.shunt_vn()
        y = ac_y(vn, 15.0, 0.4)
        net.y(self.T('C1'), self.T('C2'), y if net.mode == 'ac' else 1.0 / (abs(1.0 / y) * 0.2))

    def poles(self):
        n = max(1, min(4, int(_f(self.p.get('poles'), 3))))
        return [(str(2 * k + 1), str(2 * k + 2)) for k in range(n)]

    def parts(self):
        ts = [t for a, b in self.poles() for t in (a, b)]
        out = [{'name': 'main', 'sym': 'qf' if self.p.get('breaker') else 'qs', 'terms': ts, 'kind': 'switch'}]
        if self.shunt() is not None:
            out.append({'name': 'shunt', 'sym': 'shunt', 'terms': ['C1', 'C2'], 'kind': 'coil'})
        return out

    def contacts(self):
        return [{'name': f'{a}-{b}', 'a': a, 'b': b, 'kind': 'NO'} for a, b in self.poles()]

    def act(self, c):
        return self.on

    def emit(self, net):
        self.emit_shunt(net)
        if not self.p.get('breaker'):
            return self.emit_contacts(net)
        for k, c in enumerate(self.contacts()):
            if self.closed(c):
                if net.mode == 'ohm':
                    net.link(self.T(c['a']), self.T(c['b']))
                else:
                    net.y(self.T(c['a']), self.T(c['b']), 1.0 / 0.002, key=(self.id, k))

    def drive(self, ac, dc):
        if self.shunt() is not None:
            self.vsh = 0.0 if self.flt.get('coil_open') else math.hypot(abs(ac.vd(self.T('C1'), self.T('C2'))),
                                                                         abs(dc.vd(self.T('C1'), self.T('C2'))) if dc is not None else 0.0)
        if not self.p.get('breaker'):
            return
        self.i = max([math.hypot(abs(ac.ik((self.id, k))), abs(dc.ik((self.id, k)))) for k in range(len(self.poles()))] or [0.0])

    def tnext(self):
        if self.on and self.shunt_on():
            return 0.0
        if not self.p.get('breaker') or not self.on:
            return INF
        r = max(0.1, _f(self.p.get('rating'), 16))
        if self.i > 10 * r:
            return max(0.0, 0.005 - self.mag_t)
        return Thermal.time_to(self.H, (self.i / r) ** 2, _f(self.p.get('tau'), 120), 1.44)

    def adv(self, h):
        if self.on and self.shunt_on():
            self.on = False
            self.tripped = True
            self.ckt.ev('trip', dev=self.id, shunt=True)
            return
        if not self.p.get('breaker'):
            return
        r = max(0.1, _f(self.p.get('rating'), 16))
        m2 = (self.i / r) ** 2 if self.on else 0.0
        self.H = Thermal.step(self.H, m2, _f(self.p.get('tau'), 120), 30.0, h)
        self.mag_t = self.mag_t + h if (self.on and self.i > 10 * r) else 0.0
        if self.on and (self.H >= 1.44 - 1e-9 or self.mag_t >= 0.005 - 1e-9):
            self.on = False
            self.tripped = True
            self.ckt.ev('trip', dev=self.id, i=round(self.i, 1), magnetic=self.mag_t > 0)
            if self.i > 20 * r:
                self.ckt.safety('short_circuit', dev=self.id, i=round(self.i, 1))
            self.mag_t = 0.0

    def op(self, action, value=None, hold=None):
        if action in ('on', 'off', 'toggle'):
            self.on = (not self.on) if action == 'toggle' else action == 'on'
            if self.on:
                self.tripped = False
            return ''
        return super().op(action, value, hold)

    def ops(self):
        return ['on', 'off']

    def sig(self):
        return self.on

    def value(self):
        return self.on

    def view(self):
        v = {'on': self.on}
        if self.p.get('breaker'):
            v.update(tripped=self.tripped, i=round(self.i, 2))
        if self.shunt() is not None:
            v.update(shunt=self.shunt_on(), tripped=self.tripped)
        return v


class Fuse(Dev):
    """FU: poles 1 or 3; melts when I > 1.25 In for t = 300 / (I/In)^4 s (damage integrates, cools with 30 s)."""
    cat = 'protect'
    defaults = {'poles': 1, 'rating': 10.0, 'r': 0.005}

    def init(self):
        n = max(1, min(3, int(_f(self.p.get('poles'), 1))))
        self.np = n
        self.D = [0.0] * n
        self.blown = [False] * n
        self.i = [0.0] * n

    def pole_terms(self):
        return [(str(2 * k + 1), str(2 * k + 2)) for k in range(self.np)]

    def parts(self):
        ts = [t for a, b in self.pole_terms() for t in (a, b)]
        return [{'name': 'main', 'sym': 'fuse', 'terms': ts}]

    def intact(self, k):
        return not self.blown[k] and k not in (self.flt.get('fuse_blown') or ())

    def emit(self, net):
        r = max(1e-4, _f(self.p.get('r'), 0.005))
        for k, (a, b) in enumerate(self.pole_terms()):
            if self.intact(k):
                net.y(self.T(a), self.T(b), 1.0 / r, key=(self.id, k))

    def drive(self, ac, dc):
        for k in range(self.np):
            self.i[k] = math.hypot(abs(ac.ik((self.id, k))), abs(dc.ik((self.id, k))))

    def _melt_t(self, i):
        m = i / max(1e-3, _f(self.p.get('rating'), 10))
        return 300.0 / m ** 4 if m > 1.25 else INF

    def tnext(self):
        t = INF
        for k in range(self.np):
            if self.intact(k):
                tm = self._melt_t(self.i[k])
                if tm < INF:
                    t = min(t, max(0.0, (1.0 - self.D[k]) * tm))
        return t

    def adv(self, h):
        In = max(1e-3, _f(self.p.get('rating'), 10))
        for k in range(self.np):
            if not self.intact(k):
                continue
            tm = self._melt_t(self.i[k])
            if tm < INF:
                self.D[k] += h / tm
            else:
                self.D[k] *= math.exp(-h / 30.0)
            if self.D[k] >= 1.0 - 1e-9:
                self.blown[k] = True
                a, b = self.pole_terms()[k]
                self.ckt.ev('fuse_blown', dev=self.id, pole=f'{a}-{b}', i=round(self.i[k], 1))
                if self.i[k] > 20 * In:
                    self.ckt.safety('short_circuit', dev=self.id, i=round(self.i[k], 1))

    def replace(self):
        self.blown = [False] * self.np
        self.D = [0.0] * self.np

    def sig(self):
        return tuple(self.intact(k) for k in range(self.np))

    def value(self):
        return any(not self.intact(k) for k in range(self.np))

    def view(self):
        return {'blown': [f'{a}-{b}' for k, (a, b) in enumerate(self.pole_terms()) if not self.intact(k)], 'i': [round(x, 2) for x in self.i]}


class FR(Dev):
    """Thermal overload relay: heater poles 1-2 3-4 5-6 in the main circuit, NC 95-96, NO 97-98; trips at 1.2 x setting
    (thermal time constant tau, class 10 like), manual reset once cooled."""
    cat = 'protect'
    operator = True
    defaults = {'poles': 3, 'setting': 8.0, 'tau': 120.0, 'r': 0.01}

    def init(self):
        self.np = 2 if int(_f(self.p.get('poles'), 3)) == 2 else 3
        self.H = 0.0
        self.tripped = False
        self.i = 0.0

    def pole_terms(self):
        return [(str(2 * k + 1), str(2 * k + 2)) for k in range(self.np)]

    def parts(self):
        ts = [t for a, b in self.pole_terms() for t in (a, b)]
        return [{'name': 'heater', 'sym': 'fr', 'terms': ts, 'kind': 'heater'},
                {'name': '95-96', 'sym': 'fr_nc', 'terms': ['95', '96'], 'kind': 'NC'},
                {'name': '97-98', 'sym': 'fr_no', 'terms': ['97', '98'], 'kind': 'NO'}]

    def contacts(self):
        return [{'name': '95-96', 'a': '95', 'b': '96', 'kind': 'NC'}, {'name': '97-98', 'a': '97', 'b': '98', 'kind': 'NO'}]

    def act(self, c):
        return self.tripped

    def setting(self):
        s = max(0.05, _f(self.p.get('setting'), 8))
        return s * _f(self.flt.get('fr_low'), 1.0) if self.flt.get('fr_low') else s

    def emit(self, net):
        self.emit_contacts(net)
        r = max(1e-4, _f(self.p.get('r'), 0.01))
        for k, (a, b) in enumerate(self.pole_terms()):
            net.y(self.T(a), self.T(b), 1.0 / r, key=(self.id, k))

    def drive(self, ac, dc):
        self.i = max([math.hypot(abs(ac.ik((self.id, k))), abs(dc.ik((self.id, k)))) for k in range(self.np)] or [0.0])

    def tnext(self):
        if self.tripped:
            return INF
        return Thermal.time_to(self.H, (self.i / self.setting()) ** 2, _f(self.p.get('tau'), 120), 1.44)

    def adv(self, h):
        self.H = Thermal.step(self.H, (self.i / self.setting()) ** 2, _f(self.p.get('tau'), 120), 30.0, h)
        if not self.tripped and self.H >= 1.44 - 1e-9:
            self.tripped = True
            self.ckt.ev('trip', dev=self.id, i=round(self.i, 2), setting=round(self.setting(), 2))

    def reset(self):
        if not self.tripped:
            return ''
        if self.H > 1.0:
            return _tr('{id} 还没冷却，稍后再复位', id=self.id)
        self.tripped = False
        return ''

    def op(self, action, value=None, hold=None):
        if action == 'reset':
            return self.reset()
        return super().op(action, value, hold)

    def ops(self):
        return ['reset']

    def sig(self):
        return self.tripped

    def value(self):
        return self.tripped

    def view(self):
        return {'tripped': self.tripped, 'heat': round(self.H / 1.44, 3), 'i': round(self.i, 2), 'setting': round(self.setting(), 2)}


# ======================================================================= coils: contactor, relay, timer, current relay
class Coil(Dev):
    """Armature driven by coil A1-A2. Picks up at >= 75 % of the rated voltage after t_pick (20 ms), drops out below 50 % after t_drop (10 ms).
    'push' presses the armature by hand (testing with the power off)."""
    cat = 'relay'
    defaults = {'vn': 110.0, 'supply': 'ac', 'va': 10.0, 'pf': 0.35, 'w': 5.0, 't_pick': 0.02, 't_drop': 0.01, 'contacts': None}
    default_contacts = ['13-14:NO', '21-22:NC']
    coil_sym = 'coil'

    def init(self):
        self.pos = False
        self.want = False
        self.ct = 0.0
        self.push = False
        self.vc = 0.0
        self.ic = 0.0
        self.has_coil = True
        self._cs = [_contact_spec(c) for c in (self.p.get('contacts') or self.default_contacts)]

    def dc_coil(self):
        return str(self.p.get('supply') or 'ac').lower() == 'dc'

    def coil_parts(self):
        return [{'name': 'coil', 'sym': self.coil_sym, 'terms': ['A1', 'A2'], 'kind': 'coil'}]

    def contact_sym(self, c):
        return {'NO': 'no', 'NC': 'nc'}.get(c['kind'], 'no')

    def parts(self):
        return self.coil_parts() + [{'name': c['name'], 'sym': self.contact_sym(c), 'terms': [c['a'], c['b']], 'kind': c['kind']} for c in self._cs]

    def contacts(self):
        return self._cs

    def armature(self):
        return self.pos or self.push

    def act(self, c):
        return self.armature()

    def coil_y(self, mode):
        vn = max(1.0, _f(self.p.get('vn'), 110))
        if self.dc_coil():
            r = vn * vn / max(0.1, _f(self.p.get('w'), 5))
            return 1.0 / r
        if mode == 'ac':
            return ac_y(vn, _f(self.p.get('va'), 10), _f(self.p.get('pf'), 0.35))
        return 1.0 / (abs(1.0 / ac_y(vn, _f(self.p.get('va'), 10), _f(self.p.get('pf'), 0.35))) * 0.2)     # DC resistance of an AC coil

    def emit(self, net):
        self.emit_contacts(net)
        self.has_coil = not self.flt.get('coil_open')
        if self.has_coil:
            net.y(self.T('A1'), self.T('A2'), self.coil_y(net.mode), key=(self.id, 'coil'))

    def coil_drive(self, ac, dc):
        if not self.has_coil:
            self.vc = self.ic = 0.0
            return
        net = dc if self.dc_coil() else ac
        self.vc = abs(net.vd(self.T('A1'), self.T('A2')))
        self.ic = abs(net.ik((self.id, 'coil')))

    def drive(self, ac, dc):
        self.coil_drive(ac, dc)
        vn = max(1.0, _f(self.p.get('vn'), 110))
        self.want = self.vc >= (0.5 if self.pos else 0.75) * vn

    def tnext(self):
        if self.want != self.pos:
            return max(0.0, _f(self.p.get('t_pick' if self.want else 't_drop'), 0.02) - self.ct)
        return INF

    def adv(self, h):
        if self.want != self.pos:
            self.ct += h
            if self.ct >= _f(self.p.get('t_pick' if self.want else 't_drop'), 0.02) - 1e-9:
                self.pos = self.want
                self.ct = 0.0
        else:
            self.ct = 0.0

    def op(self, action, value=None, hold=None):
        if action in ('push', 'release_push'):
            self.push = action == 'push'
            return ''
        return super().op(action, value, hold)

    def sig(self):
        return self.armature()

    def value(self):
        return self.armature()

    def view(self):
        return {'on': self.armature(), 'v': round(self.vc, 1), 'push': self.push}


class Contactor(Coil):
    """KM: coil A1-A2, main poles 1-2 3-4 5-6 (NO), auxiliary contacts (default 13-14 NO, 21-22 NC).
    split: True draws the main poles one by one (parts '1-2', '3-4', '5-6'), for poles that sit in different circuits
    (a braking contactor that switches a transformer and the DC to the motor)."""
    defaults = {**Coil.defaults, 'main': True, 'va': 12.0, 'split': False}

    def init(self):
        super().init()
        if self.p.get('main', True):
            self._cs = [_contact_spec(f'{a}-{b}:NO') | {'main': True} for a, b in (('1', '2'), ('3', '4'), ('5', '6'))] + self._cs

    def parts(self):
        out = self.coil_parts()
        main = [c for c in self._cs if c.get('main')]
        if main and self.p.get('split'):
            out += [{'name': c['name'], 'sym': 'km', 'terms': [c['a'], c['b']], 'kind': 'main'} for c in main]
        elif main:
            out.append({'name': 'main', 'sym': 'km', 'terms': [t for c in main for t in (c['a'], c['b'])], 'kind': 'main'})
        out += [{'name': c['name'], 'sym': self.contact_sym(c), 'terms': [c['a'], c['b']], 'kind': c['kind']} for c in self._cs if not c.get('main')]
        return out


class Relay(Coil):
    """KA intermediate relay."""


class Timer(Coil):
    """KT: on-delay (mode on) or off-delay (mode off); contacts kinds NO/NC (instantaneous) and TNO/TNC (timed)."""
    defaults = {**Coil.defaults, 'mode': 'on', 'delay': 3.0}
    default_contacts = ['15-16:TNC', '17-18:TNO']

    def init(self):
        super().init()
        self.timed = False
        self.el = 0.0

    @property
    def coil_sym(self):
        return 'coil_toff' if self.off_delay() else 'coil_ton'

    def off_delay(self):
        return str(self.p.get('mode') or 'on').lower().startswith('off')

    def contact_sym(self, c):
        if c['kind'] in ('TNO', 'TNC'):
            return ('tno_' if c['kind'] == 'TNO' else 'tnc_') + ('off' if self.off_delay() else 'on')
        return super().contact_sym(c)

    def act(self, c):
        return self.timed if c['kind'] in ('TNO', 'TNC') else self.armature()

    def delay(self):
        return max(0.0, _f(self.p.get('delay'), 3.0))

    def tnext(self):
        t = super().tnext()
        a = self.armature()
        if not self.off_delay() and a and not self.timed:
            t = min(t, max(0.0, self.delay() - self.el))
        if self.off_delay() and not a and self.timed:
            t = min(t, max(0.0, self.delay() - self.el))
        return t

    def adv(self, h):
        a = self.armature()
        if self.off_delay():
            if a:
                self.timed, self.el = True, 0.0
            elif self.timed:
                self.el += h
                if self.el >= self.delay() - 1e-9:
                    self.timed, self.el = False, 0.0
        else:
            if a and not self.timed:
                self.el += h
                if self.el >= self.delay() - 1e-9:
                    self.timed = True
            elif not a:
                self.timed, self.el = False, 0.0
        super().adv(h)
        if self.off_delay() and self.armature():
            self.timed, self.el = True, 0.0

    def sig(self):
        return (self.armature(), self.timed)

    def view(self):
        return {**super().view(), 'timed': self.timed, 'el': round(self.el, 2), 'delay': self.delay()}


class CurrentRelay(Coil):
    """KI under-current relay: low-impedance coil in series with the load; picks up when I >= i_pick, drops out below i_drop."""
    defaults = {**Coil.defaults, 'i_pick': 0.5, 'i_drop': 0.3, 'r': 0.5, 'supply': 'dc'}
    default_contacts = ['13-14:NO']
    coil_sym = 'coil_i'

    def coil_y(self, mode):
        return 1.0 / max(1e-3, _f(self.p.get('r'), 0.5))

    def drive(self, ac, dc):
        self.ic = math.hypot(abs(ac.ik((self.id, 'coil'))), abs(dc.ik((self.id, 'coil')))) if self.has_coil else 0.0
        self.vc = 0.0
        self.want = self.ic >= _f(self.p.get('i_drop' if self.pos else 'i_pick'), 0.5)

    def view(self):
        return {'on': self.armature(), 'i': round(self.ic, 3)}


# ======================================================================= speed relay
class SpeedRelay(Dev):
    """KS: contacts driven by the speed of a motor or shaft ('src'). dir fwd/rev; closes above on_rpm, opens below off_rpm."""
    cat = 'relay'
    phase = 3
    defaults = {'src': '', 'on_rpm': 120.0, 'off_rpm': 100.0, 'contacts': None}

    def init(self):
        self._cs = [_contact_spec(c) for c in (self.p.get('contacts') or [{'t': '1-2', 'kind': 'NO', 'dir': 'fwd'}, {'t': '3-4', 'kind': 'NO', 'dir': 'rev'}])]
        self.fwd = self.rev = False

    def parts(self):
        return [{'name': c['name'], 'sym': 'ks_' + ('nc' if c['kind'] == 'NC' else 'no'), 'terms': [c['a'], c['b']], 'kind': c['kind'], 'dir': c.get('dir', 'fwd')}
                for c in self._cs]

    def contacts(self):
        return self._cs

    def act(self, c):
        return self.rev if c.get('dir') == 'rev' else self.fwd

    def rpm(self):
        return self.ckt.speed_of(self.p.get('src'))

    def post(self, h):
        n = self.rpm()
        on, off = _f(self.p.get('on_rpm'), 120), _f(self.p.get('off_rpm'), 100)
        self.fwd = n >= (off if self.fwd else on)
        self.rev = -n >= (off if self.rev else on)

    def sig(self):
        return (self.fwd, self.rev)

    def value(self):
        return self.fwd or self.rev

    def view(self):
        return {'fwd': self.fwd, 'rev': self.rev, 'rpm': round(self.rpm(), 1)}


# ======================================================================= operator devices
class Button(Dev):
    """SB: kind no (13-14) / nc (11-12) / combo (NO 13-14 + NC 21-22) / estop (mushroom, latching, NC 11-12; turn to reset)."""
    cat = 'operator'
    operator = True
    defaults = {'kind': 'no', 'color': 'green', 'contacts': None}

    def init(self):
        k = str(self.p.get('kind') or 'no').lower()
        dflt = {'no': ['13-14:NO'], 'nc': ['11-12:NC'], 'combo': ['13-14:NO', '21-22:NC'], 'estop': ['11-12:NC']}.get(k, ['13-14:NO'])
        self._cs = [_contact_spec(c) for c in (self.p.get('contacts') or dflt)]
        self.kind = k
        self.pressed = False
        self.until = None

    def parts(self):
        sym = lambda c: ('estop' if self.kind == 'estop' else 'pb_' + ('nc' if c['kind'] == 'NC' else 'no'))  # noqa: E731
        return [{'name': c['name'], 'sym': sym(c), 'terms': [c['a'], c['b']], 'kind': c['kind']} for c in self._cs]

    def contacts(self):
        return self._cs

    def act(self, c):
        return self.pressed

    def tnext(self):
        if self.until is not None:
            return max(0.0, self.until - self.ckt.t)
        return INF

    def adv(self, h):
        if self.until is not None and self.ckt.t + h >= self.until - 1e-9:
            self.pressed = False
            self.until = None

    def op(self, action, value=None, hold=None):
        if action == 'press':
            self.pressed = True
            self.until = None if (self.kind == 'estop' or hold is None) else self.ckt.t + max(0.0, _f(hold, 0.3))
            return ''
        if action in ('release', 'reset'):
            self.pressed = False
            self.until = None
            return ''
        if action == 'toggle':
            self.pressed = not self.pressed
            self.until = None
            return ''
        return super().op(action, value, hold)

    def ops(self):
        return ['press', 'release'] if self.kind != 'estop' else ['press', 'reset']

    def sig(self):
        return self.pressed

    def value(self):
        return self.pressed

    def view(self):
        return {'pressed': self.pressed, 'kind': self.kind, 'color': self.p.get('color')}


class Limit(Dev):
    """SQ limit / position switch. Actuated by the machine ('act': {axis, at, band} | {axis, ge|le} | {dev, pos: [...]} | {mech, state}) or by hand
    (no 'act': doors, guards; operations actuate / release / toggle). Fault sq_misaligned: the machine no longer reaches it.
    'transit' (s): snap-action changeover, break before make: while it moves all its contacts are open (a change-speed jog
    switch must not leave the contactor it pulsed latched through its own holding contact).
    A contact can carry its own 'act' ({t: '11-12', kind: NC, act: {axis: ARM, ge: 590}}): one switch whose contacts are
    operated by different positions (a combined up / down limit switch, a drum switch)."""
    cat = 'operator'
    phase = 3
    defaults = {'act': None, 'contacts': None, 'normally': False, 'transit': 0.0, 'guard': False}     # guard: a guard-door switch (7.0 S11)

    def init(self):
        self._cs = [_contact_spec(c) for c in (self.p.get('contacts') or ['13-14:NO', '11-12:NC'])]
        self.manual = bool(self.p.get('normally'))
        self.on = self.manual
        self.operator = not self.p.get('act')
        self.tr = None                                   # end of a break-before-make transit
        self.cact = {}                                   # contacts with an 'act' of their own: name -> operated

    def _set(self, on):
        on = bool(on)
        if on != self.on and _f(self.p.get('transit'), 0.0) > 0 and self.ckt is not None:
            self.tr = self.ckt.t + _f(self.p.get('transit'), 0.0)
        self.on = on

    def closed(self, c):
        if self.tr is not None and self.ckt.cf.get((self.id, c['name'])) != 'welded':
            return False
        return super().closed(c)

    def tnext(self):
        return max(0.0, self.tr - self.ckt.t) if self.tr is not None else INF

    def parts(self):
        return [{'name': c['name'], 'sym': 'sq_' + ('nc' if c['kind'] == 'NC' else 'no'), 'terms': [c['a'], c['b']], 'kind': c['kind']} for c in self._cs]

    def contacts(self):
        return self._cs

    def act(self, c):
        if c['name'] in self.cact:
            return self.cact[c['name']]
        return self.on

    def sense(self):
        a = self.p.get('act')
        if not a:
            self._set(self.manual)
        else:
            self._set(False if self.flt.get('sq_misaligned') else bool(self.ckt.mech_actuates(a)))
        for c in self._cs:
            if c.get('act') is not None:
                self.cact[c['name']] = not self.flt.get('sq_misaligned') and bool(self.ckt.mech_actuates(c['act']))

    def emit(self, net):
        if self.ckt is not None:
            self.sense()                                 # the machine position (or the cabinet door) as it is now, also before the first step
        self.emit_contacts(net)

    def post(self, h):
        if self.tr is not None and self.ckt.t + h >= self.tr - 1e-9:
            self.tr = None
        self.sense()

    def op(self, action, value=None, hold=None):
        if self.p.get('act'):
            return _tr('{id} 由机床的机械位置带动，不能直接操作', id=self.id)
        if action in ('actuate', 'press', 'close'):
            self.manual = True
        elif action in ('release', 'open'):
            self.manual = False
        elif action == 'toggle':
            self.manual = not self.manual
        else:
            return super().op(action, value, hold)
        self._set(self.manual)
        return ''

    def ops(self):
        return [] if self.p.get('act') else ['actuate', 'release']

    def sig(self):
        return (self.on, self.tr is not None, tuple(sorted(self.cact.items())))

    def value(self):
        return self.on

    def view(self):
        return {'on': self.on, **({'contacts': dict(self.cact)} if self.cact else {})}


class Sensor(Dev):
    """B: a field signal for a PLC input (the PLC I/O diagram, iodiagram.py).
    wires 3: proximity / photoelectric sensor BN (+24 V) BU (0 V) BK (output); out pnp switches BK to BN, npn switches BK to BU,
    only while it gets >= v_min between BN and BU (it draws about 10 mA itself).
    wires 2: two-wire sensor (magnetic cylinder switch) in series with the PLC input, BN to the plus side: on ~r_on2, off a leakage
    current of i_leak (a few volts stay on the input).
    wires 0: a potential-free contact (contact '13-14:NO'; sym no | sq | fr | ks picks the drawing: plain, position switch,
    thermal overload, rotation monitor).
    on: the sensor sees its target / the contact is actuated (nc: the output works the other way round).
    Operated by hand (actuate / release) unless linked: the PLC I/O diagram sets it from the control cell."""
    cat = 'operator'
    defaults = {'wires': 3, 'out': 'pnp', 'nc': False, 'contact': '13-14:NO', 'sym': 'no', 'linked': False, 'r_on': 2.0, 'r_self': 2400.0,
                'r_on2': 300.0, 'i_leak': 0.001, 'v_min': 10.0}

    def init(self):
        self.on = False
        self.powered = False
        self.w = int(_f(self.p.get('wires'), 3))
        self.w = self.w if self.w in (0, 2, 3) else 3
        self.npn = str(self.p.get('out') or 'pnp').lower() == 'npn'
        self.operator = not self.p.get('linked')
        self._cs = [_contact_spec(self.p.get('contact') or '13-14:NO')] if self.w == 0 else []

    def parts(self):
        if self.w == 0:
            c = self._cs[0]
            k = 'nc' if c['kind'] == 'NC' else 'no'
            s = str(self.p.get('sym') or 'no')
            return [{'name': c['name'], 'sym': k if s not in ('sq', 'fr', 'ks') else f'{s}_{k}', 'terms': [c['a'], c['b']], 'kind': c['kind']}]
        kind = 'NC' if self.p.get('nc') else 'NO'
        if self.w == 2:
            return [{'name': 'main', 'sym': 'bs2', 'terms': ['BU', 'BN'] if self.npn else ['BN', 'BU'], 'kind': kind}]
        return [{'name': 'main', 'sym': 'bs3', 'terms': ['BN', 'BK', 'BU'], 'kind': kind, 'out': 'npn' if self.npn else 'pnp'}]

    def contacts(self):
        return self._cs

    def act(self, c):
        return self.on

    def conducts(self):
        """The output is switched on (wires 0: the contact is closed)."""
        if self.w == 0:
            return self.closed(self._cs[0]) if self.ckt is not None else self.on != (self._cs[0]['kind'] == 'NC')
        w = self.flt.get('wrong')
        return self.on != bool(w['nc'] if w else self.p.get('nc'))

    def emit(self, net):
        if self.w == 0:
            self.emit_contacts(net)
            return
        if net.mode == 'ohm':                            # electronics: the ohm meter sees an open circuit
            return
        bn, bu = self.T('BN'), self.T('BU')
        if self.w == 2:
            r = _f(self.p.get('r_on2'), 300) if self.conducts() else 24.0 / max(1e-6, _f(self.p.get('i_leak'), 0.001))
            net.y(bn, bu, 1.0 / max(1.0, r))
            return
        net.y(bn, bu, 1.0 / max(10.0, _f(self.p.get('r_self'), 2400)))
        if self.powered and self.conducts():
            npn = self.flt['wrong']['npn'] if self.flt.get('wrong') else self.npn
            net.y(self.T('BK'), bu if npn else bn, 1.0 / max(0.01, _f(self.p.get('r_on'), 2)))

    def drive(self, ac, dc):
        if self.w == 3:
            v = dc.vd(self.T('BN'), self.T('BU')) if dc is not None else 0.0
            self.powered = v >= _f(self.p.get('v_min'), 10)

    def op(self, action, value=None, hold=None):
        if self.p.get('linked'):
            return _tr('{id} 跟着控制单元里的设备动作，在单元里操作它', id=self.id)
        if action in ('actuate', 'press', 'close'):
            self.on = True
        elif action in ('release', 'open'):
            self.on = False
        elif action == 'toggle':
            self.on = not self.on
        else:
            return super().op(action, value, hold)
        return ''

    def ops(self):
        return [] if self.p.get('linked') else ['actuate', 'release']

    def sig(self):
        return (self.on, self.powered)

    def value(self):
        return self.conducts()

    def view(self):
        v = {'on': self.on, 'out': self.conducts(), 'wires': self.w}
        if self.w == 3:
            v['powered'] = self.powered
        return v


class Selector(Dev):
    """SA selector / cross switch / handle with a cam table: positions, contacts [{t: '1-2', on: [positions]}];
    'spring': {position: return_to} for positions that spring back when released."""
    cat = 'operator'
    operator = True
    defaults = {'positions': ['0', '1'], 'pos': None, 'contacts': None, 'spring': None, 'style': 'knob'}

    def init(self):
        self.positions = [str(x) for x in (self.p.get('positions') or ['0', '1'])]
        self.pos = str(self.p.get('pos') if self.p.get('pos') is not None else self.positions[0])
        self._cs = [_contact_spec(c) for c in (self.p.get('contacts') or [{'t': '1-2', 'on': self.positions[1:]}])]
        self.until = None

    def parts(self):
        return [{'name': c['name'], 'sym': 'sa', 'terms': [c['a'], c['b']], 'kind': 'NO', 'on': [str(x) for x in c.get('on') or []]} for c in self._cs]

    def contacts(self):
        return self._cs

    def act(self, c):
        return self.pos in [str(x) for x in c.get('on') or []]

    def tnext(self):
        return max(0.0, self.until - self.ckt.t) if self.until is not None else INF

    def adv(self, h):
        if self.until is not None and self.ckt.t + h >= self.until - 1e-9:
            back = (self.p.get('spring') or {}).get(self.pos)
            if back is not None:
                self.pos = str(back)
            self.until = None

    def op(self, action, value=None, hold=None):
        if action in ('select', 'set'):
            v = str(value)
            if v not in self.positions:
                return _tr('{id} 没有档位 {v}（可选：{all}）', id=self.id, v=v, all=_tr('、').join(self.positions))
            self.pos = v
            sp = self.p.get('spring') or {}
            self.until = (self.ckt.t + max(0.0, _f(hold, 0.3))) if (v in sp and hold is not None) else None
            return ''
        if action in ('next', 'prev'):
            i = self.positions.index(self.pos) if self.pos in self.positions else 0
            i = min(len(self.positions) - 1, i + 1) if action == 'next' else max(0, i - 1)
            return self.op('select', self.positions[i])
        if action == 'release':
            back = (self.p.get('spring') or {}).get(self.pos)
            if back is not None:
                self.pos = str(back)
            self.until = None
            return ''
        return super().op(action, value, hold)

    def ops(self):
        return ['select']

    def sig(self):
        return self.pos

    def value(self):
        return self.pos

    def view(self):
        return {'pos': self.pos, 'positions': self.positions}


class Handle(Selector):
    """Mechanical handle or lever (feed handle, spindle lever, change-speed lever): positions only, no contacts of its own.
    Position switches read it ({dev, pos} in their 'act'), the mechanics too (dir_by).
    'stops': [{when: <act spec>, to: position}]: a dog on the machine knocks the handle back (usually to the middle) when
    `when` becomes true, e.g. the table reaching the end of its travel."""
    defaults = {'positions': ['0', '1'], 'pos': None, 'spring': None, 'style': 'handle', 'stops': None}

    def init(self):
        super().init()
        self._cs = []

    def parts(self):
        return []

    def adv(self, h):
        super().adv(h)
        for s in self.p.get('stops') or ():
            to = str(s.get('to', self.positions[0]))
            if self.pos != to and to in self.positions and self.ckt.mech_actuates(s.get('when')):
                self.pos = to
                self.until = None
                self.ckt.ev('operate', dev=self.id, action='select', value=to, actor='machine')
                break


# ======================================================================= loads
class Lamp(Dev):
    """HL indicator / EL lighting: lit at >= 60 % of the rated voltage. Cold resistance (ohm meter) = hot / 8."""
    cat = 'load'
    defaults = {'vn': 6.0, 'w': 2.0, 'color': 'green'}

    def init(self):
        self.v = 0.0
        self.lit = False

    def parts(self):
        return [{'name': 'main', 'sym': 'lamp', 'terms': ['1', '2']}]

    def emit(self, net):
        if self.flt.get('load_open'):
            return
        vn = max(0.5, _f(self.p.get('vn'), 6))
        r = vn * vn / max(0.05, _f(self.p.get('w'), 2))
        net.y(self.T('1'), self.T('2'), 1.0 / (r / 8 if net.mode == 'ohm' else r))

    def drive(self, ac, dc):
        va = abs(ac.vd(self.T('1'), self.T('2')))
        vd = abs(dc.vd(self.T('1'), self.T('2'))) if dc is not None else 0.0
        self.v = math.hypot(va, vd)
        self.lit = not self.flt.get('load_open') and self.v >= 0.6 * max(0.5, _f(self.p.get('vn'), 6))

    def value(self):
        return self.lit

    def view(self):
        return {'lit': self.lit, 'v': round(self.v, 1), 'color': self.p.get('color')}


class Solenoid(Coil):
    """YA electromagnet, YC clutch, YB brake, YV valve, YH chuck (role): a coil load energized at >= 65 % (holds down to 40 %)."""
    cat = 'load'
    defaults = {**Coil.defaults, 'role': 'magnet', 'vn': 110.0, 'va': 20.0, 'pf': 0.4, 'w': 20.0, 't_pick': 0.03, 't_drop': 0.02}
    default_contacts: list = []

    def init(self):
        super().init()
        self._cs = []

    def parts(self):
        return [{'name': 'coil', 'sym': {'clutch': 'yc', 'brake': 'yb', 'valve': 'yv', 'chuck': 'yh'}.get(str(self.p.get('role')), 'ya'),
                 'terms': ['1', '2'], 'kind': 'load'}]

    def emit(self, net):
        self.has_coil = not (self.flt.get('load_open') or self.flt.get('coil_open'))
        if self.has_coil:
            net.y(self.T('1'), self.T('2'), self.coil_y(net.mode), key=(self.id, 'coil'))

    def coil_drive(self, ac, dc):
        if not self.has_coil:
            self.vc = self.ic = 0.0
            return
        self.vc = abs((dc if self.dc_coil() else ac).vd(self.T('1'), self.T('2')))

    def drive(self, ac, dc):
        self.coil_drive(ac, dc)
        vn = max(1.0, _f(self.p.get('vn'), 110))
        self.want = self.vc >= (0.4 if self.pos else 0.65) * vn

    def sig(self):
        return None                    # energizing a solenoid does not change the network

    def view(self):
        return {'on': self.armature(), 'v': round(self.vc, 1), 'role': self.p.get('role')}


class Resistor(Dev):
    cat = 'passive'
    defaults = {'ohm': 100.0}

    def parts(self):
        return [{'name': 'main', 'sym': 'res', 'terms': ['1', '2']}]

    def emit(self, net):
        net.y(self.T('1'), self.T('2'), 1.0 / max(1e-4, _f(self.p.get('ohm'), 100)))


# ======================================================================= motor
class Motor(Dev):
    """Three-phase induction motor. conn: Y | D (terminals U V W), YD (U1 V1 W1 U2 V2 W2, star-delta by external contactors),
    DYY (two-speed Dahlander: 1U 1V 1W low speed delta, 2U 2V 2W high speed double star with 1U 1V 1W shorted).
    Windings are impedances that depend on the speed (locked rotor current ist x rated at standstill). Torque factor from the
    positive / negative sequence of the winding voltages: direction, single phasing (a running motor keeps turning with high current,
    a stopped one only hums), plugging (reverse sequence brakes), DC injection braking (DC current in the windings)."""
    cat = 'load'
    defaults = {'conn': 'D', 'kw': 4.0, 'vn': 380.0, 'rpm': 1440.0, 'rpm_high': 2880.0, 'ist': 6.5, 'load': 0.6, 'tau': None, 'tau_coast': None,
                'r_dc': None}
    BUCKETS = (0.0, 0.3, 0.55, 0.75, 0.92, 1.0)

    def init(self):
        self.s = 0.0                 # rpm, signed (+ = forward: L1-L2-L3 on U-V-W)
        self.tgt = 0.0
        self.tau = 1.0
        self.mode = ''
        self.tf = 0.0
        self.single = False
        self.hum = False
        self.i_line = 0.0
        self.i_dc = 0.0
        self.vpos = 0.0
        self.bk = 0

    # windings: (name, a, b, phase index)
    def conn(self):
        return str(self.p.get('conn') or 'D').upper()

    def term_list(self):
        c = self.conn()
        if c == 'YD':
            return ['U1', 'V1', 'W1', 'U2', 'V2', 'W2']
        if c == 'DYY':
            return ['1U', '1V', '1W', '2U', '2V', '2W']
        return ['U', 'V', 'W']

    def windings(self):
        """Winding list; a motor lead opened by a fault ('motor_phase_open') is cut off from its terminal (internal floating node)."""
        c = self.conn()
        opn = self.open_terms()

        def T(t):
            return self.T('#o' + t) if t in opn else self.T(t)
        if c == 'Y':
            return [('U', T('U'), T('#S'), 0), ('V', T('V'), T('#S'), 1), ('W', T('W'), T('#S'), 2)]
        if c == 'YD':
            return [('U', T('U1'), T('U2'), 0), ('V', T('V1'), T('V2'), 1), ('W', T('W1'), T('W2'), 2)]
        if c == 'DYY':
            return [('U', T('1U'), T('2U'), 0), ('U', T('2U'), T('1V'), 0), ('V', T('1V'), T('2V'), 1), ('V', T('2V'), T('1W'), 1),
                    ('W', T('1W'), T('2W'), 2), ('W', T('2W'), T('1U'), 2)]
        return [('U', T('U'), T('V'), 0), ('V', T('V'), T('W'), 1), ('W', T('W'), T('U'), 2)]

    def parts(self):
        return [{'name': 'main', 'sym': 'motor6' if len(self.term_list()) == 6 else 'motor', 'terms': self.term_list()}]

    def i_rated(self):
        kw = max(0.05, _f(self.p.get('kw'), 4))
        return _f(self.p.get('i_n'), 0) or kw * 1000 / (SQ3 * _f(self.p.get('vn'), 380) * 0.76)

    def w_rated(self):
        """(winding rated voltage, winding rated current)."""
        vn, In = _f(self.p.get('vn'), 380), self.i_rated()
        c = self.conn()
        if c == 'Y':
            return vn / SQ3, In
        if c == 'DYY':
            return vn / 2, In / SQ3
        return vn, In / SQ3

    def n_full(self):
        return _f(self.p.get('rpm_high'), 2880) if self.mode == 'YY' else _f(self.p.get('rpm'), 1440)

    def taus(self):
        kw = max(0.05, _f(self.p.get('kw'), 4))
        return (_f(self.p.get('tau'), 0) or 0.25 + 0.06 * kw), (_f(self.p.get('tau_coast'), 0) or 1.2 + 0.25 * kw)

    def open_terms(self):
        out = set()
        tl = self.term_list()
        for x in self.flt.get('phase_open') or ():
            x = str(x).upper()
            if x in tl:
                out.add(x)
            elif x[:1] + '1' in tl:                      # 'V' on a six-lead motor: the line-side lead (V1 / 1V)
                out.add(x[:1] + '1')
            elif '1' + x[:1] in tl:
                out.add('1' + x[:1])
        return out

    def emit(self, net):
        vw, iw = self.w_rated()
        self._w = []
        x = self.BUCKETS[self.bk]
        ist, run = max(1.0, _f(self.p.get('ist'), 6.5)), 0.35 + 0.5 * max(0.0, min(1.0, _f(self.p.get('load'), 0.6)))
        if self.flt.get('jam'):                          # a jammed machine: the motor still turns but draws jam x its load current
            run = min(ist, run * float(self.flt['jam']))
        f = ist + (run - ist) * x ** 3
        if self.single:
            f *= 1.7
        pf = 0.35 + 0.45 * x
        rdc = _f(self.p.get('r_dc'), 0) or 0.04 * vw / max(1e-3, iw)
        for j, (name, a, b, ph) in enumerate(self.windings()):
            if net.mode == 'ac':
                y = ac_y(vw, vw * iw * f, pf)
            else:
                y = 1.0 / max(1e-3, rdc)
            net.y(a, b, y, key=(self.id, j))

    def drive(self, ac, dc):
        vw, iw = self.w_rated()
        T = self.T
        c = self.conn()
        if c == 'DYY':
            v1 = [ac.v(T('1U')), ac.v(T('1V')), ac.v(T('1W'))]
            spread = max(abs(v1[0] - v1[1]), abs(v1[1] - v1[2]), abs(v1[2] - v1[0]))
            vn = _f(self.p.get('vn'), 380)
            ws = self.windings()                # phase k = half windings 2k, 2k+1 (an open lead is cut off inside the motor)
            if spread < 0.1 * vn and max(abs(ac.vd(T('2U'), T('2V'))), abs(ac.vd(T('2V'), T('2W')))) > 0.3 * vn:
                self.mode = 'YY'
                ph = [(ac.vd(ws[2 * k + 1][1], ws[2 * k + 1][2]) - ac.vd(ws[2 * k][1], ws[2 * k][2])) / 2 for k in range(3)]
                vref = vn / SQ3
                sgn = -1.0                  # the double-star field turns the other way for the same sequence (review)
            else:
                self.mode = 'D'
                ph = [ac.vd(ws[2 * k][1], ws[2 * k][2]) + ac.vd(ws[2 * k + 1][1], ws[2 * k + 1][2]) for k in range(3)]
                vref = vn
                sgn = 1.0
        else:
            ph = [0j, 0j, 0j]
            for name, a, b, k in self.windings():
                ph[k] = ac.vd(a, b)
            vref = vw
            sgn = 1.0
            if c == 'YD':
                mag = max(abs(v) for v in ph)
                self.mode = 'Y' if 0.2 * vw < mag < 0.75 * vw else ('D' if mag >= 0.75 * vw else '')
            else:
                self.mode = c
        vp = (ph[0] + A3 * ph[1] + A3 * A3 * ph[2]) / 3
        vm = (ph[0] + A3 * A3 * ph[1] + A3 * ph[2]) / 3
        self.tf = sgn * (abs(vp) ** 2 - abs(vm) ** 2) / max(1.0, vref) ** 2
        self.vpos = max(abs(vp), abs(vm)) / max(1.0, vref)     # field strength (either sequence)
        # currents
        cur = {}
        idc = 0.0
        for j, (name, a, b, k) in enumerate(self.windings()):
            i = ac.ik((self.id, j))
            cur[a] = cur.get(a, 0j) + i
            cur[b] = cur.get(b, 0j) - i
            idc = max(idc, abs(dc.ik((self.id, j))))
        self.i_line = max([abs(cur.get(T(t), 0j)) for t in self.term_list()] or [0.0])
        self.i_dc = idc
        n_full = self.n_full()
        tau, tau_coast = self.taus()
        tf = abs(self.tf)
        self.single = False
        self.hum = False
        if tf >= 0.15 and self.vpos > 0.3:
            d = 1.0 if self.tf > 0 else -1.0
            self.tgt = d * n_full * min(1.0, 0.92 + 0.08 * min(tf, 1.0))
            self.tau = tau / max(0.25, min(tf, 1.5))
            if self.s * d < -0.05 * n_full:           # plugging: low torque at slip ~2, braking takes about a start time
                self.tau *= 2.0
        elif self.vpos > 0.3 and tf < 0.15:
            if abs(self.s) > 0.3 * n_full:            # single phasing while running: keeps turning, high current
                self.tgt = math.copysign(0.85 * n_full, self.s)
                self.tau = tau * 2
                self.single = True
            else:                                     # single phasing from standstill: hums, does not start
                self.tgt, self.tau = 0.0, tau
                self.hum = True
        elif idc > 0.3 * iw:                          # DC injection braking; the braking torque goes with I^2 (time constant at rated current)
            self.tgt, self.tau = 0.0, (0.3 + 0.2 * tau) * min(8.0, max(0.5, (iw / idc) ** 2))
        else:
            self.tgt, self.tau = 0.0, tau_coast

    def adv(self, h):
        self.s = self.tgt + (self.s - self.tgt) * math.exp(-h / max(1e-3, self.tau))
        if abs(self.s) < 0.5 and self.tgt == 0.0:
            self.s = 0.0
        n_full = max(1.0, self.n_full())
        d = 1.0 if self.tf > 0 else -1.0 if self.tf < 0 else (1.0 if self.s >= 0 else -1.0)
        x = max(0.0, min(1.0, self.s * d / n_full)) if abs(self.tf) >= 0.15 else min(1.0, abs(self.s) / n_full)
        bk = 0
        for k, b in enumerate(self.BUCKETS):
            if x >= b - 0.08:
                bk = k
        self.bk = bk

    def sig(self):
        return (self.bk, self.single)

    def running(self):
        return abs(self.s) > 0.5 * max(1.0, _f(self.p.get('rpm'), 1440))

    def value(self):
        return self.running()

    def view(self):
        d = 1 if self.s > 30 else -1 if self.s < -30 else 0
        v = {'rpm': round(self.s, 1), 'dir': d, 'running': self.running(), 'i': round(self.i_line, 2), 'mode': self.mode, 'hum': self.hum,
             'single': self.single, 'kw': self.p.get('kw')}
        if getattr(self, 'hand', None):
            v['hand'] = self.hand
        return v

    def op(self, action, value=None, hold=None):
        if action == 'turn':                             # 盘车: turn the shaft by hand (only safe with the power off and locked)
            if abs(self.s) > 1.0:
                return _tr('{id} 还在转，停稳以后再盘车', id=self.id)
            self.hand = 'stiff' if self.flt.get('jam') else 'free'
            self.ckt.ev('hand_turn', dev=self.id, result=self.hand, powered=self.ckt.powered() or None)
            return ''
        return super().op(action, value, hold)

    def ops(self):
        return ['turn']


# ======================================================================= transformer, rectifier
class Transformer(Dev):
    """TC control transformer: primary 1-2 (vp), secondaries [{t: '3-4', v: 110}, ...]; ideal transformer stamped into the matrix,
    winding resistance from the rating (short-circuit impedance about 4 %), magnetising current 5 %."""
    cat = 'conv'
    defaults = {'vp': 380.0, 'va': 150.0, 'secondaries': [{'t': '3-4', 'v': 110.0}], 'uk': 0.04}

    def secs(self):
        out = []
        for k, s in enumerate(self.p.get('secondaries') or []):
            t = str(s.get('t') or f'{2 * k + 3}-{2 * k + 4}')
            a, _, b = t.partition('-')
            out.append({'name': t, 'a': a, 'b': b, 'v': _f(s.get('v'), 110), 'k': k})
        return out

    def parts(self):
        ts = ['1', '2'] + [t for s in self.secs() for t in (s['a'], s['b'])]
        return [{'name': 'main', 'sym': 'tc', 'terms': ts, 'secs': [s['v'] for s in self.secs()]}]

    def emit(self, net):
        vp, va = max(1.0, _f(self.p.get('vp'), 380)), max(1.0, _f(self.p.get('va'), 150))
        secs = self.secs()
        uk = _f(self.p.get('uk'), 0.04)
        opn = set(self.flt.get('sec_open') or ())
        vak = va / max(1, len(secs))
        if net.mode == 'ac':
            net.y(self.T('1'), self.T('2'), ac_y(vp, 0.05 * va, 0.1))
            xs = []
            for s in secs:
                if s['name'] in opn:
                    continue
                rw = uk * s['v'] ** 2 / vak
                mid = self.T(f"#s{s['k']}")
                net.y(mid, self.T(s['a']), 1.0 / max(1e-4, rw))
                xs.append((mid, self.T(s['b']), s['v'] / vp))
            if xs:
                net.xfmr(self.T('1'), self.T('2'), xs)
        else:
            net.y(self.T('1'), self.T('2'), 1.0 / max(1e-3, 0.5 * uk * vp * vp / va))
            for s in secs:
                if s['name'] in opn:
                    continue
                net.y(self.T(s['a']), self.T(s['b']), 1.0 / max(1e-3, 0.5 * uk * s['v'] ** 2 / vak))


class Rectifier(Dev):
    """VC bridge rectifier AC1 AC2 -> + -: a DC source of 0.9 x the AC rms minus two diode drops (one open diode: half wave,
    0.45 x), internal resistance r. The AC side sees the DC load as a resistance (P / V^2), found by a short iteration."""
    cat = 'conv'
    defaults = {'r': 0.5, 'vd': 0.7}

    def init(self):
        self.vac = 0.0
        self.y_eq = 1e-6
        self.vdc = 0.0
        self._src = None

    def parts(self):
        return [{'name': 'main', 'sym': 'vc', 'terms': ['AC1', 'AC2', '+', '-']}]

    def k(self):
        o = set(self.flt.get('diode_open') or ())
        pos = not ({'D1', 'D4'} & o)
        neg = not ({'D2', 'D3'} & o)
        return 0.45 * (pos + neg)

    def v0(self):
        kk = self.k()
        drop = 2 * _f(self.p.get('vd'), 0.7) if kk > 0 else 0.0
        return max(0.0, kk * self.vac - drop)

    def emit(self, net):
        r = max(1e-3, _f(self.p.get('r'), 0.5))
        if net.mode == 'ac':
            net.y(self.T('AC1'), self.T('AC2'), self.y_eq)
        elif net.mode == 'dc':
            net.y(self.T('+'), self.T('-'), 1.0 / r)
            net.isrc(self.T('-'), self.T('+'), self.v0() / r)

    def set_ac(self, ac):
        self.vac = abs(ac.vd(self.T('AC1'), self.T('AC2')))

    def update_eq(self, dc):
        """After a DC solve: equivalent AC-side conductance of the DC load. True if it changed by more than 10 %."""
        r = max(1e-3, _f(self.p.get('r'), 0.5))
        vout = dc.vd(self.T('+'), self.T('-')) if dc is not None else 0.0
        iout = (self.v0() - vout) / r
        self.vdc = vout
        p = max(0.0, vout * iout)
        y = p / self.vac ** 2 if self.vac > 1.0 else 1e-6
        y = max(1e-6, y)
        ch = abs(y - self.y_eq) > 0.1 * max(self.y_eq, 1e-4)
        self.y_eq = y
        return ch

    def view(self):
        return {'vac': round(self.vac, 1), 'vdc': round(self.vdc, 1)}


# ======================================================================= connection
class Connector(Dev):
    """XS socket + XP plug, n poles: S1..Sn (socket side) - P1..Pn (plug side), connected while plugged in."""
    cat = 'conn'
    operator = True
    defaults = {'poles': 3, 'plugged': True}

    def init(self):
        self.plugged = bool(self.p.get('plugged', True))
        self.n = max(1, int(_f(self.p.get('poles'), 3)))

    def parts(self):
        return [{'name': 'main', 'sym': 'xs', 'terms': [t for k in range(1, self.n + 1) for t in (f'S{k}', f'P{k}')]}]

    def contacts(self):
        return [{'name': f'S{k}-P{k}', 'a': f'S{k}', 'b': f'P{k}', 'kind': 'NO'} for k in range(1, self.n + 1)]

    def act(self, c):
        return self.plugged

    def op(self, action, value=None, hold=None):
        if action in ('plug', 'unplug', 'toggle'):
            self.plugged = (not self.plugged) if action == 'toggle' else action == 'plug'
            return ''
        return super().op(action, value, hold)

    def ops(self):
        return ['plug', 'unplug']

    def sig(self):
        return self.plugged

    def value(self):
        return self.plugged

    def view(self):
        return {'plugged': self.plugged}


class Terminal(Dev):
    """X terminal strip: each terminal is a node (several wires land on one terminal)."""
    cat = 'conn'
    defaults = {'n': 0, 'terms': None}

    def term_names(self):
        if self.p.get('terms'):
            return [str(t) for t in self.p['terms']]
        return [str(k) for k in range(1, int(_f(self.p.get('n'), 0)) + 1)]

    def parts(self):
        return [{'name': t, 'sym': 'term', 'terms': [t]} for t in self.term_names()]

    def emit(self, net):
        pass


# ======================================================================= PLC terminals
class Plc(Dev):
    """PLC terminals. di: [{t: 'I0.0', name: 'SB1', addr: '%I0.0'}] 24 V DC inputs (sink or source: True when |V(DI) - V(common)| >= threshold);
    dq: [{t: 'Q0.0', name: 'KM1', com: '1L'}] relay outputs (contact com - Q closed while the PLC output is on); 'L+'/'M' 24 V sensor supply.
    ac_in: True adds L / N: the PLC is powered only while it sees mains there (it goes dark with the cabinet)."""
    cat = 'plc'
    defaults = {'di': [], 'dq': [], 'di_com': '1M', 'v_thr': 15.0, 'r_in': 4700.0, 'supply': True, 'ac_in': False, 'model': ''}

    def init(self):
        self.di = [dict(x) if isinstance(x, dict) else {'t': str(x)} for x in (self.p.get('di') or [])]
        self.dq = [dict(x) if isinstance(x, dict) else {'t': str(x)} for x in (self.p.get('dq') or [])]
        for e in self.di + self.dq:
            e['t'] = str(e['t'])
            e.setdefault('name', e['t'].replace('.', '_'))
        for e in self.dq:
            e.setdefault('com', '1L')
        self.ins = {e['name']: False for e in self.di}
        self.outs = {e['name']: False for e in self.dq}
        self.powered = not self.p.get('ac_in')
        self._di_h = {}
        self.over = set()

    def parts(self):
        out = []
        if self.p.get('ac_in'):
            out += [{'name': 'L', 'sym': 'plc_t', 'terms': ['L']}, {'name': 'N', 'sym': 'plc_t', 'terms': ['N']}]
        if self.p.get('supply', True):
            out += [{'name': 'L+', 'sym': 'plc_t', 'terms': ['L+']}, {'name': 'M', 'sym': 'plc_t', 'terms': ['M']}]
        out.append({'name': str(self.p.get('di_com') or '1M'), 'sym': 'plc_t', 'terms': [str(self.p.get('di_com') or '1M')]})
        out += [{'name': e['t'], 'sym': 'plc_di', 'terms': [e['t']], 'label': e['name'], 'addr': e.get('addr')} for e in self.di]
        for com in dict.fromkeys(e['com'] for e in self.dq):
            out.append({'name': com, 'sym': 'plc_t', 'terms': [com]})
        out += [{'name': e['t'], 'sym': 'plc_dq', 'terms': [e['t']], 'label': e['name'], 'addr': e.get('addr')} for e in self.dq]
        return out

    def contacts(self):
        return [{'name': e['t'], 'a': e['com'], 'b': e['t'], 'kind': 'NO', 'out': e['name']} for e in self.dq]

    def act(self, c):
        return self.powered and bool(self.outs.get(c.get('out')))

    def emit(self, net):
        self.emit_contacts(net)
        com = self.T(str(self.p.get('di_com') or '1M'))
        g = 1.0 / max(10.0, _f(self.p.get('r_in'), 4700))
        for e in self.di:
            net.y(self.T(e['t']), com, g)
        if self.p.get('ac_in') and net.mode != 'ohm':
            net.y(self.T('L'), self.T('N'), ac_y(220.0, 30.0, 0.8) if net.mode == 'ac' else 1.0 / 400.0)
        if self.p.get('supply', True) and self.powered and net.mode != 'ohm':
            net.y(self.T('L+'), self.T('M'), 2.0)
            if net.mode == 'dc':
                net.isrc(self.T('M'), self.T('L+'), 24.0 * 2.0)

    def drive(self, ac, dc):
        if self.p.get('ac_in'):
            self.powered = abs(ac.vd(self.T('L'), self.T('N'))) > 150.0
        com = self.T(str(self.p.get('di_com') or '1M'))
        thr = _f(self.p.get('v_thr'), 15)
        for e in self.di:
            v = abs(dc.vd(self.T(e['t']), com)) if dc is not None else 0.0
            self.ins[e['name']] = self.powered and v >= thr
            if abs(ac.vd(self.T(e['t']), com)) > 30.0 and e['name'] not in self.over:
                self.over.add(e['name'])
                self.ckt.safety('plc_input_ac', dev=self.id, t=e['t'])

    def sig(self):
        return (self.powered, tuple(bool(self.outs.get(e['name'])) for e in self.dq))

    def view(self):
        return {'powered': self.powered, 'di': dict(self.ins), 'dq': dict(self.outs)}

    def get(self, key):
        if key in self.ins:
            return self.ins[key]
        if key in self.outs:
            return self.outs[key]
        for e in self.di:
            if e['t'] == key:
                return self.ins[e['name']]
        for e in self.dq:
            if e['t'] == key:
                return self.outs[e['name']]
        return super().get(key)


TYPES = {'supply3': Supply3, 'supply_dc': SupplyDC, 'switch': Switch, 'fuse': Fuse, 'fr': FR, 'contactor': Contactor, 'relay': Relay,
         'timer': Timer, 'current_relay': CurrentRelay, 'speed_relay': SpeedRelay, 'button': Button, 'limit': Limit, 'selector': Selector,
         'lamp': Lamp, 'solenoid': Solenoid, 'motor': Motor, 'transformer': Transformer, 'rectifier': Rectifier, 'resistor': Resistor,
         'connector': Connector, 'terminal': Terminal, 'plc': Plc, 'handle': Handle}

# 7.0 E2: field signals of the PLC I/O diagram (sensors, potential-free contacts)
TYPES['sensor'] = Sensor
TYPE_LABEL['sensor'] = '传感器'
STD_CODE['B'] = ('BG', True)

# 7.0 S11: the known live point for checking the test-for-dead meter
class Prover(Dev):
    """XS: a known live point to check the meter on before and after testing for dead (a test socket fed from another supply,
    or a proving unit): L-N 230 V AC (N bonded to earth) and + / - 24 V DC. The circuit's power and lockout do not switch it."""
    cat = 'supply'
    needs_dc = True
    defaults = {'v': 230.0, 'vdc': 24.0, 'r': 0.5}

    def parts(self):
        return [{'name': 'main', 'sym': 'prover', 'terms': ['L', 'N', '+', '-']}]

    def emit(self, net):
        net.link(self.T('N'), '0')
        if net.mode == 'ohm':
            return
        r = max(1e-3, _f(self.p.get('r'), 0.5))
        if net.mode == 'ac':
            net.y(self.T('L'), '0', 1.0 / r)
            net.isrc('0', self.T('L'), complex(_f(self.p.get('v'), 230.0) / r, 0.0))
        else:
            net.y(self.T('+'), self.T('-'), 1.0 / r)
            net.isrc(self.T('-'), self.T('+'), _f(self.p.get('vdc'), 24.0) / r)

    def view(self):
        return {'v': _f(self.p.get('v'), 230.0), 'vdc': _f(self.p.get('vdc'), 24.0)}


TYPES['prover'] = Prover
TYPE_LABEL['prover'] = '验电器检验插座'
STD_CODE.setdefault('XS', ('XD', False))

# 7.0 变频器（vfactory/drive/circuit_dev.py）
from ..drive import circuit_dev as _vfd_dev  # noqa: E402
_vfd_dev.register()
