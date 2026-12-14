"""The drive model: a V/f frequency converter with its motor and load, stepped with the cell clock (20 ms, any step works).

  mains (ok / off / phase) -> DC link -> V/f output (ramp from the setpoint) -> motor (slip, torque, current) -> load (inertia, torque)
  terminals: six digital inputs (functions set by parameters), one analog input (0-10 V or 4-20 mA from the wiring), relay outputs,
  an analog output (output frequency, 0-100 %)

Faults (trip, output off, fault relay) and what causes them in the model:
  oc     output current above 2.4 x rated: accel time too short for the inertia, jammed load, stall
  ov     DC link above 800 V: decel time too short (the regenerated energy has nowhere to go; no braking resistor; real drives
         usually extend the ramp by themselves: the trainer has that function switched off)
  lu     DC link below 65 % while running: mains lost
  ol     motor I2t: current above the overload setting (rated current) for a while (150 % for 60 s)
  olinv  drive I2t: current above the drive's rating for a while
  lp     input phase loss under load
  lf     output phase loss (a motor lead open)
A fault is reset (keypad, reset terminal, power cycle) once its cause is gone; a start from the terminals then needs a new edge.

Everything is plain Python attributes: the drive deep-copies and pickles with the cell.
"""
from __future__ import annotations

import math

from . import dialects as DL

TWO_PI_60 = 2 * math.pi / 60
V_TRIP_OV = 800.0
OC_X = 2.4                 # over current trip, x drive rated current
OL_TRIP = 75.0             # I2t trip level: (1.5^2 - 1) x 60 s
KEYS = ('run', 'stop', 'fwd', 'rev', 'mode', 'set', 'up', 'down', 'pu')


def _f(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def motor_spec(m=None):
    m = dict(m or {})
    kw = max(0.1, _f(m.get('kw'), 4.0))
    v = _f(m.get('v'), 380.0)
    i = _f(m.get('i'), 0.0) or round(kw * 2.2 * 380.0 / v, 1)          # about 2.2 A per kW at 380 V
    return {'kw': kw, 'v': v, 'i': i, 'f': _f(m.get('f'), 50.0), 'rpm': _f(m.get('rpm'), 1440.0)}


class Drive:
    def __init__(self, dialect='generic', pv=None, motor=None, load=None):
        self.dialect = dialect if dialect in DL.DIALECTS else 'generic'
        self.motor = motor_spec(motor)
        ld = dict(load or {})
        self.J = max(1e-4, _f(ld.get('J'), 0.25))
        self.tl = _f(ld.get('tl'), 0.3)                  # constant load torque, x rated torque
        self.quad = _f(ld.get('quad'), 0.0)               # fan / pump torque at rated speed, x rated torque
        self.pv = DL.defaults(self.dialect, self.motor)
        for k, v in (pv or {}).items():
            if k in self.pv:
                x, err = DL.check_value(self.dialect, k, v)
                if not err:
                    self.pv[k] = x
        self.t = 0.0
        self.f = 0.0               # output frequency, signed (+ forward)
        self.n = 0.0               # motor speed r/min, signed
        self.tq = 0.0              # motor torque N·m
        self.i = 0.0               # output current A
        self.vdc = self.v_rect()
        self.bleed_s = 0.0         # 7.0 S11: time constant of the bleeder resistor once the electronics are off (0: the old model)
        self.th = 0.0              # motor I2t
        self.thd = 0.0             # drive I2t
        self.out = False           # output switched on
        self.phase = 'stop'        # acc / const / dec / stop
        self.panel_run = False
        self.panel_dir = 1
        self.pu = False            # Mitsubishi-style: PU mode selected with the PU/EXT key (Pr.79 = 0)
        self.fault = None
        self.fault_info = {}
        self.history = []          # last faults
        self.need_edge = False
        self.dark = False
        self.mains = 'ok'          # ok / off / phase   (set by the host before step)
        self.lead_open = False
        self.extra = 0.0           # extra load torque x rated (jam, overload)
        self.sto = False           # hardwired stop (e-stop): output off
        self.di = [False] * 6
        self.ai = ('V', 0.0)       # what is wired to the analog input: ('V', volts) | ('mA', milliamps)
        self.f_set = 0.0
        self._di_prev = [False] * 6
        self._lp_t = 0.0
        self._lf_t = 0.0
        self.kp = {'st': 'mon', 'i': 0, 'v': None, 'm': 0, 'pend': None, 'flash': 0.0}
        self.msg = ''
        self.log = []              # parameter writes and keypad actions [{t, kind, ...}]
        self.st = {'trips': 0, 'starts': 0, 'i_peak': 0.0, 'vdc_peak': self.vdc, 'f_peak': 0.0, 'kp_keys': 0, 'writes': 0}
        self.trip_n = {}
        self.c = {}
        self.recanon()

    # ---------------- settings ----------------
    def recanon(self):
        self.c = DL.canon(self.dialect, self.pv, self.motor, self.pu)
        m = self.c['m']
        self.kw = max(0.1, _f(m.get('kw'), self.motor['kw']))
        self.i_n = max(0.1, _f(m.get('i'), self.motor['i']))
        # mechanics follow the real motor of the part; a wrong nameplate only changes what the drive thinks (protection)
        mo = self.motor
        self.pp = max(1, int(round(60 * mo['f'] / max(1.0, mo['rpm']))))
        self.ns_n = 60 * mo['f'] / self.pp
        self.slip_n = max(1.0, self.ns_n - mo['rpm'])
        self.t_n = mo['kw'] * 1000 / (TWO_PI_60 * mo['rpm'])
        self.i_rated = mo['i']                            # drive rating = motor rating
        self.cap = 1.2e-4 * max(0.37, mo['kw'])           # DC link capacitance F

    def v_rect(self):
        return 1.35 * 380.0

    def set_dialect(self, dialect):
        """Switch the numbering: parameters back to the new dialect's defaults (a different drive on the bench)."""
        if dialect not in DL.DIALECTS:
            return 'no_dialect'
        self.dialect = dialect
        self.pv = DL.defaults(dialect, self.motor)
        self.pu = False
        self.kp = {'st': 'mon', 'i': 0, 'v': None, 'm': 0, 'pend': None, 'flash': 0.0}
        self.recanon()
        return ''

    def set_param(self, pid, value, src='api', force=False):
        """Write one parameter. '' or an error id (see ERRORS in keypad.py). force: no access / state checks (teacher, start state)."""
        sp = DL.spec(self.dialect, pid)
        if sp is None:
            return 'no_param'
        x, err = DL.check_value(self.dialect, pid, value)
        if err:
            return err
        if not force:
            if self.out and not sp.get('run'):
                return 'running'
            if sp.get('needs') == 'qc' and int(_f(self.pv.get('P0010'))) != 1:
                return 'needs_qc'
            if pid == 'P0970' and x == 1 and int(_f(self.pv.get('P0010'))) != 30:
                return 'needs_p0010_30'
            if (pid == 'Pr.178' and x == 61) or (pid == 'Pr.179' and x == 60) or (pid in ('Pr.180', 'Pr.181', 'Pr.182', 'Pr.184') and x in (60, 61)):
                return 'range'                          # STF / STR can only go to their own terminals
        old = self.pv.get(pid)
        if pid in ('F50', 'P0970', 'ALLC') and x == 1:
            self.pv = DL.defaults(self.dialect, self.motor)
            self.pu = False
            self._log('reset_all', p=pid, src=src)
            self.recanon()
            return ''
        self.pv[pid] = x
        if pid == 'Pr.79':
            self.pu = x == 1
        self.st['writes'] += 1
        self._log('set', p=pid, v=x, old=old, src=src)
        self.recanon()
        return ''

    def _log(self, kind, **kw):
        self.log.append({'t': round(self.t, 2), 'kind': kind, **kw})
        if len(self.log) > 300:
            del self.log[:100]

    # ---------------- terminals ----------------
    def di_fn(self, k):
        fn = self.c['di'][k] if k < len(self.c['di']) else None
        return fn

    def _active(self, name):
        for k, fn in enumerate(self.c['di']):
            nm = fn[0] if isinstance(fn, tuple) else fn
            if nm == name and self.di[k]:
                return True
        return False

    def _ms_freq(self):
        """Frequency selected by multi-speed terminals, or None (nothing selected / not configured)."""
        c = self.c
        if c['ms'] == 'binary':
            idx = sum(b for b, nm in ((1, 'ms1'), (2, 'ms2'), (4, 'ms3')) if self._active(nm))
            return c['fixed'].get(idx) if idx else None
        if c['ms'] == 'siemens':
            tot, hit = 0.0, False
            bits, idx = 0, 0
            for k, fn in enumerate(c['di']):
                if isinstance(fn, tuple) and self.di[k]:
                    tot += c['fixed'].get(fn[1], 0.0) if fn[1] <= 7 else 0.0
                    hit = True
                elif fn == 'ffb':
                    if self.di[k]:
                        idx |= 1 << bits
                    bits += 1
            if idx:
                return c['fixed'].get(idx, 0.0)
            return tot if hit else None
        rh, rm, rl = self._active('rh'), self._active('rm'), self._active('rl')
        combo = {(False, True, True): 4, (True, False, True): 5, (True, True, False): 6, (True, True, True): 7}.get((rh, rm, rl))
        if combo and c['fixed'].get(combo) is not None:
            return c['fixed'][combo]
        if rl:
            return c['fixed'][3]
        if rm:
            return c['fixed'][2]
        if rh:
            return c['fixed'][1]
        return None

    def ai_reading(self, a=None):
        """(reading in the input's own unit, unit) of the analog input with the configured type; a wrong type reads wrong."""
        kind, val = self.ai
        a = a or self.c['ai']
        if a['type'] == 'V':
            x = val if kind == 'V' else min(10.0, val * 0.5)
            return max(0.0, min(10.5, x)), 'V'
        x = val if kind == 'mA' else min(20.0, val * 2.0)
        return max(0.0, min(21.0, x)), 'mA'

    def ai_freq(self):
        c = self.c
        a = c['ai']
        if c.get('ai4') is not None:                    # Mitsubishi-style: AU on = terminal 4 (current), else terminal 2 (voltage)
            if self._active('au'):
                a = c['ai4']
                if self.ai[0] != 'mA':
                    return 0.0
            elif self.ai[0] != 'V':
                return 0.0
        x, _u = self.ai_reading(a)
        x1, x2 = a['x1'], a['x2']
        if abs(x2 - x1) < 1e-9:
            return a['y1']
        x = min(max(x, min(x1, x2)), max(x1, x2))
        return a['y1'] + (x - x1) * (a['y2'] - a['y1']) / (x2 - x1)

    def setpoint(self):
        c = self.c
        ms = self._ms_freq()
        if c['ref'] == 'fixed':
            f = ms or 0.0
        elif c['ms_over'] and ms is not None:
            f = ms
        elif c['ref'] == 'panel':
            f = c['panel_f']
        else:
            f = self.ai_freq()
        f = abs(f)
        return min(max(f, c['f_min']), c['f_max'])

    def run_command(self):
        """(run, direction) from the command source."""
        c = self.c
        if c['cmd'] == 'panel':
            return self.panel_run, self.panel_dir
        fw = self._active('fwd') or self._active('on') or self._active('ffdon')
        rv = self._active('rev') or self._active('onrev')
        if c['ms'] == 'siemens' and any(fn == 'ffb' for fn in c['di']):
            fw = fw or (self._ms_freq() is not None and any(self.di[k] for k, fn in enumerate(c['di']) if fn == 'ffb'))
        if fw and rv:
            return False, 1
        d = -1 if rv else 1
        if self._active('revdir'):
            d = -d
        return fw or rv, d

    # ---------------- operation ----------------
    def reset(self, src='keypad'):
        if self.fault is None:
            return ''
        k = self.fault
        if k == 'lu' and (self.mains == 'off' or self.vdc < 0.8 * self.v_rect()):
            return 'cause'
        if k == 'ov' and self.vdc > 700:
            return 'cause'
        if k == 'ol' and self.th > 0.8 * OL_TRIP:
            return 'cause'
        if k == 'olinv' and self.thd > 0.8 * OL_TRIP:
            return 'cause'
        self._log('reset', fault=self.fault_info.get('code'), src=src)
        self.fault = None
        self.fault_info = {}
        self.need_edge = True
        self.panel_run = False
        self.msg = ''
        return ''

    def trip(self, kind):
        if self.fault is not None:
            return
        code = DL.fault_code(self.dialect, kind, self.phase)
        self.fault = kind
        self.fault_info = {'kind': kind, 'code': code, 't': round(self.t, 2), 'f': round(abs(self.f), 2), 'i': round(self.i, 2),
                           'vdc': round(self.vdc), 'phase': self.phase}
        self.history.insert(0, dict(self.fault_info))
        del self.history[8:]
        self.trip_n[kind] = self.trip_n.get(kind, 0) + 1
        self.st['trips'] += 1
        self.out = False
        self.panel_run = False
        self._log('trip', fault=code)

    # ---------------- step ----------------
    def step(self, dt):
        dt = max(0.0, float(dt))
        if dt <= 0:
            return
        self.t += dt
        c = self.c
        vr = self.v_rect()
        # power: DC link
        if self.mains == 'off':
            if self.dark and self.bleed_s > 0:          # 7.0 S11: electronics off, only the bleeder resistor discharges the link
                self.vdc *= math.exp(-dt / self.bleed_s)
            else:
                load_w = (max(0.0, self.tq * self.n * TWO_PI_60) if self.out else 0.0) + 15.0     # motor + control electronics
                e = max(0.0, 0.5 * self.cap * self.vdc ** 2 - load_w * dt)
                self.vdc = math.sqrt(2 * e / self.cap)
        elif self.vdc < vr:
            self.vdc = vr                               # the rectifier recharges the link at once
        was_dark = self.dark
        self.dark = self.vdc < 150.0
        if was_dark and not self.dark:                  # power came back: faults reset, panel run cleared
            self.fault = None
            self.fault_info = {}
            self.need_edge = True
            self.panel_run = False
            self.th = self.thd = 0.0
        # reset terminal (rising edge)
        for k, fn in enumerate(c['di']):
            if fn == 'reset' and self.di[k] and not self._di_prev[k]:
                self.reset('terminal')
        self._di_prev = list(self.di)
        run, dirn = self.run_command()
        if self.need_edge:
            if run and c['cmd'] == 'terminal':
                run = False
            else:
                self.need_edge = False
        blocked = self.fault is not None or self.dark or not c['run_ok'] or self.sto or self._active('coast')
        if blocked:
            run = False
        if self.out and (self.sto or self._active('coast') or self.dark):
            self.out = False
        self.f_set = self.setpoint()
        if run and not self.out and self.fault is None:
            self.out = True
            self.st['starts'] += 1
        if self.out and not run and c['stop'] == 'coast':
            self.out = False
        # ramp
        if self.out:
            tgt = dirn * self.f_set if run else 0.0
            up = c['acc_ref'] / c['acc'] * dt
            dn = c['acc_ref'] / c['dec'] * dt
            f = self.f
            if f * tgt < 0 or abs(tgt) < abs(f) - 1e-9:    # towards zero first (direction change) / slow down
                nf = f - math.copysign(min(dn, abs(f) - (abs(tgt) if f * tgt > 0 else 0.0)), f)
                self.phase = 'dec'
            elif abs(tgt) > abs(f) + 1e-9:
                s = math.copysign(1.0, tgt)
                nf = s * min(abs(tgt), abs(f) + up)
                self.phase = 'acc'
            else:
                nf = tgt
                self.phase = 'const'
            self.f = nf
            if not run and abs(self.f) < 1e-6:
                self.f = 0.0
                self.out = False
        if not self.out:
            self.f = 0.0
            self.phase = 'stop'
        self._mech(dt)
        self._protect(dt)
        self.st['i_peak'] = max(self.st['i_peak'], round(self.i, 2))
        self.st['vdc_peak'] = max(self.st['vdc_peak'], round(self.vdc))
        self.st['f_peak'] = max(self.st['f_peak'], round(abs(self.f), 2))
        if self.kp.get('flash'):
            self.kp['flash'] = max(0.0, self.kp['flash'] - dt)

    def load_torque(self, n):
        mo = self.motor
        x = n / max(1.0, mo['rpm'])
        return (max(0.02, self.tl) + self.extra) * self.t_n + self.quad * self.t_n * x * x

    def _mech(self, dt):
        mo = self.motor
        tau = self.J * TWO_PI_60 * self.slip_n / max(1e-3, self.t_n)
        k = max(1, min(400, int(math.ceil(dt / max(1e-4, 0.3 * tau)))))
        h = dt / k
        p_in = 0.0
        tq = 0.0
        for _ in range(k):
            tl = self.load_torque(self.n)
            if self.out and not self.lead_open:
                ns = 60 * self.f / self.pp
                tq = self.t_n * (ns - self.n) / self.slip_n
                tq = max(-3.0 * self.t_n, min(3.0 * self.t_n, tq))
                acc = tq - math.copysign(tl, self.n if abs(self.n) > 1e-6 else (ns or 1.0))
                if abs(self.n) < 1e-6 and abs(tq) <= tl:
                    acc = 0.0
            else:
                tq = 0.0
                acc = -math.copysign(tl, self.n) if abs(self.n) > 1e-6 else 0.0
            nn = self.n + acc / self.J / TWO_PI_60 * h
            if not (self.out and not self.lead_open) and self.n * nn <= 0:
                nn = 0.0
            self.n = nn
            p_in += tq * self.n * TWO_PI_60 * h
        self.tq = tq
        p_mech = p_in / dt
        x = tq / max(1e-6, self.t_n)
        if self.out:
            mag = 0.35 * min(1.0, abs(self.f) / max(1.0, self.c['f_base'])) + 0.05
            self.i = mo['i'] * math.sqrt(mag * mag + (0.937 * x) ** 2)
            if self.lead_open:
                self.i = 0.0
        else:
            self.i = 0.0
        # DC link: regenerated power charges the capacitors, minus what the motor and drive losses absorb
        p_loss = 0.06 * mo['kw'] * 1000 * (self.i / max(0.1, mo['i'])) ** 2 + 0.3 * mo['kw'] * 1000
        if self.out and p_mech < 0:
            net = -p_mech - p_loss
            if net > 0:
                e = 0.5 * self.cap * self.vdc ** 2 + net * dt
                self.vdc = math.sqrt(2 * e / self.cap)
        if self.vdc > self.v_rect() and (not self.out or p_mech >= 0 or -p_mech < p_loss):
            self.vdc = max(self.v_rect(), self.vdc - (self.vdc - self.v_rect()) * min(1.0, dt / 0.5))
        self.p_kw = max(0.0, p_mech) / 1000 + (0.03 * mo['kw'] if self.out else 0.0)

    def _protect(self, dt):
        if self.fault is not None:
            # cooling while tripped
            self.th = max(0.0, self.th - dt * self.th / 30.0)
            self.thd = max(0.0, self.thd - dt * self.thd / 30.0)
            return
        if self.vdc > V_TRIP_OV:
            self.trip('ov')
            return
        if self.out and self.vdc < 0.65 * self.v_rect():
            self.trip('lu')
            return
        if self.out and self.i > OC_X * self.i_rated:
            self.trip('oc')
            return
        ol = self.c.get('ol') or 0.0
        if ol > 0:
            r = self.i / ol
            self.th = self.th + dt * (r * r - 1) if r > 1.05 else max(0.0, self.th - dt * self.th / 120.0)
            if self.th >= OL_TRIP:
                self.trip('ol')
                return
        r = self.i / max(0.1, self.i_rated)
        self.thd = self.thd + dt * (r * r - 1) if r > 1.05 else max(0.0, self.thd - dt * self.thd / 120.0)
        if self.thd >= OL_TRIP:
            self.trip('olinv')
            return
        if self.out and self.mains == 'phase' and self.i > 0.4 * self.i_rated:
            self._lp_t += dt
            if self._lp_t >= 1.0:
                self.trip('lp')
                return
        else:
            self._lp_t = max(0.0, self._lp_t - dt)
        if self.out and self.lead_open and abs(self.f) > 3.0:
            self._lf_t += dt
            if self._lf_t >= 0.5:
                self.trip('lf')
                return
        else:
            self._lf_t = 0.0

    # ---------------- outputs ----------------
    def running(self):
        return self.out

    def relay(self, which='ro'):
        fn = self.c.get(which) or 'fault'
        return (self.fault is not None) if fn == 'fault' else self.out

    def ao(self):
        """Analog output 0..1 (output frequency of the full scale)."""
        return max(0.0, min(1.0, abs(self.f) / max(1.0, self.c.get('ao_full') or 50.0)))

    def v_out(self):
        return self.c['m'].get('v', 380.0) * min(1.0, abs(self.f) / max(1.0, self.c.get('f_base') or 50.0)) if self.out else 0.0

    def speed_frac(self):
        return self.n / max(1.0, self.motor['rpm'])

    def stats(self):
        s = {'hz': round(abs(self.f), 2), 'hz_set': round(self.f_set, 2), 'dir': (1 if self.f > 0 else -1 if self.f < 0 else 0), 'run': self.out,
             'rpm': round(self.n, 1), 'amps': round(self.i, 2), 'vdc': round(self.vdc), 'faulted': self.fault is not None,
             'fault': (self.fault_info.get('code') or '') if self.fault else '', 'trips': self.st['trips'], 'starts': self.st['starts'],
             'i_peak': self.st['i_peak'], 'vdc_peak': self.st['vdc_peak'], 'f_peak': self.st['f_peak'], 'writes': self.st['writes'],
             'cmd': self.c['cmd'], 'ref': self.c['ref'], 'dialect': self.dialect, 'ol_a': round(self.c.get('ol') or 0.0, 2)}
        for k in DL.FAULT_NAME:
            s['trip_' + k] = self.trip_n.get(k, 0)
        return s

    def state(self):
        """Persistent part of the drive (what the part params keep): dialect and parameter values."""
        return {'dialect': self.dialect, 'pv': dict(self.pv), 'pu': bool(self.pu)}
