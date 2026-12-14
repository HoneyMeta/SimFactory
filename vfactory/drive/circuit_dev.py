"""The drive as a device of the relay-circuit simulator (vfactory/circuit): type 'vfd' in a netlist.

Terminals  L1 L2 L3 (mains in), U V W (to the motor), +24 / COM (internal 24 V for the digital inputs), DI1…DI6 (24 V inputs to COM,
           functions set by the drive parameters), TA-TC (fault relay, closes on fault) / TB-TC (opens on fault), RA-RC (run relay),
           P+ / N- (DC link: its voltage stays after the mains are off until the bleeder resistor has discharged it; the CHARGE lamp is
           lit above 36 V).
Params     dialect, pv (parameter values), motor (id of the motor device it feeds: its speed follows the drive), kw / rpm / amps,
           inertia / load / quad (mechanics, as the cell part), bleed_s (time constant of the DC-link bleeder once the electronics
           are off; 0 = the link collapses within a second).
The output side is a three-phase source while the drive runs (sequence by direction); the motor device it feeds is told the drive's
speed after its own step (phase 3), because a phasor network has no frequency. The mains side draws the drive's input power.
"""
from __future__ import annotations

import cmath
import math

from ..circuit import devices as D
from . import keypad as KP
from .model import Drive

SQ3 = math.sqrt(3.0)
DI_N = 6
LABEL = '变频器'


class VfdDev(D.Dev):
    cat = 'conv'
    phase = 3
    operator = True
    needs_dc = True
    defaults = {'dialect': 'generic', 'pv': {}, 'motor': '', 'kw': 4.0, 'rpm': 1440.0, 'amps': 8.8, 'inertia': 0.25, 'load': 0.3, 'quad': 0.0,
                'r_in': 4700.0, 'v_thr': 15.0, 'bleed_s': 0.0}
    SAFE_V = 36.0              # the CHARGE lamp goes out below this; touching the terminals before is a safety violation

    def init(self):
        p = self.p
        self.vfd = Drive(p.get('dialect') or 'generic', p.get('pv') or {}, motor={'kw': p.get('kw'), 'rpm': p.get('rpm'), 'i': p.get('amps')},
                           load={'J': p.get('inertia'), 'tl': p.get('load'), 'quad': p.get('quad')})
        self.vin = 0.0
        self.vfd.bleed_s = max(0.0, D._f(p.get('bleed_s'), 0.0))

    def parts(self):
        out = [{'name': t, 'sym': 'plc_t', 'terms': [t]} for t in ('L1', 'L2', 'L3', 'U', 'V', 'W', '+24', 'COM', 'P+', 'N-')]
        out += [{'name': f'DI{k}', 'sym': 'plc_di', 'terms': [f'DI{k}'], 'label': f'DI{k}'} for k in range(1, DI_N + 1)]
        out += [{'name': 'TA-TC', 'sym': 'no', 'terms': ['TA', 'TC']}, {'name': 'TB-TC', 'sym': 'nc', 'terms': ['TB', 'TC']},
                {'name': 'RA-RC', 'sym': 'no', 'terms': ['RA', 'RC']}]
        return out

    def contacts(self):
        return [{'name': 'TA-TC', 'a': 'TA', 'b': 'TC', 'kind': 'NO', 'out': 'ro'}, {'name': 'TB-TC', 'a': 'TB', 'b': 'TC', 'kind': 'NC', 'out': 'ro'},
                {'name': 'RA-RC', 'a': 'RA', 'b': 'RC', 'kind': 'NO', 'out': 'do'}]

    def act(self, c):
        return self.vfd.relay(c.get('out') or 'ro') and not self.vfd.dark

    def emit(self, net):
        self.emit_contacts(net)
        d = self.vfd
        if net.mode == 'ohm':
            return
        com = self.T('COM')
        g = 1.0 / max(10.0, D._f(self.p.get('r_in'), 4700))
        for k in range(1, DI_N + 1):
            net.y(self.T(f'DI{k}'), com, g)
        if net.mode == 'dc':
            if not d.dark:
                net.y(self.T('+24'), com, 2.0)
                net.isrc(com, self.T('+24'), 24.0 * 2.0)
            if d.vdc > 0.5:                              # the DC link on P+ / N- (floating, through the bleeder's resistance)
                g = 1.0 / 2000.0
                net.y(self.T('P+'), self.T('N-'), g)
                net.isrc(self.T('N-'), self.T('P+'), d.vdc * g)
            return
        # mains side: the drive's input power (at least the standby of the electronics)
        va = max(60.0, 1000.0 * getattr(d, 'p_kw', 0.0) / 0.95)
        for a, b in (('L1', 'L2'), ('L2', 'L3'), ('L3', 'L1')):
            net.y(self.T(a), self.T(b), D.ac_y(380.0, va / 3, 0.95))
        # output side: three-phase source while running (rated magnitude: the motor gets its speed from the drive, see post)
        if d.out and not d.lead_open:
            vp = 380.0 / SQ3
            r = 0.05
            seq = (0.0, -120.0, 120.0) if d.f >= 0 else (0.0, 120.0, -120.0)
            for t, deg in zip(('U', 'V', 'W'), seq):
                net.y(self.T(t), '0', 1.0 / r)
                net.isrc('0', self.T(t), cmath.rect(vp, math.radians(deg)) / r)

    def drive(self, ac, dc):
        d = self.vfd
        vs = [abs(ac.vd(self.T(a), self.T(b))) for a, b in (('L1', 'L2'), ('L2', 'L3'), ('L3', 'L1'))]
        self.vin = max(vs)
        ok = [v > 0.8 * 380.0 for v in vs]
        d.mains = 'ok' if all(ok) else 'off' if max(vs) < 0.3 * 380.0 else 'phase'
        com = self.T('COM')
        thr = D._f(self.p.get('v_thr'), 15.0)
        d.di = [(abs(dc.vd(self.T(f'DI{k}'), com)) >= thr) if dc is not None else False for k in range(1, DI_N + 1)]

    def post(self, h):
        d = self.vfd
        d.step(h)
        m = self.ckt.devs.get(str(self.p.get('motor') or ''))
        if isinstance(m, D.Motor):
            m.s = d.n
            m.tgt = d.n

    def sig(self):
        d = self.vfd
        return (d.out, d.f >= 0, d.fault is not None, d.dark, d.relay('ro'), d.relay('do'), round(getattr(d, 'p_kw', 0.0), 1), self.charged())

    def charged(self):
        return self.vfd.vdc >= self.SAFE_V

    def value(self):
        return self.vfd.out

    def view(self):
        d = self.vfd
        return {'hz': round(abs(d.f), 2), 'run': d.out, 'dir': 1 if d.f >= 0 else -1, 'fault': (d.fault_info.get('code') or '') if d.fault else '',
                'amps': round(d.i, 2), 'vin': round(self.vin), 'di': {f'DI{k + 1}': bool(v) for k, v in enumerate(d.di)}, 'dialect': d.dialect,
                'display': KP.view(d).get('display'), 'vdc': round(d.vdc), 'charge': self.charged()}

    def get(self, key):
        d = self.vfd
        if key in ('hz', 'f'):
            return round(abs(d.f), 2)
        if key == 'fault':
            return (d.fault_info.get('code') or '') if d.fault else ''
        return super().get(key)

    def op(self, action, value=None, hold=None):
        if action == 'key':
            KP.press(self.vfd, str(value or ''))
            return ''
        if action == 'reset':
            return self.vfd.reset('keypad') and D._tr('故障原因还没消除，不能复位')
        return super().op(action, value, hold)

    def ops(self):
        return ['key', 'reset']


def register():
    D.TYPES.setdefault('vfd', VfdDev)
    D.TYPE_LABEL.setdefault('vfd', LABEL)
