"""HMI documents (7.0 H): several screens with a start screen, screen-change buttons, an alarm table on word bits, the alarm
runtime (active / acknowledged / cleared with time stamps, history) and the headless grader of the HMI tasks.

Format 2 (stored per plant under data/plc/<plant>/hmi/<id>.json, or in a cell definition 'hmi': [...]):
    {"id": "water", "name": "...", "cell": "PLC1", "version": 2, "size": [960, 560], "start": "main",
     "screens": [{"id": "main", "name": "...", "widgets": [...]}, {"id": "trend", ...}],
     "alarms": [{"id": "A1", "tag": "AlarmWord", "bit": 0, "class": "alarm", "text": "..."}]}
A 6.x document has one screen (widgets at the top level); migrate() turns it into format 2 on load (screen 'main' = the start
screen). Widgets: button switch lamp number input bar trend text rect (6.x), goto (screen change: target = screen id) and
alarms (alarm view: show = 'active' | 'history', ack = true shows the acknowledge button).

Alarm table: tag = a PLC tag or address (word: AlarmWord, %MW100; or a bit: %M101.0, VF1_FAULT); bit = the bit of a word tag
counted from the least significant bit, so with the Siemens byte order %MW100 bit 0 = %M101.0 and bit 8 = %M100.0.
Class 'alarm' must be acknowledged (it stays in the list after it went until it is acknowledged); class 'warning' needs no
acknowledgement (it leaves the list when it goes). The runtime keeps the time of came / went / acknowledged (PLC time and wall
clock) and a history (last HIST_MAX events). On the server the PLC service evaluates the table every 0.1 s while an HMI view
has asked for its alarms in the last 10 minutes (plc/api.py).
"""
from __future__ import annotations

import copy
import re
import time

from ..i18n import _tr

WIDGETS_V1 = ('button', 'switch', 'lamp', 'number', 'input', 'trend', 'text', 'bar', 'rect')
WIDGETS = WIDGETS_V1 + ('goto', 'alarms')
CLASSES = ('alarm', 'warning')
CLASS_LABEL = {'alarm': '报警（要确认）', 'warning': '警告（不用确认）'}
MAX_SCREENS = 20
MAX_ALARMS = 200
HIST_MAX = 500
_SAFE = re.compile(r'[^A-Za-z0-9_\-]')


class HmiError(ValueError):
    pass


# ======================================================================= format
def is_v2(d):
    return isinstance(d, dict) and isinstance(d.get('screens'), list)


def migrate(d):
    """6.x one-screen document → format 2 (a copy; format 2 documents are returned as a normalized copy)."""
    if not isinstance(d, dict):
        return d
    d = copy.deepcopy(d)
    if not is_v2(d):
        ws = d.pop('widgets', None) or []
        d['screens'] = [{'id': 'main', 'name': d.get('name') or _tr('主画面'), 'widgets': ws}]
        d['start'] = 'main'
    d['version'] = 2
    d.setdefault('size', [960, 560])
    d.setdefault('alarms', [])
    ids = [s.get('id') for s in d['screens'] if isinstance(s, dict)]
    if d.get('start') not in ids:
        d['start'] = ids[0] if ids else 'main'
    for s in d['screens']:
        if isinstance(s, dict):
            s.setdefault('widgets', [])
            s.setdefault('name', s.get('id'))
    return d


def widget_count(d):
    return sum(len(s.get('widgets') or []) for s in migrate(d).get('screens') or []) if isinstance(d, dict) else 0


def normalize(body, hid):
    """A document from the editor (either format) → a clean format 2 document; HmiError with a message when it is not valid."""
    d = migrate(body if isinstance(body, dict) else {})
    scr = d.get('screens') or []
    if not scr or len(scr) > MAX_SCREENS:
        raise HmiError(_tr('画面数要在 1 到 {n} 个之间', n=MAX_SCREENS))
    ids, n_w = set(), 0
    for s in scr:
        if not isinstance(s, dict):
            raise HmiError(_tr('画面格式不对'))
        sid = _SAFE.sub('_', str(s.get('id') or ''))[:40]
        if not sid or sid in ids:
            raise HmiError(_tr('画面编号不能为空、不能重复：{v}', v=s.get('id')))
        ids.add(sid)
        s['id'] = sid
        s['name'] = str(s.get('name') or sid)[:40]
        ws = s.get('widgets') or []
        if not isinstance(ws, list):
            raise HmiError(_tr('控件列表不对（最多 500 个）'))
        n_w += len(ws)
        for w in ws:
            if not isinstance(w, dict) or w.get('type') not in WIDGETS:
                raise HmiError(_tr('不认识的控件类型：{v}', v=w.get('type') if isinstance(w, dict) else w))
    if n_w > 500:
        raise HmiError(_tr('控件列表不对（最多 500 个）'))
    for s in scr:
        for w in s['widgets']:
            if w['type'] == 'goto' and w.get('target') and w['target'] not in ids:
                raise HmiError(_tr('画面切换按钮"{l}"指向不存在的画面 {v}', l=w.get('label') or w.get('id'), v=w['target']))
    al = d.get('alarms') or []
    if not isinstance(al, list) or len(al) > MAX_ALARMS:
        raise HmiError(_tr('报警表最多 {n} 条', n=MAX_ALARMS))
    aids = set()
    clean = []
    for i, a in enumerate(al):
        if not isinstance(a, dict):
            raise HmiError(_tr('报警表第 {n} 行格式不对', n=i + 1))
        aid = _SAFE.sub('_', str(a.get('id') or f'A{i + 1}'))[:20]
        if aid in aids:
            raise HmiError(_tr('报警编号重复：{v}', v=aid))
        aids.add(aid)
        cls = a.get('class') or 'alarm'
        if cls not in CLASSES:
            raise HmiError(_tr('报警类别只能是报警或警告：{v}', v=cls))
        bit = a.get('bit')
        if bit not in (None, ''):
            try:
                bit = int(bit)
            except (TypeError, ValueError):
                raise HmiError(_tr('报警表第 {n} 行的位号不对', n=i + 1)) from None
            if not 0 <= bit <= 31:
                raise HmiError(_tr('报警表第 {n} 行的位号不对', n=i + 1))
        else:
            bit = None
        clean.append({'id': aid, 'tag': str(a.get('tag') or '').strip()[:60], 'bit': bit, 'class': cls, 'text': str(a.get('text') or '')[:120]})
    out = {'id': hid, 'name': str(d.get('name') or hid)[:60], 'cell': d.get('cell'), 'version': 2, 'size': d.get('size') or [960, 560],
           'start': d['start'] if d.get('start') in ids else scr[0]['id'], 'screens': scr, 'alarms': clean,
           'saved_at': time.strftime('%Y-%m-%d %H:%M:%S')}
    return out


def screen(d, sid):
    return next((s for s in d.get('screens') or [] if s.get('id') == sid), None)


def reachable(d):
    """Screen ids reachable from the start screen through screen-change buttons (the start screen included)."""
    d = migrate(d)
    seen, todo = set(), [d.get('start')]
    while todo:
        sid = todo.pop()
        s = screen(d, sid)
        if s is None or sid in seen:
            continue
        seen.add(sid)
        todo += [w.get('target') for w in s.get('widgets') or [] if w.get('type') == 'goto' and w.get('target')]
    return seen


def returns_to_start(d):
    """Screen ids from which the start screen can be reached again."""
    d = migrate(d)
    ok = {d.get('start')}
    changed = True
    while changed:
        changed = False
        for s in d.get('screens') or []:
            if s['id'] not in ok and any(w.get('type') == 'goto' and w.get('target') in ok for w in s.get('widgets') or []):
                ok.add(s['id'])
                changed = True
    return ok


def widgets(d, where='reachable'):
    """[(screen id, widget)] on the start screen ('start'), the reachable screens ('reachable'), the reachable screens other than
    the start screen ('nonstart') or all screens ('all')."""
    d = migrate(d)
    if where == 'start':
        sids = {d.get('start')}
    elif where in ('reachable', 'nonstart'):
        sids = reachable(d) - ({d.get('start')} if where == 'nonstart' else set())
    else:
        sids = {s['id'] for s in d.get('screens') or []}
    return [(s['id'], w) for s in d.get('screens') or [] if s['id'] in sids for w in s.get('widgets') or []]


# ======================================================================= alarm bits
_BIT = re.compile(r'^%?M[X]?(\d+)\.([0-7])$', re.I)
_WORD = re.compile(r'^%?M([WD])(\d+)$', re.I)


def canon_bit(tag, bit, tags=None):
    """The memory bit an alarm row watches, as '%M<byte>.<bit>' (None when it is not a memory bit: an I/O name, a DB tag)."""
    a = str(tag or '').strip().strip('"')
    for t in tags or []:
        if str(t.get('name') or '').upper() == a.upper() and t.get('addr'):
            a = str(t['addr'])
            break
    m = _BIT.match(a)
    if m:
        return f'%M{int(m.group(1))}.{int(m.group(2))}' if bit in (None, 0) else None
    m = _WORD.match(a)
    if m and bit is not None:
        size = 2 if m.group(1).upper() == 'W' else 4
        byte = int(m.group(2)) + size - 1 - int(bit) // 8
        return f'%M{byte}.{int(bit) % 8}'
    return None


def bit_value(v, bit):
    if v is None:
        return False
    if bit is None:
        return bool(v)
    try:
        return bool((int(v) >> int(bit)) & 1)
    except (TypeError, ValueError):
        return False


def plc_reader(plc, io_values=None):
    """name or address → value from a soft PLC (PlcRuntime.value), falling back to the I/O image."""
    io_values = io_values or {}

    def read(name):
        if not name:
            return None
        f = getattr(plc, 'value', None)
        if f is not None:
            try:
                v = f(name)
                if v is not None:
                    return v
            except Exception:                           # noqa: BLE001  unknown name: try the I/O image
                pass
        for k, v in io_values.items():
            if str(k).upper() == str(name).upper():
                return v
        return None
    return read


class AlarmEngine:
    """Alarm states of one HMI document. update() with a reader evaluates the table; ack() acknowledges; view() for the screen."""

    def __init__(self, alarms=None):
        self.defs = {}
        self.act = {}            # id → entry of the active list
        self.hist = []
        self.sync(alarms or [])

    def sync(self, alarms):
        self.defs = {a['id']: dict(a) for a in alarms or [] if isinstance(a, dict) and a.get('id')}
        for k in list(self.act):
            if k not in self.defs:
                del self.act[k]

    def _ev(self, a, ev, t, wall):
        self.hist.append({'id': a['id'], 'text': a.get('text') or '', 'class': a.get('class') or 'alarm', 'ev': ev, 't': round(float(t), 2),
                          'wall': wall})
        if len(self.hist) > HIST_MAX:
            del self.hist[:len(self.hist) - HIST_MAX]

    def update(self, read, t, wall=None):
        wall = wall if wall is not None else time.strftime('%H:%M:%S')
        for aid, a in self.defs.items():
            on = bit_value(read(a.get('tag')), a.get('bit'))
            e = self.act.get(aid)
            if on and (e is None or e['state'] == 'out'):
                if e is not None:                       # came again before it was acknowledged: a new occurrence
                    del self.act[aid]
                self.act[aid] = {'id': aid, 'text': a.get('text') or '', 'class': a.get('class') or 'alarm', 'state': 'in',
                                 't_in': round(float(t), 2), 'wall_in': wall, 't_out': None, 'wall_out': None, 't_ack': None, 'wall_ack': None}
                self._ev(a, 'in', t, wall)
            elif not on and e is not None and e['state'] in ('in', 'in_ack'):
                e['t_out'], e['wall_out'] = round(float(t), 2), wall
                self._ev(a, 'out', t, wall)
                if e['state'] == 'in_ack' or e['class'] == 'warning':
                    del self.act[aid]                   # acknowledged (or a warning): leaves the list
                else:
                    e['state'] = 'out'                  # went, still to be acknowledged
        return self

    def ack(self, ids=None, t=0.0, wall=None):
        wall = wall if wall is not None else time.strftime('%H:%M:%S')
        n = 0
        for aid in list(self.act):
            e = self.act[aid]
            if (ids and aid not in ids) or e['class'] == 'warning':
                continue
            if e['state'] == 'in':
                e['state'], e['t_ack'], e['wall_ack'] = 'in_ack', round(float(t), 2), wall
            elif e['state'] == 'out':
                e['t_ack'], e['wall_ack'] = round(float(t), 2), wall
                del self.act[aid]
            else:
                continue
            self._ev(self.defs.get(aid, e), 'ack', t, wall)
            n += 1
        return n

    def view(self, hist=100):
        act = sorted(self.act.values(), key=lambda e: -e['t_in'])
        return {'active': act, 'history': list(reversed(self.hist[-hist:])),
                'unacked': sum(1 for e in act if e['class'] == 'alarm' and e['state'] in ('in', 'out'))}


# ======================================================================= headless grader (control/scoring.py, HMI tasks)
class Grader:
    """Runs a submitted HMI document against the cell during a scoring run: the alarm table is evaluated every scan, HMI
    buttons and inputs are operated the way the HMI panel does it, and checks look at the document and the alarm states.
    Test steps: {"hmi": {"press": "HMI_START"}} (the button bound to that tag), {"hmi": {"input": "SP", "value": 3.5}},
    {"hmi": {"ack": true}} (the acknowledge button of an alarm view), {"hmi": {"write": "SP", "value": 6.0}} (the test itself);
    checks: {"hmi": {...}} see check()."""

    def __init__(self, doc, run):
        self.doc = migrate(doc) if isinstance(doc, dict) else None
        self.run = run
        self.eng = AlarmEngine((self.doc or {}).get('alarms') or [])
        self.release = []                   # (t, tag) momentary buttons to let go
        prog = getattr(run, 'program', None) or {}
        self.tags = prog.get('tags') if isinstance(prog, dict) else None

    # ---------------- values ----------------
    def reader(self):
        return plc_reader(self.run.plc, self.run.sim.outputs)

    def read(self, name):
        return self.reader()(name)

    def _write(self, name, v):
        plc = self.run.plc
        if plc is None or not name:
            return False
        try:
            plc.write(name, v)
            return True
        except Exception:                               # noqa: BLE001
            return False

    def tick(self):
        t = self.run.sim.t
        keep = []
        for r in self.release:
            if t >= r[0] - 1e-9:
                self._write(r[1], r[2])
            else:
                keep.append(r)
        self.release = keep
        if self.doc is not None and self.eng.defs:
            self.eng.update(self.reader(), t, wall=f'{t:.2f}')

    # ---------------- finding widgets ----------------
    def find(self, type_, var=None, where='reachable'):
        if self.doc is None:
            return []
        out = []
        for _sid, w in widgets(self.doc, where):
            if w.get('type') != type_:
                continue
            if var is not None and str(w.get('var') or '').strip('"').upper() != str(var).upper():
                continue
            out.append(w)
        return out

    # ---------------- actions ----------------
    def do(self, a):
        sim = self.run.sim
        if a.get('press'):
            for w in self.find('button', a['press']):
                if w.get('panel'):                      # a physical button of the cell (the panel's I/O name → its component)
                    e = next((e for e in self.run.cell.get('io') or [] if str(e.get('name')).upper() == str(w.get('var')).upper()), {})
                    sim.panel(e.get('comp') or w.get('var'), 'press', hold=0.3)
                elif w.get('mode') == 'toggle':
                    self._write(w['var'], not bool(self.read(w['var'])))
                else:                                   # momentary: pressed for 0.3 s (NC: pressed = 0)
                    self._write(w['var'], not w.get('nc'))
                    self.release.append((sim.t + 0.3, w['var'], bool(w.get('nc'))))
                break
        if a.get('input'):
            for w in self.find('input', a['input']):
                self._write(w['var'], a.get('value'))
                break
        if a.get('write'):
            self._write(a['write'], a.get('value'))
        if a.get('ack'):
            if any(w.get('ack', True) for w in self.find('alarms')):
                self.eng.ack(None, sim.t, wall=f'{sim.t:.2f}')

    # ---------------- checks ----------------
    def _alarm_rows(self, bit):
        """Alarm table rows that watch the memory bit '%M101.0'."""
        return [a for a in (self.doc or {}).get('alarms') or [] if canon_bit(a.get('tag'), a.get('bit'), self.tags) == bit]

    def check(self, c, stats=None):
        d = self.doc
        if d is None:
            return False
        if 'screens' in c:                              # {"screens": 2}: at least n screens, all reachable from the start screen
            return len(d['screens']) >= int(c['screens']) and reachable(d) == {s['id'] for s in d['screens']}
        if 'min_screens' in c:                          # at least n screens reachable from the start screen
            return len(reachable(d)) >= int(c['min_screens'])
        if c.get('return'):                             # every screen leads back to the start screen
            return returns_to_start(d) >= reachable(d)
        if 'widget' in c:                               # {"widget": "number", "where": "start", "near_stat": "water.PU1.p", "tol": 0.3}
            ws = self.find(c['widget'], c.get('var'), c.get('where', 'reachable'))
            return any(self._widget_ok(w, c, stats) for w in ws)
        if 'alarm' in c:                                # {"alarm": "%M101.0", "class": "alarm", "state": "in" | "in_ack" | "gone"}
            rows = [a for a in self._alarm_rows(c['alarm']) if not c.get('class') or a.get('class') == c['class']]
            if not rows or not all((a.get('text') or '').strip() for a in rows):
                return False
            ids = {a['id'] for a in rows}
            st = c.get('state', 'in')
            if st == 'gone':
                return not any(i in self.eng.act for i in ids) and any(h['id'] in ids and h['ev'] == 'out' for h in self.eng.hist)
            return any(self.eng.act.get(i, {}).get('state') == st for i in ids)
        if 'alarm_view' in c:                           # an alarm view on a reachable screen (with the acknowledge button)
            return any(w.get('ack', True) or not c.get('ack') for w in self.find('alarms'))
        return False

    def _widget_ok(self, w, c, stats):
        var = w.get('var')
        vs = list(w.get('vars') or []) + ([var] if var else [])
        if 'near_stat' in c or 'near' in c:
            want = []
            for k in (c.get('near_stat') if isinstance(c.get('near_stat'), list) else [c.get('near_stat')] if c.get('near_stat') else []):
                cur = stats or {}
                for p in str(k).split('.'):
                    cur = cur.get(p) if isinstance(cur, dict) else None
                want.append(cur)
            want += c.get('near') if isinstance(c.get('near'), list) else ([c['near']] if 'near' in c else [])
            tol = float(c.get('tol', 0.3))
            for x in want:                              # every wanted value is shown by one of the widget's tags
                if not isinstance(x, (int, float)):
                    return False
                if not any(isinstance(self.read(v), (int, float)) and not isinstance(self.read(v), bool) and abs(float(self.read(v)) - float(x)) <= tol
                           for v in vs):
                    return False
        if 'eq_out' in c:                               # a lamp shows the same as a signal of the cell (as the PLC sees it)
            ref = self.read(c['eq_out'])
            if bool(self.read(var)) != bool(ref):
                return False
        if 'on' in c and bool(self.read(var)) != bool(c['on']):
            return False
        if 'min_le' in c and not float(w.get('min', 0) or 0) <= float(c['min_le']):
            return False
        if 'max_ge' in c and not float(w.get('max', 100) or 0) >= float(c['max_ge']):
            return False
        if 'max_le' in c and not float(w.get('max', 100) or 0) <= float(c['max_le']):
            return False
        if c.get('unit') and c['unit'].lower() not in str(w.get('unit') or '').lower():
            return False
        return True
