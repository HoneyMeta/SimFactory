"""Simulation of the sensor bench part numbers (7.0 S9): subclasses of the cell's sensor classes, registered at the end of
control/sim.py. A sensor without params.model (every cell before 7.0 S9) works exactly as before; with a part number it follows
the physics in models.py: real switching distances with correction factors, a diffuse sensor that sees its background, the
unstable zone near the threshold, retro-reflective / through-beam sensors that miss shiny or clear parts.

Statistics per bench sensor (CellSim.stats 'sensors.<id>'): pulses (rising edges of the output), hits (parts that touched the
sensing face: mounted too close), chatter (output changes while the received signal sat in the unstable zone).
A diffuse sensor's received signal varies by +-10 % from scan to scan (models.py NOISE): set close to the threshold it chatters, set
with a margin it switches cleanly.
The emitter gains params.sequence: a fixed list of part templates handed out in order (loops), each may carry dx / dy, an offset
of that part across the emitter (lateral play of real parts on a conveyor).
"""
from __future__ import annotations

import math

from ..control import sim as S
from ..i18n import _tr
from . import models as M

FACE_PROX = 0.05            # the 3D model's sensing face is 50 mm in front of the mounting point (web scene_ext/cell.ts mkProx)


def _f(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


class _Count:
    """Pulse / hit counters of a bench sensor."""

    def _count_init(self):
        self.pulses = 0
        self.hits = 0
        self.chatter = 0
        self._prev = None
        self._touch = set()

    def _out(self, det, unstable=False):
        out = bool(det) != bool(self.p.get('nc'))
        if self._prev is not None and out != self._prev:
            if out:
                self.pulses += 1
            if unstable:
                self.chatter += 1
        self._prev = out
        self.sig['detect'] = out

    def _hit(self, p):
        if p.id not in self._touch:
            self._touch.add(p.id)
            self.hits += 1
            self.sim.log(_tr('零件 {p} 擦到了传感器 {id} 的感应面（安装间隙太小）', p=p.id, id=self.id), kind='sensor_hit')

    def add_stats(self, s):
        if self.bench:                              # sensors without a part number (every older scene) add nothing
            s.setdefault('sensors', {})[self.id] = {'pulses': self.pulses, 'hits': self.hits, 'chatter': self.chatter}


class ProxModel(_Count, S.ProxSensor):
    def init(self):
        super().init()
        self.bench = bool(self.p.get('model'))
        self.d_min = None
        self._count_init()

    def sense(self):
        if not self.bench:
            return super().sense()
        det = False
        dmin = None
        for p in self.sim.live:
            if not (p.z - 0.005 <= self.z <= p.z + p.h + 0.005):
                continue
            lx, ly = self.loc(p.x, p.y)
            d = M.face_distance(lx, ly + FACE_PROX, p.r)
            if d is None:
                continue
            if d < 0:
                self._hit(p)
                d = 0.0
            if dmin is None or d < dmin:
                dmin = d
            if d <= M.prox_reach(self.type, self.rng_, p):
                det = True
        self.d_min = dmin
        self.det = det
        self._out(det)

    def view(self):
        v = {'d': self.det}
        if self.bench:
            v['o'] = bool(self.sig.get('detect'))
        return v


class BeamModel(_Count, S.BeamSensor):
    def init(self):
        super().init()
        self.bench = bool(self.p.get('model'))
        self.light = False          # the receiver gets light
        self.gain = 0.0             # diffuse: excess gain of the nearest surface
        self.stable = True
        self._count_init()

    def sense(self):
        if not self.bench:
            return super().sense()
        if self.type == 'diffuse_sensor':
            self._diffuse()
        else:
            self._beam()

    def _diffuse(self):
        best, bd = None, math.inf
        for p in self.sim.live:
            if not (p.z - 1e-6 <= self.z <= p.z + p.h + 1e-6):
                continue
            lx, ly = self.loc(p.x, p.y)
            d = M.face_distance(lx, ly, p.r, flat=p.kind in M.FLAT)
            if d is None:
                continue
            d = max(0.0, d)
            if d < bd:
                bd, best = d, p
        bg = _f(self.p.get('bg'), 0.0)
        if best is not None and (bg <= 0 or bd < bg):       # a part behind the background is hidden by it
            refl = M.reflectance(best)
        elif bg > 0:
            best, bd, refl = None, bg, _f(self.p.get('bg_refl'), 0.5)
        else:
            bd, refl = math.inf, 0.0
        g = 0.0 if bd < M.BLIND or not math.isfinite(bd) else self.rng_ * refl / bd
        lo, hi = M.UNSTABLE
        unstable = lo < g < hi
        ge = g * (1.0 + M.NOISE * (2.0 * self.sim.rng.random() - 1.0)) if g > 0 else 0.0
        light = ge >= 1.0
        self.gain, self.stable, self.light = g, not unstable, light
        self.hit = best if light else None
        self.hit_d = bd if light and math.isfinite(bd) else self.rng_
        self.det = light
        self._out(light, unstable)

    def _beam(self):
        L = self.rng_
        if L > _f(self.p.get('rated'), 3.0):            # beyond the rated range no light comes back
            self.light, self.hit, self.hit_d = False, None, L
            self.det = True
            self._out(True)
            return
        best, bd = None, L
        for p in self.sim.live:
            if not (p.z - 1e-6 <= self.z <= p.z + p.h + 1e-6):
                continue
            lx, ly = self.loc(p.x, p.y)
            if abs(lx) >= p.r or ly > p.r or ly < -L - p.r:
                continue
            if not M.beam_sees(p, self.p):
                continue
            dd = max(0.0, -ly - math.sqrt(max(0.0, p.r * p.r - lx * lx)))
            if dd < bd:
                bd, best = dd, p
        self.hit = best
        self.hit_d = bd if best is not None else L
        self.light = best is None
        self.det = best is not None
        self._out(self.det)

    def view(self):
        v = super().view()
        if self.bench:
            v['o'] = bool(self.sig.get('detect'))
            if self.type == 'diffuse_sensor':
                v['st'] = self.stable
        return v


class SeqEmitter(S.Emitter):
    """Emitter with params.sequence (see the module text); without it exactly the emitter of control/sim.py."""

    def init(self):
        super().init()
        self.si = 0
        self._off = (0.0, 0.0)

    def _tpl(self):
        seq = self.p.get('sequence')
        if not isinstance(seq, list) or not seq:
            return super()._tpl()
        t = dict(seq[self.si % len(seq)] or {})
        self.si += 1
        self._off = (_f(t.pop('dx', 0.0)), _f(t.pop('dy', 0.0)))
        t.pop('weight', None)
        return t

    def step(self, dt):
        p = super().step(dt)
        if p is not None and self._off != (0.0, 0.0):
            vx, vy = self.vec(*self._off)
            p.x += vx
            p.y += vy
            self._off = (0.0, 0.0)
        return p


CLASSES = {'inductive': ProxModel, 'capacitive': ProxModel, 'diffuse_sensor': BeamModel, 'retro_sensor': BeamModel, 'emitter': SeqEmitter}
