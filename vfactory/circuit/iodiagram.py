"""PLC I/O wiring diagram of a control cell (7.0 E2): a netlist generated from the cell's I/O table and linked to the cell simulation.

A control cell with the circuit layer switched on holds one more part, a 'circuit' part with params {io_link: true, style: 'pnp' |
'npn'} (layer_comp / add_layer; the PLC scenes switch it on with their 'circuit_layer' flag, teachers with the circuit panel). It
has no netlist of its own: control/sim.py CircuitComp builds it here from the cell's I/O table whenever the cell is built.

  sheet pwr    mains L1/N through QF1 to the PLC's own supply L/N
  sheets di*   one per input byte (I0.x, I1.x ...): the 24 V sensor supply L+/M of the PLC, one field device per BOOL input with an
               address, the DI terminals and the input common 1M. PNP (source) wiring: 1M to M, the device switches L+ onto the
               input; NPN (sink) wiring: 1M to L+, the device switches the input to M.
               Field devices: pushbutton / emergency stop SB, selector SA, 3-wire PNP/NPN sensor B (photoelectric and proximity
               sensors, level and label sensors), 2-wire magnetic switch B (cylinder end positions), position switch SQ, thermal
               overload contact FR, rotation monitor KS (motor running), potential-free contact K (signals from another controller).
  sheets dq*   relay outputs, five on one common (1L: Q0.0-Q0.4, 2L: Q0.5-Q1.1 ...), each with its load on the 24 V DC supply G1:
               contactor coil KM (motors, conveyors), indicator lamp HL, solenoid valve YV (cylinders, stoppers, valves),
               interface relay KA (commands to another controller).

The link (CircuitComp.link_feed / link_drive, used by CellSim.inputs / apply_outputs): every scan the field devices take the state
of the cell's own parts (button pressed, sensor detecting, overload tripped; the cell's sensor faults included), the circuit settles
and the PLC inputs are read at the DI terminals; the PLC outputs close the DQ contacts and the cell's actuators follow the loads
(coil picked up, lamp lit). A wire_break on a linked point is an open wire in this circuit (DI wire 'I0.0', DQ wire 'Q0.0'),
never a flag in the cell as well. INT/DINT points and points without an address are not drawn and work as before.
"""
from __future__ import annotations

import re

# Display texts: Chinese source, English through vfactory/locale/en.json where the netlist is served (netlist.translated).
NAME = 'PLC I/O 接线图'
DESC = '按控制单元的 I/O 表自动生成：PLC 电源、输入端子上的按钮和传感器、继电器输出上的线圈、指示灯和电磁阀。现场设备跟着单元里的设备动作。'
SHEET_PWR = 'PLC 电源'
T_MAINS = '交流电源 220V'
T_QF = 'PLC 电源开关'
T_PLC = 'PLC（直流输入，继电器输出）'
T_G1 = '输出回路 24V 直流电源'
T_X = '端子排'

COMP_ID = 'EIO'
ADDR = re.compile(r'^%?([IQ])X?(\d+)\.([0-7])$', re.I)
PITCH = 6                 # one zone per column
Y_DEV, Y_TERM, Y_P, Y_M, H = 9, 19, 3, 5, 22

# (part type, signal) -> field device of a PLC input
CYL = {('pusher', 'front'), ('pusher', 'back'), ('pivot_arm', 'turned'), ('pivot_arm', 'home'), ('gripper', 'closed'), ('pick_place', 'x_back'),
       ('pick_place', 'x_front'), ('pick_place', 'z_top'), ('pick_place', 'z_bottom'), ('chain_transfer', 'is_up')}
POS = {('turntable', 'home'), ('turntable', 'turned'), ('lift', 'bottom'), ('lift', 'top'), ('stacker_crane', 'fork_home'),
       ('stacker_crane', 'fork_left_end'), ('stacker_crane', 'fork_right_end'), ('pick_place', 'x_at'), ('pick_place', 'z_at')}
SENS = {('turntable', 'part'), ('lift', 'part'), ('stacker_crane', 'loaded'), ('labeler', 'gap'), ('labeler', 'low'), ('filler', 'level'),
        ('filler', 'tank_ok'), ('gripper', 'holding'), ('pick_place', 'gripped')}
# (part type, signal) -> load of a PLC output
DRIVES = {'motor', 'chain_transfer', 'turntable', 'lift', 'belt_conveyor', 'roller_conveyor', 'curved_conveyor'}
VALVES = {('pusher', 'extend'), ('pusher', 'retract'), ('stopper', 'raise'), ('stopper', 'lower'), ('pivot_arm', 'turn'), ('gripper', 'close'),
          ('pick_place', 'x_ext'), ('pick_place', 'z_down'), ('pick_place', 'grip'), ('chain_transfer', 'up'), ('lift', 'up'), ('turntable', 'turn'),
          ('filler', 'valve'), ('stacker_crane', 'fork_left'), ('stacker_crane', 'fork_right'), ('stacker_crane', 'lift')}


# ---------------------------------------------------------------- the layer part
def is_layer(c):
    return isinstance(c, dict) and c.get('type') == 'circuit' and bool((c.get('params') or {}).get('io_link'))


def has_layer(cell):
    return any(is_layer(c) for c in (cell or {}).get('components') or [])


def layer_comp(cell, style='pnp'):
    """The circuit part that carries the diagram (a small cabinet in a corner of the cell)."""
    from ..i18n import label
    L, W = ((cell or {}).get('size') or [8, 4])[:2]
    ids = {str(c.get('id')) for c in (cell or {}).get('components') or []}
    cid, k = COMP_ID, 1
    while cid in ids:
        k += 1
        cid = f'{COMP_ID}{k}'
    return {'id': cid, 'type': 'circuit', 'label': label(NAME), 'pos': [round(float(L) / 2 - 0.45, 3), round(float(W) / 2 - 0.35, 3), 0], 'rot': 0,
            'size': [0.6, 0.4], 'params': {'io_link': True, 'style': _style(style)}}


def add_layer(cell, opts=True):
    """Switch the layer on in a cell definition (in place; nothing happens when it is on already). opts: True or {'style': 'npn'}.
    7.0 S9 wiring tasks: opts['strip'] = [cell part ids, '1M']: the diagram starts without the wires of those parts' field devices
    (and of the input common 1M); the student wires them (params.edits, as any wiring change)."""
    if not has_layer(cell):
        style = opts.get('style') if isinstance(opts, dict) else None
        lc = layer_comp(cell, style or 'pnp')
        cell.setdefault('components', []).append(lc)
        refs = opts.get('strip') if isinstance(opts, dict) else None
        if refs:
            lc['params']['edits'] = {'remove': strip_ids(cell, lc['params']['style'], refs)}
    return cell


def strip_ids(cell, style, refs):
    """Ids of the generated wires that touch the input devices (sensors, switches) of the cell parts in refs, and the 1M wire when '1M'
    is in refs."""
    from . import netlist as N
    nl, link = build(cell, cell.get('io') or [], style)
    nl = N.load(nl)
    refs = {str(r) for r in refs}
    devs = {x['dev'] for x in link['in'] if str(x['comp']) in refs}      # input devices only: a pusher's valve stays wired
    out = []
    for w in nl['wires']:
        ends = (str(w['from']), str(w['to']))
        if any(e.split(':')[0] in devs for e in ends) or ('1M' in refs and 'PLC:1M' in ends):
            out.append(w['id'])
    return out


def remove_layer(cell):
    cell['components'] = [c for c in (cell or {}).get('components') or [] if not is_layer(c)]
    return cell


def _style(s):
    return 'npn' if str(s or '').lower() == 'npn' else 'pnp'


def _bit(a, d):
    m = ADDR.match(str(a or '').strip())
    if not m or m.group(1).upper() != d:
        return None
    return int(m.group(2)), int(m.group(3))


# ---------------------------------------------------------------- the netlist
def build(cell, io, style='pnp'):
    """(netlist, link) of a control cell: its definition (components) and I/O table. link = {style, in: [...], out: [...]}:
    in  {name, comp, signal, dev, kind: button | estop | switch | switch3 | sensor, nc, pos (switch3), wire}
    out {name, comp, signal, dev, read: want | lit, wire}"""
    from ..i18n import use
    with use('zh-CN'):                                   # texts in the source language; translated where they are served
        return _Builder(cell or {}, io or [], _style(style)).run()


class _Builder:
    def __init__(self, cell, io, style):
        from ..control import catalog as K
        self.K = K
        self.style = style
        self.comps = {str(c.get('id')): c for c in cell.get('components') or [] if c.get('id') and not is_layer(c)}
        self.ins, self.outs, seen = [], [], set()
        for e in io:
            if (e.get('type') or 'BOOL') != 'BOOL' or e.get('comp') not in self.comps or not e.get('name'):
                continue
            d = 'I' if e.get('dir') == 'in' else 'Q'
            b = _bit(e.get('addr'), d)
            if b is None or (d, b) in seen:
                continue
            seen.add((d, b))
            (self.ins if d == 'I' else self.outs).append((b, e))
        self.ins.sort(key=lambda x: x[0])
        self.outs.sort(key=lambda x: x[0])
        self.n_of = {}
        for _b, e in self.ins + self.outs:
            self.n_of[e['comp']] = self.n_of.get(e['comp'], 0) + 1
        self.devs, self.wires, self.sheets, self.cnt = [], [], [], {}
        self.byid = {}
        self.xterms, self.x1_draw = [], []
        self.di, self.dq = [], []
        self.plc_draw = []
        self.link = {'style': style, 'in': [], 'out': []}

    # ---------------- helpers
    def nid(self, prefix):
        self.cnt[prefix] = self.cnt.get(prefix, 0) + 1
        return f'{prefix}{self.cnt[prefix]}'

    def dev(self, cid, typ, label, params, **kw):
        d = {'id': cid, 'type': typ, 'label': label, 'params': params, 'draw': []}
        d.update(kw)
        self.devs.append(d)
        self.byid[cid] = d
        return d

    def draw(self, d, part, sheet, x, y, rot=0):
        d['draw'].append({'part': part, 'sheet': sheet, 'at': [x, y], 'rot': rot})

    def wire(self, a, b, no=None, via=None, wid=None):
        w = {'from': a, 'to': b}
        if wid:
            w['id'] = wid
        if no is not None:
            w['no'] = no
        if via:
            w['via'] = via
        self.wires.append(w)

    def out_of(self, c):
        """Output type of a 3-wire sensor: the part's own params.out (7.0 S9 sensor bench: a PNP card may get an NPN sensor),
        else the diagram's wiring style."""
        o = str((c.get('params') or {}).get('out') or '').lower()
        return o if o in ('pnp', 'npn') else self.style

    def xterm(self):
        self.xterms.append(str(len(self.xterms) + 1))
        return self.xterms[-1]

    def zlabel(self, e):
        c = self.comps[e['comp']]
        if self.n_of.get(e['comp'], 0) == 1:
            return c.get('label') or self.K.COMP_TYPES.get(c.get('type'), {}).get('label') or c['id']
        for sig, _t, desc in self.K.signals(c)['in' if e.get('dir') == 'in' else 'out']:
            if sig == e.get('signal'):
                return desc
        return e['name']

    # ---------------- run
    def run(self):
        plc = self.dev('PLC', 'plc', T_PLC, {'model': '', 'ac_in': True, 'supply': True, 'di_com': '1M', 'di': self.di, 'dq': self.dq}, review=True)
        self.power(plc)
        pages = {}
        for b, e in self.ins:
            pages.setdefault(b[0], []).append((b, e))
        keys = sorted(pages)
        for i, byte in enumerate(keys):
            self.di_page(plc, i, pages[byte], i == len(keys) - 1)
        groups = {}
        for b, e in self.outs:
            groups.setdefault((b[0] * 8 + b[1]) // 5, []).append((b, e))
        gk = sorted(groups)
        for i in range(0, len(gk), 2):
            self.dq_page(plc, i // 2, [(g, groups[g]) for g in gk[i:i + 2]])
        if self.xterms:
            x1 = self.dev('X1', 'terminal', T_X, {'terms': list(self.xterms)})
            x1['draw'] = self.x1_draw
        nl = {'format': 'vf-circuit', 'version': 1, 'id': 'plc_io', 'kind': 'generated', 'level': 1, 'name': NAME, 'desc': DESC,
              'style': self.style, 'sheets': self.sheets, 'components': self.devs, 'wires': self.wires, 'machine': [], 'panel': {},
              'fault_points': [], 'tests': []}
        return nl, self.link

    def xdraw(self, t, sheet, x, y):
        self.x1_draw.append({'part': t, 'sheet': sheet, 'at': [x, y], 'rot': 0})

    def power(self, plc):
        self.sheets.append({'id': 'pwr', 'name': SHEET_PWR, 'size': [12, 18], 'zones': 1})
        sup = self.dev('L', 'supply3', T_MAINS, {'v': 380})
        self.draw(sup, 'main', 'pwr', 2, 2)
        qf = self.dev('QF1', 'switch', T_QF, {'poles': 2, 'breaker': True, 'rating': 6, 'on': True}, review=True)
        self.draw(qf, 'main', 'pwr', 2, 6)
        self.draw(plc, 'L', 'pwr', 2, 15)
        self.draw(plc, 'N', 'pwr', 6, 15)
        self.wire('L:L1', 'QF1:1', 'L1')
        self.wire('L:N', 'QF1:3', 'N')
        self.wire('QF1:2', 'PLC:L', 'L11')
        self.wire('QF1:4', 'PLC:N', 'N11')

    # ---------------- inputs
    def di_page(self, plc, i, ents, last):
        sid = f'di{i}'
        a0, a1 = ents[0][0], ents[-1][0]
        n = len(ents)
        W = PITCH * (n + 1 + (1 if last else 0))
        self.sheets.append({'id': sid, 'name': f'DI I{a0[0]}.{a0[1]}–I{a1[0]}.{a1[1]}', 'size': [W, H], 'zones': W // PITCH,
                            'zone_labels': [''] + [self.zlabel(e) for _b, e in ents] + ([''] if last else [])})
        if i == 0:
            self.draw(plc, 'L+', sid, 1.5, Y_TERM)
            self.draw(plc, 'M', sid, 4.5, Y_TERM)
            src = {'L+': 'PLC:L+', 'M': 'PLC:M'}
        else:
            tp, tm = self.xterm(), self.xterm()
            self.xdraw(tp, sid, 1.5, Y_TERM)
            self.xdraw(tm, sid, 4.5, Y_TERM)
            self.wire('PLC:L+', f'X1:{tp}', 'L+')
            self.wire('PLC:M', f'X1:{tm}', 'M')
            src = {'L+': f'X1:{tp}', 'M': f'X1:{tm}'}
        sx, yr = {'L+': 1.5, 'M': 4.5}, {'L+': Y_P, 'M': Y_M}

        def rail(k, to, x):
            self.wire(src[k], to, k, [[sx[k], yr[k]], [x, yr[k]]])
        switch3 = {}
        for j, (b, e) in enumerate(ents):
            x = PITCH * (j + 1) + PITCH / 2
            t = f'I{b[0]}.{b[1]}'
            self.di.append({'t': t, 'name': e['name'], 'addr': f'%I{b[0]}.{b[1]}', 'desc': e.get('comment') or e['name']})
            self.draw(plc, t, sid, x, Y_TERM)
            c = self.comps[e['comp']]
            ctype, sig = c.get('type'), e.get('signal')
            nc = e.get('contact') == 'NC'
            lab = e.get('comment') or e['name']
            ent = {'name': e['name'], 'comp': e['comp'], 'signal': sig, 'nc': nc, 'wire': t}
            if ctype == 'switch' and int(self.K.param(c, 'positions') or 2) == 3:
                d = switch3.get(e['comp'])
                if d is None:
                    d = switch3[e['comp']] = self.dev(self.nid('SA'), 'selector', c.get('label') or lab,
                                                      {'positions': ['L', '0', 'R'], 'pos': '0', 'contacts': [{'t': '13-14', 'on': ['L']}, {'t': '23-24', 'on': ['R']}]})
                part = '13-14' if sig == 'left' else '23-24'
                ent.update(dev=d['id'], kind='switch3', pos='L' if sig == 'left' else 'R', nc=False)
                top, bot = part.split('-')
            elif ctype == 'switch':
                d = self.dev(self.nid('SA'), 'selector', lab, {'positions': ['0', '1'], 'pos': '0', 'contacts': [{'t': '13-14', 'on': ['1']}]})
                part, top, bot = '13-14', '13', '14'
                ent.update(dev=d['id'], kind='switch', nc=False)
            elif ctype in ('button', 'estop'):
                kind = 'estop' if ctype == 'estop' else ('nc' if nc else 'no')
                d = self.dev(self.nid('SB'), 'button', lab, {'kind': kind, 'color': 'red' if ctype == 'estop' else self.K.param(c, 'color') or 'green'})
                part = '11-12' if kind in ('nc', 'estop') else '13-14'
                top, bot = part.split('-')
                ent.update(dev=d['id'], kind='estop' if ctype == 'estop' else 'button', nc=True if ctype == 'estop' else nc)
            elif ctype in self.K.SENSORS or (ctype, sig) in SENS:
                d = self.dev(self.nid('B'), 'sensor', lab, {'wires': 3, 'out': self.out_of(c), 'nc': nc, 'linked': True})
                ent.update(dev=d['id'], kind='sensor')
                self.draw(d, 'main', sid, x, Y_DEV)
                rail('L+', f"{d['id']}:BN", x)
                rail('M', f"{d['id']}:BU", x + 2)
                self.wire(f"{d['id']}:BK", f'PLC:{t}', t, wid=t)
                self.link['in'].append(ent)
                continue
            elif (ctype, sig) in CYL:
                d = self.dev(self.nid('B'), 'sensor', lab, {'wires': 2, 'out': self.style, 'nc': nc, 'linked': True})
                part, top, bot = 'main', ('BU' if self.style == 'npn' else 'BN'), ('BN' if self.style == 'npn' else 'BU')
                ent.update(dev=d['id'], kind='sensor')
            else:
                sym, pre = ('sq', 'SQ') if (ctype, sig) in POS else ('fr', 'FR') if (ctype, sig) == ('motor', 'ol_ok') \
                    else ('ks', 'KS') if (ctype, sig) == ('motor', 'running') else ('no', 'K')
                contact = ('95-96:NC' if nc else '97-98:NO') if sym == 'fr' else ('11-12:NC' if nc else '13-14:NO')
                d = self.dev(self.nid(pre), 'sensor', lab, {'wires': 0, 'sym': sym, 'contact': contact, 'linked': True})
                part = contact.split(':')[0]
                top, bot = part.split('-')
                ent.update(dev=d['id'], kind='sensor')
            self.draw(d, part, sid, x, Y_DEV)
            rail('M' if self.style == 'npn' else 'L+', f"{d['id']}:{top}", x)
            self.wire(f"{d['id']}:{bot}", f'PLC:{t}', t, wid=t)
            self.link['in'].append(ent)
        if last:
            x = PITCH * (n + 1) + PITCH / 2
            self.draw(plc, '1M', sid, x, Y_TERM)
            rail('L+' if self.style == 'npn' else 'M', 'PLC:1M', x)

    # ---------------- outputs
    def dq_page(self, plc, i, groups):
        sid = f'dq{i}'
        a0, a1 = groups[0][1][0][0], groups[-1][1][-1][0]
        ncol = sum(1 + len(ents) for _g, ents in groups)
        W = PITCH * (1 + ncol)
        zl = ['']
        for _g, ents in groups:
            zl += [''] + [self.zlabel(e) for _b, e in ents]
        self.sheets.append({'id': sid, 'name': f'DQ Q{a0[0]}.{a0[1]}–Q{a1[0]}.{a1[1]}', 'size': [W, H], 'zones': W // PITCH, 'zone_labels': zl})
        if 'G1' not in self.byid:
            g1 = self.dev('G1', 'supply_dc', T_G1, {'v': 24}, review=True)
            self.draw(g1, 'main', sid, 3, Y_DEV)
            via = {'+': lambda x: [[3, Y_P], [x, Y_P]], '0V': lambda x: [[3, 15], [5, 15], [5, Y_M], [x, Y_M]]}
            src = {'+': 'G1:+', '0V': 'G1:-'}
        else:
            tp, t0 = self.xterm(), self.xterm()
            self.xdraw(tp, sid, 1.5, Y_TERM)
            self.xdraw(t0, sid, 4.5, Y_TERM)
            self.wire('G1:+', f'X1:{tp}', '24V')
            self.wire('G1:-', f'X1:{t0}', '0V')
            via = {'+': lambda x: [[1.5, Y_P], [x, Y_P]], '0V': lambda x: [[4.5, Y_M], [x, Y_M]]}
            src = {'+': f'X1:{tp}', '0V': f'X1:{t0}'}
        col = 1
        for g, ents in groups:
            com = f'{g + 1}L'
            x = PITCH * col + PITCH / 2
            col += 1
            self.draw(plc, com, sid, x, Y_TERM)
            self.wire(src['+'], f'PLC:{com}', '24V', via['+'](x))
            for b, e in ents:
                x = PITCH * col + PITCH / 2
                col += 1
                t = f'Q{b[0]}.{b[1]}'
                self.dq.append({'t': t, 'name': e['name'], 'addr': f'%Q{b[0]}.{b[1]}', 'com': com, 'desc': e.get('comment') or e['name']})
                self.draw(plc, t, sid, x, Y_TERM)
                c = self.comps[e['comp']]
                ctype, sig = c.get('type'), e.get('signal')
                lab = e.get('comment') or e['name']
                if ctype == 'lamp':
                    d = self.dev(self.nid('HL'), 'lamp', lab, {'vn': 24, 'w': 1.0, 'color': self.K.param(c, 'color') or 'green'})
                    part, p1, p2, read = 'main', '1', '2', 'lit'
                elif ctype in DRIVES and sig in ('run', 'fwd', 'rev', 'roll_fwd', 'roll_rev'):
                    d = self.dev(self.nid('KM'), 'contactor', lab, {'supply': 'dc', 'vn': 24, 'w': 6.0}, review=True)
                    part, p1, p2, read = 'coil', 'A1', 'A2', 'want'
                elif (ctype, sig) in VALVES:
                    d = self.dev(self.nid('YV'), 'solenoid', lab, {'role': 'valve', 'supply': 'dc', 'vn': 24, 'w': 4.8}, review=True)
                    part, p1, p2, read = 'coil', '1', '2', 'want'
                else:
                    d = self.dev(self.nid('KA'), 'relay', lab, {'supply': 'dc', 'vn': 24, 'w': 0.5})
                    part, p1, p2, read = 'coil', 'A1', 'A2', 'want'
                self.draw(d, part, sid, x, Y_DEV + 4, 180)            # pin 1 at the bottom (to the output), pin 2 at the top
                self.wire(f'PLC:{t}', f"{d['id']}:{p1}", t, wid=t)
                self.wire(src['0V'], f"{d['id']}:{p2}", '0V', via['0V'](x))
                self.link['out'].append({'name': e['name'], 'comp': e['comp'], 'signal': sig, 'dev': d['id'], 'read': read, 'wire': t})
