"""Work-order fault category 'vfd' ("变频参数"): a work order or exam presets wrong drive parameters; the student finds and fixes
them on the drive keypad. Registered into teach/workorder.py (register_category + the cause / action / fix vocabulary).

A fault in a work-order variant (inject[]):
    {"cat": "vfd", "target": "VF1", "fault": "vfd_ramp", "param": "acc", "value": 0.3, "ok": {"ge": 2.5}}
  param   a parameter id of the drive's dialect (P1120, Pr.7, F05) or a cross-reference key (acc, dec, cmd, ref, f_min, f_max, ai_y2,
          ol, di1…di6, ff1…ff7 …: see dialects.XREF) that works whatever dialect the drive is set to
  value   the wrong value; values: {dialect: value} when the numbers differ per dialect (command source: F00 = 0 / P0700 = 1 / Pr.79 = 1)
  ok      when the fault counts as fixed: {"ge": x} / {"le": x} / {"eq": x} / {"ne": x} / {"in": [...]}, or ok_by: {dialect: {...}};
          default: the parameter no longer has the wrong value
  fault   the kind for the diagnosis vocabulary: vfd_ramp, vfd_cmd, vfd_terminal, vfd_scale, vfd_protect (derived from param when missing)
The fix is the student's own keypad work: there is no repair action to pick; the work order logs "edit_vfd" once the parameter is right.
"""
from __future__ import annotations

from ..i18n import _tr
from . import dialects as DL

CAUSES = {
    'vfd_ramp': {'label': '变频器加减速时间不合适（加速过电流 / 减速过电压）', 'kinds': ['vfd_ramp']},
    'vfd_cmd': {'label': '变频器命令源 / 频率给定源 / 运行模式设置错误', 'kinds': ['vfd_cmd']},
    'vfd_terminal': {'label': '变频器端子功能或多段速设置错误', 'kinds': ['vfd_terminal']},
    'vfd_scale': {'label': '变频器模拟量量程或上下限频率设置错误', 'kinds': ['vfd_scale']},
    'vfd_protect': {'label': '变频器保护参数（电机额定电流 / 过载保护）设置错误', 'kinds': ['vfd_protect']},
}
# the constant-pressure water supply (s17): pressure transmitter faults (part faults tx_offset / tx_damping, catalog_ext.py)
WATER_CAUSES = {
    'tx_drift': {'label': '压力变送器零点 / 量程漂移（读数不准）', 'kinds': ['tx_offset']},
    'tx_clog': {'label': '取压管堵塞 / 变送器反应慢', 'kinds': ['tx_damping']},
}
ACTIONS = {'edit_vfd': {'label': '在变频器面板上修改参数', 'loto': False, 'min': 3, 'cost': 0, 'self': True},
           'calibrate': {'label': '校准变送器（零点、量程）', 'loto': True, 'min': 15, 'cost': 0}}
FIXES = {k: {'edit_vfd': 1.0} for k in CAUSES}
FIXES.update({'tx_offset': {'calibrate': 1.0, 'replace': 0.6}, 'tx_damping': {'clean': 1.0, 'replace': 0.6}})
KIND_OF_XREF = {'acc': 'vfd_ramp', 'dec': 'vfd_ramp', 'acc_ref': 'vfd_ramp', 'stop': 'vfd_ramp', 'cmd': 'vfd_cmd', 'ref': 'vfd_cmd',
                'panel_f': 'vfd_cmd', 'access': 'vfd_cmd', 'commission': 'vfd_cmd', 'f_min': 'vfd_scale', 'f_max': 'vfd_scale',
                'f_base': 'vfd_scale', 'ai_type': 'vfd_scale', 'ai_x1': 'vfd_scale', 'ai_y1': 'vfd_scale', 'ai_x2': 'vfd_scale',
                'ai_y2': 'vfd_scale', 'ao_full': 'vfd_scale', 'ol': 'vfd_protect', 'm_i': 'vfd_protect', 'm_v': 'vfd_protect',
                'm_kw': 'vfd_protect', 'm_f': 'vfd_protect', 'm_rpm': 'vfd_protect'}


def _f(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def resolve(dialect, param):
    """A native id or a cross-reference key -> (native id, xref key) for this dialect; (None, None) when there is none."""
    if DL.spec(dialect, param) is not None:
        return param, DL.spec(dialect, param).get('xref')
    for p in DL.table(dialect):
        if p.get('xref') == param:
            return p['id'], param
    return None, None


def kind_of(f, dialect='generic'):
    if f.get('fault') in CAUSES:
        return f['fault']
    x = None
    for dl in [dialect] + [k for k in DL.DIALECTS if k != dialect]:      # a native id names its dialect (P1120, Pr.7, F05)
        pid, x = resolve(dl, f.get('param'))
        if pid is not None:
            break
    x = x or ''
    if x.startswith('di') or x.startswith('ff'):
        return 'vfd_terminal'
    return KIND_OF_XREF.get(x, 'vfd_cmd')


def _comp(rt, f):
    from ..teach import scenes
    from .parts import VfdComp
    st = scenes.cell(rt)
    sim = scenes._sim(st) if st else None
    c = sim.comps.get(str(f.get('target') or '')) if sim is not None else None
    if not isinstance(c, VfdComp) and sim is not None:
        cs = [x for x in sim.comps.values() if isinstance(x, VfdComp)]
        c = cs[0] if cs and not f.get('target') else c
    return st, (c if isinstance(c, VfdComp) else None)


def _value(f, dialect):
    vb = f.get('values')
    if isinstance(vb, dict) and dialect in vb:
        return vb[dialect]
    return f.get('value')


def _fixed(f, dialect, v):
    cond = (f.get('ok_by') or {}).get(dialect) if isinstance(f.get('ok_by'), dict) else None
    cond = cond or f.get('ok')
    if not isinstance(cond, dict) or not cond:
        return abs(_f(v) - _f(_value(f, dialect))) > 1e-6
    x = _f(v)
    for op, ref in cond.items():
        if op == 'ge' and not x >= _f(ref) - 1e-9:
            return False
        if op == 'le' and not x <= _f(ref) + 1e-9:
            return False
        if op == 'eq' and abs(x - _f(ref)) > 1e-6:
            return False
        if op == 'ne' and abs(x - _f(ref)) <= 1e-6:
            return False
        if op == 'in' and not any(abs(x - _f(r)) <= 1e-6 for r in (ref or [])):
            return False
    return True


class VfdFaults:
    self_fix = 'edit_vfd'

    @staticmethod
    def kind(f):
        return kind_of(f)

    @staticmethod
    def inject(rt, f):
        st, c = _comp(rt, f)
        if c is None:
            return _tr('这个沙箱里没有变频器 {t}', t=f.get('target') or '')
        d = c.drive
        pid, _x = resolve(d.dialect, f.get('param'))
        if pid is None:
            return _tr('变频器（{d}）没有参数 {p}', d=_tr(DL.DIALECT_LABEL[d.dialect]), p=f.get('param'))
        n = len(d.log)
        err = d.set_param(pid, _value(f, d.dialect), src='wo', force=True)
        del d.log[n:]                                   # silently: the keypad history must not give the answer away
        if err:
            return _tr('变频器参数 {p} 设不进去：{e}', p=pid, e=err)
        from .api import persist
        persist(rt, st, c)
        return None

    @staticmethod
    def active(rt, f):
        _st, c = _comp(rt, f)
        if c is None:
            return False
        d = c.drive
        pid, _x = resolve(d.dialect, f.get('param'))
        return pid is not None and not _fixed(f, d.dialect, d.pv.get(pid))

    @staticmethod
    def clear(rt, f):
        pass                                            # fixed only on the keypad


def register(W):
    """W: the globals of teach/workorder.py."""
    W['CAUSES'].update(CAUSES)
    W['CAUSES'].update(WATER_CAUSES)
    W['CAUSE_OF_KIND'].update({k: c for c, v in list(CAUSES.items()) + list(WATER_CAUSES.items()) for k in v['kinds']})
    W['ACTIONS'].update(ACTIONS)
    W['FIXES'].update(FIXES)
    W['register_category']('vfd', VfdFaults)
