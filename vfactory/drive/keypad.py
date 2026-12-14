"""Keypad of the drive: an LED display and keys, operated the way the selected dialect's drives are operated.

  generic     MODE: monitor <-> parameter list;  SET: list -> edit -> write;  ▲▼: parameter / value / panel frequency;
              STOP/RST stops and resets a fault;  FWD / REV set the panel direction
  siemens     P: monitor -> r0000 -> parameter number -> value -> write;  Fn: next monitored value, back to r0000, acknowledges a
              fault;  ▲▼ in the monitor change the motor-potentiometer setpoint P1040 (when P1000 = 1);  ⇄ reverses;  O stops (no reset)
  mitsubishi  MODE: monitor -> parameter setting (P.  0 … ALLC) -> monitor;  dial (▲▼) + SET: value, written with a flicker;  in the PU
              monitor the dial sets the frequency, SET writes it;  PU/EXT switches the operation mode (Pr.79 = 0, stopped);
              STOP/RESET stops and resets a fault;  writing a parameter while running shows Er2
The keypad state lives on the Drive (drive.kp), so it is copied and pickled with it.
"""
from __future__ import annotations

from . import dialects as DL

# message ids -> text (translated where served)
MSG = {
    'no_param': '没有这个参数', 'range': '数值超出范围或这个端子不能设这个功能', 'running': '运行中不能修改这个参数，先停机',
    'needs_qc': '电机铭牌参数只能在 P0010 = 1（快速调试）时修改', 'needs_p0010_30': '工厂复位要先设 P0010 = 30',
    'cause': '故障原因还没消除，不能复位', 'not_panel': '命令源不是面板：面板上的运行键不起作用',
    'p0010': 'P0010 不为 0（调试状态），变频器不运行', 'faulted': '变频器故障中：先复位', 'no_pu': '只有 Pr.79 = 0 且停机时才能切换 PU / 外部',
    'not_panel_ref': '频率给定源不是面板：▲▼ 不改频率', 'written': '已写入', 'reset_ok': '故障已复位', 'dark': '变频器没电', 'no_dialect': '没有这种参数习惯',
}
KEYS = {'generic': ['run', 'stop', 'fwd', 'rev', 'mode', 'set', 'up', 'down'],
        'siemens': ['run', 'stop', 'rev', 'mode', 'set', 'up', 'down'],
        'mitsubishi': ['run', 'stop', 'fwd', 'rev', 'mode', 'set', 'up', 'down', 'pu']}
MON = {'generic': ['hz', 'set', 'a', 'v'], 'siemens': ['hz', 'a', 'v', 'vdc'], 'mitsubishi': ['hz', 'a', 'v']}
UNIT = {'hz': 'Hz', 'set': 'Hz', 'a': 'A', 'v': 'V', 'vdc': 'V'}
PANEL_STEP = 0.1


def _f(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def items(d):
    """What the parameter list scrolls through (Siemens-style starts with r0000)."""
    ids = DL.visible(d.dialect, d.pv)
    return (['r0000'] + ids) if d.dialect == 'siemens' else ids


def _cur_item(d):
    its = items(d)
    if not its:
        return None
    d.kp['i'] = d.kp.get('i', 0) % len(its)
    return its[d.kp['i']]


def _fmt(v, sp=None):
    if sp is not None and 'opts' in sp:
        return f'{v:g}' if isinstance(v, float) else str(v)
    st = (sp or {}).get('step') or 0.01
    if st >= 1:
        return str(int(round(_f(v))))
    nd = 1 if st >= 0.1 else 2
    return f'{_f(v):.{nd}f}'


def _pid_display(d, pid):
    if pid == 'r0000':
        return 'r0000'
    if d.dialect == 'mitsubishi':
        if pid.startswith('Pr.'):
            return 'P.' + pid[3:].rjust(3)
        return pid
    return pid


def _mon_value(d, what):
    if what == 'hz':
        return abs(d.f)
    if what == 'set':
        return d.f_set
    if what == 'a':
        return d.i
    if what == 'v':
        return d.v_out()
    return d.vdc


def _panel_ref_pid(d):
    if d.dialect == 'siemens':
        return 'P1040' if d.c['ref'] == 'panel' else None
    if d.dialect == 'mitsubishi':
        return 'PU.F' if d.c['ref'] == 'panel' else None
    return 'F02' if d.c['ref'] == 'panel' else None


def _write(d, pid, v):
    err = d.set_param(pid, v, src='keypad')
    if err:
        d.msg = err
        if d.dialect == 'mitsubishi' and err == 'running':
            d.kp['err'] = 'Er2'
            d.kp['flash'] = 1.2
        return False
    d.msg = 'written'
    d.kp['flash'] = 1.0
    return True


def _step_value(d, pid, v, sgn, n):
    sp = DL.spec(d.dialect, pid)
    if sp is None:
        return v
    if 'opts' in sp:
        ks = list(sp['opts'].keys())
        try:
            j = [abs(_f(k) - _f(v)) < 1e-6 for k in ks].index(True)
        except ValueError:
            j = 0
        return ks[(j + sgn * n) % len(ks)]
    if sp['default'] == 9999 and abs(_f(v) - 9999) < 1e-6:
        v = sp['lo'] if sgn > 0 else sp['hi']
        return v
    x = _f(v) + sgn * n * (sp.get('step') or 1)
    x = min(max(x, sp['lo']), sp['hi'])
    x, _e = DL.check_value(d.dialect, pid, x)
    return x


def press(d, key, n=1):
    """One key (n repeats for ▲▼). Returns a message id ('' when nothing to say); d.msg keeps it for the view."""
    n = max(1, min(500, int(n or 1)))
    d.st['kp_keys'] += 1
    d.msg = ''
    d.kp.pop('err', None)
    if d.dark:
        d.msg = 'dark'
        return d.msg
    if key not in KEYS.get(d.dialect, KEYS['generic']):
        return ''
    kp = d.kp
    dl = d.dialect
    c = d.c
    d._log('key', key=key, n=n if n > 1 else None)
    if key == 'run':
        if d.fault is not None:
            d.msg = 'faulted'
        elif c['cmd'] != 'panel':
            d.msg = 'not_panel'
        elif not c['run_ok']:
            d.msg = c['block'] or 'p0010'
        else:
            d.panel_run = True
            d.need_edge = False
        return d.msg
    if key == 'stop':
        if d.fault is not None and dl != 'siemens':
            r = d.reset('keypad')
            d.msg = r or 'reset_ok'
            return d.msg
        if c['cmd'] == 'panel':
            d.panel_run = False
        return d.msg
    if key in ('fwd', 'rev'):
        if dl == 'siemens' and key == 'rev':
            d.panel_dir = -d.panel_dir
        else:
            d.panel_dir = 1 if key == 'fwd' else -1
        return d.msg
    if key == 'pu':
        if int(_f(d.pv.get('Pr.79'))) != 0 or d.out:
            d.msg = 'no_pu'
        else:
            d.pu = not d.pu
            d.panel_run = False
            d.recanon()
        return d.msg
    st = kp.get('st', 'mon')
    if key == 'mode':
        if dl == 'siemens':                       # Fn
            if d.fault is not None:
                r = d.reset('keypad')
                d.msg = r or 'reset_ok'
            elif st == 'mon':
                kp['m'] = (kp.get('m', 0) + 1) % len(MON[dl])
            elif st == 'list':
                kp['i'] = 0
            else:
                kp['st'], kp['v'] = 'list', None
            return d.msg
        if st == 'mon':
            kp['st'], kp['i'], kp['pend'] = 'list', 0, None
        elif st == 'list':
            kp['st'] = 'mon'
        else:
            kp['st'], kp['v'] = 'list', None
        return d.msg
    if key == 'set':
        if st == 'mon':
            if dl == 'siemens':
                kp['st'], kp['i'] = 'list', 0
            elif dl == 'mitsubishi' and kp.get('pend') is not None:
                if _write(d, 'PU.F', kp['pend']):
                    kp['pend'] = None
            else:
                kp['m'] = (kp.get('m', 0) + 1) % len(MON[dl])
            return d.msg
        if st == 'list':
            pid = _cur_item(d)
            if pid is None:
                return d.msg
            if pid == 'r0000':
                kp['st'] = 'mon'
            else:
                kp['st'], kp['v'] = 'edit', d.pv.get(pid)
            return d.msg
        pid = _cur_item(d)
        if pid and pid != 'r0000':
            _write(d, pid, kp.get('v'))
        kp['st'], kp['v'] = 'list', None
        kp['i'] = min(kp.get('i', 0), max(0, len(items(d)) - 1))
        return d.msg
    if key in ('up', 'down'):
        sgn = 1 if key == 'up' else -1
        if st == 'mon':
            pid = _panel_ref_pid(d)
            if pid is None:
                d.msg = 'not_panel_ref'
                return d.msg
            if dl == 'mitsubishi':
                base = kp['pend'] if kp.get('pend') is not None else _f(d.pv.get('PU.F'))
                kp['pend'] = round(min(max(base + sgn * n * PANEL_STEP, 0.0), c['f_max']), 2)
            else:
                v = round(min(max(_f(d.pv.get(pid)) + sgn * n * PANEL_STEP, 0.0), c['f_max']), 2)
                d.set_param(pid, v, src='keypad')
            return d.msg
        if st == 'list':
            its = items(d)
            if its:
                kp['i'] = (kp.get('i', 0) + sgn * n) % len(its)
            return d.msg
        pid = _cur_item(d)
        if pid and pid != 'r0000':
            kp['v'] = _step_value(d, pid, kp.get('v'), sgn, n)
        return d.msg
    return d.msg


def view(d):
    """{display, blink, leds, st, item, param, msg, keys, mon}: what the panel shows."""
    kp = d.kp
    dl = d.dialect
    c = d.c
    leds = {'run': d.out, 'fwd': d.out and d.f >= 0, 'rev': d.out and d.f < 0, 'fault': d.fault is not None,
            'loc': c['cmd'] == 'panel', 'hz': False, 'a': False, 'v': False}
    if dl == 'mitsubishi':
        mode = c.get('mode') or 'EXT'
        leds['pu'] = 'PU' in mode
        leds['ext'] = 'EXT' in mode
    out = {'dialect': dl, 'st': kp.get('st', 'mon'), 'blink': False, 'leds': leds, 'msg': d.msg, 'keys': KEYS.get(dl, KEYS['generic']),
           'item': None, 'param': None, 'dark': d.dark}
    if d.dark:
        out['display'] = ''
        out['leds'] = {k: False for k in leds}
        return out
    st = kp.get('st', 'mon')
    if kp.get('err') and kp.get('flash'):
        out['display'] = kp['err']
        out['blink'] = True
        return out
    if st == 'mon':
        if d.fault is not None:
            out['display'] = d.fault_info.get('code') or ''
            out['blink'] = True
            return out
        if dl == 'mitsubishi' and kp.get('pend') is not None:
            out['display'] = f"{kp['pend']:.2f}"
            out['blink'] = True
            leds['hz'] = True
            return out
        what = MON[dl][kp.get('m', 0) % len(MON[dl])]
        v = _mon_value(d, what)
        out['display'] = f'{v:.2f}' if what in ('hz', 'set', 'a') else f'{v:.0f}'
        leds[UNIT[what].lower() if UNIT[what] != 'Hz' else 'hz'] = True
        out['mon'] = what
        if d.kp.get('flash') and dl == 'mitsubishi':
            out['blink'] = True
        return out
    pid = _cur_item(d)
    out['item'] = pid
    if pid is None:
        out['display'] = '----'
        return out
    if pid != 'r0000':
        sp = DL.spec(dl, pid)
        val = kp.get('v') if st == 'edit' else d.pv.get(pid)
        out['param'] = {'id': pid, 'name': sp['name'], 'unit': sp.get('unit') or '', 'value': val,
                        'opts': {str(k): v for k, v in sp['opts'].items()} if 'opts' in sp else None, 'review': bool(sp.get('review'))}
    if st == 'list':
        out['display'] = _pid_display(d, pid)
        if kp.get('flash') and dl == 'mitsubishi':
            out['blink'] = True
        return out
    sp = DL.spec(dl, pid)
    out['display'] = 'r0000' if pid == 'r0000' else _fmt(kp.get('v'), sp)
    out['blink'] = True
    return out


def set_by_keys(d, pid, value):
    """Reach parameter pid and write value with key presses only (the way a student does it). Returns the keys pressed, or None
    when the parameter is not in the keypad's list (hidden by the access level / display mode) or the value cannot be reached."""
    keys = []

    def k(key, n=1):
        while n > 0:                      # a held key: at most 500 steps per press() call
            m = min(500, n)
            press(d, key, m)
            keys.append((key, m) if m > 1 else key)
            n -= m
    if pid in ('P1040', 'F02') and d.c['ref'] == 'panel' and pid == _panel_ref_pid(d):
        while d.kp.get('st') != 'mon':
            k('mode' if d.dialect != 'siemens' else 'set')
        diff = round((_f(value) - _f(d.pv.get(pid))) / PANEL_STEP)
        if diff:
            k('up' if diff > 0 else 'down', abs(diff))
        return keys if abs(_f(d.pv.get(pid)) - _f(value)) < 1e-6 else None
    if pid == 'PU.F':
        if d.c['ref'] != 'panel':
            return None
        while d.kp.get('st') != 'mon':
            k('mode')
        diff = round((_f(value) - _f(d.pv.get(pid))) / PANEL_STEP)
        if diff:
            k('up' if diff > 0 else 'down', abs(diff))
        k('set')
        return keys if abs(_f(d.pv.get(pid)) - _f(value)) < 1e-6 else None
    its = items(d)
    if pid not in its:
        return None
    if d.kp.get('st') == 'edit':
        k('mode')
    if d.kp.get('st') == 'mon':
        k('set' if d.dialect == 'siemens' else 'mode')
    j = its.index(pid)
    cur = d.kp.get('i', 0) % len(its)
    if j != cur:
        fwd = (j - cur) % len(its)
        k('up', fwd) if fwd <= len(its) - fwd else k('down', len(its) - fwd)
    k('set')
    sp = DL.spec(d.dialect, pid)
    if 'opts' in sp:
        ks = list(sp['opts'].keys())
        tgt = [abs(_f(x) - _f(value)) < 1e-6 for x in ks].index(True)
        cur = [abs(_f(x) - _f(d.kp.get('v'))) < 1e-6 for x in ks].index(True) if any(abs(_f(x) - _f(d.kp.get('v'))) < 1e-6 for x in ks) else 0
        n = (tgt - cur) % len(ks)
        if n:
            k('up', n)
    else:
        v0 = d.kp.get('v')
        if sp['default'] == 9999 and abs(_f(v0) - 9999) < 1e-6:
            k('up')
            v0 = d.kp.get('v')
        diff = round((_f(value) - _f(v0)) / (sp.get('step') or 1))
        if diff:
            k('up' if diff > 0 else 'down', abs(diff))
    k('set')
    ok = abs(_f(d.pv.get(pid)) - _f(value)) < 1e-6
    if d.dialect != 'siemens':
        k('mode')
    else:
        k('mode')                         # Fn: back to r0000
        k('set')                          # P at r0000: monitor
    return keys if ok else None
