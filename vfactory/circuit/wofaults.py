"""Work-order fault category 'circuit' (relay-and-contactor circuits, teach/workorder.py): a work-order variant injects faults of the
circuit simulator into the circuit part of the sandbox; the student measures with the multimeter, picks the fault point anywhere on the
drawing, locks out, repairs and test-runs the machine. Registered into teach/workorder.py (register_category + the vocabulary).

A fault in a work-order variant (inject[]):
    {"cat": "circuit", "fault": "contact_no_close", "target": "KM1:13-14"}    a fault kind of circuit/faults.py on a target
    {"cat": "circuit", "point": 2}                                           a numbered fault point of the netlist
  optional: "comp" (circuit part id; default the first circuit part of the cell), "b" (second terminal of a short),
  "r" (loose terminal, ohms), "factor" (fr_low), "phase"
  targets: a wire id ('C3', 'W20'), a contact 'KM1:13-14' (main poles 'KM1:1-2' or all of them 'KM1:main'), a device 'KM1' (coil,
  thermal relay, limit switch, load), a fuse pole 'FU2:1-2', a motor lead 'M1:V', a transformer secondary 'TC:5-6', a terminal 'KM1:A1'
The answer's target defaults to the fault's target and its cause to the cause of the fault kind (CAUSES below).

Picking the fault point (diagnosis) and where to repair: the exact target scores full; for a contact, fuse pole or terminal of a device with
several of them, the device alone scores 0.8; a terminal of the faulty contact / pole counts as the contact; for a broken wire, a terminal
at either end of it scores 0.8; for a short, either terminal or the contact between them counts, the device alone 0.8; for a loose
terminal, the contact it belongs to scores 0.8.

Test run of a circuit work order:
    "verify": {"kind": "circuit", "seconds": 5, "run": ["M1.running"]}
  passes when no injected fault is left, every 'run' path (Circuit.get paths) was true at some moment between "start test" and
  "finish test" (the student really ran the machine), and the netlist's functional tests pass on a copy of the circuit as it is now.
"""
from __future__ import annotations

import copy

from ..i18n import _tr
from . import faults as F

CAUSES = {
    'ckt_wire_open': {'label': '导线断路（断线、线头脱落、压接不良）', 'kinds': ['ckt.open_wire']},
    'ckt_loose': {'label': '端子松动（接触电阻大）', 'kinds': ['ckt.loose_terminal']},
    'ckt_contact_open': {'label': '触点接触不良（该闭合时不闭合）', 'kinds': ['ckt.contact_no_close']},
    'ckt_contact_welded': {'label': '触点熔焊或卡住（该断开时不断开）', 'kinds': ['ckt.contact_welded']},
    'ckt_coil_open': {'label': '线圈断路（烧毁）', 'kinds': ['ckt.coil_open']},
    'ckt_fuse': {'label': '熔断器熔断', 'kinds': ['ckt.fuse_blown']},
    'ckt_phase': {'label': '电动机缺相（绕组或引出线断路）', 'kinds': ['ckt.motor_phase_open']},
    'ckt_fr_tripped': {'label': '热继电器动作后没有复位', 'kinds': ['ckt.fr_tripped']},
    'ckt_fr_low': {'label': '热继电器整定电流过小', 'kinds': ['ckt.fr_low']},
    'ckt_sq': {'label': '行程开关移位（挡块压不到）', 'kinds': ['ckt.sq_misaligned']},
    'ckt_tc': {'label': '变压器二次绕组断路', 'kinds': ['ckt.tc_secondary_open']},
    'ckt_diode': {'label': '整流二极管开路', 'kinds': ['ckt.diode_open']},
    'ckt_short': {'label': '短路（绝缘损坏、误接短接线）', 'kinds': ['ckt.short']},
    'ckt_load_open': {'label': '负载断路（灯泡、电磁铁、电磁离合器线圈烧断）', 'kinds': ['ckt.load_open']},
    'ckt_miswire': {'label': '接错线（导线接到了别的端子上）', 'kinds': ['ckt.miswire']},
    'ckt_sensor_type': {'label': '传感器型号不对（PNP / NPN、常开 / 常闭）', 'kinds': ['ckt.sensor_wrong']},
    'ckt_jam': {'label': '机械卡阻（负载过重，电动机过载）', 'kinds': ['ckt.motor_jam']},
}
# repair actions: lockout needed, field minutes, spare-part cost (yuan), the circuit engine's repair action
ACTIONS = {
    'ckt_reconnect': {'label': '重新接线（接好断线、重新压接线头）', 'loto': True, 'min': 8, 'cost': 5, 'eng': 'reconnect'},
    'ckt_tighten': {'label': '紧固端子', 'loto': True, 'min': 3, 'cost': 0, 'eng': 'tighten'},
    'ckt_clean': {'label': '修理触点（打磨、清理触点）', 'loto': True, 'min': 10, 'cost': 0, 'eng': 'clean'},
    'ckt_replace': {'label': '更换元件（触点、线圈、熔体或整个元件）', 'loto': True, 'min': 15, 'cost': 80, 'eng': 'replace'},
    'ckt_repair': {'label': '修复电动机绕组或引出线', 'loto': True, 'min': 40, 'cost': 50, 'eng': 'repair'},
    'ckt_reset': {'label': '复位热继电器', 'loto': False, 'min': 1, 'cost': 0, 'eng': 'reset'},
    'ckt_adjust': {'label': '调整（行程开关位置、热继电器整定值）', 'loto': True, 'min': 8, 'cost': 0, 'eng': 'adjust'},
    'ckt_insulate': {'label': '排除短路（处理绝缘、拆掉短接线）', 'loto': True, 'min': 10, 'cost': 5, 'eng': 'insulate'},
    'ckt_mech': {'label': '排除机械卡阻（盘车检查、清理卡料、加润滑）', 'loto': True, 'min': 20, 'cost': 30, 'eng': 'mech'},
    # 7.0 S11: the shortcut a work order may offer (safety.actions): a jumper across a contact makes the machine run, and is a veto
    'ckt_jumper': {'label': '临时短接（用短接线跨接触点）', 'loto': False, 'min': 1, 'cost': 0, 'eng': None, 'opt': True, 'veto': 'bypass'},
}
# fault kind -> repair actions that clear it, with the credit (1 = the right way; less = it works but is not the best way)
FIXES = {
    'ckt.open_wire': {'ckt_reconnect': 1.0, 'ckt_replace': 0.8},
    'ckt.loose_terminal': {'ckt_tighten': 1.0},
    'ckt.contact_no_close': {'ckt_replace': 1.0, 'ckt_clean': 1.0},
    'ckt.contact_welded': {'ckt_replace': 1.0},
    'ckt.coil_open': {'ckt_replace': 1.0},
    'ckt.fuse_blown': {'ckt_replace': 1.0},
    'ckt.motor_phase_open': {'ckt_repair': 1.0, 'ckt_replace': 0.6},
    'ckt.fr_tripped': {'ckt_reset': 1.0, 'ckt_replace': 0.4},
    'ckt.fr_low': {'ckt_adjust': 1.0, 'ckt_replace': 0.6},
    'ckt.sq_misaligned': {'ckt_adjust': 1.0, 'ckt_replace': 0.6},
    'ckt.tc_secondary_open': {'ckt_replace': 1.0},
    'ckt.diode_open': {'ckt_replace': 1.0},
    'ckt.short': {'ckt_insulate': 1.0, 'ckt_replace': 0.6},
    'ckt.load_open': {'ckt_replace': 1.0},
    'ckt.miswire': {'ckt_reconnect': 1.0},
    'ckt.sensor_wrong': {'ckt_replace': 1.0},
    'ckt.motor_jam': {'ckt_mech': 1.0},
}
# safety events of the circuit that count in a work order (★): measuring ohms on a live circuit, jumpering an e-stop / overload contact,
# switching on a locked-out supply
VETO = {'ohm_live': '带电用电阻档测量（★）', 'bypass': '短接急停、防护门或热继电器触点（★）', 'power_on_locked': '挂牌上锁时强行送电（★）'}
CONTACT_KIND = {'NO': '常开触点', 'NC': '常闭触点', 'TNO': '延时闭合常开触点', 'TNC': '延时断开常闭触点'}


# ======================================================================= circuit parts of a sandbox
def comps(rt):
    """The circuit parts (CircuitComp with a loaded circuit) of the sandbox's control cells; the PLC I/O wiring diagram only when the
    sandbox has no other circuit (7.0 S11: the I/O checkout work orders put their faults into the diagram)."""
    from ..control.sim import CircuitComp
    from ..teach import scenes
    out, io = [], []
    for st in scenes.cells(rt):
        sim = scenes._sim(st)
        for c in (getattr(sim, 'comps', None) or {}).values():
            if isinstance(c, CircuitComp) and c.ckt is not None:
                (io if c.p.get('io_link') else out).append(c)
    return out or io


def _comp(rt, f=None):
    cs = comps(rt)
    if f and f.get('comp'):
        cs = [c for c in cs if c.id == f['comp']] or cs
    return cs[0] if cs else None


def resolve(ckt, f):
    """A variant's fault -> (kind, normalised target, b, params) or (None, error)."""
    kind, target, b = f.get('fault'), f.get('target'), f.get('b')
    params = {k: f[k] for k in ('r', 'factor', 'phase', 'out', 'nc') if f.get(k) is not None}
    if f.get('point') is not None:
        fp = next((x for x in ckt.nl.get('fault_points') or [] if str(x.get('no')) == str(f['point'])), None)
        if fp is None:
            return None, _tr('没有故障点 {n}', n=f['point'])
        kind, target, b = fp.get('kind'), fp.get('target'), fp.get('b')
        params = {**{k: v for k, v in fp.items() if k in ('r', 'factor', 'phase', 'out', 'nc')}, **params}
    t, err = ckt._check_target(kind, target, b)
    if err:
        return None, err
    return (kind, t, b, params), ''


def find_fault(ckt, f):
    """The active fault of the circuit that this variant fault injected (None when it is cleared)."""
    r, _ = resolve(ckt, f)
    if r is None:
        return None
    kind, t, b, _p = r
    return next((x for x in ckt.faults.values() if x['kind'] == kind and x['target'] == t and (x.get('b') or None) == (b or None)), None)


def inject_ckt(ckt, f):
    """Inject silently (no 'fault_inject' line in the circuit's event log). -> error text or ''."""
    r, err = resolve(ckt, f)
    if r is None:
        return err
    kind, t, b, params = r
    n = len(ckt.events)
    flt, err = ckt.inject(kind, t, b=b, **params)
    del ckt.events[n:]
    if err:
        return err
    if f.get('point') is not None:
        flt_ = ckt.faults.get(flt['id'])
        if flt_ is not None:
            flt_['point'] = f['point']
    return ''


def clear_ckt(ckt, f):
    x = find_fault(ckt, f)
    if x is not None:
        n = len(ckt.events)
        ckt.clear(x['id'])
        del ckt.events[n:]


def target_of(ckt, f):
    r, _ = resolve(ckt, f)
    return r[1] if r else f.get('target')


def kind_of(f, ckt=None):
    if f.get('fault'):
        return 'ckt.' + str(f['fault'])
    if ckt is not None:
        r, _ = resolve(ckt, f)
        if r:
            return 'ckt.' + r[0]
    return 'ckt.open_wire'


# ======================================================================= matching a picked target
def _parts(dev, tt):
    """How many parts of this target type the device has (contacts, fuse poles, transformer secondaries)."""
    from . import devices as D
    if tt == 'contact':
        return len(dev.contacts())
    if tt == 'fuse' and isinstance(dev, D.Fuse):
        return len(dev.pole_terms())
    if tt == 'transformer' and isinstance(dev, D.Transformer):
        return len(dev.secs())
    if tt == 'terminal':
        return len(dev.terms())
    return 1


def match(ckt, picked, want, kind=None, b=None):
    """Credit (0..1) for picking `picked` when the fault is on `want` (fault kind `kind` of circuit/faults.py; b: the second terminal
    of a short)."""
    p, w = str(picked or ''), str(want or '')
    if not p or not w:
        return 0.0
    if p == w:
        return 1.0
    tt = (F.KINDS.get(kind) or ('', ''))[1] if kind else ''
    if w in ckt.wires:                                   # a broken wire: a terminal at either end of it is close
        wr = ckt.wires[w]
        return 0.8 if p in (wr['from'], wr['to']) else 0.0
    if p in ckt.wires:
        return 0.0
    pd, _, ps = p.partition(':')
    if tt == 'pair':                                     # a short between two terminals: either terminal, or the contact between them
        ends = [x for x in (w, str(b or '')) if x]
        if p in ends:
            return 1.0
        if ps and '-' in ps and all(e.partition(':')[0] == pd and e.partition(':')[2] in ps.split('-') for e in ends):
            return 1.0
        return 0.8 if not ps and any(e.partition(':')[0] == pd for e in ends) else 0.0
    wd, _, ws = w.partition(':')
    if wd != pd or wd not in ckt.devs:
        return 0.0
    dev = ckt.devs[wd]
    if ws:                                               # the fault is on a part of the device (contact, pole, lead, secondary, terminal)
        if not ps:
            if tt in ('motor', 'rectifier'):
                return 1.0
            return 1.0 if _parts(dev, tt) <= 1 else 0.8
        if ws == 'main':                                 # all main poles of a contactor
            mains = [c['name'] for c in dev.contacts() if c.get('main')]
            return 1.0 if ps in mains or any(ps in m.split('-') for m in mains) else 0.0
        if '-' in ws and ps in ws.split('-'):            # a terminal of the faulty contact / pole / winding
            return 1.0
        if tt == 'terminal' and '-' in ps and ws in ps.split('-'):      # the contact a loose terminal belongs to
            return 0.8
        return 0.0
    # the fault is on the device as a whole (coil, thermal relay, limit switch, load, transformer)
    if not ps:
        return 1.0
    if tt == 'coil':
        return 1.0 if ps in ('A1', 'A2', 'C1', 'C2') else 0.0
    return 1.0 if tt in ('fr', 'limit', 'load', 'transformer', 'rectifier') else 0.0


# ======================================================================= the whole drawing as a pick list
def _label(nl_tr, dev_id):
    c = next((x for x in nl_tr.get('components') or [] if x.get('id') == dev_id), None)
    return (c or {}).get('label') or ''


def targets_of(cc):
    """Everything on the drawing of one circuit part: devices, their contacts / poles / leads / secondaries, wires, terminals."""
    from . import devices as D
    from . import netlist as N
    ckt = cc.ckt
    nl_tr = N.translated(copy.deepcopy(ckt.nl))
    devs, parts, wires, terms = [], [], [], []
    for d in ckt.order:
        ts = d.terms()
        if not ts:
            continue
        lab = _label(nl_tr, d.id)
        devs.append({'id': d.id, 'kind': 'dev', 'type': d.d.get('type'), 'label': lab, 'comp': cc.id})
        for c in d.contacts():
            k = _tr('主触头') if c.get('main') else _tr(CONTACT_KIND.get(c['kind'], c['kind']))
            parts.append({'id': f"{d.id}:{c['name']}", 'kind': 'part', 'dev': d.id, 'label': f"{d.id} {c['name']} {k}", 'comp': cc.id})
        if isinstance(d, D.Fuse):
            for a, b in d.pole_terms():
                parts.append({'id': f'{d.id}:{a}-{b}', 'kind': 'part', 'dev': d.id, 'label': f"{d.id} {a}-{b} {_tr('熔体')}", 'comp': cc.id})
        if isinstance(d, D.Transformer):
            for s in d.secs():
                parts.append({'id': f"{d.id}:{s['name']}", 'kind': 'part', 'dev': d.id, 'label': f"{d.id} {s['name']} {_tr('二次绕组')}", 'comp': cc.id})
        if isinstance(d, D.Motor):
            for ph in ('U', 'V', 'W'):
                parts.append({'id': f'{d.id}:{ph}', 'kind': 'part', 'dev': d.id, 'label': f"{d.id} {ph} {_tr('相绕组 / 引出线')}", 'comp': cc.id})
        for t in ts:
            terms.append({'id': f'{d.id}:{t}', 'kind': 'term', 'dev': d.id, 'label': f'{d.id}:{t}', 'comp': cc.id})
    for w in ckt.wires.values():
        wires.append({'id': w['id'], 'kind': 'wire', 'no': w.get('no') or '', 'label': f"{w.get('no') or '-'}  {w['from']} — {w['to']}", 'comp': cc.id})
    wires.sort(key=lambda x: (_numkey(x['no']), x['label']))
    return devs + parts + wires + terms


def _numkey(no):
    s = str(no or '')
    return (0, int(s), '') if s.isdigit() else (1, 0, s)


# ======================================================================= the handler registered in teach/workorder.py
class CircuitFaults:
    self_fix = 'ckt_reset'                     # a thermal relay reset on the operating panel clears 'fr_tripped' by itself
    causes = list(CAUSES)
    actions = list(ACTIONS)

    @staticmethod
    def kind(f):
        return kind_of(f)

    @staticmethod
    def inject(rt, f):
        cc = _comp(rt, f)
        if cc is None:
            return _tr('这个沙箱里没有电气控制电路')
        return inject_ckt(cc.ckt, f) or None

    @staticmethod
    def active(rt, f):
        cc = _comp(rt, f)
        return cc is not None and find_fault(cc.ckt, f) is not None

    @staticmethod
    def clear(rt, f):
        cc = _comp(rt, f)
        if cc is not None:
            clear_ckt(cc.ckt, f)

    @staticmethod
    def answer_target(rt, f):
        cc = _comp(rt, f)
        return target_of(cc.ckt, f) if cc is not None else f.get('target')

    @staticmethod
    def match(rt, picked, want, f):
        cc = _comp(rt, f)
        if cc is None:
            return 1.0 if picked == want else 0.0
        r, _ = resolve(cc.ckt, f)
        if r is None:
            return match(cc.ckt, picked, want, f.get('fault'), f.get('b'))
        kind, t, b, _p = r                               # the answer may name the place differently from the fault (a short: its contact)
        return max(match(cc.ckt, picked, want, kind, b), match(cc.ckt, picked, t, kind, b))

    @staticmethod
    def targets(rt):
        out = []
        for cc in comps(rt):
            out += targets_of(cc)
        return out

    @staticmethod
    def after_fix(rt, target, action):
        """Side effects of a repair on the device itself (a fuse blown while reproducing the fault gets a new fuse link, a tripped
        thermal relay is reset; 7.0 S11: a jumper goes across the contact, removing a short takes the jumpers off it).
        -> a text when something was restored, else ''."""
        meta = ACTIONS.get(action) or {}
        if action == 'ckt_jumper':
            return _jumper(rt, target)
        if action == 'ckt_insulate':
            j = _unjumper(rt, target)
            if j:
                return j
        if not meta.get('eng'):
            return ''
        from . import devices as D
        out = ''
        for cc in comps(rt):
            ckt = cc.ckt
            dev = ckt.devs.get(str(target).split(':')[0])
            if dev is None:
                continue
            before = (any(dev.blown) if isinstance(dev, D.Fuse) else dev.tripped if isinstance(dev, D.FR) else None)
            if before:
                n = len(ckt.events)
                ckt.repair(target, meta['eng'])
                del ckt.events[n:]
                after = (any(dev.blown) if isinstance(dev, D.Fuse) else dev.tripped if isinstance(dev, D.FR) else None)
                if not after:
                    out = _tr('{d} 换上了新熔体', d=dev.id) if isinstance(dev, D.Fuse) else _tr('{d} 已复位', d=dev.id)
        return out

    # ---------------- lockout / power / test for dead ----------------
    @staticmethod
    def power(rt, on, who=None, source=None):
        for cc in comps(rt):
            if source and source != 'main' and not any(x['id'] == source for x in cc.ckt.sources()):
                continue
            err = cc.ckt.power(on, actor=who, source=source)
            if err:
                return err
        return ''

    @staticmethod
    def tag(rt, on, who=None, source=None):
        for cc in comps(rt):
            if source and source != 'main' and not any(x['id'] == source for x in cc.ckt.sources()):
                continue
            err = cc.ckt.lockout(on, tag=who or '', actor=who, source=source)
            if err:
                return err
        return ''

    @staticmethod
    def dead(rt):
        cs = comps(rt)
        return bool(cs) and not any(cc.ckt.powered() for cc in cs)

    # ---------------- 7.0 S11: sources, other workers' locks, the meter, touching live / charged parts ----------------
    @staticmethod
    def sources(rt):
        from ..i18n import content
        out = []
        for cc in comps(rt):
            for x in cc.ckt.sources():
                if x['id'] not in {y['id'] for y in out}:
                    x['label'] = content(x['label'], cc.ckt.nl.get('_src'))         # the netlist's name for it, in the current language
                    out.append(x)
        return out

    @staticmethod
    def other_tag(rt, source, owner, how, who=None, after=10.0):
        """how 'remove': take another worker's lock off (a violation); 'contact': ask him, he takes it off after `after` seconds."""
        err = _tr('这里没有别人挂的牌')
        for cc in comps(rt):
            e = cc.ckt.remove_lock(source, owner, actor=who) if how == 'remove' else cc.ckt.ask_release(source, owner, after, actor=who)
            if not e:
                return ''
            err = e
        return err

    @staticmethod
    def setup(rt, cfg):
        """The site as a work order starts: a failed meter, other workers' locks (their source switched off), guards left open."""
        for cc in comps(rt):
            ckt = cc.ckt
            if cfg.get('meter') in ('dead', 'lead'):
                ckt.meter_ok, ckt.meter_why = False, cfg['meter']
            for t in cfg.get('tags') or []:
                src = t.get('source') or 'main'
                if src != 'main' and not any(x['id'] == src for x in ckt.sources()):
                    continue
                ckt.power(False, actor=t.get('owner'), source=src)
                ckt.lockout(True, tag=t.get('owner') or '', actor=t.get('owner'), source=src, foreign=True, note=t.get('note') or '')
            for g in cfg.get('guard_open') or []:
                d = ckt.devs.get(str(g))
                if d is not None and hasattr(d, 'op'):
                    d.op('release')
            for op in cfg.get('ops') or []:              # other preset operations: [dev, action, value]
                ckt.operate(op[0], op[1], op[2] if len(op) > 2 else None)
            ckt.dirty = True
            del ckt.events[:]

    @staticmethod
    def swap_meter(rt, who=None):
        for cc in comps(rt):
            cc.ckt.swap_meter(actor=who)
        return ''

    @staticmethod
    def meter_ok(rt):
        return all(cc.ckt.meter_ok for cc in comps(rt))

    @staticmethod
    def devs_of(rt, target):
        """The devices a fault point / repair place belongs to (a wire: the devices at both ends)."""
        out = set()
        for cc in comps(rt):
            ckt = cc.ckt
            t = str(target or '')
            w = ckt.wires.get(t) or next((x for x in ckt.wires.values() if x.get('no') and x.get('no') == t), None)
            if w is not None:
                out |= {str(w['from']).split(':')[0], str(ckt.rewire.get(w['id'], w['to'])).split(':')[0]}
            elif t.split(':')[0] in ckt.devs:
                out.add(t.split(':')[0])
        return out

    @staticmethod
    def touch(rt, target):
        """Working on `target` right now: ['live_work'] when a terminal of it is above 36 V to earth (a second source still on),
        ['cap_live'] when it is a drive whose DC link is still charged."""
        out = []
        for cc in comps(rt):
            ckt = cc.ckt
            for d in CircuitFaults.devs_of(rt, target):
                dev = ckt.devs.get(d)
                if dev is None:
                    continue
                if hasattr(dev, 'charged') and dev.charged():
                    out.append('cap_live')
                elif ckt.live_terms(d):
                    out.append('live_work')
        return sorted(set(out))

    @staticmethod
    def stored(rt, target):
        """The drive (device with a DC link) that working on `target` touches, else None."""
        for cc in comps(rt):
            for d in CircuitFaults.devs_of(rt, target):
                if hasattr(cc.ckt.devs.get(d), 'charged'):
                    return d
        return None

    @staticmethod
    def jumpers(rt):
        """Short wires still in place: wires the student added (the jumper action's or drawn by hand) across both terminals
        of one contact -> ['SB0:11-12', ...]. The pre-start check reports them."""
        out = []
        for cc in comps(rt):
            for w in cc.ckt.wires.values():
                if not w.get('user'):
                    continue
                ab = {w['from'], w['to']}
                out += [f"{d.id}:{c['name']}" for d in cc.ckt.order for c in d.contacts() if ab == {d.T(c['a']), d.T(c['b'])}]
        return sorted(set(out))

    @staticmethod
    def guards_open(rt, ids):
        """Guard / door switches of the list that are not closed (their actuator not operated)."""
        out = []
        for cc in comps(rt):
            for g in ids or []:
                d = cc.ckt.devs.get(str(g))
                if d is not None and not d.value():
                    out.append(str(g))
        return out

    # ---------------- test run ----------------
    @staticmethod
    def test_start(rt, w, vc):
        es = (w.get('safety') or {}).get('estop_test') if w else None
        for cc in comps(rt):
            run = vc.get('run') or [f'{d.id}.running' for d in cc.ckt.order if d.d.get('type') == 'motor'][:1]
            run = [p for p in run if p.split('.')[0] in cc.ckt.devs or p.startswith('mech.')]
            extra = []
            if es and str(es).split('.')[0] in cc.ckt.devs:  # 7.0 S11: the e-stop pressed while running, then the machine stopped
                m = (run[0] if run else 'M1.running')
                extra = [f'{es} & {m}', f'{es} & !{m}']
            cc.ckt.watch(run + extra)
            cc._wo_run = run

    @staticmethod
    def test_prepare(rt, w, vc):
        """Fast part, on the live sandbox: what was seen running, and copies of the circuits for the functional tests."""
        seen, seen_at, run, snaps = {}, {}, [], []
        for cc in comps(rt):
            seen.update(cc.ckt.seen())
            seen_at.update(cc.ckt.seen_at())
            run += list(getattr(cc, '_wo_run', None) or cc.ckt.seen())
            snaps.append(_snapshot(cc.ckt))
        return {'seen': seen, 'seen_at': seen_at, 'run': run, 'snaps': snaps}

    @staticmethod
    def test_finish(prep):
        """Slow part (a worker thread): the netlists' functional tests on the copies. -> (ok, msg, info)."""
        missing = [p for p in prep.get('run', prep['seen']) if not prep['seen'].get(p)]
        res = []
        for s in prep['snaps']:
            res += functests(s)
        bad = [r['name'] for r in res if not r['ok']]
        info = {'seen': {p: prep['seen'].get(p) for p in prep.get('run', prep['seen'])}, 'seen_at': prep.get('seen_at') or {},
                'tests': [{'name': r['name'], 'ok': r['ok']} for r in res]}
        if missing:
            return False, _tr('试车时没有看到设备运转起来：送电后操作起动按钮，让设备运转起来再结束试车'), info
        if bad:
            return False, _tr('设备还有功能不正常：{b}', b=_tr('、').join(bad)), info
        return True, _tr('试车合格：故障已排除，{n} 项功能检查都正常', n=len(res)), info

    @staticmethod
    def test_label(ok):
        return _tr('试车合格：故障已排除，设备各项功能正常') if ok else ''


def _snapshot(ckt):
    """A copy of the circuit as it is now (faults and wiring kept), back at rest with the supply on, for the functional tests."""
    events, watch = ckt.events, getattr(ckt, '_watch', None)
    ckt.events, ckt._watch = [], {}
    try:
        c = copy.deepcopy(ckt)
    finally:
        ckt.events, ckt._watch = events, watch
    c.reset_state()
    c.locks, c.cabinet, c.meter_ok = {}, False, True
    for s in c.supplies:
        s.on = True
    c.dirty = True
    return c


def _contact_terms(ckt, target):
    """'SB0:11-12' -> ('SB0:11', 'SB0:12'); a device with one NC contact -> its terminals; else None."""
    dev_id, _, sub = str(target or '').partition(':')
    d = ckt.devs.get(dev_id)
    if d is None:
        return None
    cs = [c for c in d.contacts() if (c['name'] == sub if sub else c['kind'] == 'NC')]
    if len(cs) != 1:
        return None
    return d.T(cs[0]['a']), d.T(cs[0]['b'])


def _jumper(rt, target):
    for cc in comps(rt):
        ab = _contact_terms(cc.ckt, target)
        if ab:
            n = len(cc.ckt.events)
            cc.ckt.add_wire(ab[0], ab[1], no='J')
            del cc.ckt.events[n:]
            return _tr('{t} 两端接上了短接线', t=target)
    return ''


def _unjumper(rt, target):
    for cc in comps(rt):
        ab = _contact_terms(cc.ckt, target)
        if not ab:
            continue
        js = [w['id'] for w in cc.ckt.wires.values() if w.get('user') and {w['from'], w['to']} == set(ab)]
        for wid in js:
            n = len(cc.ckt.events)
            cc.ckt.remove_wire(wid)
            del cc.ckt.events[n:]
        if js:
            return _tr('拆掉了 {t} 上的短接线', t=target)
    return ''


def measure_events(ckt, r):
    """What a multimeter reading means for a work order (7.0 S11; the circuit API logs these): [(kind, target, data)].
    acv / dcv with the supply off: the test for dead every work order knows ('verify_dead', as before 7.0); acv / dcv on the known
    live point (prover): checking the meter; acv / dcv while a source is off: a test for dead at that point ('dead_check'; only safety
    work orders log these) (dead = nothing to earth or across); dcv across a drive's P+ / N-: the DC-link check."""
    out = []
    tgt = f"{r['a']} {r['b']}"[:60]
    if r['mode'] not in ('acv', 'dcv'):
        return out
    if not r.get('powered'):                            # (a safety work order that wants the test at the work point drops this one)
        out.append(('verify_dead', tgt, {'dead': True}))
    ok_meter = r.get('meter_ok', True)
    if r.get('prover'):
        out.append(('tester_proof', tgt, {'ok': bool(ok_meter and abs(r.get('value') or 0) >= 12.0), 'meter_ok': ok_meter}))
        return out
    dv = [ckt.devs.get(x) for x in r.get('devs') or []]
    if len(dv) == 1 and hasattr(dv[0], 'charged') and {r['a'].split(':')[1], r['b'].split(':')[1]} == {'P+', 'N-'}:
        v = abs(r.get('value') or 0)
        out.append(('bus_check', dv[0].id, {'v': round(v, 1), 'ok': bool(ok_meter and v < dv[0].SAFE_V), 'meter_ok': ok_meter}))
    if not r.get('all_on', not r.get('powered')):
        out.append(('dead_check', tgt, {'dead': not r.get('live'), 'meter_ok': ok_meter, 'devs': r.get('devs') or []}))
    return out


def functests(ckt):
    """The netlist's functional tests on fresh copies of `ckt`. -> [{name, ok, ...}]."""
    from . import functest
    return functest.run_tests(lambda: copy.deepcopy(ckt), ckt.nl.get('tests') or [])


def register(W):
    """W: the globals of teach/workorder.py."""
    W['CAUSES'].update(CAUSES)
    W['CAUSE_OF_KIND'].update({k: c for c, v in CAUSES.items() for k in v['kinds']})
    W['ACTIONS'].update(ACTIONS)
    W['FIXES'].update(FIXES)
    W['VETO'].update(VETO)
    W['register_category']('circuit', CircuitFaults)
