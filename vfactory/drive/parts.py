"""Control-cell simulation classes of the drive package (registered into control/sim.py CLASSES; catalog entries in catalog_ext.py).

  VfdComp     a Motor subclass: conveyors and pumps that name it as their motor follow its speed (s = speed / rated speed, signed)
  PumpComp    pump + pipe network: pressure p (bar) from the pump curve at the drive speed, the demand valve and the tank
  PressureTx  pressure transmitter: the pump's pressure as an analog word 0–27648 over the range
Grading: every part with add_stats(s) puts its figures into CellSim.stats() (drives.VF1.hz, water.PU1.in_band…). The drive's parameter
values travel with a submitted program under the key 'vf_cell' (capture / apply_cell_state), because they are part of the student's work.
"""
from __future__ import annotations

import math

from ..control import sim as S
from . import keypad as KP
from .model import Drive

AQ_FULL = 27648.0


def _f(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def drive_of_params(p):
    d = Drive(p.get('dialect') or 'generic', p.get('pv') or {}, motor={'kw': p.get('kw'), 'rpm': p.get('rpm'), 'i': p.get('amps')},
              load={'J': p.get('inertia'), 'tl': p.get('load'), 'quad': p.get('quad')})
    if p.get('pu') and d.dialect == 'mitsubishi':
        d.pu = True
        d.recanon()
    return d


class VfdComp(S.Motor):
    def init(self):
        S.Motor.init(self)
        self.drive = drive_of_params(self.p)
        self.sense()

    def step(self, dt):
        d = self.drive
        d.di = [bool(self.cmd.get(f'di{k}')) for k in range(1, 7)]
        w = _f(self.cmd.get('ai'), 0.0)
        if self.p.get('ai_sig') == 'mA':
            d.ai = ('mA', max(0.0, min(23.5, 4.0 + 16.0 * w / AQ_FULL)))
        else:
            d.ai = ('V', max(0.0, min(11.76, 10.0 * w / AQ_FULL)))
        d.mains = 'off' if (self.sim.power_off or self.fault('vfd_mains_loss')) else 'phase' if self.fault('vfd_phase_loss') else 'ok'
        d.lead_open = self.fault('vfd_motor_phase')
        d.extra = (2.5 if self.fault('actuator_jam') else 0.0) + (0.9 if self.fault('motor_overload') else 0.0)
        d.sto = bool(self.sim.estop_cut and not self.sim.power_off)
        d.step(dt)
        self.s = d.speed_frac()
        self.moving = abs(self.s) > 0.01
        self.energized = d.out
        self.tripped = d.fault is not None

    def sense(self):
        d = self.drive
        self.sig['run'] = d.relay('do')
        self.sig['fault'] = d.relay('ro')
        self.sig['ao'] = int(round(AQ_FULL * d.ao()))

    def view(self):
        d = self.drive
        return {'s': round(self.s, 3), 'hz': round(abs(d.f), 2), 'run': d.out, 'flt': (d.fault_info.get('code') or '') if d.fault else '',
                'a': round(d.i, 1)}

    def power(self):
        return getattr(self.drive, 'p_kw', 0.0)

    def keypad(self, key, n=1):
        return KP.press(self.drive, key, n)

    def add_stats(self, s):
        s.setdefault('drives', {})[self.id] = self.drive.stats()


def _interp(profile, t):
    pts = [(float(a), float(b)) for a, b in profile or [] if isinstance(a, (int, float)) and isinstance(b, (int, float))]
    if not pts:
        return 1.0
    if t <= pts[0][0]:
        return pts[0][1]
    for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
        if t <= t1:
            return v0 + (v1 - v0) * (t - t0) / max(1e-9, t1 - t0)
    return pts[-1][1]


class PumpComp(S.Comp):
    def init(self):
        self.pr = 0.0
        self.q = 0.0
        self.qd = 0.0
        self.t_in = 0.0
        self.t_obs = 0.0
        self.p_min = None
        self.p_max = None
        self.cross = 0
        self._side = 0
        self.iae = 0.0

    def demand_factor(self, t):
        return _interp(self.p.get('profile'), t) * (1.0 + 0.06 * math.sin(2 * math.pi * t / 23.0))

    def step(self, dt):
        mo = self.sim.comps.get(str(self.p.get('motor') or ''))
        nfr = abs(mo.s) if isinstance(mo, S.Motor) else 0.0
        h0 = max(0.1, _f(self.p.get('head'), 8.0))
        q0 = max(0.1, _f(self.p.get('flow'), 30.0))
        kq = h0 / (q0 * q0)
        head = h0 * nfr * nfr
        if self.fault('actuator_jam'):
            head = 0.0
        self.q = math.sqrt(max(0.0, head - self.pr) / kq) if head > self.pr else 0.0
        self.qd = _f(self.p.get('demand'), 7.5) * self.demand_factor(self.sim.t) * math.sqrt(max(0.0, self.pr))
        cap = max(0.05, _f(self.p.get('tank'), 4.0))
        self.pr = max(0.0, self.pr + (self.q - self.qd) / cap * dt)
        self.moving = self.q > 0.01
        band = self.p.get('band') or [3.7, 4.3]
        try:
            lo, hi = float(band[0]), float(band[1])
        except (TypeError, ValueError, IndexError):
            lo, hi = 3.7, 4.3
        if self.sim.t >= _f(self.p.get('warm'), 20.0):
            self.t_obs += dt
            if lo <= self.pr <= hi:
                self.t_in += dt
            self.p_min = self.pr if self.p_min is None else min(self.p_min, self.pr)
            self.p_max = self.pr if self.p_max is None else max(self.p_max, self.pr)
            mid = (lo + hi) / 2
            self.iae += abs(self.pr - mid) * dt
            side = 1 if self.pr > mid + 0.05 else -1 if self.pr < mid - 0.05 else 0
            if side and side != self._side:
                if self._side:
                    self.cross += 1
                self._side = side

    def view(self):
        return {'p': round(self.pr, 3), 'q': round(self.q, 2), 'qd': round(self.qd, 2)}

    def power(self):
        return 0.0

    def add_stats(self, s):
        s.setdefault('water', {})[self.id] = {
            'p': round(self.pr, 3), 'q': round(self.q, 2), 'demand': round(self.qd, 2),
            'in_band': round(self.t_in / self.t_obs, 4) if self.t_obs > 0 else 0.0,
            'p_min': round(self.p_min, 3) if self.p_min is not None else None, 'p_max': round(self.p_max, 3) if self.p_max is not None else None,
            'crossings': self.cross, 'iae': round(self.iae, 2), 'ok_s': round(self.t_in, 1)}


class PressureTx(S.Comp):
    OFFSET = 1.2               # tx_offset: zero drift, bar
    TAU = 8.0                  # tx_damping: clogged impulse line, first-order lag in s

    def init(self):
        self.pm = None

    def step(self, dt):
        src = self.sim.comps.get(str(self.p.get('src') or ''))
        pr = getattr(src, 'pr', 0.0)
        if self.pm is None or not self.fault('tx_damping'):
            self.pm = pr
        else:
            self.pm += (pr - self.pm) * min(1.0, dt / self.TAU)

    def sense(self):
        if self.pm is None:
            self.step(0.0)
        pr = self.pm + (self.OFFSET if self.fault('tx_offset') else 0.0)
        x = max(0.0, min(1.17, pr / max(0.1, _f(self.p.get('range'), 10.0))))
        self.sig['value'] = int(round(AQ_FULL * x))

    def view(self):
        return {'v': self.sig.get('value', 0)}


CLASSES = {'vfd': VfdComp, 'pump': PumpComp, 'pressure_tx': PressureTx}


# ---------------- grading: the drive parameters are part of the submitted work ----------------
def capture(sim):
    """{part id: {dialect, pv}} of the drives in a running cell (None when there are none)."""
    out = {c.id: c.drive.state() for c in getattr(sim, 'comps', {}).values() if isinstance(c, VfdComp)}
    return out or None


def apply_live(sim, vfc):
    """Put drive parameters into a running cell (a work order starts its line from the reference settings)."""
    if not isinstance(vfc, dict):
        return
    for c in getattr(sim, 'comps', {}).values():
        st = vfc.get(c.id)
        if isinstance(c, VfdComp) and isinstance(st, dict):
            if st.get('dialect'):
                c.p['dialect'] = st['dialect']
            if isinstance(st.get('pv'), dict):
                c.p['pv'] = dict(st['pv'])
            c.p['pu'] = bool(st.get('pu'))
            c.drive = drive_of_params(c.p)
            c.sense()


def apply_cell_state(cell, vfc):
    """Put captured drive parameters into a cell definition (before the scoring run builds its CellSim)."""
    if not isinstance(vfc, dict):
        return
    for c in cell.get('components') or []:
        st = vfc.get(str(c.get('id')))
        if c.get('type') == 'vfd' and isinstance(st, dict):
            p = c.setdefault('params', {})
            if st.get('dialect'):
                p['dialect'] = st['dialect']
            if isinstance(st.get('pv'), dict):
                p['pv'] = dict(st['pv'])
            p['pu'] = bool(st.get('pu'))
