"""7.0 T7：表单式排故工单编辑器——老师不写代码就能加一张工单。

  GET    /api/teach/wo-author/meta                     编辑器选项：可用场景、原因、处理动作、每种故障能用哪些处理（信用分）、故障名、关键词建议
  GET    /api/teach/wo-author/scenes/{sid}             场景：能设故障的部件和 I/O 点（每个点能设哪些故障）、试车统计项（无故障试车 60 s 的数）、参考程序（设程序缺陷用）
  GET    /api/teach/wo-author                          我的工单（管理员 / 单位管理员看本单位全部）+ 工单库里能复制的
  POST   /api/teach/wo-author  {copy?, title?, scene?}  新建（copy = 从工单库复制一张来改）
  GET    /api/teach/wo-author/{wid}                    工单 + 问题清单
  PUT    /api/teach/wo-author/{wid}  {wo}              保存（不阻止保存，返回问题清单；标准路径按表单自动生成）
  DELETE /api/teach/wo-author/{wid}                    删除（已经发给班级的工单不能删）
  POST   /api/teach/wo-author/{wid}/check              自动检查：每个故障变体无界面试跑——无故障时试车合格、设故障后有现象、按标准处理后试车合格，
                                                       标准路径按评分规则算满分
  POST   /api/teach/wo-author/{wid}/publish            检查全过才存进工单库（data/teach/workorders/<编号>.json），发布向导里就能选；改过再存覆盖

工单格式和内置工单一样（见 workorder.py），表单多存两样：每个变体的 std_record（标准维修记录）和 note（排查要点），
标准路径 path 由它们和故障、原因生成。
"""
import asyncio
import copy
import hashlib
import json
import os
import re
import secrets
import time

from fastapi import Body, HTTPException, Request

from .. import store
from ..i18n import _tr, label
from . import db, scenes, workorder as W

ID_RE = re.compile(r'^[A-Za-z0-9_\-]{1,40}$')
WARM_S = 55                       # 设故障后先跑多久再处理（和 wo_check 等现象的时间一样）
MAX_VARIANTS = 12
REC_KEYS = ('phenomenon', 'cause', 'action', 'prevention')
IO_IN_FAULTS = ['sensor_stuck_off', 'sensor_flicker', 'sensor_stuck_on', 'wire_break', 'sensor_gap']
IO_OUT_FAULTS = ['wire_break', 'coil_open']
PROG_KINDS = ('prog_param', 'prog_logic')


def _ready():
    db.x('create table if not exists wo_drafts(id text primary key, owner text, org text, data text, created text, updated text, '
         'published_at text, pub_hash text)')


def lib_dir():
    from .. import paths
    return paths.data('teach', 'workorders')


def _row(wid):
    _ready()
    return db.q('select * from wo_drafts where id=?', (wid,), one=True)


def _org(u):
    return (u or {}).get('org') or 'default'


def can_edit(u, row):
    if not row:
        return False
    if row['owner'] == u['username']:
        return True
    return u['role'] in ('admin', 'orgadmin') and (row['org'] or 'default') == _org(u)


def visible(u, w):
    """工单库里谁能看到：内置的人人可见；老师编的只给同一单位。"""
    return not w.get('_org') or w.get('_org') == _org(u)


def _hash(w):
    body = {k: v for k, v in w.items() if not k.startswith('_')}
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


# ======================================================================= 场景信息（无界面跑一条线）
def _flat(d, pre=''):
    out = {}
    if isinstance(d, dict):
        for k, v in d.items():
            out.update(_flat(v, f'{pre}{k}.'))
    elif isinstance(d, (int, float)) and not isinstance(d, bool):
        out[pre[:-1]] = d
    return out


def ref_program(scene):
    """场景的参考程序（ST）：{lang, vars, source}；工单的线就跑它。"""
    r = (scene or {}).get('reference') or {}
    p = r.get('st') if isinstance(r, dict) else None
    if isinstance(p, str):
        return {'lang': 'st', 'vars': [], 'source': p}
    return copy.deepcopy(p) if isinstance(p, dict) and isinstance(p.get('source'), str) else None


def ref_source(scene):
    p = ref_program(scene)
    return p['source'] if p else None


class Line:
    """一条无界面的线：场景 + PLC 程序（参考程序，或带缺陷的），按仿真秒推进。和学员沙箱一样从空线开始、按启动。"""

    def __init__(self, scene, program):
        from ..control import scoring
        s2 = copy.deepcopy(scene)
        s2['test'] = {k: v for k, v in (scene.get('test') or {}).items() if k != 'steps'}
        self.scene = s2
        self.r = scoring.Run(s2, program=program)
        self.sim = self.r.sim
        self.error = self.r.error

    def adv(self, secs):
        r = self.r
        r.steps, r.si, r.pending = [], 0, []
        r.duration = float(secs)
        r.run()
        self.error = r.error
        return not r.error

    def start(self):
        if 'START' in self.sim.comps:
            self.sim.panel('START', 'press')

    def stats(self):
        try:
            return self.sim.stats()
        except Exception:                               # noqa: BLE001
            return {}

    def reload(self, program):
        """学员把程序改好后下载：和编程界面的在线下载一样保留同名变量的值（cold=False），线不停；下载不了才换一台装了新程序的 PLC。"""
        p = self.r.plc
        if p is not None and hasattr(p, 'load'):
            r = p.load(program, cold=False)
            if r.get('ok'):
                if hasattr(p, 'run'):
                    p.run()
                return
        from .. import plc as plcmod
        self.r.plc = plcmod.for_cell(self.r.cell, program)


def service(line, vc, clear, power=True):
    """标准处理流程：断电 2 秒 → 处理（clear）→ 送电 → 启动 → 试车 vc.seconds 秒。只改程序时（power=False）在线下载，不断电。
    返回 (合格品, {必须为 0 的统计: 增量})。"""
    if power:
        line.sim.power_off = True
        line.adv(2)
    clear()
    line.sim.power_off = False
    line.start()
    base = {k: W._get_path(line.stats(), k) for k in [vc['good']] + list(vc['zero'])}
    t0 = line.sim.t
    line.adv(vc['seconds'] + 1)
    return W.test_counts(line.sim, line.stats(), vc, base, t0)


def _stat_label(k):
    from ..control.scoring import KEY_CN
    from ..control.sim import METRIC_CN
    lab = KEY_CN.get(k) or METRIC_CN.get(k)
    if lab:
        return label(lab)
    p = k.split('.')
    if len(p) == 3 and p[0] == 'bins':
        return _tr('{b} 箱：合格数', b=p[1]) if p[2] == 'ok' else _tr('{b} 箱：总数', b=p[1]) if p[2] == 'n' else k
    if len(p) == 3 and p[0] == 'pallets' and p[2] == 'count':
        return _tr('{b}：码垛数', b=p[1])
    if len(p) == 3 and p[0] == 'racks' and p[2] == 'stored':
        return _tr('{b}：入库数', b=p[1])
    return k


_scene_cache: dict = {}


def scene_info(sid):
    """{id, name, targets[{id, kind, type?, comp?, dir?, label, faults[]}], stats[{key, label, value}], has_start, program, defaults{good, min_ok, zero}}。
    统计项的值 = 无故障时按标准流程（启动跑 55 s → 断电 2 s 再送电启动）试车 60 秒里各统计量的增量。"""
    from ..i18n import lang
    s = scenes.load_scene(sid)
    if not s or not ref_source(s) or not scenes.cell_of(s):
        return None
    key = hashlib.sha256((json.dumps([s.get('cell'), s.get('io'), s.get('test')], sort_keys=True, default=str) + ref_source(s)).encode()).hexdigest()
    ck = (sid, lang())
    hit = _scene_cache.get(ck)
    if hit and hit[0] == key:
        return hit[1]
    from ..control import catalog as K
    line = Line(s, ref_program(s))
    sim = line.sim
    tg = []
    for c in sim.comps.values():
        fl = [f for f in K.faults_for(c.type) if f in K.FAULTS]
        if not fl:
            continue
        tg.append({'id': c.id, 'kind': 'comp', 'type': c.type, 'label': label(c.d.get('label') or K.COMP_TYPES.get(c.type, {}).get('label', c.type)),
                   'faults': fl})
    for e in sim.io:
        out = (e.get('dir') or '').lower().startswith('o')
        tg.append({'id': e['name'], 'kind': 'io', 'comp': e.get('comp'), 'dir': 'out' if out else 'in', 'addr': e.get('addr'),
                   'label': label(e.get('comment') or e['name']), 'faults': list(IO_OUT_FAULTS if out else IO_IN_FAULTS)})
    tg.append({'id': 'PLC', 'kind': 'program', 'label': _tr('PLC 程序'), 'faults': list(PROG_KINDS)})
    line.start()
    line.adv(WARM_S)
    line.sim.power_off = True
    line.adv(2)
    line.sim.power_off = False
    line.start()
    b = _flat(line.stats())
    line.adv(61)
    a = _flat(line.stats())
    win = {k: round(a.get(k, 0) - b.get(k, 0), 3) for k in sorted(set(a) | set(b)) if k != 't'}
    stats = [{'key': k, 'label': _stat_label(k), 'value': v} for k, v in win.items()
             if not k.startswith(('emit_min_gap.', 'dwell_min.')) and k not in ('cycle_s', 'lead_s', 'wip', 'sort_accuracy', 'throughput_per_min')]
    good = default_good(win)
    zero = [k for k in ('sorted_wrong', 'labels_wasted', 'spilled', 'hard_drops') if k in win and not win[k]]
    info = {'id': sid, 'name': scenes.name_of(s), 'targets': tg, 'stats': stats, 'has_start': 'START' in sim.comps, 'program': ref_source(s),
            'io_comp': {e['name']: e.get('comp') for e in sim.io}, 'error': line.error or None,
            'defaults': {'seconds': 60, 'good': good, 'min_ok': max(1, int(win.get(good, 0) * 0.6)), 'zero': zero}}
    _scene_cache[ck] = (key, info)
    return info


def default_good(win):
    """试车"合格品"默认用哪个统计：R_OK 箱 → 合格数最多的箱 → 分拣正确 / 出线 / 完成 → 码垛 / 入库。"""
    pos = [k for k, v in win.items() if v > 0]
    bins = [k for k in pos if re.match(r'^bins\.[^.]+\.ok$', k)]
    if 'bins.R_OK.ok' in bins:
        return 'bins.R_OK.ok'
    if bins:
        return max(bins, key=lambda k: win[k])
    for k in ('sorted_ok', 'exited', 'removed'):
        if k in pos:
            return k
    return next((k for k in pos if re.match(r'^(pallets\.[^.]+\.count|racks\.[^.]+\.stored)$', k)), 'sorted_ok')


def wo_scenes():
    out = []
    for x in scenes.list_scenes():
        if not x.get('has_reference') or x.get('error'):
            continue
        s = scenes.load_scene(x['id'])
        if s and ref_source(s) and (scenes.cell_of(s).get('comps') or scenes.cell_of(s).get('components')):
            out.append({'id': x['id'], 'name': x.get('name'), 'level': x.get('level')})
    return out


# ======================================================================= 词汇和建议
def kw_suggest():
    """选了故障 / 处理后，维修记录关键词的建议（学员写到其中一个就算写到点子上）。"""
    cause = {'sensor_stuck_off': [_tr('脏污'), _tr('遮挡'), _tr('检测不到')], 'sensor_flicker': [_tr('松动'), _tr('偏位'), _tr('时有时无')],
             'sensor_stuck_on': [_tr('损坏'), _tr('常通'), _tr('一直有信号')], 'wire_break': [_tr('断线'), _tr('断路'), _tr('线路')],
             'actuator_jam': [_tr('卡死'), _tr('卡阻')], 'actuator_slow': [_tr('打滑'), _tr('变慢'), _tr('堵塞')],
             'motor_overload': [_tr('过载'), _tr('热继电器')], 'consumable_out': [_tr('用完'), _tr('缺料')],
             'torque_low': [_tr('扭矩'), _tr('离合器')], 'prog_param': [_tr('参数'), _tr('定时器'), _tr('设定值')],
             'prog_logic': [_tr('逻辑'), _tr('程序')]}
    action = {'clean': [_tr('清洁'), _tr('擦'), _tr('清理')], 'adjust': [_tr('调整'), _tr('紧固'), _tr('对准')],
              'replace': [_tr('更换'), _tr('换')], 'rewire': [_tr('接线'), _tr('压接'), _tr('修复')],
              'repair': [_tr('维修'), _tr('调整'), _tr('更换')], 'refill': [_tr('补充'), _tr('更换'), _tr('加')],
              'reset_trip': [_tr('复位')], 'edit_program': [_tr('程序'), _tr('改回'), _tr('下载')]}
    return {'cause': cause, 'action': action}


def best_action(f):
    fx = W.FIXES.get(W.fault_kind(f)) or {}
    return max(fx, key=lambda a: fx[a]) if fx else None


def meta():
    from ..control import catalog as K
    return {'scenes': wo_scenes(),
            'causes': [{'id': k, 'label': label(c['label']), 'kinds': c['kinds']} for k, c in W.CAUSES.items()],
            'actions': [{'id': k, 'label': label(a['label']), 'loto': a['loto'], 'min': a['min'], 'cost': a['cost']} for k, a in W.ACTIONS.items()],
            'fixes': W.FIXES, 'cause_of_kind': W.CAUSE_OF_KIND,
            'faults': {**{k: label(v) for k, v in K.FAULTS.items()}, 'prog_param': _tr('程序参数被改（定时器、计数器、比较值）'),
                       'prog_logic': _tr('程序逻辑被改')},
            'rubric': W.RUBRIC, 'kw': kw_suggest(), 'max_variants': MAX_VARIANTS}


# ======================================================================= 规范化、标准路径、校验
def _s(v, n):
    return str(v or '').strip()[:n]


def _num(v, lo, hi, d):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return d
    return max(lo, min(hi, x))


def _kws(v):
    out = []
    for x in v if isinstance(v, list) else []:
        x = _s(x, 20)
        if x and x not in out:
            out.append(x)
    return out[:12]


def normalize(w):
    """表单送来的工单 → 干净的工单 JSON（不认识的字段丢掉，长度和范围收住，变体编号补齐）。"""
    w = w if isinstance(w, dict) else {}
    rep = w.get('report') if isinstance(w.get('report'), dict) else {}
    vf = w.get('verify') if isinstance(w.get('verify'), dict) else {}
    out = {'title': _s(w.get('title'), 60), 'scene': _s(w.get('scene'), 60), 'level': int(_num(w.get('level'), 1, 5, 3)),
           'minutes': int(_num(w.get('minutes'), 5, 240, 30)), 'skills': _kws(w.get('skills'))[:8],
           'report': {'from': _s(rep.get('from'), 60), 'time': _s(rep.get('time'), 20), 'text': _s(rep.get('text'), 1000)},
           'start': {'run': True},
           'verify': {'seconds': int(_num(vf.get('seconds'), 20, 600, 60)), 'good': _s(vf.get('good'), 60) or 'sorted_ok',
                      'min_ok': int(_num(vf.get('min_ok'), 1, 1000, 3)), 'zero': [_s(z, 60) for z in (vf.get('zero') or []) if _s(z, 60)][:8]},
           'variants': []}
    seen = set()
    for i, v in enumerate((w.get('variants') or [])[:MAX_VARIANTS]):
        if not isinstance(v, dict):
            continue
        vid = _s(v.get('id'), 30)
        if not ID_RE.match(vid) or vid in seen:
            n = i + 1
            while f'v{n}' in seen:
                n += 1
            vid = f'v{n}'
        seen.add(vid)
        inj = []
        for f in (v.get('inject') or [])[:4]:
            if not isinstance(f, dict):
                continue
            if f.get('cat') == 'program':
                inj.append({'cat': 'program', 'target': 'PLC', 'kind': f.get('kind') if f.get('kind') in PROG_KINDS else 'prog_param',
                            'find': str(f.get('find') or '')[:400], 'replace': str(f.get('replace') or '')[:400]})
            else:
                inj.append({'cat': 'part', 'target': _s(f.get('target'), 60), 'fault': _s(f.get('fault'), 40)})
        ans = v.get('answer') if isinstance(v.get('answer'), dict) else {}
        rk = v.get('record') if isinstance(v.get('record'), dict) else {}
        sr = v.get('std_record') if isinstance(v.get('std_record'), dict) else {}
        nv = {'id': vid, 'title': _s(v.get('title'), 60), 'weight': _num(v.get('weight'), 0, 100, 1), 'inject': inj,
              'answer': {'target': _s(ans.get('target'), 60) or (inj[0]['target'] if inj else ''), 'cause': _s(ans.get('cause'), 40)},
              'record': {'cause': _kws(rk.get('cause')), 'action': _kws(rk.get('action'))},
              'std_record': {k: _s(sr.get(k), 300) for k in REC_KEYS}, 'note': _s(v.get('note'), 200)}
        if nv['weight'] == int(nv['weight']):
            nv['weight'] = int(nv['weight'])
        alt = [a for a in (v.get('alt') or []) if isinstance(a, dict) and a.get('target') and a.get('cause')][:4]
        if alt:
            nv['alt'] = [{'target': _s(a['target'], 60), 'cause': _s(a['cause'], 40), 'credit': _num(a.get('credit'), 0, 1, 0.8)} for a in alt]
        out['variants'].append(nv)
    return out


def make_path(w, v, info):
    """标准路径：看现象 → 判断 → （要断电的处理：断电、挂牌、验电）→ 处理 → 摘牌、送电 → （改程序下载）→ 启动 → 试车 → 维修记录 → 交单。"""
    vc = W.verify_cfg(w)
    ans = W.answer_of(v)
    faults = v.get('inject') or []
    io = set((info or {}).get('io_comp') or {})
    tgt = ans.get('target')
    what = 'program' if tgt == 'PLC' else 'io' if tgt in io else 'look'
    p = [{'do': 'observe', 'target': tgt, 'what': what, **({'note': v['note']} if v.get('note') else {})},
         {'do': 'diagnose', 'target': tgt, 'cause': ans.get('cause')}]
    acts = [(f, best_action(f)) for f in faults if (f.get('cat') or 'part') != 'program']
    loto = any(W.ACTIONS.get(a or '', {}).get('loto') for _, a in acts)
    if loto:
        p += [{'do': 'power', 'on': False}, {'do': 'tag', 'on': True}, {'do': 'verify_dead'}]
    for f, a in acts:
        p.append({'do': 'fix', 'target': f.get('target'), 'action': a})
    if loto:
        p += [{'do': 'tag', 'on': False}, {'do': 'power', 'on': True}]
    for f in faults:
        if f.get('cat') == 'program':
            p.append({'do': 'edit_program', 'find': f.get('replace'), 'replace': f.get('find')})
    if (info or {}).get('has_start', True):
        p.append({'do': 'press', 'comp': 'START'})
    p.append({'do': 'test', 'seconds': vc['seconds']})
    p.append({'do': 'record', **{k: (v.get('std_record') or {}).get(k, '') for k in REC_KEYS}})
    p.append({'do': 'submit'})
    return p


def from_builtin(w):
    """从工单库复制：去掉内部字段，每个变体从标准路径里取回标准维修记录和排查要点。"""
    c = {k: copy.deepcopy(v) for k, v in w.items() if not k.startswith('_')}
    for v in c.get('variants') or []:
        rec = next((s for s in v.get('path') or [] if s.get('do') == 'record'), {})
        v.setdefault('std_record', {k: rec.get(k, '') for k in REC_KEYS})
        v.setdefault('note', _tr('；').join(s['note'] for s in v.get('path') or [] if s.get('do') == 'observe' and s.get('note'))[:200])
    return c


def _same(info, a, b):
    if not a or not b:
        return False
    if a == b:
        return True
    ioc = (info or {}).get('io_comp') or {}
    return ioc.get(b) == a or ioc.get(a) == b


def validate(w, info):
    """[{level: error|warn, where, msg}]：error 时不能存进工单库（草稿照样能存）。where = 'base' | 'verify' | 变体编号。"""
    out = []

    def err(where, msg, level='error'):
        out.append({'level': level, 'where': where, 'msg': msg})
    if not w.get('title'):
        err('base', _tr('写一个工单标题'))
    if info is None:
        err('base', _tr('场景"{v}"不能做排故工单（要有控制单元和参考程序）', v=w.get('scene')))
        return out
    if not (w.get('report') or {}).get('text'):
        err('base', _tr('写报修单的现象（学员接单时看到的就是这段话）'))
    vf = w.get('verify') or {}
    keys = {s['key'] for s in info['stats']}
    if vf.get('good') not in keys:
        err('verify', _tr('试车的合格品统计"{v}"在这个场景里没有', v=vf.get('good')))
    for z in vf.get('zero') or []:
        if z not in keys:
            err('verify', _tr('试车"必须为 0"的统计"{v}"在这个场景里没有', v=z))
    vs = w.get('variants') or []
    if not vs:
        err('base', _tr('至少加一个故障变体'))
    elif not any(float(v.get('weight') or 0) > 0 for v in vs):
        err('base', _tr('至少一个变体的抽中权重要大于 0'))
    tmap = {t['id']: t for t in info['targets']}
    src = info.get('program') or ''
    from ..control import catalog as K
    for v in vs:
        wh = v['id']
        if not v.get('title'):
            err(wh, _tr('写变体名称（老师看的，学员看不到）'))
        inj = v.get('inject') or []
        if not inj:
            err(wh, _tr('选一个故障点和故障'))
            continue
        for f in inj:
            if f.get('cat') == 'program':
                if not f.get('find') or not f.get('replace'):
                    err(wh, _tr('程序缺陷：写清楚把程序里的哪一段改成什么'))
                elif f['find'] == f['replace']:
                    err(wh, _tr('程序缺陷：改前改后一样'))
                elif f['find'] not in src:
                    err(wh, _tr('程序缺陷：参考程序里找不到"{v}"', v=f['find'][:40]))
                elif f['replace'] in src:
                    err(wh, _tr('程序缺陷：参考程序里本来就有"{v}"，没法判断学员改没改回来', v=f['replace'][:40]))
                continue
            if f.get('fault') == 'in_common' and f.get('target') == 'PLC' and f.get('group'):
                continue                                   # 输入公共端断线：设在 PLC 的一组输入上（内置工单用，表单里还没有）
            t = tmap.get(f.get('target'))
            if t is None or t['kind'] == 'program':
                err(wh, _tr('故障点"{v}"在这个场景里没有', v=f.get('target')))
            elif f.get('fault') not in t['faults']:
                err(wh, _tr('{t} 不能设"{f}"', t=t['label'], f=label(K.FAULTS.get(f.get('fault'), f.get('fault') or '—'))))
            elif not W.FIXES.get(W.fault_kind(f)):
                err(wh, _tr('"{f}"还没有对应的处理动作', f=f.get('fault')))
        ans = W.answer_of(v)
        if ans.get('cause') not in W.CAUSES:
            err(wh, _tr('选正确的故障原因'))
        else:
            want = W.CAUSE_OF_KIND.get(W.fault_kind(inj[0]))
            if want and ans['cause'] != want:
                err(wh, _tr('原因"{a}"和故障对不上，学员按现象一般会选"{b}"', a=label(W.CAUSES[ans['cause']]['label']),
                            b=label(W.CAUSES[want]['label'])), 'warn')
        if not any(_same(info, ans.get('target'), f.get('target')) for f in inj):
            err(wh, _tr('正确的故障点要是设故障的那个点（或它所在的部件）'))
        rk = v.get('record') or {}
        if not rk.get('cause') or not rk.get('action'):
            err(wh, _tr('维修记录关键词：原因和处理各至少写一个'))
        sr = v.get('std_record') or {}
        short = [k for k in REC_KEYS if len((sr.get(k) or '').strip()) < 4]
        if short:
            err(wh, _tr('标准维修记录四栏都要写（每栏至少 4 个字）'))
        else:
            if rk.get('cause') and not W._kw_hit(sr.get('cause'), rk['cause']):
                err(wh, _tr('标准维修记录的"原因"里没有任何一个原因关键词'))
            if rk.get('action') and not W._kw_hit(sr.get('action'), rk['action']):
                err(wh, _tr('标准维修记录的"处理"里没有任何一个处理关键词'))
        mins = sum(W.ACTIONS.get(best_action(f) or '', {}).get('min', 0) for f in inj if f.get('cat') != 'program')
        if mins > (w.get('minutes') or 30):
            err(wh, _tr('标准处理的现场作业就要 {m} 分钟，超过了限时', m=mins))
    return out


# ======================================================================= 自动检查
def path_score(w, v, path, info, test_ok):
    """按标准路径造一份事件日志，用评分规则（workorder.score_run）算分：标准路径必须满分。"""
    ans = W.answer_of(v)
    active = list(v.get('inject') or [])
    evs = []
    clock = [1000.0]

    def ev(kind, target=None, **d):
        clock[0] += 5
        evs.append({'kind': kind, 'target': target, 'at_ts': clock[0], 'sim_t': None, 'data': d})
    power, tag, verified = True, False, False
    ev('accept')
    for st in path:
        do = st.get('do')
        if do == 'observe':
            ev('observe', st.get('target'), what=st.get('what'))
        elif do == 'diagnose':
            ok = _same(info, st.get('target'), ans.get('target')) and st.get('cause') == ans.get('cause')
            ev('diagnose', st.get('target'), cause=st.get('cause'), ok=ok, near=False, credit=1.0 if ok else 0.0)
        elif do == 'power':
            power = bool(st.get('on'))
            if power:
                verified = False
            ev('power', on=power)
        elif do == 'tag':
            tag = bool(st.get('on'))
            ev('tag', on=tag)
        elif do == 'verify_dead':
            verified = not power
            ev('verify_dead', dead=not power)
        elif do == 'fix':
            act = st.get('action')
            m = W.ACTIONS.get(act) or {}
            vet = []
            if m.get('loto'):
                if power:
                    vet.append('live_work')
                else:
                    if not tag:
                        vet.append('no_tag')
                    if not verified:
                        vet.append('no_verify')
            effect, credit = 'none', 0.0
            for f in list(active):
                if (f.get('cat') or 'part') == 'program' or not _same(info, st.get('target'), f.get('target')):
                    continue
                c = (W.FIXES.get(W.fault_kind(f)) or {}).get(act)
                if c:
                    active.remove(f)
                    effect, credit = 'fixed', float(c)
                    break
            ev('fix', st.get('target'), action=act, effect=effect, credit=credit, vetoes=vet, cost=m.get('cost', 0), min=m.get('min', 0))
        elif do == 'edit_program':
            for f in list(active):
                if f.get('cat') == 'program' and st.get('find') == f.get('replace'):
                    active.remove(f)
            if not any(f.get('cat') == 'program' for f in active) and not any(e['kind'] == 'fix' and e['data'].get('effect') == 'fixed' for e in evs):
                ev('fix', 'PLC', action='edit_program', effect='fixed', credit=1.0, vetoes=[], cost=0, min=0)
        elif do == 'test':
            ev('test_start', base={})
            ok = bool(test_ok) and not active and power and not tag
            ev('test_end', ok=ok, good=0, bad={}, msg='', at=clock[0] + 1)
        elif do == 'record':
            ev('record', **{k: st.get(k, '') for k in REC_KEYS})
        elif do == 'submit':
            ev('submit')
    run = {'started_ts': 1000.0, 'finished_ts': clock[0], 'mode': 'practice'}
    return W.score_run(w, v, run, evs, clock[0])


def _diff_txt(base, got, keys):
    out = []
    for k in keys:
        a, b = W._get_path(base, k), W._get_path(got, k)
        if a != b:
            out.append(_tr('{k} {a} → {b}', k=_stat_label(k), a=f'{a:g}', b=f'{b:g}'))
    return out


def check(w, info):
    """自动检查 → {ok, baseline{ok, msg}, variants[{id, title, ok, items[{key, ok, level, msg}]}], issues}。"""
    issues = validate(w, info)
    res = {'ok': False, 'baseline': None, 'variants': [], 'issues': issues, 'at': db.store.now()}
    if info is None:
        return res
    s = scenes.load_scene(w['scene'])
    prog0 = ref_program(s)
    vc = W.verify_cfg(w)
    t0 = time.time()
    # 无故障：按同样的流程试车也要合格（不然验收条件本身就有问题）
    base = Line(s, prog0)
    base.start()
    base.adv(WARM_S)
    st_base = base.stats()
    g, bad = service(base, vc, lambda: None)
    b_ok = not base.error and vc['min_ok'] <= g <= vc.get('max_ok', float('inf')) and not any(bad.values())
    res['baseline'] = {'ok': b_ok, 'good': g, 'msg': _tr('无故障时按标准流程试车合格：合格品 {n} 件', n=int(g)) if b_ok else
                       (base.error or _tr('无故障时试车也不合格：合格品 {n} 件（要求至少 {m} 件）{x}', n=int(g), m=vc['min_ok'],
                                                    x=''.join(_tr('，{k} {v:g}', k=_stat_label(k), v=val) for k, val in bad.items() if val)))}
    watch = [vc['good']] + list(vc['zero']) + [k for k in ('sorted_ok', 'sorted_wrong', 'labels_wasted', 'spilled', 'hard_drops', 'removed')
                                                   if k not in vc['zero'] and k != vc['good']]
    bad_ids = {x['where'] for x in issues if x['level'] == 'error'}
    for v in w.get('variants') or []:
        items = []
        row = {'id': v['id'], 'title': v.get('title'), 'items': items, 'ok': False}
        res['variants'].append(row)
        if v['id'] in bad_ids:
            items.append({'key': 'form', 'ok': False, 'level': 'error', 'msg': _tr('表单还有问题，先改好')})
            continue
        inj = v.get('inject') or []
        prog = [f for f in inj if f.get('cat') == 'program']
        bad_prog = copy.deepcopy(prog0)
        for f in prog:
            bad_prog['source'] = bad_prog['source'].replace(f['find'], f['replace'], 1)
        ln = Line(s, bad_prog)
        if ln.error:
            items.append({'key': 'inject', 'ok': False, 'level': 'error', 'msg': _tr('改过的程序编译不过：{e}', e=ln.error)})
            continue
        errs = [e for e in (ln.sim.inject(W.sim_target(f), f['fault']) for f in inj if f.get('cat') != 'program') if e]
        if errs:
            items.append({'key': 'inject', 'ok': False, 'level': 'error', 'msg': _tr('设不上故障：{e}', e=errs[0])})
            continue
        ln.start()
        ln.adv(WARM_S)
        st = ln.stats()
        diff = _diff_txt(st_base, st, watch)
        seen = (W._get_path(st, vc['good']) < W._get_path(st_base, vc['good'])
                or any(W._get_path(st, z) > W._get_path(st_base, z) for z in vc['zero']))
        if seen:
            items.append({'key': 'symptom', 'ok': True, 'level': 'ok', 'msg': _tr('设故障后 {n} 秒，现象：{d}', n=WARM_S, d=_tr('，').join(diff[:3]))})
        elif diff:
            items.append({'key': 'symptom', 'ok': True, 'level': 'warn',
                          'msg': _tr('试车验收的统计里看不出这个故障（只有 {d} 不一样）：学员得靠监控 I/O 才能发现', d=_tr('，').join(diff[:3]))})
        else:
            items.append({'key': 'symptom', 'ok': True, 'level': 'warn', 'msg': _tr('设故障后 {n} 秒，线上看不出任何变化：学员很难发现', n=WARM_S)})

        def clear(ln=ln, inj=inj, prog=prog):
            for f in inj:
                if f.get('cat') == 'program':
                    continue
                W.clear_part(ln.sim, f)
                if best_action(f) == 'refill':
                    W.refill(ln.sim, (info.get('io_comp') or {}).get(f['target']) or f['target'])
            if prog:
                ln.reload(copy.deepcopy(prog0))
        g, bad = service(ln, vc, clear, power=any(f.get('cat') != 'program' for f in inj))
        f_ok = not ln.error and vc['min_ok'] <= g <= vc.get('max_ok', float('inf')) and not any(bad.values())
        items.append({'key': 'fixed', 'ok': f_ok, 'level': 'ok' if f_ok else 'error',
                      'msg': _tr('按标准处理后试车合格：合格品 {n} 件', n=int(g)) if f_ok else
                      (ln.error or _tr('按标准处理后试车还是不合格：合格品 {n} 件（要求至少 {m} 件）{x}', n=int(g), m=vc['min_ok'],
                                               x=''.join(_tr('，{k} {v:g}', k=_stat_label(k), v=val) for k, val in bad.items() if val)))})
        path = v.get('path') or make_path(w, v, info)
        sc = path_score(w, v, path, info, f_ok)
        full = sc['score'] >= sc['max'] - 1e-6
        lost = [f"{d['label']} {d['got']:g}/{d['weight']:g}" for d in sc['details'] if d['got'] < d['weight'] - 1e-6]
        items.append({'key': 'score', 'ok': full, 'level': 'ok' if full else 'error',
                      'msg': _tr('标准路径按评分规则得 {s} / {m} 分', s=f"{sc['score']:g}", m=f"{sc['max']:g}") + ('' if full else _tr('：扣在 {v}', v=_tr('、').join(lost)))})
        row['ok'] = all(i['ok'] for i in items)
    res['seconds'] = round(time.time() - t0, 2)
    res['ok'] = (b_ok and bool(res['variants']) and all(r['ok'] for r in res['variants'])
                 and not any(x['level'] == 'error' for x in issues))
    return res


# ======================================================================= 存取
def _draft(row):
    d = db.jl(row['data'], {})
    d['id'] = row['id']
    return d


def _status(row):
    if not row['published_at']:
        return 'draft'
    return 'published' if row['pub_hash'] == _hash(_draft(row)) else 'changed'


def _brief(row):
    d = _draft(row)
    return {'id': row['id'], 'title': d.get('title'), 'scene': d.get('scene'), 'variants': len(d.get('variants') or []), 'owner': row['owner'],
            'updated': row['updated'], 'published_at': row['published_at'], 'status': _status(row)}


def _used_by(wid):
    n = db.q("select count(*) n from assignments where kind='workorder' and spec like ?", (f'%"wo": "{wid}"%',), one=True)
    return int((n or {}).get('n') or 0)


def _done_variants(wid):
    W.ready()
    return {r['variant'] for r in db.q('select distinct variant from wo_runs where wo=?', (wid,)) or []}


def _new_id():
    lib = W._load_all()
    while True:
        wid = 'u' + secrets.token_hex(4)
        if wid not in lib and not _row(wid):
            return wid


def register(app, mgr):
    from .api import need_teacher
    os.makedirs(lib_dir(), exist_ok=True)
    W.add_dir(lib_dir())

    def need_row(u, wid):
        row = _row(wid)
        if not row:
            raise HTTPException(404, _tr('没有这张工单：{v}', v=wid))
        if not can_edit(u, row):
            raise HTTPException(403, _tr('这不是你编的工单'))
        return row

    async def info_of(sid):
        return await asyncio.to_thread(scene_info, sid) if sid else None

    @app.get('/api/teach/wo-author/meta')
    async def woa_meta(request: Request):
        need_teacher(request)
        return await asyncio.to_thread(meta)

    @app.get('/api/teach/wo-author/scenes/{sid}')
    async def woa_scene(sid: str, request: Request):
        need_teacher(request)
        info = await info_of(sid)
        if info is None:
            raise HTTPException(404, _tr('场景"{v}"不能做排故工单（要有控制单元和参考程序）', v=sid))
        return {k: v for k, v in info.items() if k != 'io_comp'}

    @app.get('/api/teach/wo-author')
    async def woa_list(request: Request):
        u = need_teacher(request)
        _ready()
        if u['role'] in ('admin', 'orgadmin'):
            rows = db.q('select * from wo_drafts where coalesce(org, ?)=? order by updated desc', ('default', _org(u))) or []
        else:
            rows = db.q('select * from wo_drafts where owner=? order by updated desc', (u['username'],)) or []
        names = {x['username']: x['name'] for x in store.q('select username, name from users')} if rows else {}
        mine = []
        for r in rows:
            b = _brief(r)
            b['owner_name'] = names.get(r['owner']) or r['owner']
            mine.append(b)
        ids = {r['id'] for r in rows}
        lib = [{**W.summary(w), 'authored': bool(w.get('_owner'))} for w in W.all_defs() if visible(u, w) and w['id'] not in ids]
        return {'mine': mine, 'library': lib}

    @app.post('/api/teach/wo-author')
    async def woa_new(request: Request, body: dict = Body(default={})):
        u = need_teacher(request)
        _ready()
        body = body or {}
        if body.get('copy'):
            src = W.get(str(body['copy']))
            if not src or not visible(u, src):
                raise HTTPException(404, _tr('工单库里没有 {v}', v=body['copy']))
            d = normalize(from_builtin(src))
            d['title'] = (d['title'] + _tr('（副本）'))[:60]
        else:
            sid = str(body.get('scene') or '')
            ok_ids = [x['id'] for x in wo_scenes()]
            if sid not in ok_ids:
                sid = 's16_food_line' if 's16_food_line' in ok_ids else (ok_ids[-1] if ok_ids else '')
            info = await info_of(sid)
            df = (info or {}).get('defaults') or {}
            d = normalize({'title': str(body.get('title') or _tr('新排故工单'))[:60], 'scene': sid, 'level': 3, 'minutes': 30,
                           'verify': {'seconds': df.get('seconds', 60), 'good': df.get('good'), 'min_ok': df.get('min_ok', 3), 'zero': df.get('zero') or []},
                           'variants': []})
        wid = _new_id()
        now = db.store.now()
        db.x('insert into wo_drafts(id, owner, org, data, created, updated) values(?,?,?,?,?,?)',
             (wid, u['username'], _org(u), json.dumps(d, ensure_ascii=False), now, now))
        return {'ok': True, 'id': wid}

    @app.get('/api/teach/wo-author/{wid}')
    async def woa_get(wid: str, request: Request):
        u = need_teacher(request)
        row = need_row(u, wid)
        d = _draft(row)
        info = await info_of(d.get('scene'))
        return {'wo': d, 'issues': validate(d, info), 'status': _status(row), 'published_at': row['published_at'], 'used': _used_by(wid),
                'done_variants': sorted(_done_variants(wid))}

    @app.put('/api/teach/wo-author/{wid}')
    async def woa_save(wid: str, request: Request, body: dict = Body(...)):
        u = need_teacher(request)
        row = need_row(u, wid)
        d = normalize((body or {}).get('wo'))
        info = await info_of(d.get('scene'))
        for v in d['variants']:
            v['path'] = make_path(d, v, info)
        db.x('update wo_drafts set data=?, updated=? where id=?', (json.dumps(d, ensure_ascii=False), db.store.now(), wid))
        d['id'] = wid
        return {'ok': True, 'wo': d, 'issues': validate(d, info), 'status': _status(_row(wid))}

    @app.delete('/api/teach/wo-author/{wid}')
    async def woa_delete(wid: str, request: Request):
        u = need_teacher(request)
        need_row(u, wid)
        n = _used_by(wid)
        if n:
            raise HTTPException(400, _tr('已经有 {n} 个作业用了这张工单，不能删', n=n))
        p = os.path.join(lib_dir(), f'{wid}.json')
        if os.path.exists(p):
            os.remove(p)
            W._defs.clear()
        db.x('delete from wo_drafts where id=?', (wid,))
        return {'ok': True}

    @app.post('/api/teach/wo-author/{wid}/check')
    async def woa_check(wid: str, request: Request):
        u = need_teacher(request)
        row = need_row(u, wid)
        d = _draft(row)
        info = await info_of(d.get('scene'))
        return await asyncio.to_thread(check, d, info)

    @app.post('/api/teach/wo-author/{wid}/publish')
    async def woa_publish(wid: str, request: Request):
        """存进工单库：先自动检查（全过才存）；已经有学员做过的变体不能删。"""
        u = need_teacher(request)
        row = need_row(u, wid)
        d = _draft(row)
        info = await info_of(d.get('scene'))
        done = _done_variants(wid)
        gone = sorted(done - {v['id'] for v in d.get('variants') or []})
        if gone:
            raise HTTPException(400, _tr('变体"{v}"已经有学员做过，不能删；不想再抽到它，把抽中权重改成 0', v=_tr('、').join(gone)))
        res = await asyncio.to_thread(check, d, info)
        if not res['ok']:
            return {'ok': False, 'check': res}
        out = {k: v for k, v in d.items() if k != 'id'}
        out.update({'id': wid, '_owner': row['owner'], '_org': row['org'] or 'default', '_updated': db.store.now()})
        os.makedirs(lib_dir(), exist_ok=True)
        p = os.path.join(lib_dir(), f'{wid}.json')
        tmp = p + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        os.replace(tmp, p)
        W._defs.clear()
        db.x('update wo_drafts set published_at=?, pub_hash=? where id=?', (db.store.now(), _hash(_draft(row)), wid))
        return {'ok': True, 'check': res, 'status': 'published'}
