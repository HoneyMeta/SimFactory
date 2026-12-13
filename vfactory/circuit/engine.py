"""Circuit: a netlist running on the simulation clock.

    from vfactory.circuit import Circuit
    c = Circuit('start_stop')                       # netlist id / path / dict
    c.operate('QS', 'on'); c.operate('SB2', 'press', hold=0.3)
    c.advance(0.02)                                 # time step (seconds); the cell runtime calls it every 20 ms sub-step
    c.get('KM1'), c.get('M1.rpm'), c.get('mech.SP.rpm')
    c.measure('KM1:A1', 'KM1:A2', 'acv')            # 10 Mohm meter inserted between the probes, network solved again
    c.inject('coil_open', 'KM1'); c.repair('KM1', 'replace'); c.fault_list()
    c.events                                        # every user action and safety event, with sim time (see E-contract)

Time stepping: inside one advance(dt) the engine moves from event to event (armature pick-up / drop-out, timer expiry, fuse
melting, button release); between events the network does not change, so it is solved only when the switching signature changes.
All devices read the solution of the same instant and update their own state only (devices.py), so results do not depend on
the order of the component list. Deterministic, deepcopy-safe and picklable (no callbacks are stored).
"""
from __future__ import annotations

import math

from ..i18n import _tr
from . import devices as D
from . import faults as F
from . import mech as MK
from . import netlist as N
from .solver import ZERO, Net

MODES = ('acv', 'dcv', 'ohm', 'cont')
METER_G = 1e-7                 # 10 Mohm input resistance
OL_OHM = 40e6
MAX_EVENTS = 4000


def _fmt_v(v):
    a = abs(v)
    return f'{v:.1f} V' if a >= 10 else f'{v:.2f} V'


def _fmt_ohm(r):
    if r is None:
        return 'OL'
    if r < 1000:
        return f'{r:.1f} Ω' if r >= 10 else f'{r:.2f} Ω'
    if r < 1e6:
        return f'{r / 1e3:.2f} kΩ'
    return f'{r / 1e6:.2f} MΩ'


class Circuit:
    def __init__(self, netlist):
        nl = N.load(netlist)
        self.nl = nl
        self.id = nl['id']
        self.t = 0.0
        self.devs: dict = {}
        for c in nl['components']:
            cls = D.TYPES.get(c.get('type'))
            if cls is not None:
                self.devs[c['id']] = cls(self, c)
        self.order = list(self.devs.values())
        self.p1 = [d for d in self.order if d.phase == 1]
        self.p3 = [d for d in self.order if d.phase == 3]
        self.rects = [d for d in self.order if isinstance(d, D.Rectifier)]
        self.has_dc = any(isinstance(d, (D.Rectifier, D.SupplyDC, D.Plc)) for d in self.order)
        self.supplies = [d for d in self.order if isinstance(d, (D.Supply3, D.SupplyDC))]
        self.wires: dict = {w['id']: dict(w) for w in nl['wires']}
        self.wseq = 0
        self.mech: dict = {}
        for m in nl['mech']:
            cls = MK.KINDS.get(m.get('type'))
            if cls is not None and m.get('id'):
                self.mech[str(m['id'])] = cls(self, m)
        self.faults: dict = {}
        self.fseq = 0
        self.cf: dict = {}
        self.loose: dict = {}
        self.open_w: set = set()
        self.shorts: list = []
        self.events: list = []
        self.eseq = 0
        self.locked = False
        self.tag = ''
        self.cabinet = False
        self.flags = {'energised': True}
        self.ac = None
        self.dc = None
        self.dirty = True
        self.n_solves = 0
        self.n_steps = 0
        self._sig = self._signature()

    # ---------------- events ----------------
    def ev(self, kind, **kw):
        self.eseq += 1
        e = {'seq': self.eseq, 't': round(self.t, 3), 'kind': kind}
        e.update({k: v for k, v in kw.items() if v is not None})
        self.events.append(e)
        if len(self.events) > MAX_EVENTS:
            del self.events[:MAX_EVENTS // 4]
        return e

    def safety(self, code, **kw):
        return self.ev('safety', code=code, **kw)

    def events_since(self, seq=0, limit=500):
        return [e for e in self.events if e['seq'] > seq][-max(1, limit):]

    # ---------------- lookups ----------------
    def speed_of(self, src):
        d = self.devs.get(str(src or ''))
        if isinstance(d, D.Motor):
            return d.s
        m = self.mech.get(str(src or ''))
        if isinstance(m, MK.Shaft):
            return m.rpm
        return 0.0

    def mech_actuates(self, a):
        return MK.actuates(self, a)

    def has_term(self, ref):
        cid, _, t = str(ref).partition(':')
        d = self.devs.get(cid)
        return d is not None and t in d.terms()

    def powered(self):
        return any(s.on for s in self.supplies)

    # ---------------- network ----------------
    def _end(self, ref):
        return ref + '~w' if ref in self.loose else ref

    def _build(self, mode, extra=None):
        net = Net(mode)
        for d in self.order:
            d.emit(net)
        for w in self.wires.values():
            if w['id'] in self.open_w:
                continue
            net.link(self._end(w['from']), self._end(w['to']))
        for term, r in self.loose.items():
            net.y(term + '~w', term, 1.0 / max(1e-3, r))
        for a, b in self.shorts:
            net.link(a, b)
        if extra is not None:
            extra(net)
        return net

    def _solve_pair(self, extra=None):
        ac = dc = None
        for _ in range(4 if self.rects else 1):
            ac = self._build('ac', extra).solve()
            if not self.has_dc:
                return ac, ZERO
            for r in self.rects:
                r.set_ac(ac)
            dc = self._build('dc', extra).solve()
            changed = False
            for r in self.rects:
                changed = r.update_eq(dc) or changed
            if not changed:
                break
        return ac, dc

    def _solve(self):
        self.ac, self.dc = self._solve_pair()
        self.n_solves += 1
        for d in self.order:
            d.drive(self.ac, self.dc)
        self.dirty = False

    def ensure(self):
        if self.dirty or self.ac is None:
            self._solve()

    def _signature(self):
        return tuple(d.sig() for d in self.order)

    # ---------------- time ----------------
    def advance(self, dt=0.02):
        """Move the simulation clock by dt seconds (event to event inside)."""
        t_end = self.t + max(0.0, float(dt))
        self.n_steps += 1
        guard = 0
        while self.t < t_end - 1e-12 and guard < 200:
            guard += 1
            if self.dirty or self.ac is None:
                self._solve()
            h = t_end - self.t
            for d in self.order:
                tn = d.tnext()
                if tn < h:
                    h = tn
            h = max(h, 1e-6)
            for d in self.p1:
                d.adv(h)
            for m in self.mech.values():
                m.adv(h)
            for d in self.p3:
                d.post(h)
            self.t += h
            sig = self._signature()
            if sig != self._sig:
                self._sig = sig
                self.dirty = True
        if self.t > t_end:
            self.t = t_end
        if self.dirty:
            self._solve()

    def run(self, seconds, dt=0.02):
        n = int(round(seconds / dt))
        for _ in range(max(0, n)):
            self.advance(dt)

    # ---------------- operation ----------------
    def operate(self, dev, action, value=None, hold=None, actor=None):
        """Operate a device (press / release / on / off / toggle / select / reset / push / plug / unplug / actuate). '' or an error text."""
        d = self.devs.get(str(dev))
        if d is None:
            return _tr('没有元件 {dev}', dev=dev)
        err = d.op(str(action), value, hold)
        if err:
            return err
        self.dirty = True
        self.ev('operate', dev=d.id, action=str(action), value=value, hold=hold, actor=actor)
        if isinstance(d, D.FR) and action == 'reset' and not d.tripped:
            self._resolve([f for f in self.faults.values() if f['kind'] == 'fr_tripped' and f['target'] == d.id], actor, 'reset')
        self._sig = self._signature()
        return ''

    def power(self, on, actor=None):
        """Switch the supply (cabinet feeder) on or off. Locked out: switching on is refused and logged as a safety event."""
        on = bool(on)
        if on and self.locked:
            self.safety('power_on_locked', actor=actor, tag=self.tag)
            return _tr('电源已上锁挂牌（{tag}），先解锁', tag=self.tag or '-')
        for s in self.supplies:
            s.on = on
        self.dirty = True
        self.ev('power', on=on, actor=actor)
        return ''

    def lockout(self, on, tag='', actor=None):
        if on and self.powered():
            return _tr('先断开电源再上锁挂牌')
        self.locked = bool(on)
        self.tag = str(tag or '') if on else ''
        self.ev('lockout' if on else 'unlock', tag=self.tag or None, actor=actor)
        return ''

    def open_cabinet(self, opened, actor=None):
        self.cabinet = bool(opened)
        self.dirty = True
        self.ev('cabinet', open=self.cabinet, actor=actor)
        return ''

    # ---------------- PLC ----------------
    def plc_inputs(self):
        self.ensure()
        out = {}
        for d in self.order:
            if isinstance(d, D.Plc):
                out.update(d.ins)
        return out

    def set_plc_outputs(self, outs):
        for d in self.order:
            if isinstance(d, D.Plc):
                for name in d.outs:
                    v = bool((outs or {}).get(name))
                    if v != d.outs[name]:
                        d.outs[name] = v
                        self.dirty = True

    # ---------------- values ----------------
    def get(self, path):
        """'KM1' (picked), 'M1.rpm', 'HL1' (lit), 'FU1' (blown), 'FR1' (tripped), 'SA1' (position), 'PLC.I0.0' or 'PLC.SB1',
        'mech.SP.rpm', 'mech.X.pos', 'power'."""
        self.ensure()
        path = str(path)
        if path == 'power':
            return self.powered()
        head, _, rest = path.partition('.')
        if head == 'mech':
            mid, _, key = rest.partition('.')
            m = self.mech.get(mid)
            return None if m is None else (m.view() if not key else m.view().get(key))
        d = self.devs.get(head)
        if d is None:
            return None
        return d.value() if not rest else d.get(rest)

    def machine_state(self):
        rows = self.nl.get('machine') or [{'label': d.d.get('label') or d.id, 'src': f'{d.id}.rpm', 'unit': 'r/min'} for d in self.order
                                           if isinstance(d, D.Motor)]
        return [{'label': r.get('label') or r.get('src'), 'src': r.get('src'), 'unit': r.get('unit') or '', 'fmt': r.get('fmt') or '',
                 'value': self.get(r.get('src'))} for r in rows]

    def state(self):
        """Live state for the schematic and the operating panel."""
        self.ensure()
        devs, cont = {}, {}
        for d in self.order:
            devs[d.id] = d.view()
            cs = d.contacts()
            if cs:
                cont[d.id] = {c['name']: bool(d.act(c)) != (c['kind'] in ('NC', 'TNC')) for c in cs}
        out = {'t': round(self.t, 3), 'power': {'on': self.powered(), 'locked': self.locked, 'tag': self.tag}, 'cabinet': self.cabinet,
               'devs': devs, 'contacts': cont, 'mech': {k: m.view() for k, m in self.mech.items()}, 'machine': self.machine_state(),
               'seq': self.eseq, 'energised': bool(self.flags.get('energised'))}
        if self.flags.get('energised'):
            nodes = {}
            for d in self.order:
                for t in d.terms():
                    ref = f'{d.id}:{t}'
                    va = abs(self.ac.v(ref))
                    vd = self.dc.v(ref) if self.dc is not None else 0.0
                    if va > 0.5 or abs(vd) > 0.5:
                        nodes[ref] = [round(va, 1), round(vd, 1)]
            out['nodes'] = nodes
        return out

    # ---------------- multimeter ----------------
    def measure(self, a, b, mode, actor=None):
        """Multimeter between probe a (red) and b (black): mode acv | dcv | ohm | cont.
        -> {mode, value, unit, display, beep, live, powered}; an error -> {'error': text}."""
        mode = str(mode or 'acv')
        if mode not in MODES:
            return {'error': _tr('万用表没有这个档位：{m}', m=mode)}
        for x in (a, b):
            if not self.has_term(x):
                return {'error': _tr('没有端子 {t}', t=x)}
        self.ensure()

        def meter(net):
            net.node(a)
            net.node(b)
            net.y(a, b, METER_G)
        ac, dc = self._solve_pair(meter)
        va, vd = ac.vd(a, b), dc.vd(a, b)
        live = max(abs(ac.v(a)), abs(ac.v(b)), abs(dc.v(a)), abs(dc.v(b))) > 5.0 or abs(va) > 1.0 or abs(vd) > 1.0
        r = {'mode': mode, 'a': a, 'b': b, 'powered': self.powered(), 'live': bool(live), 'beep': False}
        if mode == 'acv':
            v = abs(va)
            v = 0.0 if v < 0.01 else v
            r.update(value=round(v, 2), unit='V~', display=_fmt_v(v))
        elif mode == 'dcv':
            v = 0.0 if abs(vd) < 0.01 else vd
            r.update(value=round(v, 2), unit='V', display=_fmt_v(v))
        else:
            def probe(net):
                net.node(a)
                net.node(b)
                net.isrc(b, a, 1e-3)              # 1 mA test current out of the red probe, back into the black one
            net = self._build('ohm', probe).solve()
            ohm = net.vd(a, b) / 1e-3
            ohm = None if (ohm > OL_OHM or ohm < -1.0) else max(0.0, ohm)
            r.update(value=None if ohm is None else round(ohm, 3), unit='Ω', display=_fmt_ohm(ohm))
            if mode == 'cont':
                r['beep'] = ohm is not None and ohm < 1.0
            if live:
                r['violation'] = 'ohm_live'
        self.ev('measure', a=a, b=b, mode=mode, value=r['value'], display=r['display'], beep=r['beep'] or None, live=r['live'],
                powered=r['powered'], actor=actor)
        if r.get('violation'):
            self.safety('ohm_live', a=a, b=b, actor=actor)
        return r

    # ---------------- faults ----------------
    def _wire_ref(self, target):
        t = str(target or '')
        if t in self.wires:
            return t
        for w in self.wires.values():
            if w.get('no') == t or (t.startswith('no:') and w.get('no') == t[3:]):
                return w['id']
        return None

    def _check_target(self, kind, target, b=None):
        """-> (normalised target, error)."""
        if kind not in F.KINDS:
            return None, _tr('不认识的电路故障 {k}', k=kind)
        tt = F.KINDS[kind][1]
        t = str(target or '')
        dev_id, _, sub = t.partition(':')
        dev = self.devs.get(dev_id)
        if tt == 'wire':
            w = self._wire_ref(t)
            return (w, '') if w else (None, _tr('没有导线 {t}', t=t))
        if tt in ('terminal', 'pair'):
            if not self.has_term(t):
                return None, _tr('没有端子 {t}', t=t)
            if tt == 'pair' and not self.has_term(b):
                return None, _tr('短路需要两个端子（b）')
            return t, ''
        if dev is None:
            return None, _tr('没有元件 {t}', t=dev_id)
        if tt == 'contact':
            names = [c['name'] for c in dev.contacts()]
            if sub == 'main' and isinstance(dev, D.Contactor):
                return t, ''
            if not sub and len(names) == 1:
                return f'{dev_id}:{names[0]}', ''
            if sub not in names:
                return None, _tr('{d} 没有触点 {s}（有：{all}）', d=dev_id, s=sub, all=_tr('、').join(names))
            return t, ''
        ok = {'coil': (isinstance(dev, D.Coil) and not isinstance(dev, D.Solenoid)) or (isinstance(dev, D.Switch) and dev.shunt() is not None), 'fuse': isinstance(dev, D.Fuse), 'motor': isinstance(dev, D.Motor),
              'fr': isinstance(dev, D.FR), 'limit': isinstance(dev, D.Limit), 'transformer': isinstance(dev, D.Transformer),
              'rectifier': isinstance(dev, D.Rectifier), 'load': isinstance(dev, (D.Lamp, D.Solenoid))}.get(tt, False)
        if not ok:
            return None, _tr('{d} 不能设"{k}"故障', d=dev_id, k=F.label(kind))
        return t, ''

    def inject(self, kind=None, target=None, b=None, point=None, symptom=None, actor=None, **params):
        """Inject a fault. -> (fault dict, '') or (None, error). point = fault-switch number of the netlist."""
        fp = None
        if point is not None:
            fp = next((x for x in self.nl.get('fault_points') or [] if str(x.get('no')) == str(point)), None)
            if fp is None:
                return None, _tr('没有故障点 {n}', n=point)
            kind, target, b = fp.get('kind'), fp.get('target'), fp.get('b')
            params = {**{k: v for k, v in fp.items() if k in ('r', 'factor', 'phase')}, **params}
            symptom = symptom or fp.get('symptom')
        t, err = self._check_target(kind, target, b)
        if err:
            return None, err
        if any(f['kind'] == kind and f['target'] == t and f.get('b') == b for f in self.faults.values()):
            return None, _tr('这个故障已经设置了')
        self.fseq += 1
        fid = f'F{self.fseq}'
        f = {'id': fid, 'kind': kind, 'target': t, 'label': F.label(kind), 'symptom': symptom or F.symptom(kind, t, self, b), 'at': round(self.t, 3)}
        if b:
            f['b'] = str(b)
        if fp is not None:
            f['point'] = fp.get('no')
        for k in ('r', 'factor', 'phase'):
            if params.get(k) is not None:
                f[k] = params[k]
        self.faults[fid] = f
        if kind == 'fr_tripped':
            self.devs[t].tripped = True
            self.devs[t].H = 0.0
        self._apply_faults()
        self.ev('fault_inject', id=fid, fault=kind, target=t, b=f.get('b'), point=f.get('point'), actor=actor)
        return dict(f), ''

    def clear(self, fid=None, actor=None):
        ids = [fid] if fid else list(self.faults)
        for i in ids:
            f = self.faults.pop(i, None)
            if f and f['kind'] == 'fr_tripped' and f['target'] in self.devs:
                self.devs[f['target']].tripped = False
            if f and f['kind'] == 'fuse_blown':
                dev = self.devs.get(f['target'].split(':')[0])
                if isinstance(dev, D.Fuse):
                    dev.replace()
        self._apply_faults()
        self.ev('fault_clear', id=fid, actor=actor)
        return ''

    def fault_list(self):
        return [dict(f) for f in self.faults.values()]

    def _apply_faults(self):
        for d in self.order:
            d.flt = {}
        self.cf, self.loose, self.open_w, self.shorts = {}, {}, set(), []
        for f in self.faults.values():
            k, t = f['kind'], f['target']
            dev_id, _, sub = t.partition(':')
            dev = self.devs.get(dev_id)
            if k == 'open_wire':
                self.open_w.add(t)
            elif k == 'loose_terminal':
                self.loose[t] = float(f.get('r') or 1500.0)
            elif k in ('contact_no_close', 'contact_welded'):
                mode = 'no_close' if k == 'contact_no_close' else 'welded'
                names = [c['name'] for c in dev.contacts() if c.get('main')] if sub == 'main' else [sub]
                for n in names:
                    self.cf[(dev_id, n)] = mode
            elif k == 'coil_open':
                dev.flt['coil_open'] = True
            elif k == 'load_open':
                dev.flt['load_open'] = True
            elif k == 'fuse_blown':
                poles = [i for i, (a, b) in enumerate(dev.pole_terms()) if not sub or f'{a}-{b}' == sub] or [0]
                dev.flt.setdefault('fuse_blown', set()).update(poles)
            elif k == 'motor_phase_open':
                dev.flt.setdefault('phase_open', set()).add((sub or f.get('phase') or 'U').upper())
            elif k == 'fr_low':
                dev.flt['fr_low'] = float(f.get('factor') or 0.3)
            elif k == 'sq_misaligned':
                dev.flt['sq_misaligned'] = True
            elif k == 'tc_secondary_open':
                secs = dev.secs()
                dev.flt.setdefault('sec_open', set()).add(sub or (secs[0]['name'] if secs else ''))
            elif k == 'diode_open':
                dev.flt.setdefault('diode_open', set()).add(sub or 'D1')
            elif k == 'short':
                self.shorts.append((t, f['b']))
        self.dirty = True
        self._sig = self._signature()

    def _resolve(self, fl, actor, action):
        if not fl:
            return []
        for f in fl:
            self.faults.pop(f['id'], None)
            self.ev('fault_fixed', id=f['id'], fault=f['kind'], target=f['target'], action=action, actor=actor)
        self._apply_faults()
        return [f['id'] for f in fl]

    # ---------------- repair ----------------
    def _matches(self, f, target):
        t, ft = str(target), f['target']
        if t == ft:
            return True
        if f['kind'] == 'short':
            return t in (ft, f.get('b')) or t == f'{ft}|{f.get("b")}'
        if f['kind'] in ('open_wire', 'loose_terminal'):
            return f['kind'] == 'loose_terminal' and ':' not in t and ft.split(':')[0] == t      # tighten every screw of a device
        return ':' in ft and ':' not in t and ft.split(':')[0] == t

    def repair(self, target, action, value=None, actor=None):
        """A repair action by the student. -> {ok, fixed: [fault ids], msg}. Done with the power on: also a safety event."""
        target, action = str(target or ''), str(action or '')
        if action not in F.REPAIR_ACTIONS:
            return {'ok': False, 'fixed': [], 'msg': _tr('不认识的维修动作 {a}', a=action)}
        powered = self.powered()
        if powered:
            self.safety('live_repair', target=target, action=action, actor=actor)
        hit = [f for f in self.faults.values() if self._matches(f, target) and action in F.FIX.get(f['kind'], ())]
        fixed = self._resolve(hit, actor, action)
        extra = ''
        dev = self.devs.get(target.split(':')[0])
        if isinstance(dev, D.Fuse) and action == 'replace' and any(dev.blown):
            dev.replace()
            extra = 'fuse'
        if isinstance(dev, D.FR):
            if action == 'reset' and dev.tripped:
                extra = 'reset' if not dev.reset() else ''
            elif action == 'adjust' and value is not None:
                try:
                    dev.p['setting'] = max(0.05, float(value))
                    extra = 'adjust'
                except (TypeError, ValueError):
                    pass
            elif action == 'replace':
                dev.tripped, dev.H = False, 0.0
                extra = 'replace'
        if isinstance(dev, D.Switch) and action == 'reset':
            dev.tripped = False
            extra = 'reset'
        ok = bool(fixed or extra)
        self.dirty = True
        self._sig = self._signature()
        self.ev('repair', target=target, action=action, value=value, ok=ok, fixed=fixed or None, powered=powered, locked=self.locked, actor=actor)
        return {'ok': ok, 'fixed': fixed, 'msg': '' if ok else _tr('{t} 上没有需要"{a}"的问题', t=target, a=F.REPAIR_LABEL.get(action, action))}

    # ---------------- wiring edits ----------------
    def add_wire(self, a, b, no=None, via=None, actor=None):
        a, b = str(a or ''), str(b or '')
        for x in (a, b):
            if not self.has_term(x):
                return None, _tr('没有端子 {t}', t=x)
        if a == b:
            return None, _tr('导线两端是同一个端子')
        self.wseq += 1
        wid = f'U{self.wseq}'
        while wid in self.wires:
            self.wseq += 1
            wid = f'U{self.wseq}'
        w = {'id': wid, 'from': a, 'to': b, 'user': True}
        if no:
            w['no'] = str(no)
        if via:
            w['via'] = [list(p) for p in via]
        self.wires[wid] = w
        self.dirty = True
        self.ev('wire_add', id=wid, a=a, b=b, no=w.get('no'), actor=actor)
        self._bypass_check(a, b, actor)
        return dict(w), ''

    def remove_wire(self, wid, actor=None):
        w = self.wires.pop(str(wid), None)
        if w is None:
            return _tr('没有导线 {w}', w=wid)
        self.open_w.discard(w['id'])
        self.dirty = True
        self.ev('wire_remove', id=w['id'], a=w['from'], b=w['to'], actor=actor)
        return ''

    def _bypass_check(self, a, b, actor):
        """A jumper across an e-stop or overload contact is logged as a safety event (a veto item in exams)."""
        for d in self.order:
            crit = (isinstance(d, D.Button) and d.kind == 'estop') or isinstance(d, D.FR)
            if not crit:
                continue
            for c in d.contacts():
                if c['kind'] == 'NC' and {a, b} == {d.T(c['a']), d.T(c['b'])}:
                    self.safety('bypass', dev=d.id, contact=c['name'], actor=actor)

    def reset_state(self):
        """Back to the initial state (devices, machine, time kept), faults and wiring edits kept."""
        for d in self.order:
            d.init()
        for m in self.mech.values():
            m.init()
        self._apply_faults()
        self.dirty = True
