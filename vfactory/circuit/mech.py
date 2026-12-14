"""Mechanical primitives of a machine, declared in the netlist under `mech:` (open source; the machines themselves are data).

  shaft   {id, motor, ratio, dir_by: {dev, map: {position: sign}}, clutch, brake, brake_on: energized|deenergized, tau, tau_coast}
          rpm (signed) = motor rpm x ratio x sign of the handle position; a clutch (solenoid) must be energized to drive it;
          a brake stops it within tau_brake, and the motor behind it too when the motor is not powered.
  axis    {id, motor | shaft, mm_per_rev | speed, range: [lo, hi], pos, dir_by, gears: [{clutch, k}], enable, label}
          linear axis: v = source rpm / 60 x mm_per_rev x sign (or speed mm/s at the source's rated rpm); stops hard at the range ends.
          enable: an act spec (below) that must hold for the axis to move, e.g. {mech: CL, state: released} (the arm of a radial
          drill moves only once its clamp is released).
  clamp   {id, motor | valve, release_dir: 1, time}
          clamp (0 clamped .. 1 released): moved by the motor direction (or the valve: energized = release); `released`, `clamped`.
          two_way: true (lifting screw of a radial drill arm): x runs from -1 to 1, forward turns move it up, reverse turns down,
          only while the motor is driven (a coasting motor does not move it);
          |x| = 1 released, |x| <= band (0.15) clamped; `open_pos` (x > band) / `open_neg` (x < -band) tell which way it was
          released, so position switches can clamp it again by turning the motor the other way.

Limit switches read these through `actuates(spec)`: {axis, at, band} | {axis, ge} | {axis, le} | {dev, pos: [...]} | {mech, state} |
{all: [...]} | {any: [...]} | {not: ...} | {speed: dev, ge} | {cabinet: true|false} (cabinet door open / closed).
"""
from __future__ import annotations

import math

INF = float('inf')


def _f(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


class Mech:
    kind = ''

    def __init__(self, ckt, d):
        self.ckt = ckt
        self.d = dict(d)
        self.id = str(d['id'])
        self.label = d.get('label') or self.id
        self.init()

    def init(self):
        pass

    def sign(self):
        db = self.d.get('dir_by')
        if not db:
            return 1.0
        dev = self.ckt.devs.get(str(db.get('dev')))
        pos = str(getattr(dev, 'pos', '')) if dev is not None else ''
        return _f((db.get('map') or {}).get(pos), 0.0)

    def solenoid_on(self, sid):
        dev = self.ckt.devs.get(str(sid)) if sid else None
        return bool(dev is not None and dev.value())

    def src_rpm(self):
        if self.d.get('motor'):
            return self.ckt.speed_of(self.d['motor'])
        if self.d.get('shaft'):
            return self.ckt.speed_of(self.d['shaft'])
        return 0.0

    def src_rated(self):
        m = self.ckt.devs.get(str(self.d.get('motor') or ''))
        if m is not None:
            return max(1.0, _f(m.p.get('rpm'), 1440))
        s = self.ckt.mech.get(str(self.d.get('shaft') or ''))
        if s is not None:
            return s.rated()
        return 1440.0

    def adv(self, h):
        pass

    def sig(self):
        return None

    def view(self):
        return {}


class Shaft(Mech):
    kind = 'shaft'

    def init(self):
        self.rpm = 0.0

    def rated(self):
        return self.src_rated() * _f(self.d.get('ratio'), 1.0)

    def braked(self):
        b = self.d.get('brake')
        if not b:
            return False
        on = self.solenoid_on(b)
        return on if str(self.d.get('brake_on') or 'energized') == 'energized' else not on

    def adv(self, h):
        driven = (not self.d.get('clutch')) or self.solenoid_on(self.d.get('clutch'))
        tgt = self.src_rpm() * _f(self.d.get('ratio'), 1.0) * self.sign() if driven else 0.0
        if self.braked():
            tau = _f(self.d.get('tau_brake'), 0.25)
            tgt = 0.0
        elif driven and self.sign() != 0:
            tau = _f(self.d.get('tau'), 0.15)
        else:
            tau = _f(self.d.get('tau_coast'), 2.5)
        self.rpm = tgt + (self.rpm - tgt) * math.exp(-h / max(1e-3, tau))
        if abs(self.rpm) < 0.5 and tgt == 0.0:
            self.rpm = 0.0
        if self.braked() and driven:
            self.drag()

    def drag(self):
        """The brake holds the gear train, so a motor that is not being driven slows down with the shaft (it would otherwise
        coast on and spin the shaft up again when the brake is released)."""
        m = self.ckt.devs.get(str(self.d.get('motor') or ''))
        k = _f(self.d.get('ratio'), 1.0) * self.sign()
        if m is None or not k or _f(getattr(m, 'tgt', 0.0), 0.0) != 0.0:
            return
        m.s = self.rpm / k

    def view(self):
        return {'rpm': round(self.rpm, 1), 'dir': 1 if self.rpm > 5 else -1 if self.rpm < -5 else 0, 'braked': self.braked()}


class Axis(Mech):
    kind = 'axis'

    def init(self):
        lo, hi = (list(self.d.get('range') or [0, 1000]) + [0, 1000])[:2]
        self.lo, self.hi = _f(lo, 0), _f(hi, 1000)
        self.pos = _f(self.d.get('pos'), (self.lo + self.hi) / 2)
        self.v = 0.0
        self.at_end = ''

    def gear(self):
        gs = self.d.get('gears')
        if not gs:
            return 1.0
        k = 0.0
        for g in gs:
            if self.solenoid_on(g.get('clutch')):
                k = max(k, _f(g.get('k'), 1.0))
        return k

    def adv(self, h):
        n = self.src_rpm()
        if self.d.get('speed') is not None:
            v = _f(self.d.get('speed'), 10) * n / self.src_rated()
        else:
            v = n / 60.0 * _f(self.d.get('mm_per_rev'), 0.1)
        if self.d.get('clutch') and not self.solenoid_on(self.d.get('clutch')):
            v = 0.0
        if self.d.get('enable') is not None and not actuates(self.ckt, self.d['enable']):
            v = 0.0
        v *= self.sign() * self.gear()
        self.v = v
        p = self.pos + v * h
        end = ''
        if p >= self.hi:
            p, end = self.hi, 'hi'
        elif p <= self.lo:
            p, end = self.lo, 'lo'
        if end and end != self.at_end and abs(v) > 1e-6:
            self.ckt.safety('axis_end', mech=self.id, end=end)
        self.at_end = end if abs(v) > 1e-6 or end == self.at_end else ''
        self.pos = p

    def view(self):
        return {'pos': round(self.pos, 1), 'v': round(self.v, 2), 'dir': 1 if self.v > 1e-3 else -1 if self.v < -1e-3 else 0, 'range': [self.lo, self.hi]}


class Clamp(Mech):
    kind = 'clamp'

    def init(self):
        self.x = 0.0 if not self.d.get('released') else 1.0
        self.two = bool(self.d.get('two_way'))

    def band(self):
        return _f(self.d.get('band'), 0.15)

    def adv(self, h):
        t = max(0.1, _f(self.d.get('time'), 3.0))
        if self.two:                                    # moved only while the motor drives it (a coasting motor does not turn the screw on)
            n = self.ckt.speed_of(self.d.get('motor'))
            m = self.ckt.devs.get(str(self.d.get('motor') or ''))
            tgt = _f(getattr(m, 'tgt', 0.0), 0.0)
            driven = abs(n) > 0.3 * self.src_rated() and tgt * n > 0
            dirn = (1.0 if n > 0 else -1.0) * _f(self.d.get('release_dir'), 1.0) if driven else 0.0
            self.x = max(-1.0, min(1.0, self.x + dirn * h / t))
            return
        if self.d.get('valve'):
            dirn = 1.0 if self.solenoid_on(self.d['valve']) else -1.0
            if self.d.get('motor'):
                dirn = dirn if abs(self.ckt.speed_of(self.d['motor'])) > 0.3 * self.src_rated() else 0.0
        else:
            n = self.ckt.speed_of(self.d.get('motor'))
            dirn = (1.0 if n > 0 else -1.0) * _f(self.d.get('release_dir'), 1.0) if abs(n) > 0.3 * self.src_rated() else 0.0
        self.x = max(0.0, min(1.0, self.x + dirn * h / t))

    def view(self):
        if self.two:
            b = self.band()
            return {'x': round(self.x, 3), 'released': abs(self.x) >= 0.999, 'clamped': abs(self.x) <= b, 'open_pos': self.x > b, 'open_neg': self.x < -b}
        return {'x': round(self.x, 3), 'released': self.x >= 0.999, 'clamped': self.x <= 0.001}


KINDS = {'shaft': Shaft, 'axis': Axis, 'clamp': Clamp}


def actuates(ckt, a) -> bool:
    """Is a mechanically actuated contact operated (see module doc)."""
    if not isinstance(a, dict):
        return False
    if 'all' in a:
        return all(actuates(ckt, x) for x in a['all'])
    if 'any' in a:
        return any(actuates(ckt, x) for x in a['any'])
    if 'not' in a:
        return not actuates(ckt, a['not'])
    if 'axis' in a:
        m = ckt.mech.get(str(a['axis']))
        if m is None:
            return False
        p = m.pos
        if 'at' in a:
            return abs(p - _f(a['at'])) <= _f(a.get('band'), 2.0)
        if 'ge' in a:
            return p >= _f(a['ge'])
        if 'le' in a:
            return p <= _f(a['le'])
        return False
    if 'dev' in a:
        d = ckt.devs.get(str(a['dev']))
        if d is None:
            return False
        if 'pos' in a:
            return str(getattr(d, 'pos', '')) in [str(x) for x in a['pos']]
        return bool(d.value())
    if 'mech' in a:
        m = ckt.mech.get(str(a['mech']))
        if m is None:
            return False
        return bool(m.view().get(str(a.get('state') or 'released')))
    if 'speed' in a:
        return abs(ckt.speed_of(a['speed'])) >= _f(a.get('ge'), 30)
    if 'cabinet' in a:                                   # cabinet door switch: {cabinet: false} = operated while the door is closed
        return bool(getattr(ckt, 'cabinet', False)) == bool(a['cabinet'])
    return False
